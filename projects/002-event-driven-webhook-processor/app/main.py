import base64
import hashlib
import hmac
import json
import logging
import os
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger("webhook-processor")

CLOUD_PROVIDER = os.getenv("CLOUD_PROVIDER", "local").lower()
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "whsec_multicloud_demo_secret")

# GCP settings
GCP_PROJECT_ID = os.getenv("GCP_PROJECT_ID", "damis-project-01")
PUBSUB_TOPIC_ID = os.getenv("PUBSUB_TOPIC_ID", "topic-webhooks-002")
FIRESTORE_DATABASE = os.getenv("FIRESTORE_DATABASE", "(default)")
FIRESTORE_COLLECTION = os.getenv("FIRESTORE_COLLECTION", "webhook_events")

# Azure settings
AZURE_SERVICEBUS_FQDN = os.getenv("AZURE_SERVICEBUS_FQDN", "")
AZURE_SERVICEBUS_QUEUE = os.getenv("AZURE_SERVICEBUS_QUEUE", "q-webhooks-002")
AZURE_COSMOS_ENDPOINT = os.getenv("AZURE_COSMOS_ENDPOINT", "")
AZURE_COSMOS_DATABASE = os.getenv("AZURE_COSMOS_DATABASE", "webhookdb")
AZURE_COSMOS_CONTAINER = os.getenv("AZURE_COSMOS_CONTAINER", "events")

app = FastAPI(
    title="Event-Driven Webhook Processor & Dead-Letter Queue",
    description="Asynchronous HMAC-verified webhook ingestion with retry isolation and Dead-Letter Queue (DLQ) replay across GCP (Pub/Sub + Firestore) and Azure (Service Bus + Cosmos DB).",
    version="1.0.0",
)

_memory_events: Dict[str, Dict[str, Any]] = {}
_firestore_client = None
_pubsub_publisher = None
_cosmos_container = None

