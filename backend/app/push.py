"""Opt-in, encrypted Web Push delivery on a background worker."""
import asyncio
import base64
import binascii
import json
import logging
from urllib.parse import urlsplit

import requests
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from pywebpush import WebPushException, webpush

from .database import Database


logger = logging.getLogger(__name__)


def encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode().rstrip('=')


def decode(value: str) -> bytes:
    return base64.b64decode(value + '=' * (-len(value) % 4), altchars=b'-_', validate=True)


def valid_endpoint(endpoint: str) -> bool:
    """Only permit known browser push services, never arbitrary outbound URLs."""
    try:
        url = urlsplit(endpoint)
        host = url.hostname or ''
        if (url.scheme != 'https' or url.port not in (443, None) or url.username is not None
                or url.password is not None or url.fragment or any(c.isspace() for c in endpoint)):
            return False
        return ((host == 'fcm.googleapis.com' and url.path.startswith('/fcm/send/'))
                or (host == 'updates.push.services.mozilla.com' and url.path.startswith('/wpush/'))
                or (host == 'web.push.apple.com' and len(url.path) > 1)
                or (host.endswith('.notify.windows.com') and url.path.startswith('/w/')))
    except ValueError:
        return False


def valid_keys(auth: str, p256dh: str) -> bool:
    try:
        if len(decode(auth)) != 16:
            return False
        point = decode(p256dh)
        if len(point) != 65 or point[0] != 4:
            return False
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), point)
        return True
    except (ValueError, binascii.Error):
        return False


def wicket_payload(ball: dict) -> dict:
    score = ball['scoreboard']
    return {
        'type': 'wicket',
        'seq': ball['seq'],
        'title': f"Wicket! {ball['batter']} is out",
        'body': f"{ball['bowler']} takes the wicket · {score['batting']} {score['runs']}/{score['wickets']} ({score['overs']} ov)",
    }


class NoRedirectSession(requests.Session):
    def request(self, method, url, **kwargs):
        kwargs['allow_redirects'] = False
        return super().request(method, url, **kwargs)


class WicketPush:
    def __init__(self, db: Database):
        self.db = db
        private = ec.generate_private_key(ec.SECP256R1())
        generated = encode(private.private_bytes(serialization.Encoding.DER,
                                                  serialization.PrivateFormat.PKCS8,
                                                  serialization.NoEncryption()))
        self.private_key = db.push_private_key(generated)
        key = serialization.load_der_private_key(decode(self.private_key), password=None)
        self.public_key = encode(key.public_key().public_bytes(serialization.Encoding.X962,
                                                               serialization.PublicFormat.UncompressedPoint))
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=32)

    def enqueue(self, ball: dict):
        if not ball['wicket']:
            return
        try:
            self.queue.put_nowait(wicket_payload(ball))
        except asyncio.QueueFull:
            logger.warning('Wicket push queue full; dropping an alert')

    def send(self, subscription: dict, payload: dict) -> bool:
        """Return False when the subscription is permanently gone."""
        if not valid_endpoint(subscription['endpoint']):
            return False
        try:
            with NoRedirectSession() as session:
                webpush(subscription_info={'endpoint': subscription['endpoint'], 'keys': {
                    'auth': subscription['auth'], 'p256dh': subscription['p256dh']}},
                    data=json.dumps(payload), vapid_private_key=self.private_key,
                    vapid_claims={'sub': 'https://krikbuzz.saikumargundeboina.com'},
                    ttl=60, headers={'Urgency': 'high'}, timeout=5, requests_session=session)
        except WebPushException as error:
            status = error.response.status_code if error.response is not None else None
            if status in (404, 410):
                return False
            logger.warning('Wicket push provider rejected delivery (status %s)', status)
        except Exception:
            logger.warning('Wicket push delivery failed')
        return True

    async def run(self):
        while True:
            payload = await self.queue.get()
            subscriptions = self.db.push_subscriptions()
            for offset in range(0, len(subscriptions), 8):
                batch = subscriptions[offset:offset + 8]
                results = await asyncio.gather(*(asyncio.to_thread(self.send, sub, payload) for sub in batch))
                for sub, alive in zip(batch, results):
                    if not alive:
                        self.db.unsubscribe_push(sub['endpoint'], sub['auth'])
