import time

import pytest

from app.security import InvalidToken, make_token, verify_token


SECRET = "x" * 32


def test_signed_token_round_trip():
    token = make_token({"kind": "stream", "rid": "round-1"}, SECRET, 10)
    assert verify_token(token, SECRET, "stream")["rid"] == "round-1"


def test_tampered_token_is_rejected():
    token = make_token({"kind": "stream", "rid": "round-1"}, SECRET, 10)
    with pytest.raises(InvalidToken):
        verify_token(token[:-1] + ("A" if token[-1] != "A" else "B"), SECRET, "stream")


def test_expired_token_is_rejected(monkeypatch):
    token = make_token({"kind": "submit", "rid": "round-1"}, SECRET, 1)
    monkeypatch.setattr(time, "time", lambda: 9_999_999_999)
    with pytest.raises(InvalidToken):
        verify_token(token, SECRET, "submit")
