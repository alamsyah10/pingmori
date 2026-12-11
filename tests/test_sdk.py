import httpx
import pytest

from pingmori_sdk import Pingmori


def test_sdk_does_not_break_business_logic(monkeypatch):
    def fail(*a, **kw):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(httpx, "post", fail)
    sdk = Pingmori("http://localhost:8000", "monitor", "key")

    @sdk.track
    def work():
        return 42

    assert work() == 42

    @sdk.track
    def bad():
        raise ValueError("business error")

    with pytest.raises(ValueError, match="business error"):
        bad()
