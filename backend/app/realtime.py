import asyncio
import json
from dataclasses import dataclass, field

from fastapi import WebSocket, WebSocketDisconnect


@dataclass(eq=False)
class Subscriber:
    queue: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(maxsize=512))
    overflow: bool = False


class Hub:
    def __init__(self):
        self.rooms: dict[str, set[Subscriber]] = {}

    def subscribe(self, match_id: str) -> Subscriber:
        subscriber = Subscriber()
        self.rooms.setdefault(match_id, set()).add(subscriber)
        return subscriber

    def unsubscribe(self, match_id: str, subscriber: Subscriber):
        room = self.rooms.get(match_id)
        if room is not None:
            room.discard(subscriber)
            if not room:
                self.rooms.pop(match_id, None)

    def publish(self, match_id: str, event: dict):
        payload = json.dumps(event, ensure_ascii=False, separators=(',', ':'))
        for subscriber in self.rooms.get(match_id, set()):
            if subscriber.overflow:
                continue
            try:
                subscriber.queue.put_nowait((event, payload))
            except asyncio.QueueFull:
                subscriber.overflow = True

    def online(self, match_id: str) -> int:
        return len(self.rooms.get(match_id, ()))

    async def stream(self, match_id: str, socket: WebSocket, db, since: int):
        await socket.accept()
        # Register and read the replay snapshot without yielding to a concurrent publisher.
        # New balls published during replay wait in this connection's independent queue.
        subscriber = self.subscribe(match_id)
        replay = db.balls(match_id, since)

        async def sender():
            last = since
            for event in replay:
                await socket.send_json(event)
                last = event['seq']
            while True:
                if subscriber.overflow:
                    await socket.close(code=1013, reason='Reconnect to replay missed balls')
                    return
                event, payload = await subscriber.queue.get()
                if event.get('type') == 'ball':
                    if event['seq'] <= last:
                        continue
                    last = event['seq']
                await socket.send_text(payload)

        async def receiver():
            while True:
                message = await socket.receive()
                if message.get('type') == 'websocket.disconnect':
                    return

        tasks = [asyncio.create_task(sender()), asyncio.create_task(receiver())]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        except WebSocketDisconnect:
            pass
        finally:
            self.unsubscribe(match_id, subscriber)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

