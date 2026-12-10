import hashlib
import json
import logging
import os
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional, Tuple

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger("inquiry-triage-manager")

CLOUD_PROVIDER = os.getenv("CLOUD_PROVIDER", "local").lower()
GCP_PROJECT_ID = os.getenv("GCP_PROJECT_ID", "damis-project-01")
GCP_REGION = os.getenv("GCP_REGION", "us-central1")
FIRESTORE_DATABASE = os.getenv("FIRESTORE_DATABASE", "(default)")
VERTEX_GEMINI_MODEL = os.getenv("VERTEX_GEMINI_MODEL", "gemini-2.0-flash")
ENABLE_LIVE_LLM = os.getenv("ENABLE_LIVE_LLM", "false").lower() == "true"

AZURE_COSMOS_ENDPOINT = os.getenv("AZURE_COSMOS_ENDPOINT", "")
AZURE_COSMOS_DATABASE = os.getenv("AZURE_COSMOS_DATABASE", "triagedb")
AZURE_COSMOS_CONTAINER = os.getenv("AZURE_COSMOS_CONTAINER", "tickets")
AZURE_OPENAI_ENDPOINT = os.getenv("AZURE_OPENAI_ENDPOINT", "")
AZURE_OPENAI_DEPLOYMENT = os.getenv("AZURE_OPENAI_DEPLOYMENT", "gpt-4o-mini")

ESCALATION_WEBHOOK_URL = os.getenv("ESCALATION_WEBHOOK_URL", "")

app = FastAPI(
    title="Intelligent Customer Inquiry & Triage Manager",
    description="AI-powered customer inquiry classifier, sentiment & urgency scorer, SLA queue router, and automated response drafter across GCP and Azure.",
    version="1.0.0",
)

_memory_store: Dict[str, Dict[str, Any]] = {}
_firestore_client = None
_cosmos_container = None

