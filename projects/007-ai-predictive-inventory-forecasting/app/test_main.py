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
    assert "Predictive Inventory" in ui_res.text
    assert r"</strong>\n" in ui_res.text


def test_demand_forecasting_stockout_and_po_approval():
    client.post("/demo/reset")

    # 1. Rising demand + low stock -> CRITICAL_STOCKOUT
    r1 = client.post(
        "/forecasts/analyze",
        json={
            "sku_code": "SKU-GPU-900",
            "product_name": "AI Inference GPU Server Blade",
            "category": "Compute-Hardware",
            "current_stock": 18,
            "daily_sales_history": [6, 7, 8, 9, 11, 13, 15],
            "lead_time_days": 5,
            "unit_cost_usd": 1250.0,
            "seasonality_multiplier": 1.15,
        },
    )
    assert r1.status_code == 201
    s1 = r1.json()["sku"]
    assert s1["stockout_risk"] == "CRITICAL_STOCKOUT"
    assert s1["recommended_order_qty"] > 0

    # 2. Slowing demand + high stock -> OVERSTOCK_CAPITAL_RISK
    r2 = client.post(
        "/forecasts/analyze",
        json={
            "sku_code": "SKU-DOCK-102",
            "product_name": "Legacy USB-C Desk Dock",
            "category": "Peripherals",
            "current_stock": 920,
            "daily_sales_history": [14, 12, 11, 9, 8, 7, 6],
            "lead_time_days": 4,
            "unit_cost_usd": 38.0,
            "seasonality_multiplier": 0.9,
        },
    )
    assert r2.status_code == 201
    assert r2.json()["sku"]["stockout_risk"] == "OVERSTOCK_CAPITAL_RISK"
    assert r2.json()["sku"]["recommended_order_qty"] == 0

    # 3. Approve PO on GPU SKU -> restores OPTIMAL coverage
    r3 = client.post("/skus/SKU-GPU-900/approve-po")
    assert r3.status_code == 200
    assert r3.json()["sku"]["po_status"] == "PO_APPROVED"
    assert r3.json()["sku"]["stockout_risk"] == "OPTIMAL"

    # 4. Verify inventory rollup
    inv = client.get("/inventory").json()
    assert inv["total_skus"] == 2
    assert inv["at_risk_count"] == 0
