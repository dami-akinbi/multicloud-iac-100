import hashlib
import json
import logging
import os
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger("website-uptime-monitor")

CLOUD_PROVIDER = os.getenv("CLOUD_PROVIDER", "local").lower()
GCP_PROJECT_ID = os.getenv("GCP_PROJECT_ID", "damis-project-01")
FIRESTORE_DATABASE = os.getenv("FIRESTORE_DATABASE", "(default)")

AZURE_COSMOS_ENDPOINT = os.getenv("AZURE_COSMOS_ENDPOINT", "")
AZURE_COSMOS_DATABASE = os.getenv("AZURE_COSMOS_DATABASE", "uptimedb")
AZURE_COSMOS_CONTAINER = os.getenv("AZURE_COSMOS_CONTAINER", "probe_results")

ALERT_WEBHOOK_URL = os.getenv("ALERT_WEBHOOK_URL", "")

app = FastAPI(
    title="Website Uptime, Latency & Content Integrity Monitor",
    description="Synthetic multicloud website availability, SLA latency, and content-integrity monitoring platform with automated incident alerting.",
    version="1.0.0",
)

_memory_store: Dict[str, Dict[str, Any]] = {}
_firestore_client = None
_cosmos_container = None

# Controllable target mode for deterministic live walkthroughs on /demo/target
_demo_target_mode: Literal["healthy", "defaced", "slow", "down"] = "healthy"