MINIMAL_UI_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Intelligent Customer Inquiry &amp; Triage Manager</title>
  <style>
    :root {
      --bg: #0f172a;
      --card: #1e293b;
      --border: #334155;
      --text: #f8fafc;
      --muted: #94a3b8;
      --accent: #38bdf8;
      --accent-hover: #0ea5e9;
    }
    * { box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
    body { margin: 0; background: var(--bg); color: var(--text); display: flex; justify-content: center; padding: 2rem 1rem; }
    .container { width: 100%; max-width: 960px; }
    .card { background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 1.6rem; box-shadow: 0 12px 30px rgba(0,0,0,0.35); margin-bottom: 1.25rem; }
    .badge { display: inline-block; font-size: 0.78rem; font-weight: 600; padding: 0.3rem 0.7rem; border-radius: 999px; background: rgba(56,189,248,0.15); color: var(--accent); border: 1px solid rgba(56,189,248,0.35); margin-bottom: 0.85rem; }
    h1 { margin: 0 0 0.35rem; font-size: 1.45rem; }
    h2 { margin: 0 0 0.75rem; font-size: 1.05rem; }
    p.sub { margin: 0 0 1.25rem; color: var(--muted); font-size: 0.92rem; line-height: 1.45; }
    .kpi-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 0.85rem; margin-bottom: 1.25rem; }
    @media (max-width: 720px) { .kpi-grid { grid-template-columns: repeat(2, 1fr); } }
    .kpi { background: #0f172a; border: 1px solid var(--border); border-radius: 10px; padding: 0.95rem; }
    .kpi-label { font-size: 0.75rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }
    .kpi-val { font-size: 1.25rem; font-weight: 700; margin-top: 0.25rem; }
    .preset-row { display: flex; gap: 0.55rem; flex-wrap: wrap; margin-bottom: 1rem; }
    .form-grid { display: grid; grid-template-columns: 1fr 1fr 1.4fr; gap: 0.85rem; }
    @media (max-width: 760px) { .form-grid { grid-template-columns: 1fr; } }
    label { display: block; font-size: 0.8rem; font-weight: 600; margin-bottom: 0.3rem; color: #cbd5e1; }
    input, textarea { width: 100%; padding: 0.62rem 0.78rem; border-radius: 8px; border: 1px solid var(--border); background: #0f172a; color: var(--text); font-size: 0.88rem; margin-bottom: 0.85rem; }
    textarea { min-height: 76px; line-height: 1.4; }
    .btn-row { display: flex; gap: 0.65rem; flex-wrap: wrap; }
    button { cursor: pointer; border: none; border-radius: 8px; padding: 0.62rem 0.95rem; font-weight: 600; font-size: 0.83rem; transition: 0.15s ease; }
    .btn-primary { background: var(--accent); color: #0f172a; }
    .btn-primary:hover { background: var(--accent-hover); }
    .btn-preset { background: rgba(56,189,248,0.14); color: #7dd3fc; border: 1px solid rgba(56,189,248,0.35); padding: 0.45rem 0.75rem; font-size: 0.78rem; }
    .btn-preset:hover { background: rgba(56,189,248,0.25); }
    .btn-secondary { background: #334155; color: var(--text); }
    .btn-secondary:hover { background: #475569; }
    .btn-approve { background: rgba(34,197,94,0.2); color: #86efac; border: 1px solid rgba(34,197,94,0.45); padding: 0.42rem 0.75rem; font-size: 0.78rem; }
    .btn-approve:hover { background: rgba(34,197,94,0.32); }
    .btn-escalate { background: rgba(239,68,68,0.2); color: #fca5a5; border: 1px solid rgba(239,68,68,0.45); padding: 0.42rem 0.75rem; font-size: 0.78rem; }
    .btn-escalate:hover { background: rgba(239,68,68,0.32); }
    .ticket-item { background: #0f172a; border: 1px solid var(--border); border-radius: 10px; padding: 1rem; margin-bottom: 0.8rem; }
    .ticket-head { display: flex; justify-content: space-between; align-items: center; gap: 0.5rem; flex-wrap: wrap; margin-bottom: 0.45rem; }
    .pill { font-size: 0.71rem; font-weight: 700; padding: 0.2rem 0.55rem; border-radius: 999px; text-transform: uppercase; margin-left: 0.35rem; }
    .pill-p1 { background: rgba(239,68,68,0.22); color: #fca5a5; }
    .pill-p2 { background: rgba(245,158,11,0.2); color: #fcd34d; }
    .pill-p3 { background: rgba(56,189,248,0.18); color: #7dd3fc; }
    .pill-ok { background: rgba(34,197,94,0.18); color: #86efac; }
    .draft-box { background: #020617; border: 1px solid #1e293b; border-left: 3px solid var(--accent); padding: 0.7rem 0.85rem; border-radius: 8px; font-size: 0.82rem; color: #e2e8f0; margin-top: 0.55rem; white-space: pre-wrap; }
    .banner { margin-top: 0.85rem; padding: 0.75rem 1rem; border-radius: 8px; background: #0f172a; border: 1px solid var(--border); font-size: 0.86rem; display: none; }
    .footer { display: flex; justify-content: space-between; font-size: 0.8rem; color: var(--muted); flex-wrap: wrap; gap: 0.5rem; margin-top: 1rem; }
    .footer a { color: var(--accent); text-decoration: none; }
  </style>
</head>
<body>
  <div class="container">
    <div class="card">
      <div class="badge" id="cloud-badge">Detecting AI triage engine...</div>
      <h1>Intelligent Customer Inquiry &amp; Triage Manager</h1>
      <p class="sub">Automatically classifies incoming customer inquiries, detects urgency and negative sentiment, routes tickets to the right specialist queue (<strong>Tier-2-SRE</strong>, <strong>Trust-and-Safety</strong>, <strong>Finance-Ops</strong>, <strong>Solutions-Advisory</strong>), drafts tailored replies, and triggers immediate escalations.</p>

      <div class="kpi-grid">
        <div class="kpi">
          <div class="kpi-label">Triaged Inquiries</div>
          <div class="kpi-val" id="kpi-total">0</div>
        </div>
        <div class="kpi">
          <div class="kpi-label">P1 / P2 Escalations</div>
          <div class="kpi-val" style="color:#f59e0b" id="kpi-urgent">0</div>
        </div>
        <div class="kpi">
          <div class="kpi-label">Approved Replies</div>
          <div class="kpi-val" style="color:#22c55e" id="kpi-approved">0</div>
        </div>
        <div class="kpi">
          <div class="kpi-label">Avg Triage Time</div>
          <div class="kpi-val" id="kpi-latency">0 ms</div>
        </div>
      </div>

      <div style="font-size:0.76rem; color:var(--muted); margin-bottom:0.4rem; font-weight:600;">1-CLICK SAMPLE CUSTOMER INQUIRIES:</div>
      <div class="preset-row">
        <button type="button" class="btn-preset" id="preset-outage">1. P1 Production Outage (Angry VIP)</button>
        <button type="button" class="btn-preset" id="preset-billing">2. P2 Double-Billing Refund</button>
        <button type="button" class="btn-preset" id="preset-security">3. P2 Suspicious Login Alert</button>
        <button type="button" class="btn-preset" id="preset-sales">4. P3 Enterprise Plan Upgrade</button>
      </div>

      <div class="form-grid">
        <div>
          <label for="cust-name">Customer Name</label>
          <input id="cust-name" type="text" value="Amara Okafor" />
        </div>
        <div>
          <label for="cust-email">Customer Email</label>
          <input id="cust-email" type="text" value="amara.okafor@enterprise-retail.io" />
        </div>
        <div>
          <label for="cust-subject">Inquiry Subject</label>
          <input id="cust-subject" type="text" value="Production checkout API returning 502 errors" />
        </div>
      </div>

      <label for="cust-message">Customer Message</label>
      <textarea id="cust-message">Our storefront checkout integration has been failing with HTTP 502 timeouts for the last 12 minutes. Customers cannot complete orders and we are losing revenue every minute. Please escalate immediately!</textarea>

      <div class="btn-row">
        <button type="button" class="btn-primary" id="triage-btn">Analyze, Route &amp; Draft Reply</button>
        <button type="button" class="btn-secondary" id="digest-btn">Dispatch Escalation Summary</button>
        <button type="button" class="btn-secondary" id="reset-btn">Reset Triage Queue</button>
      </div>

      <div class="banner" id="banner"></div>
    </div>

    <div class="card">
      <h2>Routed Triage Queue &amp; AI-Drafted Customer Responses</h2>
      <div id="tickets-feed"><p class="sub" style="margin:0">Loading triaged customer inquiries...</p></div>
      <div class="footer">
        <span>Project 006 &bull; <code>multicloud-iac-100</code></span>
        <span><a href="/docs" target="_blank">Swagger API Docs</a> &bull; <a href="/health" target="_blank">Health JSON</a></span>
      </div>
    </div>
  </div>

  <script>
    function showBanner(msg, color) {
      var b = document.getElementById("banner");
      b.style.display = "block";
      b.style.borderColor = color || "#38bdf8";
      b.textContent = msg;
    }

    function escapeHtml(str) {
      return String(str)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;");
    }

    async function loadHealth() {
      try {
        var res = await fetch("/health");
        var data = await res.json();
        document.getElementById("cloud-badge").textContent =
          data.cloud.toUpperCase() + " \u2022 " + data.ai_backend + " + " + data.storage_backend;
      } catch (err) {
        document.getElementById("cloud-badge").textContent = "Intelligent Customer Inquiry & Triage Manager";
      }
    }

    async function loadQueue() {
      try {
        var res = await fetch("/queue");
        if (!res.ok) {
          throw new Error("Queue request failed (" + res.status + ")");
        }
        var data = await res.json();

        document.getElementById("kpi-total").textContent = data.total_tickets;
        document.getElementById("kpi-urgent").textContent = data.urgent_count;
        document.getElementById("kpi-approved").textContent = data.approved_count;
        document.getElementById("kpi-latency").textContent = Math.round(data.avg_triage_ms) + " ms";

        var feed = document.getElementById("tickets-feed");
        if (!data.tickets || data.tickets.length === 0) {
          feed.innerHTML = '<p class="sub" style="margin:0">Queue is clear. Submit an inquiry above or click a 1-click preset scenario.</p>';
          return;
        }

        var html = "";
        for (var i = 0; i < data.tickets.length; i++) {
          var t = data.tickets[i];
          var prioClass = t.priority.indexOf("P1") === 0 ? "pill-p1" : (t.priority.indexOf("P2") === 0 ? "pill-p2" : "pill-p3");
          var statusClass = t.workflow_status === "REPLY_APPROVED" ? "pill-ok" : (t.workflow_status === "ESCALATED" ? "pill-p1" : "pill-p3");
          html += '<div class="ticket-item">' +
            '<div class="ticket-head">' +
              '<div>' +
                '<strong>' + escapeHtml(t.subject) + '</strong>' +
                '<span class="pill ' + prioClass + '">' + escapeHtml(t.priority) + '</span>' +
                '<span class="pill pill-p3">' + escapeHtml(t.assigned_queue) + '</span>' +
                '<span class="pill ' + statusClass + '">' + escapeHtml(t.workflow_status) + '</span>' +
              '</div>' +
              '<div class="btn-row">' +
                '<button type="button" class="btn-approve approve-btn" data-tid="' + escapeHtml(t.ticket_id) + '">Approve &amp; Send Draft</button>' +
                '<button type="button" class="btn-escalate escalate-btn" data-tid="' + escapeHtml(t.ticket_id) + '">Escalate to Lead</button>' +
              '</div>' +
            '</div>' +
            '<div class="sub" style="margin:0; font-size:0.82rem;">' +
              'From: <strong>' + escapeHtml(t.customer_name) + '</strong> (<code>' + escapeHtml(t.customer_email) + '</code>) &bull; Category: <code>' + escapeHtml(t.category) + '</code> &bull; Sentiment: <code>' + escapeHtml(t.sentiment) + '</code> &bull; SLA: <code>' + escapeHtml(t.sla_target) + '</code>' +
            '</div>' +
            '<div class="draft-box"><strong>AI Auto-Drafted Reply (' + escapeHtml(t.inference_source) + '):</strong>\n' + escapeHtml(t.drafted_reply) + '</div>' +
          '</div>';
        }
        feed.innerHTML = html;

        var appBtns = feed.querySelectorAll(".approve-btn");
        for (var j = 0; j < appBtns.length; j++) {
          appBtns[j].addEventListener("click", function () {
            updateTicketAction(this.getAttribute("data-tid"), "approve");
          });
        }
        var escBtns = feed.querySelectorAll(".escalate-btn");
        for (var k = 0; k < escBtns.length; k++) {
          escBtns[k].addEventListener("click", function () {
            updateTicketAction(this.getAttribute("data-tid"), "escalate");
          });
        }
      } catch (err) {
        showBanner("Failed to load triage queue: " + err.message, "#ef4444");
      }
    }

    async function updateTicketAction(ticketId, action) {
      try {
        var res = await fetch("/tickets/" + encodeURIComponent(ticketId) + "/" + action, { method: "POST" });
        var data = await res.json();
        if (!res.ok) {
          throw new Error(data.detail || "Action failed");
        }
        var color = action === "approve" ? "#22c55e" : "#ef4444";
        showBanner("Ticket '" + data.ticket.subject + "' updated -> Status: " + data.ticket.workflow_status + ".", color);
        await loadQueue();
      } catch (err) {
        showBanner("Ticket update error: " + err.message, "#ef4444");
      }
    }

    document.getElementById("triage-btn").addEventListener("click", async function () {
      try {
        showBanner("Running AI classification, sentiment scoring & response drafting...", "#38bdf8");
        var res = await fetch("/inquiries/triage", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            customer_name: document.getElementById("cust-name").value,
            customer_email: document.getElementById("cust-email").value,
            subject: document.getElementById("cust-subject").value,
            message: document.getElementById("cust-message").value
          })
        });
        var data = await res.json();
        if (!res.ok) {
          throw new Error(data.detail || "Triage failed");
        }
        var color = data.ticket.priority.indexOf("P1") === 0 ? "#ef4444" : "#22c55e";
        showBanner("Triaged -> " + data.ticket.priority + " | Routed to " + data.ticket.assigned_queue + " | Sentiment: " + data.ticket.sentiment, color);
        await loadQueue();
      } catch (err) {
        showBanner("Triage error: " + err.message, "#ef4444");
      }
    });

    document.getElementById("digest-btn").addEventListener("click", async function () {
      try {
        showBanner("Dispatching escalation summary to workflow automation...", "#38bdf8");
        var res = await fetch("/reports/escalation-summary", { method: "POST" });
        var data = await res.json();
        showBanner("Escalation Summary dispatched: " + data.headline, "#38bdf8");
      } catch (err) {
        showBanner("Digest error: " + err.message, "#ef4444");
      }
    });

    document.getElementById("reset-btn").addEventListener("click", async function () {
      await fetch("/demo/reset", { method: "POST" });
      showBanner("Triage queue cleared.", "#94a3b8");
      await loadQueue();
    });

    document.getElementById("preset-outage").addEventListener("click", function () {
      document.getElementById("cust-name").value = "Amara Okafor";
      document.getElementById("cust-email").value = "amara.okafor@enterprise-retail.io";
      document.getElementById("cust-subject").value = "Production checkout API returning 502 errors";
      document.getElementById("cust-message").value = "Our storefront checkout integration has been failing with HTTP 502 timeouts for the last 12 minutes. Customers cannot complete orders and we are losing revenue every minute. Please escalate immediately!";
    });

    document.getElementById("preset-billing").addEventListener("click", function () {
      document.getElementById("cust-name").value = "David Mensah";
      document.getElementById("cust-email").value = "d.mensah@finledger.co";
      document.getElementById("cust-subject").value = "Duplicate invoice charge on December subscription";
      document.getElementById("cust-message").value = "We were charged twice ($1,450 x 2) on our corporate card this morning. Please refund the duplicate invoice and send an updated receipt.";
    });

    document.getElementById("preset-security").addEventListener("click", function () {
      document.getElementById("cust-name").value = "Sofia Alvarez";
      document.getElementById("cust-email").value = "salvarez@medvault-health.org";
      document.getElementById("cust-subject").value = "Unrecognized SSO login attempt from foreign IP";
      document.getElementById("cust-message").value = "Our security team noticed an unauthorized login attempt on our admin account and needs immediate session revocation and audit logs.";
    });

    document.getElementById("preset-sales").addEventListener("click", function () {
      document.getElementById("cust-name").value = "Liam Chen";
      document.getElementById("cust-email").value = "lchen@northstar-logistics.com";
      document.getElementById("cust-subject").value = "Upgrading to 250-seat Enterprise tier with custom SLA";
      document.getElementById("cust-message").value = "We are expanding to 250 seats next quarter and would like enterprise pricing, dedicated support, and SOC2 documentation.";
    });

    loadHealth();
    loadQueue();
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


def _get_doc(doc_id: str) -> Optional[Dict[str, Any]]:
    try:
        if CLOUD_PROVIDER == "gcp":
            snap = get_firestore_client().collection("triage_tickets").document(doc_id).get()
            return snap.to_dict() if snap.exists else None
        if CLOUD_PROVIDER == "azure":
            items = list(
                get_cosmos_container().query_items(
                    query="SELECT * FROM c WHERE c.id = @id",
                    parameters=[{"name": "@id", "value": doc_id}],
                    enable_cross_partition_query=True,
                )
            )
            if not items:
                return None
            doc = items[0]
            for k in list(doc.keys()):
                if k.startswith("_"):
                    del doc[k]
            return doc
        return _memory_store.get(doc_id)
    except Exception as exc:
        logger.exception("Read error for doc_id=%s", doc_id)
        raise HTTPException(status_code=502, detail=f"Triage read error ({CLOUD_PROVIDER}): {exc}")


def _put_doc(doc_id: str, payload: Dict[str, Any]) -> None:
    try:
        if CLOUD_PROVIDER == "gcp":
            get_firestore_client().collection("triage_tickets").document(doc_id).set(payload)
            return
        if CLOUD_PROVIDER == "azure":
            cosmos_doc = {**payload, "id": doc_id}
            get_cosmos_container().upsert_item(body=cosmos_doc)
            return
        _memory_store[doc_id] = payload
    except Exception as exc:
        logger.exception("Write error for doc_id=%s", doc_id)
        raise HTTPException(status_code=502, detail=f"Triage write error ({CLOUD_PROVIDER}): {exc}")


def _list_docs(doc_type: str) -> List[Dict[str, Any]]:
    try:
        if CLOUD_PROVIDER == "gcp":
            docs = get_firestore_client().collection("triage_tickets").where("doc_type", "==", doc_type).stream()
            return [d.to_dict() for d in docs]
        if CLOUD_PROVIDER == "azure":
            items = list(
                get_cosmos_container().query_items(
                    query="SELECT * FROM c WHERE c.doc_type = @dtype",
                    parameters=[{"name": "@dtype", "value": doc_type}],
                    enable_cross_partition_query=True,
                )
            )
            for item in items:
                for k in list(item.keys()):
                    if k.startswith("_"):
                        del item[k]
            return items
        return [v for v in _memory_store.values() if v.get("doc_type") == doc_type]
    except Exception as exc:
        logger.exception("List error for doc_type=%s", doc_type)
        raise HTTPException(status_code=502, detail=f"Triage list error ({CLOUD_PROVIDER}): {exc}")


def _delete_all_demo_docs() -> int:
    deleted = 0
    try:
        if CLOUD_PROVIDER == "gcp":
            for doc in get_firestore_client().collection("triage_tickets").stream():
                doc.reference.delete()
                deleted += 1
            return deleted
        if CLOUD_PROVIDER == "azure":
            items = list(
                get_cosmos_container().query_items(
                    query="SELECT c.id FROM c",
                    enable_cross_partition_query=True,
                )
            )
            for item in items:
                get_cosmos_container().delete_item(item=item["id"], partition_key=item["id"])
                deleted += 1
            return deleted
        deleted = len(_memory_store)
        _memory_store.clear()
        return deleted
    except Exception as exc:
        logger.exception("Reset failed on cloud=%s", CLOUD_PROVIDER)
        raise HTTPException(status_code=502, detail=f"Triage reset error ({CLOUD_PROVIDER}): {exc}")


class InquiryCreateRequest(BaseModel):
    customer_name: str = Field(..., min_length=2, max_length=100)
    customer_email: str = Field(..., min_length=5, max_length=150)
    subject: str = Field(..., min_length=3, max_length=200)
    message: str = Field(..., min_length=5, max_length=5000)


def _try_live_cloud_llm(prompt_text: str) -> Optional[Dict[str, str]]:
    if not ENABLE_LIVE_LLM:
        return None
    try:
        if CLOUD_PROVIDER == "gcp":
            import google.auth
            from google.auth.transport.requests import Request as GoogleAuthRequest

            creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
            creds.refresh(GoogleAuthRequest())
            endpoint = (
                f"https://{GCP_REGION}-aiplatform.googleapis.com/v1/projects/{GCP_PROJECT_ID}"
                f"/locations/{GCP_REGION}/publishers/google/models/{VERTEX_GEMINI_MODEL}:generateContent"
            )
            with httpx.Client(timeout=8.0) as client:
                resp = client.post(
                    endpoint,
                    headers={"Authorization": f"Bearer {creds.token}", "Content-Type": "application/json"},
                    json={"contents": [{"role": "user", "parts": [{"text": prompt_text}]}]},
                )
                if resp.status_code == 200:
                    text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                    return {"drafted_reply": text.strip(), "inference_source": f"Vertex AI ({VERTEX_GEMINI_MODEL})"}
        elif CLOUD_PROVIDER == "azure" and AZURE_OPENAI_ENDPOINT:
            from azure.identity import DefaultAzureCredential

            token = DefaultAzureCredential().get_token("https://cognitiveservices.azure.com/.default").token
            url = f"{AZURE_OPENAI_ENDPOINT.rstrip('/')}/openai/deployments/{AZURE_OPENAI_DEPLOYMENT}/chat/completions?api-version=2024-06-01"
            with httpx.Client(timeout=8.0) as client:
                resp = client.post(
                    url,
                    headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                    json={"messages": [{"role": "user", "content": prompt_text}], "max_tokens": 220},
                )
                if resp.status_code == 200:
                    text = resp.json()["choices"][0]["message"]["content"]
                    return {"drafted_reply": text.strip(), "inference_source": f"Azure OpenAI ({AZURE_OPENAI_DEPLOYMENT})"}
    except Exception as exc:
        logger.warning("Live LLM call fell back to deterministic AI policy engine: %s", exc)
    return None


def _classify_and_draft(payload: InquiryCreateRequest) -> Tuple[str, str, str, str, str, str, str]:
    combined = f"{payload.subject} {payload.message}".lower()
    first_name = payload.customer_name.strip().split()[0]

    if any(k in combined for k in ("502", "503", "outage", "down", "timeout", "failing", "production", "losing revenue")):
        category = "Technical Outage / Bug"
        queue = "Tier-2-SRE"
        priority = "P1 - Critical"
        sla = "15 mins"
        sentiment = "URGENT_CRITICAL"
        default_reply = (
            f"Hi {first_name},\n\n"
            f"We have immediately escalated your report regarding '{payload.subject}' to our Tier-2 Site Reliability Engineering on-call team under a 15-minute P1 SLA. "
            f"Engineers are actively inspecting upstream gateway telemetry now and will provide a status update within 15 minutes."
        )
    elif any(k in combined for k in ("unauthorized", "login", "breach", "hack", "security", "sso", "suspicious", "token")):
        category = "Security & Account Access"
        queue = "Trust-and-Safety"
        priority = "P2 - High"
        sla = "30 mins"
        sentiment = "NEGATIVE_FRUSTRATED"
        default_reply = (
            f"Hi {first_name},\n\n"
            f"Our Trust & Safety team has prioritized your security alert regarding '{payload.subject}'. "
            f"We are revoking active session tokens and pulling the authentication audit trail for your tenant now."
        )
    elif any(k in combined for k in ("invoice", "refund", "charged", "billing", "duplicate", "payment", "card")):
        category = "Billing & Refunds"
        queue = "Finance-Ops"
        priority = "P2 - High"
        sla = "1 hour"
        sentiment = "NEGATIVE_FRUSTRATED"
        default_reply = (
            f"Hi {first_name},\n\n"
            f"Thank you for flagging the billing discrepancy on '{payload.subject}'. "
            f"I have routed your account to Finance Operations to verify the duplicate charge, issue an immediate refund, and send a corrected receipt."
        )
    elif any(k in combined for k in ("enterprise", "upgrade", "seats", "pricing", "soc2", "contract", "quote")):
        category = "Enterprise Sales & Pricing"
        queue = "Solutions-Advisory"
        priority = "P3 - Standard"
        sla = "4 hours"
        sentiment = "POSITIVE"
        default_reply = (
            f"Hi {first_name},\n\n"
            f"We would be delighted to support your team's expansion on '{payload.subject}'. "
            f"A Solutions Architect has been assigned to prepare volume tiering, custom SLA options, and our latest SOC2 compliance package."
        )
    else:
        category = "General Inquiry"
        queue = "Customer-Success"
        priority = "P4 - Low"
        sla = "24 hours"
        sentiment = "NEUTRAL"
        default_reply = (
            f"Hi {first_name},\n\n"
            f"Thank you for reaching out regarding '{payload.subject}'. "
            f"A Customer Success specialist is reviewing your request and will follow up shortly with full details."
        )

    prompt = (
        f"Draft a concise, empathetic 2-sentence customer support reply for a {priority} ({category}) ticket "
        f"from {payload.customer_name} with subject '{payload.subject}': {payload.message}"
    )
    llm_result = _try_live_cloud_llm(prompt)
    if llm_result:
        return category, queue, priority, sla, sentiment, llm_result["drafted_reply"], llm_result["inference_source"]

    engine_label = {
        "gcp": "Gemini Triage Policy Engine (GCP)",
        "azure": "Azure OpenAI Triage Policy Engine (Azure)",
    }.get(CLOUD_PROVIDER, "Hybrid AI Triage Policy Engine")
    return category, queue, priority, sla, sentiment, default_reply, engine_label


def _dispatch_escalation_webhook(payload: Dict[str, Any]) -> bool:
    if not ESCALATION_WEBHOOK_URL:
        return False
    try:
        with httpx.Client(timeout=5.0) as client:
            resp = client.post(ESCALATION_WEBHOOK_URL, json=payload)
            return resp.status_code < 300
    except Exception as exc:
        logger.warning("Outbound Logic App / Workflow escalation webhook skipped: %s", exc)
        return False


@app.get("/")
def root(request: Request) -> Dict[str, Any]:
    base = str(request.base_url).rstrip("/")
    return {
        "service": "Intelligent Customer Inquiry & Triage Manager",
        "cloud": CLOUD_PROVIDER,
        "endpoints": {
            "ui": f"{base}/ui",
            "health": f"{base}/health",
            "docs": f"{base}/docs",
            "queue": f"GET {base}/queue",
            "triage": f"POST {base}/inquiries/triage",
            "escalation_summary": f"POST {base}/reports/escalation-summary",
        },
    }


@app.get("/ui", response_class=HTMLResponse)
def minimal_ui() -> HTMLResponse:
    return HTMLResponse(content=MINIMAL_UI_HTML, status_code=200)


@app.get("/health")
def health() -> Dict[str, str]:
    backends = {
        "gcp": ("Vertex AI / Gemini + Cloud Workflows", "Cloud Firestore Native"),
        "azure": ("Azure OpenAI + Azure Logic Apps", "Azure Cosmos DB Serverless"),
        "local": ("Hybrid AI Triage Engine", "In-Memory Queue"),
    }
    ai_name, store_name = backends.get(CLOUD_PROVIDER, ("Unknown", "Unknown"))
    return {
        "status": "healthy",
        "service": "intelligent-customer-inquiry-triage",
        "cloud": CLOUD_PROVIDER,
        "ai_backend": ai_name,
        "storage_backend": store_name,
    }


@app.post("/inquiries/triage", status_code=201)
def triage_customer_inquiry(payload: InquiryCreateRequest) -> Dict[str, Any]:
    start = time.perf_counter()
    now = datetime.now(timezone.utc).isoformat()
    ticket_id = f"tkt-{hashlib.sha1(f'{payload.customer_email}:{payload.subject}:{uuid.uuid4().hex[:6]}'.encode()).hexdigest()[:10]}"

    category, queue, priority, sla, sentiment, drafted_reply, inference_source = _classify_and_draft(payload)
    triage_ms = round((time.perf_counter() - start) * 1000.0, 2)
    is_urgent = priority.startswith("P1") or priority.startswith("P2")

    ticket_doc: Dict[str, Any] = {
        "doc_type": "triage_ticket",
        "ticket_id": ticket_id,
        "cloud": CLOUD_PROVIDER,
        "customer_name": payload.customer_name.strip(),
        "customer_email": payload.customer_email.strip(),
        "subject": payload.subject.strip(),
        "message": payload.message.strip(),
        "category": category,
        "assigned_queue": queue,
        "priority": priority,
        "sla_target": sla,
        "sentiment": sentiment,
        "drafted_reply": drafted_reply,
        "inference_source": inference_source,
        "triage_ms": triage_ms,
        "workflow_status": "ESCALATED" if is_urgent else "DRAFT_READY",
        "created_at": now,
    }

    if is_urgent:
        ticket_doc["webhook_dispatched"] = _dispatch_escalation_webhook(ticket_doc)
    else:
        ticket_doc["webhook_dispatched"] = False

    _put_doc(ticket_id, ticket_doc)
    logger.info(json.dumps({"event": "inquiry_triaged", "ticket_id": ticket_id, "priority": priority, "queue": queue}))
    return {"ticket": ticket_doc}


@app.post("/tickets/{ticket_id}/{action}")
def update_ticket_workflow(ticket_id: str, action: Literal["approve", "escalate"]) -> Dict[str, Any]:
    doc = _get_doc(ticket_id)
    if not doc or doc.get("doc_type") != "triage_ticket":
        raise HTTPException(status_code=404, detail=f"Ticket '{ticket_id}' not found")

    doc["workflow_status"] = "REPLY_APPROVED" if action == "approve" else "ESCALATED"
    doc["updated_at"] = datetime.now(timezone.utc).isoformat()
    if action == "escalate":
        doc["webhook_dispatched"] = _dispatch_escalation_webhook(doc)
    _put_doc(ticket_id, doc)
    return {"ticket": doc}


@app.post("/reports/escalation-summary")
def generate_escalation_summary() -> Dict[str, Any]:
    tickets = _list_docs("triage_ticket")
    urgent = [t for t in tickets if str(t.get("priority", "")).startswith(("P1", "P2"))]
    by_queue: Dict[str, int] = {}
    for t in tickets:
        q = t.get("assigned_queue", "Customer-Success")
        by_queue[q] = by_queue.get(q, 0) + 1

    headline = (
        f"Triage Escalation Digest: {len(tickets)} inquiries processed, "
        f"{len(urgent)} P1/P2 urgent escalations active across {len(by_queue)} specialist queues."
    )
    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "cloud": CLOUD_PROVIDER,
        "total_tickets": len(tickets),
        "urgent_escalations": len(urgent),
        "by_queue": by_queue,
        "headline": headline,
    }
    summary["webhook_dispatched"] = _dispatch_escalation_webhook(summary)
    return summary


@app.get("/queue")
def get_triage_queue() -> Dict[str, Any]:
    tickets = _list_docs("triage_ticket")
    tickets.sort(key=lambda x: x.get("created_at", ""), reverse=True)

    urgent_count = sum(1 for t in tickets if str(t.get("priority", "")).startswith(("P1", "P2")))
    approved_count = sum(1 for t in tickets if t.get("workflow_status") == "REPLY_APPROVED")
    latencies = [float(t.get("triage_ms", 0.0)) for t in tickets if t.get("triage_ms") is not None]
    avg_ms = round(sum(latencies) / len(latencies), 2) if latencies else 0.0

    return {
        "cloud": CLOUD_PROVIDER,
        "total_tickets": len(tickets),
        "urgent_count": urgent_count,
        "approved_count": approved_count,
        "avg_triage_ms": avg_ms,
        "tickets": tickets,
    }


@app.post("/demo/reset")
def reset_triage_queue() -> Dict[str, Any]:
    deleted = _delete_all_demo_docs()
    return {"status": "reset_complete", "deleted_items": deleted}
