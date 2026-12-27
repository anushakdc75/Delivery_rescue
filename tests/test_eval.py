import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_harness_runs_the_synthetic_fixture(tmp_path):
    subprocess.run([sys.executable, str(ROOT / "eval" / "run_eval.py"), "--out", str(tmp_path)],
                   check=True, capture_output=True, timeout=120)
    report = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))
    assert report["synthetic"] is True and report["passed"] == report["cases"] == 12
    assert report["incorrect_action_rate"] == 0 and report["llm_cost_inr_per_resolved"] is None
    assert (tmp_path / "report.md").read_text(encoding="utf-8").count("SYNTHETIC") == 1
