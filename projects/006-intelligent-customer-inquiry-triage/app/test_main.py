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
    assert "Intelligent Customer Inquiry" in ui_res.text
    assert r"</strong>\n" in ui_res.text


def test_inquiry_classification_routing_and_approval_flow():
    client.post("/demo/reset")

    # 1. P1 Outage ticket -> routed to Tier-2-SRE with ESCALATED status
    r1 = client.post(
        "/inquiries/triage",
        json={
            "customer_name": "Amara Okafor",
            "customer_email": "amara@enterprise.io",
            "subject": "Production API 502 outage",
            "message": "Checkout is failing with 502 timeouts in production.",
        },
    )
    assert r1.status_code == 201
    t1 = r1.json()["ticket"]
    assert t1["assigned_queue"] == "Tier-2-SRE"
    assert t1["priority"] == "P1 - Critical"
    assert t1["workflow_status"] == "ESCALATED"
    tid = t1["ticket_id"]

    # 2. Billing refund inquiry -> routed to Finance-Ops
    r2 = client.post(
        "/inquiries/triage",
        json={
            "customer_name": "David Mensah",
            "customer_email": "david@finledger.co",
            "subject": "Duplicate invoice refund",
            "message": "We were charged twice on our billing statement.",
        },
    )
    assert r2.status_code == 201
    assert r2.json()["ticket"]["assigned_queue"] == "Finance-Ops"

    # 3. Approve drafted reply on first ticket
    r3 = client.post(f"/tickets/{tid}/approve")
    assert r3.status_code == 200
    assert r3.json()["ticket"]["workflow_status"] == "REPLY_APPROVED"

    # 4. Verify queue metrics & escalation digest
    q = client.get("/queue").json()
    assert q["total_tickets"] == 2
    assert q["urgent_count"] == 2
    assert q["approved_count"] == 1