MINIMAL_UI_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Website Uptime &amp; Content Integrity Monitor</title>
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
    .container { width: 100%; max-width: 940px; }
    .card { background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 1.6rem; box-shadow: 0 12px 30px rgba(0,0,0,0.35); margin-bottom: 1.25rem; }
    .badge { display: inline-block; font-size: 0.78rem; font-weight: 600; padding: 0.3rem 0.7rem; border-radius: 999px; background: rgba(56,189,248,0.15); color: var(--accent); border: 1px solid rgba(56,189,248,0.35); margin-bottom: 0.85rem; }
    h1 { margin: 0 0 0.35rem; font-size: 1.45rem; }
    h2 { margin: 0 0 0.75rem; font-size: 1.05rem; }
    p.sub { margin: 0 0 1.25rem; color: var(--muted); font-size: 0.92rem; line-height: 1.45; }
    .kpi-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 0.85rem; margin-bottom: 1.25rem; }
    @media (max-width: 720px) { .kpi-grid { grid-template-columns: repeat(2, 1fr); } }
    .kpi { background: #0f172a; border: 1px solid var(--border); border-radius: 10px; padding: 0.95rem; }
    .kpi-label { font-size: 0.75rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }
    .kpi-val { font-size: 1.3rem; font-weight: 700; margin-top: 0.25rem; }
    .form-grid { display: grid; grid-template-columns: 1fr 1.6fr 1fr 0.8fr; gap: 0.8rem; }
    @media (max-width: 780px) { .form-grid { grid-template-columns: 1fr; } }
    label { display: block; font-size: 0.8rem; font-weight: 600; margin-bottom: 0.3rem; color: #cbd5e1; }
    input { width: 100%; padding: 0.62rem 0.78rem; border-radius: 8px; border: 1px solid var(--border); background: #0f172a; color: var(--text); font-size: 0.88rem; margin-bottom: 0.9rem; }
    .btn-row { display: flex; gap: 0.65rem; flex-wrap: wrap; margin-bottom: 0.4rem; }
    button { cursor: pointer; border: none; border-radius: 8px; padding: 0.64rem 0.95rem; font-weight: 600; font-size: 0.84rem; transition: 0.15s ease; }
    .btn-primary { background: var(--accent); color: #0f172a; }
    .btn-primary:hover { background: var(--accent-hover); }
    .btn-ok { background: rgba(34,197,94,0.2); color: #86efac; border: 1px solid rgba(34,197,94,0.45); }
    .btn-ok:hover { background: rgba(34,197,94,0.3); }
    .btn-warn { background: rgba(245,158,11,0.2); color: #fcd34d; border: 1px solid rgba(245,158,11,0.45); }
    .btn-warn:hover { background: rgba(245,158,11,0.3); }
    .btn-danger { background: rgba(239,68,68,0.2); color: #fca5a5; border: 1px solid rgba(239,68,68,0.45); }
    .btn-danger:hover { background: rgba(239,68,68,0.3); }
    .btn-secondary { background: #334155; color: var(--text); }
    .btn-secondary:hover { background: #475569; }
    .mon-item { background: #0f172a; border: 1px solid var(--border); border-radius: 10px; padding: 0.95rem; margin-bottom: 0.75rem; }
    .mon-head { display: flex; justify-content: space-between; align-items: center; gap: 0.5rem; flex-wrap: wrap; margin-bottom: 0.4rem; }
    .pill { font-size: 0.72rem; font-weight: 700; padding: 0.2rem 0.55rem; border-radius: 999px; text-transform: uppercase; margin-left: 0.35rem; }
    .pill-healthy { background: rgba(34,197,94,0.18); color: #86efac; }
    .pill-warn { background: rgba(245,158,11,0.2); color: #fcd34d; }
    .pill-down { background: rgba(239,68,68,0.22); color: #fca5a5; }
    .inc-item { background: #0f172a; border-left: 4px solid #ef4444; border-top: 1px solid var(--border); border-right: 1px solid var(--border); border-bottom: 1px solid var(--border); border-radius: 8px; padding: 0.8rem 0.95rem; margin-bottom: 0.65rem; }
    .banner { margin-top: 0.85rem; padding: 0.75rem 1rem; border-radius: 8px; background: #0f172a; border: 1px solid var(--border); font-size: 0.86rem; display: none; }
    .footer { display: flex; justify-content: space-between; font-size: 0.8rem; color: var(--muted); flex-wrap: wrap; gap: 0.5rem; margin-top: 1rem; }
    .footer a { color: var(--accent); text-decoration: none; }
  </style>
</head>
<body>
  <div class="container">
    <div class="card">
      <div class="badge" id="cloud-badge">Detecting synthetic monitoring engine...</div>
      <h1>Website Uptime, Latency &amp; Content Integrity Monitor</h1>
      <p class="sub">Continuously probes business-critical web endpoints for <strong>HTTP availability</strong>, <strong>response latency SLA compliance</strong>, and <strong>content keyword integrity</strong> (detecting silent defacement even on HTTP 200), dispatching immediate incident alerts across GCP and Azure.</p>

      <div class="kpi-grid">
        <div class="kpi">
          <div class="kpi-label">Monitored Endpoints</div>
          <div class="kpi-val" id="kpi-endpoints">0</div>
        </div>
        <div class="kpi">
          <div class="kpi-label">Availability SLA</div>
          <div class="kpi-val" style="color:#22c55e" id="kpi-sla">100.0%</div>
        </div>
        <div class="kpi">
          <div class="kpi-label">Avg Latency</div>
          <div class="kpi-val" id="kpi-latency">0 ms</div>
        </div>
        <div class="kpi">
          <div class="kpi-label">Active Incidents</div>
          <div class="kpi-val" id="kpi-incidents">0</div>
        </div>
      </div>

      <div class="form-grid">
        <div>
          <label for="mon-name">Endpoint Label</label>
          <input id="mon-name" type="text" value="Storefront Checkout Portal" />
        </div>
        <div>
          <label for="mon-url">Target HTTPS URL</label>
          <input id="mon-url" type="text" value="" />
        </div>
        <div>
          <label for="mon-keyword">Required Content Keyword</label>
          <input id="mon-keyword" type="text" value="STOREFRONT_OPERATIONAL" />
        </div>
        <div>
          <label for="mon-sla">Max Latency (ms)</label>
          <input id="mon-sla" type="number" value="400" />
        </div>
      </div>

      <div class="btn-row">
        <button type="button" class="btn-primary" id="add-probe-btn">Register &amp; Probe Endpoint</button>
        <button type="button" class="btn-secondary" id="sweep-btn">Run Full Synthetic Sweep</button>
        <button type="button" class="btn-secondary" id="reset-btn">Reset Monitor Ledger</button>
      </div>

      <div style="margin-top:0.85rem; padding-top:0.85rem; border-top:1px solid var(--border);">
        <div style="font-size:0.78rem; color:var(--muted); margin-bottom:0.45rem; font-weight:600;">LIVE TARGET FAULT INJECTION (SIMULATE REAL-WORLD OUTAGES ON <code>/demo/target</code>):</div>
        <div class="btn-row">
          <button type="button" class="btn-ok" id="mode-healthy-btn">1. Restore Healthy Target (200 OK)</button>
          <button type="button" class="btn-warn" id="mode-slow-btn">2. Inject Latency Spike (&gt;400ms)</button>
          <button type="button" class="btn-danger" id="mode-defaced-btn">3. Inject Silent Content Defacement</button>
          <button type="button" class="btn-danger" id="mode-down-btn">4. Inject 503 Service Outage</button>
        </div>
      </div>

      <div class="banner" id="banner"></div>
    </div>

    <div class="card">
      <h2>Monitored Endpoints &amp; Live Synthetic Probe Results</h2>
      <div id="monitors-feed"><p class="sub" style="margin:0">Loading monitored endpoints...</p></div>
    </div>

    <div class="card">
      <h2>Dispatched Uptime &amp; Content-Integrity Incident Alerts</h2>
      <div id="incidents-feed"><p class="sub" style="margin:0">No incidents detected. All monitored endpoints passing SLA and content checks.</p></div>
      <div class="footer">
        <span>Project 005 &bull; <code>multicloud-iac-100</code></span>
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
          data.cloud.toUpperCase() + " \u2022 " + data.storage_backend + " + " + data.automation_backend;
      } catch (err) {
        document.getElementById("cloud-badge").textContent = "Website Uptime & Content Integrity Monitor";
      }
    }

    async function loadStatus() {
      try {
        var res = await fetch("/status");
        if (!res.ok) {
          throw new Error("Status request failed (" + res.status + ")");
        }
        var data = await res.json();

        document.getElementById("kpi-endpoints").textContent = data.total_monitors;
        var slaEl = document.getElementById("kpi-sla");
        slaEl.textContent = Number(data.availability_sla_pct).toFixed(1) + "%";
        slaEl.style.color = data.availability_sla_pct >= 99.0 ? "#22c55e" : "#ef4444";
        document.getElementById("kpi-latency").textContent = Math.round(data.avg_latency_ms) + " ms";

        var incEl = document.getElementById("kpi-incidents");
        incEl.textContent = data.incident_count;
        incEl.style.color = data.incident_count > 0 ? "#ef4444" : "#22c55e";

        var mFeed = document.getElementById("monitors-feed");
        if (!data.monitors || data.monitors.length === 0) {
          mFeed.innerHTML = '<p class="sub" style="margin:0">No endpoints registered yet. Click <strong>Register &amp; Probe Endpoint</strong> above.</p>';
        } else {
          var mHtml = "";
          for (var i = 0; i < data.monitors.length; i++) {
            var m = data.monitors[i];
            var st = m.last_status || "PENDING";
            var pillClass = st === "HEALTHY" ? "pill-healthy" : (st === "LATENCY_SLA_BREACH" ? "pill-warn" : "pill-down");
            mHtml += '<div class="mon-item">' +
              '<div class="mon-head">' +
                '<div>' +
                  '<strong>' + escapeHtml(m.name) + '</strong>' +
                  '<span class="pill ' + pillClass + '">' + escapeHtml(st) + '</span>' +
                  '<span class="pill pill-healthy">HTTP ' + escapeHtml(m.last_http_status || "-") + '</span>' +
                  '<span class="pill pill-healthy">' + Math.round(m.last_latency_ms || 0) + ' ms / ' + m.max_latency_ms + ' ms SLA</span>' +
                '</div>' +
                '<button type="button" class="btn-secondary probe-now-btn" data-mon-id="' + escapeHtml(m.monitor_id) + '">Probe Now</button>' +
              '</div>' +
              '<div class="sub" style="margin:0; font-size:0.82rem;">' +
                'URL: <code>' + escapeHtml(m.url) + '</code> &bull; Keyword: <code>' + escapeHtml(m.expected_keyword || "(any)") + '</code> &bull; Checks: ' + (m.total_checks || 0) + ' (' + (m.healthy_checks || 0) + ' passed)' +
              '</div>' +
            '</div>';
          }
          mFeed.innerHTML = mHtml;
          var probeBtns = mFeed.querySelectorAll(".probe-now-btn");
          for (var j = 0; j < probeBtns.length; j++) {
            probeBtns[j].addEventListener("click", function () {
              probeMonitor(this.getAttribute("data-mon-id"));
            });
          }
        }

        var iFeed = document.getElementById("incidents-feed");
        if (!data.incidents || data.incidents.length === 0) {
          iFeed.innerHTML = '<p class="sub" style="margin:0">No incidents detected. All monitored endpoints passing SLA and content checks.</p>';
        } else {
          var iHtml = "";
          for (var k = 0; k < data.incidents.length; k++) {
            var inc = data.incidents[k];
            iHtml += '<div class="inc-item">' +
              '<div style="font-weight:700; color:#fca5a5; margin-bottom:0.25rem;">[' + escapeHtml(inc.severity) + '] ' + escapeHtml(inc.incident_type) + ' &bull; ' + escapeHtml(inc.monitor_name) + '</div>' +
              '<div style="font-size:0.85rem; color:#e2e8f0;">' + escapeHtml(inc.summary) + '</div>' +
            '</div>';
          }
          iFeed.innerHTML = iHtml;
        }
      } catch (err) {
        showBanner("Failed to load monitoring status: " + err.message, "#ef4444");
      }
    }

    async function probeMonitor(monitorId) {
      try {
        showBanner("Executing live synthetic HTTP probe...", "#38bdf8");
        var res = await fetch("/monitors/" + encodeURIComponent(monitorId) + "/check", { method: "POST" });
        var data = await res.json();
        if (!res.ok) {
          throw new Error(data.detail || "Probe failed");
        }
        var color = data.probe.status === "HEALTHY" ? "#22c55e" : "#ef4444";
        showBanner("Probe result for '" + data.monitor.name + "': " + data.probe.status + " (" + Math.round(data.probe.latency_ms) + " ms).", color);
        await loadStatus();
      } catch (err) {
        showBanner("Probe error: " + err.message, "#ef4444");
      }
    }

    async function setTargetModeAndSweep(mode, label, color) {
      try {
        showBanner("Switching /demo/target mode to '" + label + "' and running synthetic sweep...", color);
        await fetch("/demo/target/mode", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ mode: mode })
        });
        var res = await fetch("/sweeps/run", { method: "POST" });
        var sweep = await res.json();
        showBanner("Target set to '" + label + "' -> Sweep completed (" + sweep.checked_count + " endpoints checked, " + sweep.incidents_triggered + " new alerts).", color);
        await loadStatus();
      } catch (err) {
        showBanner("Fault injection error: " + err.message, "#ef4444");
      }
    }

    document.getElementById("add-probe-btn").addEventListener("click", async function () {
      try {
        showBanner("Registering endpoint and running initial probe...", "#38bdf8");
        var res = await fetch("/monitors", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            name: document.getElementById("mon-name").value,
            url: document.getElementById("mon-url").value,
            expected_keyword: document.getElementById("mon-keyword").value,
            max_latency_ms: parseInt(document.getElementById("mon-sla").value, 10)
          })
        });
        var data = await res.json();
        if (!res.ok) {
          throw new Error(data.detail || "Registration failed");
        }
        var color = data.probe.status === "HEALTHY" ? "#22c55e" : "#ef4444";
        showBanner("Registered '" + data.monitor.name + "' -> Initial check: " + data.probe.status + " (" + Math.round(data.probe.latency_ms) + " ms).", color);
        await loadStatus();
      } catch (err) {
        showBanner("Registration error: " + err.message, "#ef4444");
      }
    });

    document.getElementById("sweep-btn").addEventListener("click", async function () {
      try {
        showBanner("Running full synthetic sweep across all registered endpoints...", "#38bdf8");
        var res = await fetch("/sweeps/run", { method: "POST" });
        var data = await res.json();
        showBanner("Synthetic sweep finished: " + data.checked_count + " endpoints probed, " + data.incidents_triggered + " alerts triggered.", "#38bdf8");
        await loadStatus();
      } catch (err) {
        showBanner("Sweep error: " + err.message, "#ef4444");
      }
    });

    document.getElementById("reset-btn").addEventListener("click", async function () {
      await fetch("/demo/reset", { method: "POST" });
      showBanner("Monitor ledger reset.", "#94a3b8");
      await loadStatus();
    });

    document.getElementById("mode-healthy-btn").addEventListener("click", function () {
      setTargetModeAndSweep("healthy", "Healthy (200 OK)", "#22c55e");
    });
    document.getElementById("mode-slow-btn").addEventListener("click", function () {
      setTargetModeAndSweep("slow", "Latency Spike (>400ms)", "#f59e0b");
    });
    document.getElementById("mode-defaced-btn").addEventListener("click", function () {
      setTargetModeAndSweep("defaced", "Silent Content Defacement", "#ef4444");
    });
    document.getElementById("mode-down-btn").addEventListener("click", function () {
      setTargetModeAndSweep("down", "503 Service Outage", "#ef4444");
    });

    document.getElementById("mon-url").value = window.location.origin + "/demo/target";
    loadHealth();
    loadStatus();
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
            snap = get_firestore_client().collection("uptime_monitor").document(doc_id).get()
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
        raise HTTPException(status_code=502, detail=f"Monitor read error ({CLOUD_PROVIDER}): {exc}")


def _put_doc(doc_id: str, payload: Dict[str, Any]) -> None:
    try:
        if CLOUD_PROVIDER == "gcp":
            get_firestore_client().collection("uptime_monitor").document(doc_id).set(payload)
            return
        if CLOUD_PROVIDER == "azure":
            cosmos_doc = {**payload, "id": doc_id}
            get_cosmos_container().upsert_item(body=cosmos_doc)
            return
        _memory_store[doc_id] = payload
    except Exception as exc:
        logger.exception("Write error for doc_id=%s", doc_id)
        raise HTTPException(status_code=502, detail=f"Monitor write error ({CLOUD_PROVIDER}): {exc}")


def _list_docs(doc_type: str) -> List[Dict[str, Any]]:
    try:
        if CLOUD_PROVIDER == "gcp":
            docs = get_firestore_client().collection("uptime_monitor").where("doc_type", "==", doc_type).stream()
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
        raise HTTPException(status_code=502, detail=f"Monitor list error ({CLOUD_PROVIDER}): {exc}")


def _delete_all_demo_docs() -> int:
    deleted = 0
    try:
        if CLOUD_PROVIDER == "gcp":
            for doc in get_firestore_client().collection("uptime_monitor").stream():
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
        raise HTTPException(status_code=502, detail=f"Monitor reset error ({CLOUD_PROVIDER}): {exc}")


class MonitorCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=100)
    url: str = Field(..., min_length=8, max_length=500)
    expected_keyword: str = Field(default="", max_length=200)
    max_latency_ms: int = Field(default=500, ge=50, le=15000)


class DemoTargetModeRequest(BaseModel):
    mode: Literal["healthy", "defaced", "slow", "down"]


def _dispatch_alert_webhook(incident_payload: Dict[str, Any]) -> bool:
    if not ALERT_WEBHOOK_URL:
        return False
    try:
        with httpx.Client(timeout=5.0) as client:
            resp = client.post(ALERT_WEBHOOK_URL, json=incident_payload)
            return resp.status_code < 300
    except Exception as exc:
        logger.warning("Outbound Logic App / Workflow alert webhook skipped: %s", exc)
        return False


def _evaluate_probe(monitor: Dict[str, Any]) -> Dict[str, Any]:
    url: str = monitor["url"]
    expected_keyword: str = monitor.get("expected_keyword", "")
    max_latency_ms: int = int(monitor.get("max_latency_ms", 500))

    start = time.perf_counter()
    http_status = 0
    body_text = ""
    fetch_error = ""

    if url.startswith("local://demo-target"):
        if _demo_target_mode == "healthy":
            http_status = 200
            body_text = "STOREFRONT_OPERATIONAL | Checkout & Payment Gateway Ready"
            latency_ms = 24.0
        elif _demo_target_mode == "slow":
            http_status = 200
            body_text = "STOREFRONT_OPERATIONAL | Checkout & Payment Gateway Ready"
            latency_ms = float(max_latency_ms + 240)
        elif _demo_target_mode == "defaced":
            http_status = 200
            body_text = "UNAUTHORIZED_PAGE_MODIFICATION_DETECTED"
            latency_ms = 28.0
        else:
            http_status = 503
            body_text = "Service Unavailable"
            latency_ms = 35.0
    else:
        try:
            with httpx.Client(timeout=6.0, follow_redirects=True) as client:
                resp = client.get(url)
                http_status = resp.status_code
                body_text = resp.text[:4000]
        except Exception as exc:
            fetch_error = str(exc)
        latency_ms = round((time.perf_counter() - start) * 1000.0, 2)

    content_sha256 = hashlib.sha256(body_text.encode("utf-8")).hexdigest()
    keyword_matched = True if not expected_keyword else (expected_keyword in body_text)

    if fetch_error or http_status >= 400 or http_status == 0:
        status = "DOWN"
        severity = "CRITICAL"
        summary = f"Endpoint '{monitor['name']}' unreachable or returned HTTP {http_status} ({fetch_error or 'server error'})."
    elif not keyword_matched:
        status = "DEFACEMENT_DETECTED"
        severity = "CRITICAL"
        summary = f"Content integrity violation on '{monitor['name']}': HTTP {http_status} returned, but expected keyword '{expected_keyword}' is missing."
    elif latency_ms > max_latency_ms:
        status = "LATENCY_SLA_BREACH"
        severity = "WARNING"
        summary = f"Latency SLA breach on '{monitor['name']}': {round(latency_ms)} ms exceeded {max_latency_ms} ms threshold."
    else:
        status = "HEALTHY"
        severity = "INFO"
        summary = f"Endpoint '{monitor['name']}' passed HTTP {http_status}, latency ({round(latency_ms)} ms), and content integrity checks."

    now = datetime.now(timezone.utc).isoformat()
    probe_record = {
        "checked_at": now,
        "status": status,
        "http_status": http_status,
        "latency_ms": latency_ms,
        "keyword_matched": keyword_matched,
        "content_sha256": content_sha256,
        "summary": summary,
    }

    monitor["last_status"] = status
    monitor["last_http_status"] = http_status
    monitor["last_latency_ms"] = latency_ms
    monitor["last_content_sha256"] = content_sha256
    monitor["last_checked_at"] = now
    monitor["total_checks"] = int(monitor.get("total_checks", 0)) + 1
    if status == "HEALTHY":
        monitor["healthy_checks"] = int(monitor.get("healthy_checks", 0)) + 1
    _put_doc(monitor["monitor_id"], monitor)

    incident = None
    if status != "HEALTHY":
        inc_id = f"inc-{uuid.uuid4().hex[:8]}"
        incident = {
            "doc_type": "incident_alert",
            "incident_id": inc_id,
            "monitor_id": monitor["monitor_id"],
            "monitor_name": monitor["name"],
            "url": url,
            "incident_type": status,
            "severity": severity,
            "http_status": http_status,
            "latency_ms": latency_ms,
            "summary": summary,
            "created_at": now,
        }
        incident["webhook_dispatched"] = _dispatch_alert_webhook(incident)
        _put_doc(inc_id, incident)
        logger.warning(json.dumps({"event": "uptime_incident_triggered", "incident_id": inc_id, "type": status}))

    return {"monitor": monitor, "probe": probe_record, "incident": incident}


@app.get("/")
def root(request: Request) -> Dict[str, Any]:
    base = str(request.base_url).rstrip("/")
    return {
        "service": "Website Uptime, Latency & Content Integrity Monitor",
        "cloud": CLOUD_PROVIDER,
        "endpoints": {
            "ui": f"{base}/ui",
            "health": f"{base}/health",
            "docs": f"{base}/docs",
            "status": f"GET {base}/status",
            "create_monitor": f"POST {base}/monitors",
            "run_sweep": f"POST {base}/sweeps/run",
            "demo_target": f"GET {base}/demo/target",
        },
    }


@app.get("/ui", response_class=HTMLResponse)
def minimal_ui() -> HTMLResponse:
    return HTMLResponse(content=MINIMAL_UI_HTML, status_code=200)


@app.get("/health")
def health() -> Dict[str, str]:
    backends = {
        "gcp": ("Cloud Firestore Native", "Cloud Workflows + Monitoring"),
        "azure": ("Azure Cosmos DB Serverless", "Azure Logic Apps + Monitor"),
        "local": ("In-Memory Synthetic Store", "Local Sweep Scheduler"),
    }
    store_name, auto_name = backends.get(CLOUD_PROVIDER, ("Unknown", "Unknown"))
    return {
        "status": "healthy",
        "service": "website-uptime-content-monitor",
        "cloud": CLOUD_PROVIDER,
        "storage_backend": store_name,
        "automation_backend": auto_name,
    }


@app.get("/demo/target")
def demo_target_endpoint() -> JSONResponse:
    if _demo_target_mode == "slow":
        time.sleep(0.55)
        return JSONResponse(
            status_code=200,
            content={"status": "degraded_latency", "banner": "STOREFRONT_OPERATIONAL | High Backend Load"},
        )
    if _demo_target_mode == "defaced":
        return JSONResponse(
            status_code=200,
            content={"status": "compromised", "banner": "UNAUTHORIZED_CONTENT_DEFACEMENT_ACTIVE"},
        )
    if _demo_target_mode == "down":
        return JSONResponse(
            status_code=503,
            content={"status": "unavailable", "error": "Upstream database connection pool exhausted"},
        )
    return JSONResponse(
        status_code=200,
        content={"status": "ok", "banner": "STOREFRONT_OPERATIONAL | Checkout & Payment Gateway Ready"},
    )


@app.post("/demo/target/mode")
def set_demo_target_mode(payload: DemoTargetModeRequest) -> Dict[str, str]:
    global _demo_target_mode
    _demo_target_mode = payload.mode
    return {"mode": _demo_target_mode}


@app.post("/monitors", status_code=201)
def register_and_probe_monitor(payload: MonitorCreateRequest) -> Dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    mon_id = f"mon-{hashlib.sha1(f'{payload.name}:{payload.url}'.encode()).hexdigest()[:10]}"
    existing = _get_doc(mon_id)

    monitor_doc: Dict[str, Any] = {
        "doc_type": "monitor_target",
        "monitor_id": mon_id,
        "cloud": CLOUD_PROVIDER,
        "name": payload.name.strip(),
        "url": payload.url.strip(),
        "expected_keyword": payload.expected_keyword.strip(),
        "max_latency_ms": payload.max_latency_ms,
        "total_checks": int(existing.get("total_checks", 0)) if existing else 0,
        "healthy_checks": int(existing.get("healthy_checks", 0)) if existing else 0,
        "created_at": existing.get("created_at", now) if existing else now,
    }
    return _evaluate_probe(monitor_doc)


@app.post("/monitors/{monitor_id}/check")
def check_single_monitor(monitor_id: str) -> Dict[str, Any]:
    monitor = _get_doc(monitor_id)
    if not monitor or monitor.get("doc_type") != "monitor_target":
        raise HTTPException(status_code=404, detail=f"Monitor '{monitor_id}' not found")
    return _evaluate_probe(monitor)


@app.post("/sweeps/run")
def run_synthetic_sweep() -> Dict[str, Any]:
    monitors = _list_docs("monitor_target")
    results = []
    incidents_triggered = 0
    for mon in monitors:
        outcome = _evaluate_probe(mon)
        results.append(outcome["probe"])
        if outcome["incident"] is not None:
            incidents_triggered += 1
    return {
        "checked_count": len(monitors),
        "incidents_triggered": incidents_triggered,
        "results": results,
    }


@app.get("/status")
def get_monitoring_status() -> Dict[str, Any]:
    monitors = _list_docs("monitor_target")
    incidents = _list_docs("incident_alert")
    incidents.sort(key=lambda x: x.get("created_at", ""), reverse=True)

    total_checks = sum(int(m.get("total_checks", 0)) for m in monitors)
    healthy_checks = sum(int(m.get("healthy_checks", 0)) for m in monitors)
    sla_pct = round((healthy_checks / total_checks) * 100.0, 2) if total_checks > 0 else 100.0

    latencies = [float(m.get("last_latency_ms", 0.0)) for m in monitors if m.get("last_latency_ms") is not None]
    avg_latency = round(sum(latencies) / len(latencies), 2) if latencies else 0.0

    return {
        "cloud": CLOUD_PROVIDER,
        "total_monitors": len(monitors),
        "availability_sla_pct": sla_pct,
        "avg_latency_ms": avg_latency,
        "incident_count": len(incidents),
        "monitors": monitors,
        "incidents": incidents[:15],
    }


@app.post("/demo/reset")
def reset_demo_ledger() -> Dict[str, Any]:
    global _demo_target_mode
    _demo_target_mode = "healthy"
    deleted = _delete_all_demo_docs()
    return {"status": "reset_complete", "deleted_items": deleted}
