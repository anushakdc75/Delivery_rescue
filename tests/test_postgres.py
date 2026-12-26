"""Runs only when TEST_DATABASE_URL points at a PostgreSQL server."""
import os

import pytest

from app.store import Conflict, Store

URL = os.getenv("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")


def test_store_contract_on_postgres(monkeypatch):
    monkeypatch.setenv("APP_SECRET", "pg")
    s = Store(URL)
    with s._tx() as q:
        for table in ("docs", "events", "hits"):
            q(f"DELETE FROM {table}")
    assert s.insert("k", "t", "1", {"a": 1}) and not s.insert("k", "t", "1", {"a": 2})
    data, version = s.get("k", "t", "1")
    assert data == {"a": 1}
    s.update("k", "t", "1", {"a": 3}, version)
    with pytest.raises(Conflict):
        s.update("k", "t", "1", {"a": 4}, version)
    s.put("k", "t", "1", {"a": 5})
    assert s.list("k", "t")[0][2] == {"a": 5} and s.list("k", "other") == []
    s.event("t", "AWB1", "x", note="9876543210")
    assert s.events("t", "AWB1")[0]["note"] == "[PHONE]"
    assert all(s.take_slot("t", 3, 60) == 0 for _ in range(3)) and s.take_slot("t", 3, 60) > 0
