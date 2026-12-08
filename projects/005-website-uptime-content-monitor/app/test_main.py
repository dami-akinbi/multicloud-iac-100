from fastapi.testclient import TestClient
from main import app

client = TestClient(app)


def test_health_and_ui():
    client.post("/demo/reset")
    health_res = client.get("/health")
    assert health_res.status_code == 200
    assert health_res.json()["status"] == "healthy"

    ui_res = client.get("/ui")
    assert ui_res.status_code == 200
    assert "text/html" in ui_res.headers["content-type"]
    assert "Website Uptime" in ui_res.text


def test_uptime_defacement_latency_and_outage_detection():
    client.post("/demo/reset")

    # 1. Register monitor in healthy mode
    r1 = client.post(
        "/monitors",
        json={
            "name": "Storefront Checkout",
            "url": "local://demo-target",
            "expected_keyword": "STOREFRONT_OPERATIONAL",
            "max_latency_ms": 400,
        },
    )
    assert r1.status_code == 201
    assert r1.json()["probe"]["status"] == "HEALTHY"
    mon_id = r1.json()["monitor"]["monitor_id"]

    # 2. Inject silent content defacement -> HTTP 200 but missing keyword -> CRITICAL incident
    client.post("/demo/target/mode", json={"mode": "defaced"})
    r2 = client.post(f"/monitors/{mon_id}/check")
    assert r2.status_code == 200
    assert r2.json()["probe"]["status"] == "DEFACEMENT_DETECTED"
    assert r2.json()["incident"]["severity"] == "CRITICAL"

    # 3. Inject latency spike -> WARNING incident
    client.post("/demo/target/mode", json={"mode": "slow"})
    r3 = client.post("/sweeps/run")
    assert r3.status_code == 200
    assert r3.json()["incidents_triggered"] == 1

    # 4. Verify status aggregation
    status_res = client.get("/status")
    assert status_res.status_code == 200
    data = status_res.json()
    assert data["total_monitors"] == 1
    assert data["incident_count"] == 2
