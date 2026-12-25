"""Run the live fan-out and replay check against a deployed Krikbuzz instance."""
import argparse
import asyncio
import json
import time
from datetime import datetime
from urllib.parse import urlencode, urlsplit, urlunsplit
from urllib.request import urlopen

from websockets.asyncio.client import connect


def ws_address(origin: str, since: int) -> str:
    url = urlsplit(origin)
    scheme = 'wss' if url.scheme == 'https' else 'ws'
    return urlunsplit((scheme, url.netloc, '/ws', urlencode({'matchId': 'demo', 'since': since}), ''))


def cursor(origin: str) -> int:
    with urlopen(origin.rstrip('/') + '/api/matches/demo', timeout=15) as response:
        return json.load(response)['last_seq']


async def next_ball(socket) -> tuple[dict, float]:
    async with asyncio.timeout(15):
        while True:
            message = json.loads(await socket.recv())
            if message['type'] == 'ball':
                return message, time.time()


async def run(origin: str, clients: int, rounds: int) -> None:
    since = await asyncio.to_thread(cursor, origin)
    sockets = await asyncio.gather(*(connect(ws_address(origin, since), open_timeout=15) for _ in range(clients)))
    try:
        # Allow every connection to consume startup replay before measuring fresh deliveries.
        warmup_cursor = await asyncio.to_thread(cursor, origin)
        for seq in range(since + 1, warmup_cursor + 1):
            events = await asyncio.gather(*(next_ball(socket) for socket in sockets))
            assert all(ball['seq'] == seq for ball, _ in events), 'Startup replay mismatch'
        last_seq = warmup_cursor
        for _ in range(rounds):
            events = await asyncio.gather(*(next_ball(socket) for socket in sockets))
            last_seq += 1
            assert all(ball['seq'] == last_seq for ball, _ in events), 'Client sequence mismatch'
            arrivals = [arrival for _, arrival in events]
            created = datetime.fromisoformat(events[0][0]['created_at']).timestamp()
            latest_delay = max(arrivals) - created
            spread = max(arrivals) - min(arrivals)
            print(f'Ball {last_seq}: {clients}/{clients} clients | fan-out spread {spread:.3f}s | maximum delivery delay {latest_delay:.3f}s')
            assert latest_delay < 1.0, 'Delivery exceeded one-second target (ensure client and server clocks are synchronized)'

        await sockets[0].close()
        missed = [(await next_ball(sockets[1]))[0]['seq'] for _ in range(2)]
        replay = await connect(ws_address(origin, last_seq), open_timeout=15)
        sockets[0] = replay
        replayed = [(await next_ball(replay))[0]['seq'] for _ in range(2)]
        assert replayed == missed == [last_seq + 1, last_seq + 2], 'Reconnect replay mismatch'
        print(f'Reconnect replay verified: {replayed}')
    finally:
        await asyncio.gather(*(socket.close() for socket in sockets), return_exceptions=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', required=True, help='Public or local FastAPI HTTP(S) origin')
    parser.add_argument('--clients', type=int, default=50)
    parser.add_argument('--rounds', type=int, default=5)
    args = parser.parse_args()
    if args.clients < 2 or args.rounds < 1:
        parser.error('At least two clients and one round are required')
    asyncio.run(run(args.url, args.clients, args.rounds))
