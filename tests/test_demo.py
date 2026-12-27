from tests.test_security import bearer


def test_demo_simulation_is_admin_only(env):
    assert env.client.post("/api/demo/simulate").status_code == 401
    response = env.client.post("/api/demo/simulate", headers=bearer("admin-token"))
    assert response.status_code == 200
    payload = response.json()
    assert payload["mode"].startswith("SIMULATED DEMO")
    assert payload["whatsapp"]["status"] == "SIMULATED_DELIVERED"
    assert payload["voice"]["status"] == "SIMULATED_CALL_COMPLETED"
    assert "No TMS mutation" in payload["guardrails"]
