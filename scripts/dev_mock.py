"""Run the whole app locally against the in-process mock TMS (no network, no real data).

    python scripts/dev_mock.py     then open http://127.0.0.1:8000  (token: dev-admin)
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
for name, value in {"ENABLE_EVAL_ENDPOINTS": "true", "OPS_ADMIN_TOKEN": "dev-admin", "TMS_API_KEY": "mock-tms-key-0001",
                    "DISABLE_SCHEDULER": "1", "SQLITE_PATH": "/tmp/rescue-dev.db"}.items():
    os.environ.setdefault(name, value)

import uvicorn  # noqa: E402

from app import tms  # noqa: E402
from app.main import app  # noqa: E402
from tests.mock_tms import MockTMS  # noqa: E402

mock = MockTMS()
reasons = ["CUSTOMER_NOT_REACHABLE", "ADDRESS_ISSUE", "COD_NOT_READY", "CUSTOMER_REFUSED", "FUTURE_DELIVERY_REQUESTED"]
for i in range(40):
    mock.add(f"MOCK{i:06d}", reason=reasons[i % 5], language=[None, "hi", "ta", "hinglish"][i % 4])
tms.transport = mock.transport
uvicorn.run(app, host="127.0.0.1", port=int(os.getenv("PORT", "8000")))
