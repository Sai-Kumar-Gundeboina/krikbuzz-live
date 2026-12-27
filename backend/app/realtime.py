import asyncio
import json
import time
from dataclasses import dataclass, field

from fastapi import WebSocket, WebSocketDisconnect


@dataclass(eq=False)
class Subscriber:
    queue: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(maxsize=512))
    overflow: bool = False
    last_active: float = field(default_factory=time.monotonic)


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

    def active(self, match_id: str) -> int:
        now = time.monotonic()
        return sum(now - subscriber.last_active < 60 for subscriber in self.rooms.get(match_id, ()))

    async def stream(self, match_id: str, socket: WebSocket, db, since: int):
        await socket.accept()
        # Register and capture the high-water mark without yielding to a concurrent publisher.
        # New balls published during replay wait in this connection's independent queue.
        subscriber = self.subscribe(match_id)
        replay_until = db.state(match_id)['last_seq']

        async def sender():
            last = since
            while last < replay_until:
                page = db.ball_page(match_id, last, replay_until)
                if not page:
                    break
                for row in page:
                    if subscriber.overflow:
                        await socket.close(code=1013, reason='Reconnect to replay missed balls')
                        return
                    await socket.send_text(row['event'])
                    last = row['seq']
                await asyncio.sleep(0)
            if subscriber.overflow:
                await socket.close(code=1013, reason='Reconnect to replay missed balls')
                return
            await socket.send_json({'type': 'replay_complete', 'seq': last})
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
                text = message.get('text')
                if text and len(text) < 200:
                    try:
                        activity = json.loads(text)
                        if isinstance(activity, dict) and activity.get('type') == 'activity' and isinstance(activity.get('active'), bool):
                            subscriber.last_active = time.monotonic() if activity['active'] else float('-inf')
                    except ValueError:
                        pass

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

