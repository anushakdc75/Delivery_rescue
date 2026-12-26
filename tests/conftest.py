from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app import config, service, tms
from app.main import app
from app.store import Store
from tests.mock_tms import MockTMS

MONDAY = datetime(2026, 12, 28, 9, 0, tzinfo=config.IST)
KEY = "test-tms-key-000001"


class Clock:
    now = MONDAY

    def __call__(self):
        return self.now

    def advance(self, **kw):
        self.now += timedelta(**kw)


@pytest.fixture
def env(monkeypatch, tmp_path):
    for name, value in {"ENABLE_EVAL_ENDPOINTS": "true", "APP_SECRET": "test-secret", "OPS_ADMIN_TOKEN": "admin-token",
                        "TMS_RATE_LIMIT_PER_MINUTE": "100000", "TMS_BACKOFF_SECONDS": "0",
                        "DISABLE_SCHEDULER": "1"}.items():
        monkeypatch.setenv(name, value)
    for name in ("ANTHROPIC_API_KEY", "TMS_API_KEY", "DATABASE_URL"):
        monkeypatch.delenv(name, raising=False)
    mock, clock = MockTMS(), Clock()
    monkeypatch.setattr(tms, "transport", mock.transport)
    config.set_clock(clock)
    service.reset_store(Store(str(tmp_path / "t.db")))
    with TestClient(app) as client:
        yield Env(client, mock, clock, tmp_path)
    config.set_clock(None)
    service.reset_store()


class Env:
    def __init__(self, client, mock, clock, tmp):
        self.client, self.tms, self.clock, self.tmp = client, mock, clock, tmp

    def start(self, awb="AWB100001", key=KEY, **ndr):
        if awb not in self.tms.ndrs:
            self.tms.add(awb, **ndr)
        r = self.client.post("/api/eval/conversations", json={"awb": awb, "tms_api_key": key})
        assert r.status_code == 200, r.text
        return r.json()

    def say(self, cid, text):
        r = self.client.post(f"/api/eval/conversations/{cid}/messages", json={"text": text})
        assert r.status_code == 200, r.text
        return [m["text"] for m in r.json()["messages"]]

    def state(self, cid):
        return service.load(cid)[1]["state"]
