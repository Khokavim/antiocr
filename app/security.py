import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Any


class InvalidToken(ValueError):
    pass


def _encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def session_digest(session_id: str, secret: str) -> str:
    return hmac.new(secret.encode(), session_id.encode(), hashlib.sha256).hexdigest()[
        :32
    ]


def make_token(claims: dict[str, Any], secret: str, ttl_seconds: int) -> str:
    body = {
        **claims,
        "exp": int(time.time()) + ttl_seconds,
        "nonce": secrets.token_urlsafe(8),
    }
    encoded = _encode(json.dumps(body, separators=(",", ":"), sort_keys=True).encode())
    signature = _encode(
        hmac.new(secret.encode(), encoded.encode(), hashlib.sha256).digest()
    )
    return f"{encoded}.{signature}"


def verify_token(token: str, secret: str, expected_kind: str) -> dict[str, Any]:
    try:
        encoded, supplied = token.split(".", 1)
        expected = _encode(
            hmac.new(secret.encode(), encoded.encode(), hashlib.sha256).digest()
        )
        if not hmac.compare_digest(supplied, expected):
            raise InvalidToken("invalid signature")
        claims = json.loads(_decode(encoded))
    except (ValueError, TypeError, json.JSONDecodeError) as exc:
        raise InvalidToken("malformed token") from exc
    if claims.get("kind") != expected_kind:
        raise InvalidToken("wrong token kind")
    if not isinstance(claims.get("exp"), int) or claims["exp"] < int(time.time()):
        raise InvalidToken("expired token")
    return claims