MINIMAL_UI_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Event-Driven Webhook Processor & DLQ</title>
  <style>
    :root {
      --bg: #0f172a;
      --card: #1e293b;
      --border: #334155;
      --text: #f8fafc;
      --muted: #94a3b8;
      --accent: #38bdf8;
      --accent-hover: #0ea5e9;
      --success: #22c55e;
      --warn: #f59e0b;
      --error: #ef4444;
    }
    * { box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
    body { margin: 0; background: var(--bg); color: var(--text); display: flex; justify-content: center; padding: 2rem 1rem; }
    .container { width: 100%; max-width: 820px; }
    .card { background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 1.75rem; box-shadow: 0 12px 30px rgba(0,0,0,0.35); margin-bottom: 1.25rem; }
    .badge { display: inline-block; font-size: 0.78rem; font-weight: 600; padding: 0.3rem 0.7rem; border-radius: 999px; background: rgba(56,189,248,0.15); color: var(--accent); border: 1px solid rgba(56,189,248,0.35); margin-bottom: 0.85rem; }
    h1 { margin: 0 0 0.35rem; font-size: 1.45rem; }
    h2 { margin: 0 0 0.75rem; font-size: 1.08rem; }
    p.sub { margin: 0 0 1.25rem; color: var(--muted); font-size: 0.92rem; line-height: 1.45; }
    .grid { display: grid; grid-template-columns: 1fr 1fr; gap: 0.9rem; }
    @media (max-width: 640px) { .grid { grid-template-columns: 1fr; } }
    label { display: block; font-size: 0.82rem; font-weight: 600; margin-bottom: 0.3rem; color: #cbd5e1; }
    select, textarea, input { width: 100%; padding: 0.65rem 0.8rem; border-radius: 8px; border: 1px solid var(--border); background: #0f172a; color: var(--text); font-size: 0.9rem; margin-bottom: 0.9rem; }
    textarea { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; min-height: 92px; }
    .btn-row { display: flex; gap: 0.75rem; flex-wrap: wrap; }
    button { cursor: pointer; border: none; border-radius: 8px; padding: 0.68rem 1rem; font-weight: 600; font-size: 0.88rem; transition: 0.15s ease; }
    .btn-primary { background: var(--accent); color: #0f172a; }
    .btn-primary:hover { background: var(--accent-hover); }
    .btn-danger { background: rgba(239,68,68,0.2); color: #fca5a5; border: 1px solid rgba(239,68,68,0.45); }
    .btn-danger:hover { background: rgba(239,68,68,0.32); }
    .btn-secondary { background: #334155; color: var(--text); }
    .btn-secondary:hover { background: #475569; }
    .btn-sm { padding: 0.35rem 0.65rem; font-size: 0.78rem; }
    .status-banner { margin-top: 1rem; padding: 0.8rem 1rem; border-radius: 8px; background: #0f172a; border: 1px solid var(--border); font-size: 0.86rem; display: none; }
    .event-item { background: #0f172a; border: 1px solid var(--border); border-radius: 10px; padding: 0.9rem; margin-bottom: 0.7rem; }
    .event-head { display: flex; justify-content: space-between; align-items: center; gap: 0.5rem; flex-wrap: wrap; margin-bottom: 0.45rem; }
    .pill { font-size: 0.74rem; font-weight: 700; padding: 0.2rem 0.55rem; border-radius: 999px; text-transform: uppercase; }
    .pill-processed { background: rgba(34,197,94,0.16); color: var(--success); }
    .pill-queued { background: rgba(245,158,11,0.16); color: var(--warn); }
    .pill-dlq { background: rgba(239,68,68,0.18); color: var(--error); }
    pre { background: #020617; padding: 0.65rem; border-radius: 8px; overflow-x: auto; font-size: 0.76rem; color: #cbd5e1; margin: 0.4rem 0 0; }
    .footer { display: flex; justify-content: space-between; font-size: 0.8rem; color: var(--muted); flex-wrap: wrap; gap: 0.5rem; }
    .footer a { color: var(--accent); text-decoration: none; }
  </style>
</head>
<body>
  <div class="container">
    <div class="card">
      <div class="badge" id="cloud-badge">Detecting active cloud broker &amp; database...</div>
      <h1>Event-Driven Webhook Processor &amp; DLQ</h1>
      <p class="sub">HMAC-SHA256 authenticated webhook ingestion with asynchronous queue decoupling, automated retries, Dead-Letter Queue (DLQ) quarantine, and one-click replay.</p>

      <div class="grid">
        <div>
          <label for="event-type">Event Scenario</label>
          <select id="event-type">
            <option value="payment.succeeded">payment.succeeded (Normal Processing)</option>
            <option value="order.fulfilled">order.fulfilled (Normal Processing)</option>
            <option value="poison.pill">poison.pill (Simulate Transient Failure -> DLQ)</option>
          </select>
        </div>
        <div>
          <label for="sig-mode">HMAC-SHA256 Signature Mode</label>
          <select id="sig-mode">
            <option value="valid">Valid X-Webhook-Signature (Authorized)</option>
            <option value="invalid">Tampered Signature (Test HTTP 401 Rejection)</option>
          </select>
        </div>
      </div>

      <label for="payload-json">Webhook JSON Payload</label>
      <textarea id="payload-json">{"order_id": "ORD-2026-8841", "amount_usd": 249.00, "customer": "enterprise-client"}</textarea>

      <div class="btn-row">
        <button type="button" class="btn-primary" id="send-btn">Dispatch Signed Webhook</button>
        <button type="button" class="btn-secondary" id="refresh-btn">Refresh Live Queue &amp; DLQ Feed</button>
      </div>

      <div class="status-banner" id="status-banner"></div>
    </div>

    <div class="card">
      <div class="event-head">
        <h2 style="margin:0">Live Event Audit &amp; Dead-Letter Queue</h2>
        <span class="badge" style="margin:0" id="counts-badge">Processed: 0 | DLQ: 0</span>
      </div>
      <div id="events-list"><p class="sub" style="margin:0">Loading events...</p></div>

      <div class="footer" style="margin-top:1rem">
        <span>Project 002 • <code>multicloud-iac-100</code></span>
        <span><a href="/docs" target="_blank">Swagger API Docs</a> • <a href="/health" target="_blank">Health JSON</a></span>
      </div>
    </div>
  </div>

  <script>
    const eventSelect = document.getElementById("event-type");
    const payloadArea = document.getElementById("payload-json");

    eventSelect.addEventListener("change", () => {
      if (eventSelect.value === "poison.pill") {
        payloadArea.value = JSON.stringify({
          order_id: "ORD-ERR-999",
          simulate_failure: true,
          reason: "Downstream ledger timeout simulation"
        }, null, 2);
      } else if (eventSelect.value === "order.fulfilled") {
        payloadArea.value = JSON.stringify({
          order_id: "ORD-2026-9012",
          carrier: "DHL-Express",
          region: "EMEA"
        }, null, 2);
      } else {
        payloadArea.value = JSON.stringify({
          order_id: "ORD-2026-8841",
          amount_usd: 249.00,
          customer: "enterprise-client"
        }, null, 2);
      }
    });

    async function computeHmacHex(secret, message) {
      const enc = new TextEncoder();
      const key = await crypto.subtle.importKey(
        "raw", enc.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]
      );
      const sig = await crypto.subtle.sign("HMAC", key, enc.encode(message));
      return Array.from(new Uint8Array(sig)).map(b => b.toString(16).padStart(2, "0")).join("");
    }

    async function loadHealth() {
      try {
        const res = await fetch("/health");
        const data = await res.json();
        document.getElementById("cloud-badge").textContent =
          `${data.cloud.toUpperCase()} •${data.broker_backend} + ${data.store_backend}`; } catch { document.getElementById("cloud-badge").textContent = "Serverless Event-Driven Runtime"; } }  async function loadEvents() { const listEl = document.getElementById("events-list"); try { const res = await fetch("/events"); const data = await res.json(); document.getElementById("counts-badge").textContent = `Processed: ${data.summary.processed} | Queued: ${data.summary.queued} \vert{} DLQ:${data.summary.dead_lettered}`;

        if (!data.events || data.events.length === 0) {
          listEl.innerHTML = `<p class="sub" style="margin:0">No webhook events ingested yet. Click <strong>Dispatch Signed Webhook</strong> above.</p>`;
          return;
        }

        listEl.innerHTML = data.events.map(ev => {
          const isDlq = ev.status === "dead_lettered";
          const isProcessed = ev.status === "processed" || ev.status === "replayed_and_processed";
          const pillClass = isDlq ? "pill-dlq" : (isProcessed ? "pill-processed" : "pill-queued");
          const replayBtn = isDlq
            ? `<button type="button" class="btn-danger btn-sm" onclick="replayEvent('${ev.event_id}')">Replay from DLQ</button>`
            : "";
          return `
            <div class="event-item">
              <div class="event-head">
                <div>
                  <strong>${ev.event_type}</strong> • <code>${ev.event_id}</code>
                  <span class="pill ${pillClass}">${ev.status}</span>
                </div>
                ${replayBtn}
              </div>
              <pre>${JSON.stringify(ev, null, 2)}</pre>
            </div>
          `;
        }).join("");
      } catch (err) {
        listEl.innerHTML = `<p class="sub" style="margin:0">Error loading events: ${err}</p>`; } }  async function replayEvent(eventId) { const banner = document.getElementById("status-banner"); const res = await fetch(`/dlq/${encodeURIComponent(eventId)}/replay`, { method: "POST" });
      const data = await res.json();
      banner.style.display = "block";
      banner.style.borderColor = res.ok ? "#22c55e" : "#ef4444";
      banner.textContent = res.ok
        ? `Replayed event ${eventId} from Dead-Letter Queue -> Status:${data.status}`
        : `Replay failed: ${data.detail || "Unknown error"}`;
      await loadEvents();
    }

    document.getElementById("send-btn").addEventListener("click", async () => {
      const banner = document.getElementById("status-banner");
      let parsedPayload;
      try {
        parsedPayload = JSON.parse(payloadArea.value);
      } catch {
        banner.style.display = "block";
        banner.style.borderColor = "#ef4444";
        banner.textContent = "Invalid JSON in Webhook Payload box.";
        return;
      }

      const bodyObj = {
        event_type: eventSelect.value,
        source: "recruiter-live-ui",
        payload: parsedPayload
      };
      const rawBody = JSON.stringify(bodyObj);
      const sigMode = document.getElementById("sig-mode").value;
      const sigHex = sigMode === "valid"
        ? await computeHmacHex("whsec_multicloud_demo_secret", rawBody)
        : "0000deadbeefinvalid0000";

      const res = await fetch("/webhooks/ingest", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-Webhook-Signature": `sha256=${sigHex}` }, body: rawBody }); const data = await res.json();  banner.style.display = "block"; if (!res.ok) { banner.style.borderColor = "#ef4444"; banner.textContent = `HTTP ${res.status} Rejected: ${data.detail}`; } else { banner.style.borderColor = "#38bdf8"; banner.textContent = `HTTP ${res.status} Accepted • Event ID: ${data.event_id} • Broker: ${data.broker} • Current Status: ${data.status}`;
      }

      setTimeout(loadEvents, 900);
    });

    document.getElementById("refresh-btn").addEventListener("click", loadEvents);
    loadHealth();
    loadEvents();
  </script>
</body>
</html>
"""


def get_firestore_client():
    global _firestore_client
    if _firestore_client is None:
        from google.cloud import firestore
        _firestore_client = firestore.Client(project=GCP_PROJECT_ID, database=FIRESTORE_DATABASE)
    return _firestore_client


def get_pubsub_publisher():
    global _pubsub_publisher
    if _pubsub_publisher is None:
        from google.cloud import pubsub_v1
        _pubsub_publisher = pubsub_v1.PublisherClient()
    return _pubsub_publisher


def get_cosmos_container():
    global _cosmos_container
    if _cosmos_container is None:
        from azure.cosmos import CosmosClient
        from azure.identity import DefaultAzureCredential

        credential = DefaultAzureCredential()
        client = CosmosClient(url=AZURE_COSMOS_ENDPOINT, credential=credential)
        db = client.get_database_client(AZURE_COSMOS_DATABASE)
        _cosmos_container = db.get_container_client(AZURE_COSMOS_CONTAINER)
    return _cosmos_container


class WebhookEnvelope(BaseModel):
    event_type: str = Field(..., min_length=2, max_length=64)
    source: str = Field(default="external-partner", max_length=64)
    payload: Dict[str, Any] = Field(default_factory=dict)


def _verify_signature(raw_body: bytes, signature_header: Optional[str]) -> bool:
    if not signature_header or not signature_header.startswith("sha256="):
        return False
    provided_sig = signature_header.split("=", 1)[1].strip()
    expected_sig = hmac.new(WEBHOOK_SECRET.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(provided_sig, expected_sig)


def _save_event(record: Dict[str, Any]) -> None:
    event_id = record["event_id"]
    try:
        if CLOUD_PROVIDER == "gcp":
            get_firestore_client().collection(FIRESTORE_COLLECTION).document(event_id).set(record)
            return

        if CLOUD_PROVIDER == "azure":
            cosmos_doc = {**record, "id": event_id}
            get_cosmos_container().upsert_item(body=cosmos_doc)
            return

        _memory_events[event_id] = record
    except Exception as exc:
        logger.exception("Storage write failed for event_id=%s on cloud=%s", event_id, CLOUD_PROVIDER)
        raise HTTPException(status_code=502, detail=f"Storage write error ({CLOUD_PROVIDER}): {exc}")


def _get_event(event_id: str) -> Optional[Dict[str, Any]]:
    try:
        if CLOUD_PROVIDER == "gcp":
            doc = get_firestore_client().collection(FIRESTORE_COLLECTION).document(event_id).get()
            return doc.to_dict() if doc.exists else None

        if CLOUD_PROVIDER == "azure":
            from azure.cosmos.exceptions import CosmosResourceNotFoundError
            try:
                return get_cosmos_container().read_item(item=event_id, partition_key=event_id)
            except CosmosResourceNotFoundError:
                return None

        return _memory_events.get(event_id)
    except Exception as exc:
        logger.exception("Storage read failed for event_id=%s on cloud=%s", event_id, CLOUD_PROVIDER)
        raise HTTPException(status_code=502, detail=f"Storage read error ({CLOUD_PROVIDER}): {exc}")


def _list_events(limit: int = 25) -> List[Dict[str, Any]]:
    try:
        if CLOUD_PROVIDER == "gcp":
            docs = get_firestore_client().collection(FIRESTORE_COLLECTION).stream()
            items = [d.to_dict() for d in docs]
        elif CLOUD_PROVIDER == "azure":
            items = list(
                get_cosmos_container().query_items(
                    query="SELECT * FROM c",
                    enable_cross_partition_query=True,
                )
            )
            for item in items:
                for k in list(item.keys()):
                    if k.startswith("_"):
                        del item[k]
        else:
            items = list(_memory_events.values())

        items.sort(key=lambda x: x.get("received_at", ""), reverse=True)
        return items[:limit]
    except Exception as exc:
        logger.exception("Failed listing events on cloud=%s", CLOUD_PROVIDER)
        raise HTTPException(status_code=502, detail=f"Storage query error ({CLOUD_PROVIDER}): {exc}")


def _is_poison_pill(record: Dict[str, Any]) -> bool:
    if record.get("replayed"):
        return False
    if record.get("event_type") == "poison.pill":
        return True
    payload = record.get("payload") or {}
    return bool(payload.get("simulate_failure") is True)


def _execute_business_logic(record: Dict[str, Any], attempt: int = 1) -> Dict[str, Any]:
    if _is_poison_pill(record):
        raise RuntimeError(f"Simulated downstream processor failure on attempt {attempt} for poison-pill payload")

    now = datetime.now(timezone.utc).isoformat()
    record["status"] = "replayed_and_processed" if record.get("replayed") else "processed"
    record["processed_at"] = now
    record["delivery_attempts"] = attempt
    record["dlq_reason"] = None
    _save_event(record)
    logger.info(json.dumps({"event": "webhook_processed", "event_id": record["event_id"], "cloud": CLOUD_PROVIDER}))
    return record


def _quarantine_to_dlq(record: Dict[str, Any], reason: str, attempts: int) -> Dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    record["status"] = "dead_lettered"
    record["dead_lettered_at"] = now
    record["delivery_attempts"] = attempts
    record["dlq_reason"] = reason
    _save_event(record)
    logger.warning(json.dumps({"event": "webhook_dead_lettered", "event_id": record["event_id"], "reason": reason}))
    return record


def _drain_azure_servicebus_queue() -> Dict[str, Any]:
    if CLOUD_PROVIDER != "azure" or not AZURE_SERVICEBUS_FQDN:
        return {"drained": 0}

    from azure.identity import DefaultAzureCredential
    from azure.servicebus import ServiceBusClient, ServiceBusSubQueue

    credential = DefaultAzureCredential()
    processed_count = 0
    dlq_count = 0

    with ServiceBusClient(fully_qualified_namespace=AZURE_SERVICEBUS_FQDN, credential=credential) as sb_client:
        # 1. Drain active queue messages (abandoning poison pills until max_delivery_count moves them to $DeadLetterQueue)
        with sb_client.get_queue_receiver(queue_name=AZURE_SERVICEBUS_QUEUE, max_wait_time=3) as receiver:
            while True:
                messages = receiver.receive_messages(max_message_count=5, max_wait_time=2)
                if not messages:
                    break
                for msg in messages:
                    body_str = b"".join(msg.body).decode("utf-8")
                    data = json.loads(body_str)
                    event_id = data["event_id"]
                    record = _get_event(event_id) or data
                    attempt = (msg.delivery_count or 0) + 1
                    try:
                        _execute_business_logic(record, attempt=attempt)
                        receiver.complete_message(msg)
                        processed_count += 1
                    except Exception as exc:
                        logger.warning(
                            "Abandoning Azure Service Bus message event_id=%s (attempt %s): %s",
                            event_id,
                            attempt,
                            exc,
                        )
                        receiver.abandon_message(msg)

        # 2. Inspect native Service Bus $DeadLetterQueue and persist quarantined items to Cosmos DB
        with sb_client.get_queue_receiver(
            queue_name=AZURE_SERVICEBUS_QUEUE,
            sub_queue=ServiceBusSubQueue.DEAD_LETTER,
            max_wait_time=2,
        ) as dlq_receiver:
            while True:
                dlq_messages = dlq_receiver.receive_messages(max_message_count=5, max_wait_time=2)
                if not dlq_messages:
                    break
                for dmsg in dlq_messages:
                    body_str = b"".join(dmsg.body).decode("utf-8")
                    data = json.loads(body_str)
                    event_id = data["event_id"]
                    record = _get_event(event_id) or data
                    reason = dmsg.dead_letter_reason or "MaxDeliveryCountExceeded"
                    _quarantine_to_dlq(record, reason=f"Azure Service Bus DLQ: {reason}", attempts=dmsg.delivery_count or 3)
                    dlq_receiver.complete_message(dmsg)
                    dlq_count += 1

    return {"processed": processed_count, "dead_lettered": dlq_count}


@app.get("/")
def root(request: Request) -> Dict[str, Any]:
    base = str(request.base_url).rstrip("/")
    return {
        "service": "Event-Driven Webhook Processor & Dead-Letter Queue",
        "cloud": CLOUD_PROVIDER,
        "endpoints": {
            "ui": f"{base}/ui",
            "health": f"{base}/health",
            "docs": f"{base}/docs",
            "ingest": f"POST {base}/webhooks/ingest",
            "events": f"GET {base}/events",
            "replay_dlq": f"POST {base}/dlq/{{event_id}}/replay",
        },
    }


@app.get("/ui", response_class=HTMLResponse)
def minimal_ui() -> HTMLResponse:
    return HTMLResponse(content=MINIMAL_UI_HTML, status_code=200)


@app.get("/health")
def health() -> Dict[str, str]:
    backends = {
        "gcp": ("Cloud Pub/Sub + Dead-Letter Topic", "Cloud Firestore"),
        "azure": ("Azure Service Bus + $DeadLetterQueue", "Azure Cosmos DB (Serverless)"),
        "local": ("In-Memory Async Broker + DLQ", "In-Memory Store"),
    }
    broker_name, store_name = backends.get(CLOUD_PROVIDER, ("Unknown", "Unknown"))
    return {
        "status": "healthy",
        "service": "event-driven-webhook-processor",
        "cloud": CLOUD_PROVIDER,
        "broker_backend": broker_name,
        "store_backend": store_name,
    }


@app.post("/webhooks/ingest", status_code=202)
async def ingest_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    x_webhook_signature: Optional[str] = Header(default=None),
) -> Dict[str, Any]:
    raw_body = await request.body()
    if not _verify_signature(raw_body, x_webhook_signature):
        raise HTTPException(status_code=401, detail="Invalid or missing HMAC-SHA256 X-Webhook-Signature")

    try:
        envelope = WebhookEnvelope.model_validate_json(raw_body)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"Invalid webhook JSON envelope: {exc}")

    event_id = f"evt-{uuid.uuid4().hex[:10]}"
    received_at = datetime.now(timezone.utc).isoformat()
    record: Dict[str, Any] = {
        "event_id": event_id,
        "event_type": envelope.event_type,
        "source": envelope.source,
        "payload": envelope.payload,
        "cloud": CLOUD_PROVIDER,
        "status": "queued",
        "received_at": received_at,
        "processed_at": None,
        "dead_lettered_at": None,
        "delivery_attempts": 0,
        "dlq_reason": None,
        "replayed": False,
    }
    _save_event(record)

    if CLOUD_PROVIDER == "gcp":
        publisher = get_pubsub_publisher()
        topic_path = publisher.topic_path(GCP_PROJECT_ID, PUBSUB_TOPIC_ID)
        future = publisher.publish(
            topic_path,
            data=json.dumps(record).encode("utf-8"),
            event_id=event_id,
            event_type=envelope.event_type,
        )
        msg_id = future.result(timeout=10)
        return {
            "event_id": event_id,
            "status": "queued",
            "cloud": "gcp",
            "broker": f"Cloud Pub/Sub ({PUBSUB_TOPIC_ID})",
            "broker_message_id": msg_id,
        }

    if CLOUD_PROVIDER == "azure":
        from azure.identity import DefaultAzureCredential
        from azure.servicebus import ServiceBusClient, ServiceBusMessage

        credential = DefaultAzureCredential()
        with ServiceBusClient(fully_qualified_namespace=AZURE_SERVICEBUS_FQDN, credential=credential) as sb_client:
            with sb_client.get_queue_sender(queue_name=AZURE_SERVICEBUS_QUEUE) as sender:
                sb_msg = ServiceBusMessage(
                    body=json.dumps(record),
                    message_id=event_id,
                    subject=envelope.event_type,
                )
                sender.send_messages(sb_msg)

        background_tasks.add_task(_drain_azure_servicebus_queue)
        return {
            "event_id": event_id,
            "status": "queued",
            "cloud": "azure",
            "broker": f"Azure Service Bus ({AZURE_SERVICEBUS_QUEUE})",
        }

    # Local mode: simulate max 3 retries before routing poison pills to DLQ
    max_local_attempts = 3
    for attempt in range(1, max_local_attempts + 1):
        try:
            updated = _execute_business_logic(record, attempt=attempt)
            return {
                "event_id": event_id,
                "status": updated["status"],
                "cloud": "local",
                "broker": "In-Memory Async Broker",
            }
        except Exception as exc:
            if attempt == max_local_attempts:
                quarantined = _quarantine_to_dlq(record, reason=str(exc), attempts=attempt)
                return {
                    "event_id": event_id,
                    "status": quarantined["status"],
                    "cloud": "local",
                    "broker": "In-Memory Dead-Letter Queue",
                }


@app.post("/workers/pubsub")
async def pubsub_push_worker(request: Request) -> JSONResponse:
    envelope = await request.json()
    message = envelope.get("message") or {}
    raw_data = message.get("data")
    if not raw_data:
        raise HTTPException(status_code=400, detail="Missing base64 message.data in Pub/Sub push envelope")

    decoded = json.loads(base64.b64decode(raw_data).decode("utf-8"))
    event_id = decoded["event_id"]
    record = _get_event(event_id) or decoded
    attempt = int(envelope.get("deliveryAttempt") or 1)

    try:
        updated = _execute_business_logic(record, attempt=attempt)
        return JSONResponse(status_code=200, content={"event_id": event_id, "status": updated["status"]})
    except Exception as exc:
        logger.warning("Pub/Sub worker transient failure for event_id=%s (attempt %s): %s", event_id, attempt, exc)
        # Returning HTTP 500 triggers Pub/Sub exponential backoff retry -> Dead-Letter Topic after max_delivery_attempts
        return JSONResponse(status_code=500, content={"event_id": event_id, "error": str(exc)})


@app.post("/workers/dlq-sink")
async def pubsub_dlq_sink(request: Request) -> JSONResponse:
    envelope = await request.json()
    message = envelope.get("message") or {}
    raw_data = message.get("data")
    if not raw_data:
        return JSONResponse(status_code=200, content={"status": "ignored_empty_dlq_message"})

    decoded = json.loads(base64.b64decode(raw_data).decode("utf-8"))
    event_id = decoded["event_id"]
    record = _get_event(event_id) or decoded
    attrs = message.get("attributes") or {}
    reason = attrs.get("CloudPubSubDeadLetterSourceDeliveryCount", "MaxDeliveryAttemptsExceeded")

    quarantined = _quarantine_to_dlq(
        record,
        reason=f"GCP Pub/Sub Dead-Letter Topic (deliveries={reason})",
        attempts=int(reason) if str(reason).isdigit() else 5,
    )
    return JSONResponse(status_code=200, content={"event_id": event_id, "status": quarantined["status"]})


@app.post("/workers/azure-drain")
def azure_drain_worker() -> Dict[str, Any]:
    return _drain_azure_servicebus_queue()


@app.get("/events")
def list_all_events() -> Dict[str, Any]:
    events = _list_events(limit=30)
    processed = sum(1 for e in events if e.get("status") in {"processed", "replayed_and_processed"})
    queued = sum(1 for e in events if e.get("status") == "queued")
    dlq = sum(1 for e in events if e.get("status") == "dead_lettered")
    return {
        "cloud": CLOUD_PROVIDER,
        "summary": {
            "total": len(events),
            "processed": processed,
            "queued": queued,
            "dead_lettered": dlq,
        },
        "events": events,
    }


@app.post("/dlq/{event_id}/replay")
def replay_dlq_event(event_id: str) -> Dict[str, Any]:
    record = _get_event(event_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Webhook event not found")
    if record.get("status") != "dead_lettered":
        raise HTTPException(status_code=400, detail=f"Event '{event_id}' is not in dead_lettered state")

    record["replayed"] = True
    if isinstance(record.get("payload"), dict):
        record["payload"]["simulate_failure"] = False

    updated = _execute_business_logic(record, attempt=int(record.get("delivery_attempts", 0)) + 1)
    return {
        "event_id": event_id,
        "status": updated["status"],
        "processed_at": updated["processed_at"],
    }
