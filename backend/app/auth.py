import base64
import hashlib
import hmac
import json
import secrets
import time


def _encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode().rstrip('=')


def _decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + '=' * (-len(value) % 4))


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    cost = 600_000
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), salt, cost)
    return f'pbkdf2_sha256${cost}${_encode(salt)}${_encode(digest)}'


def verify_password(password: str, stored: str) -> bool:
    try:
        algorithm, cost, salt, digest = stored.split('$')
        if algorithm != 'pbkdf2_sha256':
            return False
        expected = hashlib.pbkdf2_hmac('sha256', password.encode(), _decode(salt), int(cost))
        return hmac.compare_digest(_encode(expected), digest)
    except (ValueError, TypeError):
        return False


def issue_token(user_id: int, secret: str) -> str:
    header = _encode(b'{"alg":"HS256","typ":"JWT"}')
    payload = _encode(json.dumps({'sub': str(user_id), 'iat': int(time.time()), 'exp': int(time.time()) + 86_400 * 7,
                                  'iss': 'krikbuzz-live'}, separators=(',', ':')).encode())
    signature = _encode(hmac.digest(secret.encode(), f'{header}.{payload}'.encode(), 'sha256'))
    return f'{header}.{payload}.{signature}'


def verify_token(token: str, secret: str) -> int | None:
    try:
        header, payload, signature = token.split('.')
        expected = _encode(hmac.digest(secret.encode(), f'{header}.{payload}'.encode(), 'sha256'))
        if not hmac.compare_digest(signature, expected):
            return None
        metadata = json.loads(_decode(header))
        claims = json.loads(_decode(payload))
        if metadata.get('alg') != 'HS256' or claims.get('iss') != 'krikbuzz-live' or claims.get('exp', 0) <= time.time():
            return None
        return int(claims['sub'])
    except (ValueError, TypeError, KeyError, UnicodeError):
        return None


def public_user(user) -> dict:
    return {key: user[key] for key in ('id', 'email', 'name', 'role')}

