from fastapi.testclient import TestClient
from main import app

client = TestClient(app)


def test_health_and_ui():
    client.post("/demo/reset")
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json()["status"] == "healthy"

    ui = client.get("/ui")
    assert ui.status_code == 200
    assert "PostureWatch" in ui.text
    assert "Cloud Posture" in ui.text


def test_baseline_drift_and_least_privilege_wide_scan():
    client.post("/demo/reset")

    # 1. Clean baseline scan
    clean = client.post("/scans/live", json={"scope": "fixture"})
    assert clean.status_code == 201
    assert clean.json()["scan"]["compliance_score"] == 100
    base = client.post("/baselines", json={})
    assert base.status_code == 201

    # 2. Inject multi-drift and verify CRITICAL/HIGH findings + drift events
    client.post("/demo/drift/mode", json={"mode": "multi_drift"})
    drifted = client.post("/scans/live", json={"scope": "fixture"})
    assert drifted.status_code == 201
    assert drifted.json()["scan"]["finding_count"] == 3
    assert len(drifted.json()["drift_events"]) == 3

    # 3. Verify wide scan reports least-privilege block cleanly
    wide = client.post("/scans/live", json={"scope": "wide"})
    assert wide.status_code == 201
    assert wide.json()["scan"]["access_status"] == "LEAST_PRIVILEGE_BLOCKED"

    # 4. Verify posture aggregation & evidence endpoint
    p = client.get("/posture").json()
    assert p["total_scans"] == 3
    assert p["least_privilege_blocks"] == 1
    ev = client.get(f"/scans/{drifted.json()['scan']['scan_id']}/evidence")
    assert ev.status_code == 200