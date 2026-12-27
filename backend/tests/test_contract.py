"""Actual HTTP and WebSocket integration tests using a disposable local server."""
import asyncio
import json
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import uvicorn
from websockets.asyncio.client import connect
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.push import encode


class ContractTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        # Measure production-style networking, without asyncio's debug tracing overhead.
        asyncio.get_running_loop().set_debug(False)
        settings = Settings(database=':memory:', overs=2, simulator=False,
                            admin_email='admin@example.com', admin_password='adminpass123')
        config = uvicorn.Config(create_app(settings), host='127.0.0.1', port=0, log_level='error', access_log=False)
        self.server = uvicorn.Server(config)
        self.server_task = asyncio.create_task(self.server.serve())
        async with asyncio.timeout(10):
            while not self.server.started:
                await asyncio.sleep(0.02)
        port = self.server.servers[0].sockets[0].getsockname()[1]
        self.base = f'http://127.0.0.1:{port}'
        self.ws_base = f'ws://127.0.0.1:{port}/ws?matchId=demo&since='
        self.sockets = []

    async def asyncTearDown(self):
        await asyncio.gather(*(socket.close() for socket in self.sockets), return_exceptions=True)
        self.server.should_exit = True
        await asyncio.wait_for(self.server_task, 10)

    async def api(self, path, body=None, token=None, method=None):
        def call():
            headers = {'Content-Type': 'application/json'}
            if token:
                headers['Authorization'] = f'Bearer {token}'
            request = Request(self.base + path, data=json.dumps(body).encode() if body is not None else None,
                              headers=headers, method=method or ('POST' if body is not None else 'GET'))
            try:
                with urlopen(request, timeout=10) as response:
                    return response.status, json.load(response)
            except HTTPError as error:
                with error:
                    return error.code, json.load(error)
        return await asyncio.to_thread(call)

    async def socket(self, since):
        client = await connect(self.ws_base + str(since), open_timeout=10)
        self.sockets.append(client)
        return client

    async def receive(self, socket, event_type='ball'):
        async with asyncio.timeout(3):
            while True:
                event = json.loads(await socket.recv())
                if event['type'] == event_type:
                    return event

    async def test_wicket_notification_subscription_api(self):
        root = '/api/matches/demo/push'
        code, key = await self.api(root + '/key')
        self.assertEqual(code, 200)
        self.assertEqual((await self.api(root + '/key'))[1], key)
        device = ec.generate_private_key(ec.SECP256R1())
        subscription = {'endpoint': 'https://fcm.googleapis.com/fcm/send/test-contract', 'auth': encode(b'0123456789abcdef'),
                        'p256dh': encode(device.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))}
        self.assertEqual((await self.api(root + '/subscribe', dict(subscription, endpoint='https://127.0.0.1/private')))[0], 422)
        self.assertEqual(await self.api(root + '/subscribe', subscription), (200, {'subscribed': True}))
        self.assertEqual(await self.api(root + '/status', subscription), (200, {'subscribed': True}))
        invalid = dict(subscription, auth=encode(b'fedcba9876543210'))
        self.assertEqual((await self.api(root + '/subscribe', invalid))[0], 403)
        self.assertEqual(await self.api(root + '/unsubscribe', invalid), (200, {'subscribed': False}))
        self.assertEqual(await self.api(root + '/status', subscription), (200, {'subscribed': True}))
        self.assertEqual(await self.api(root + '/unsubscribe', subscription), (200, {'subscribed': False}))
        self.assertEqual(await self.api(root + '/status', subscription), (200, {'subscribed': False}))

    async def test_bounded_history_and_websocket_replay(self):
        root = '/api/matches/demo'
        service = self.server.config.app.state.service
        for _ in range(625):
            service.db.tick('demo', '1')
        _, snapshot = await self.api(root)
        until = snapshot['last_seq']
        self.assertEqual(until, 625)

        code, first = await self.api(root + f'/balls?since=0&until={until}&limit=250')
        self.assertEqual(code, 200)
        self.assertEqual([b['seq'] for b in first['balls']], list(range(1, 251)))
        service.tick('1')
        code, second = await self.api(root + f'/balls?since=250&until={until}&limit=250')
        self.assertEqual(code, 200)
        self.assertEqual([b['seq'] for b in second['balls']], list(range(251, 501)))
        _, third = await self.api(root + f'/balls?since=500&until={until}&limit=250')
        self.assertEqual([b['seq'] for b in third['balls']], list(range(501, 626)))
        self.assertEqual((await self.api(root + '/balls?limit=501'))[0], 422)
        self.assertEqual(await self.api(root + f'/balls?since={until}&until={until}&limit=10'), (200, {'balls': []}))
        # Unpaginated legacy callers still receive the entire ordered history.
        _, history = await self.api(root + '/balls?since=0')
        self.assertEqual([b['seq'] for b in history['balls']], list(range(1, 627)))

        # The server replays multiple bounded pages before a new live ball.
        replay = await self.socket(0)
        self.assertEqual((await self.receive(replay))['seq'], 1)
        live = service.tick('1')
        self.assertEqual(live['seq'], 627)
        for expected in range(2, 627):
            self.assertEqual((await self.receive(replay))['seq'], expected)
        marker = await self.receive(replay, 'replay_complete')
        self.assertEqual(marker['seq'], 626)
        self.assertEqual((await self.receive(replay))['seq'], 627)

    async def test_contract_and_fifty_clients(self):
        root = '/api/matches/demo'
        self.assertEqual(await self.api('/api/health'), (200, {'status': 'ok'}))
        code, first = await self.api('/api/auth/signup', {'email': 'fan@example.com', 'password': 'password123', 'name': 'Fan', 'role': 'admin'})
        self.assertEqual(code, 201)
        self.assertEqual(first['user']['role'], 'fan')
        token = first['token']
        _, second = await self.api('/api/auth/signup', {'email': 'another@example.com', 'password': 'password123', 'name': 'Another'})
        _, admin = await self.api('/api/auth/login', {'email': 'admin@example.com', 'password': 'adminpass123'})
        self.assertEqual(admin['user']['role'], 'admin')
        self.assertEqual((await self.api('/api/auth/login', {'email': 'fan@example.com', 'password': 'wrong'}))[0], 401)
        self.assertEqual((await self.api('/api/auth/login', {'email': 'fan@example.com', 'password': 'password123'}))[0], 200)
        self.assertEqual((await self.api(root + '/simulate', {}, token))[0], 403)
        self.assertEqual((await self.api(root + '/simulate', {}))[0], 401)
        controls = {'enabled': False, 'daily_budget': 40}
        self.assertEqual((await self.api(root + '/ai-controls'))[0], 401)
        self.assertEqual((await self.api(root + '/ai-controls', token=token))[0], 403)
        self.assertEqual((await self.api(root + '/ai-controls', controls, token))[0], 403)
        code, saved = await self.api(root + '/ai-controls', controls, admin['token'])
        self.assertEqual(code, 200)
        self.assertEqual((saved['enabled'], saved['daily_budget']), (False, 40))
        self.assertEqual((await self.api(root + '/ai-controls', token=admin['token']))[1]['daily_budget'], 40)
        _, matches = await self.api('/api/matches')
        self.assertEqual(matches['matches'][0]['id'], 'demo')
        prediction = {'innings': 1, 'over': 1, 'bucket': '6-10'}
        self.assertEqual((await self.api(root + '/predictions', prediction, token))[0], 201)
        self.assertEqual((await self.api(root + '/predictions', prediction, token))[0], 409)
        self.assertEqual((await self.api(root + '/predictions', dict(prediction, bucket='0-5'), second['token']))[0], 201)

        sockets = await asyncio.gather(*(self.socket(0) for _ in range(50)))
        await sockets[0].send(json.dumps({'type': 'activity', 'active': False}))
        await asyncio.sleep(0.05)
        _, controls_state = await self.api(root + '/ai-controls', token=admin['token'])
        self.assertEqual(controls_state['active_viewers'], 49)
        await sockets[0].send(json.dumps({'type': 'activity', 'active': True}))
        start = time.perf_counter()
        _, delivery = await self.api(root + '/simulate', {'outcome': 'WD'}, admin['token'])
        first_ball = delivery['ball']
        seen = await asyncio.gather(*(self.receive(socket) for socket in sockets))
        elapsed = time.perf_counter() - start
        print(f'50 clients received sequence {first_ball["seq"]} in {elapsed:.3f} seconds')
        self.assertLess(elapsed, 1)
        self.assertTrue(all(ball['seq'] == first_ball['seq'] for ball in seen))
        self.assertEqual(first_ball['scoreboard']['overs'], '0.0')
        self.assertEqual((await self.api(root + '/predictions', prediction, second['token']))[0], 409)

        await asyncio.gather(*(socket.close() for socket in sockets[:10]))
        sequences = []
        for outcome in ('1', '2', '4', '0', '0', '0'):
            start = time.perf_counter()
            _, delivery = await self.api(root + '/simulate', {'outcome': outcome}, admin['token'])
            sequences.append(delivery['ball']['seq'])
            live_events = await asyncio.gather(*(self.receive(socket) for socket in sockets[10:]))
            self.assertLess(time.perf_counter() - start, 1)
            self.assertTrue(all(event['seq'] == sequences[-1] for event in live_events))
        replay_clients = await asyncio.gather(*(self.socket(first_ball['seq']) for _ in range(10)))
        for index, expected in enumerate(sequences):
            events = await asyncio.gather(*(self.receive(socket) for socket in replay_clients))
            self.assertTrue(all(event['seq'] == expected for event in events), msg=f'Replay index {index}')
        _, history = await self.api(root + f'/balls?since={first_ball["seq"]}')
        self.assertEqual([ball['seq'] for ball in history['balls']], sequences)
        final_score = history['balls'][-1]['scoreboard']
        self.assertEqual((final_score['runs'], final_score['overs']), (8, '1.0'))
        _, leaderboard = await self.api(root + '/leaderboard')
        self.assertEqual([entry['points'] for entry in leaderboard['leaderboard']], [10, 3])

        # A live delivery following replay must arrive after the last missed delivery.
        _, live = await self.api(root + '/simulate', {'outcome': '1'}, admin['token'])
        events = await asyncio.gather(*(self.receive(socket) for socket in replay_clients + sockets[10:]))
        self.assertTrue(all(event['seq'] == live['ball']['seq'] for event in events))
        self.assertEqual((await self.api(root + '/chat', {'text': 'you are a fucking idiot'}, second['token']))[0], 422)
        self.assertEqual((await self.api(root + '/chat', {'text': 'Great cricket!'}, token))[0], 201)
        chat_event = await self.receive(replay_clients[0], 'chat')
        self.assertEqual(chat_event['message']['text'], 'Great cricket!')
        for i in range(4):
            self.assertEqual((await self.api(root + '/chat', {'text': f'Cheer {i}'}, token))[0], 201)
        self.assertEqual((await self.api(root + '/chat', {'text': 'One more'}, token))[0], 429)
        _, answer = await self.api(root + '/ask', {'question': 'Who is the top scorer?'})
        self.assertIn('runs from', answer['answer'])
        _, threshold = await self.api(root + '/ask', {'question': 'Who scored more than 20?'})
        self.assertEqual(threshold['rows'], [])
        self.assertIn('No batter has scored more than 20 runs', threshold['answer'])
        _, refusal = await self.api(root + '/ask', {'question': 'What is the weather in Mumbai tomorrow?'})
        self.assertIn('don’t have enough information', refusal['answer'])


if __name__ == '__main__':
    unittest.main()
