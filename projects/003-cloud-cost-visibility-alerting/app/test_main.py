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
    assert "Cloud Cost Visibility" in ui_res.text


def test_business_category_mapping_and_threshold_alerts():
    client.post("/demo/reset")

    # 1. Ingest $35 under Virtual Machines -> maps to "Servers & Compute", no alert yet
    r1 = client.post(
        "/costs/ingest",
        json={
            "raw_service": "Virtual Machines",
            "amount_usd": 35.00,
            "tags": {"cost_center": "Core-Operations"},
        },
    )
    assert r1.status_code == 201
    b1 = r1.json()
    assert b1["record"]["business_category"] == "Servers & Compute"
    assert b1["cumulative_spend_usd"] == 35.0
    assert len(b1["newly_triggered_alerts"]) == 0

    # 2. Ingest $30 under Azure SQL -> cumulative $65 -> triggers $50 threshold alert
    r2 = client.post(
        "/costs/ingest",
        json={
            "raw_service": "Azure SQL",
            "amount_usd": 30.00,
            "tags": {"cost_center": "Customer-Portal"},
        },
    )
    assert r2.status_code == 201
    b2 = r2.json()
    assert b2["record"]["business_category"] == "Customer Databases & Analytics"
    assert b2["cumulative_spend_usd"] == 65.0
    assert [a["threshold_usd"] for a in b2["newly_triggered_alerts"]] == [50.0]

    # 3. Ingest $150 runaway spike -> cumulative $215 -> triggers $100 and $200 alerts once
    r3 = client.post(
        "/costs/ingest",
        json={
            "raw_service": "Compute Engine",
            "amount_usd": 150.00,
            "tags": {"cost_center": "Core-Operations"},
        },
    )
    assert r3.status_code == 201
    b3 = r3.json()
    assert [a["threshold_usd"] for a in b3["newly_triggered_alerts"]] == [100.0, 200.0]


def test_weekly_delta_report_and_dashboard():
    report_res = client.post("/reports/weekly-delta", json={"prior_week_baseline_usd": 50.0})
    assert report_res.status_code == 200
    rep = report_res.json()
    assert rep["current_week_usd"] == 215.0
    assert rep["total_delta_usd"] == 165.0
    assert rep["top_business_driver"] == "Servers & Compute"

    dash_res = client.get("/dashboard")
    assert dash_res.status_code == 200
    dash = dash_res.json()
    assert dash["total_spend_usd"] == 215.0
    assert len(dash["alerts"]) == 3
