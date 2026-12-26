import asyncio
import json
import unittest
from unittest.mock import patch

import http_ece
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from requests import Response

from backend.app.ai import Gemini
from backend.app.database import Database
from backend.app.main import MatchService
from backend.app.push import WicketPush, encode, valid_endpoint, valid_keys
from backend.app.realtime import Hub


class WicketPushTests(unittest.IsolatedAsyncioTestCase):
    async def test_wicket_is_encrypted_and_expired_subscription_is_removed(self):
        db = Database(':memory:', 5)
        self.addCleanup(db.close)
        push = WicketPush(db)
        self.assertEqual(WicketPush(db).public_key, push.public_key)
        device = ec.generate_private_key(ec.SECP256R1())
        auth = b'0123456789abcdef'
        public = device.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        endpoint = 'https://fcm.googleapis.com/fcm/send/test-device'
        self.assertTrue(valid_endpoint(endpoint))
        self.assertTrue(valid_keys(encode(auth), encode(public)))
        for invalid in ['http://fcm.googleapis.com/fcm/send/test', 'https://fcm.googleapis.com.evil.test/fcm/send/test',
                        'https://127.0.0.1/admin', 'https://fcm.googleapis.com@127.0.0.1/fcm/send/test']:
            self.assertFalse(valid_endpoint(invalid))
        db.subscribe_push(endpoint, encode(auth), encode(public))
        db.subscribe_push(endpoint, encode(auth), encode(public))
        self.assertEqual(len(db.push_subscriptions()), 1)
        service = MatchService(db, Hub(), Gemini('', ''), push)
        service.tick('4')
        self.assertTrue(push.queue.empty())
        ball = service.tick('W')
        payload = push.queue.get_nowait()
        self.assertEqual(payload['seq'], ball['seq'])
        self.assertIn(ball['batter'], payload['title'])
        self.assertIn(str(ball['scoreboard']['wickets']), payload['body'])

        response = Response()
        response.status_code = 201
        response._content = b''
        with patch('backend.app.push.NoRedirectSession.post', return_value=response) as send:
            self.assertTrue(push.send(db.push_subscriptions()[0], payload))
            args, kwargs = send.call_args
            self.assertEqual(args[0], endpoint)
            self.assertIn('vapid', kwargs['headers']['authorization'].lower())
            plain = http_ece.decrypt(kwargs['data'], private_key=device, auth_secret=auth, version='aes128gcm')
            self.assertEqual(json.loads(plain), payload)

        response.status_code = 410
        with patch('backend.app.push.NoRedirectSession.post', return_value=response):
            worker = asyncio.create_task(push.run())
            try:
                push.enqueue(ball)
                async with asyncio.timeout(3):
                    while db.push_subscriptions():
                        await asyncio.sleep(.01)
            finally:
                worker.cancel()
                await asyncio.gather(worker, return_exceptions=True)

    async def test_unsubscribe_requires_device_secret(self):
        db = Database(':memory:', 5)
        self.addCleanup(db.close)
        endpoint = 'https://web.push.apple.com/test-device'
        db.subscribe_push(endpoint, 'secret', 'public')
        with self.assertRaises(PermissionError):
            db.subscribe_push(endpoint, 'different', 'public')
        db.unsubscribe_push(endpoint, 'different')
        self.assertTrue(db.is_push_subscribed(endpoint, 'secret'))
        db.unsubscribe_push(endpoint, 'secret')
        self.assertFalse(db.is_push_subscribed(endpoint, 'secret'))
