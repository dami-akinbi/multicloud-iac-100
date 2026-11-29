import base64
import hashlib
import hmac
import json

from fastapi.testclient import TestClient
from main import WEBHOOK_SECRET, app

client = TestClient(app)


def _sign(body_bytes: bytes) -> str:
    digest = hmac.new(WEBHOOK_SECRET.encode("utf-8"), body_bytes, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def test_health_and_ui():
    health_res = client.get("/health")
    assert health_res.status_code == 200
    assert health_res.json()["status"] == "healthy"

    ui_res = client.get("/ui")
    assert ui_res.status_code == 200
    assert "text/html" in ui_res.headers["content-type"]
    assert "Event-Driven Webhook Processor" in ui_res.text


def test_rejects_invalid_hmac_signature():
    raw = json.dumps({"event_type": "payment.succeeded", "payload": {"amount": 100}}).encode("utf-8")
    res = client.post(
        "/webhooks/ingest",
        content=raw,
        headers={"Content-Type": "application/json", "X-Webhook-Signature": "sha256=badsignature"},
    )
    assert res.status_code == 401


def test_valid_webhook_ingestion_and_processing():
    raw = json.dumps(
        {
            "event_type": "payment.succeeded",
            "source": "stripe-sim",
            "payload": {"order_id": "ORD-101", "amount_usd": 99.5},
        }
    ).encode("utf-8")

    res = client.post(
        "/webhooks/ingest",
        content=raw,
        headers={"Content-Type": "application/json", "X-Webhook-Signature": _sign(raw)},
    )
    assert res.status_code == 202
    data = res.json()
    assert data["status"] == "processed"

    events_res = client.get("/events")
    assert events_res.status_code == 200
    assert events_res.json()["summary"]["processed"] >= 1


def test_poison_pill_routes_to_dlq_and_replays():
    raw = json.dumps(
        {
            "event_type": "poison.pill",
            "source": "chaos-test",
            "payload": {"simulate_failure": True},
        }
    ).encode("utf-8")

    res = client.post(
        "/webhooks/ingest",
        content=raw,
        headers={"Content-Type": "application/json", "X-Webhook-Signature": _sign(raw)},
    )
    assert res.status_code == 202
    data = res.json()
    assert data["status"] == "dead_lettered"
    event_id = data["event_id"]

    replay_res = client.post(f"/dlq/{event_id}/replay")
    assert replay_res.status_code == 200
    assert replay_res.json()["status"] == "replayed_and_processed"


def test_pubsub_push_worker_endpoint():
    event_payload = {
        "event_id": "evt-pubsub-test1",
        "event_type": "order.created",
        "source": "gcp-pubsub",
        "payload": {"item": "cloud-architect-book"},
        "cloud": "local",
        "status": "queued",
        "received_at": "2026-11-29T00:00:00+00:00",
    }
    encoded = base64.b64encode(json.dumps(event_payload).encode("utf-8")).decode("utf-8")
    push_res = client.post(
        "/workers/pubsub",
        json={"message": {"data": encoded, "messageId": "msg-1"}, "deliveryAttempt": 1},
    )
    assert push_res.status_code == 200
    assert push_res.json()["status"] == "processed"
