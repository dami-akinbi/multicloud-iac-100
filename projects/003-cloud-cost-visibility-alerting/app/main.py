import json
import logging
import os
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger("cost-visibility-engine")

CLOUD_PROVIDER = os.getenv("CLOUD_PROVIDER", "local").lower()
GCP_PROJECT_ID = os.getenv("GCP_PROJECT_ID", "damis-project-01")
FIRESTORE_DATABASE = os.getenv("FIRESTORE_DATABASE", "(default)")
BIGQUERY_DATASET = os.getenv("BIGQUERY_DATASET", "finops_analytics_003")
BIGQUERY_TABLE = os.getenv("BIGQUERY_TABLE", "cost_records")

AZURE_COSMOS_ENDPOINT = os.getenv("AZURE_COSMOS_ENDPOINT", "")
AZURE_COSMOS_DATABASE = os.getenv("AZURE_COSMOS_DATABASE", "costdb")
AZURE_COSMOS_CONTAINER = os.getenv("AZURE_COSMOS_CONTAINER", "finops_items")

# Optional downstream Logic App / Cloud Workflow HTTP webhook URL for email/SMS dispatch
ALERT_WEBHOOK_URL = os.getenv("ALERT_WEBHOOK_URL", "")
THRESHOLDS_USD = [50.0, 100.0, 200.0]

SERVICE_TO_BUSINESS_CATEGORY: Dict[str, str] = {
    "virtual machines": "Servers & Compute",
    "compute engine": "Servers & Compute",
    "container apps": "Servers & Compute",
    "cloud run": "Servers & Compute",
    "app service": "Servers & Compute",
    "azure sql": "Customer Databases & Analytics",
    "cosmos db": "Customer Databases & Analytics",
    "cloud firestore": "Customer Databases & Analytics",
    "cloud sql": "Customer Databases & Analytics",
    "bigquery": "Customer Databases & Analytics",
    "blob storage": "File Storage & Backups",
    "cloud storage": "File Storage & Backups",
    "azure backup": "File Storage & Backups",
    "virtual network": "Networking & Security",
    "load balancer": "Networking & Security",
    "cloud nat": "Networking & Security",
}

app = FastAPI(
    title="Cloud Cost Visibility & Alerting Dashboard",
    description="Translates technical cloud resource spend into non-technical business categories, enforces $50/$100/$200 budget threshold alerts, and generates weekly cost delta reports across GCP and Azure.",
    version="1.0.0",
)

_memory_store: Dict[str, Dict[str, Any]] = {}
_firestore_client = None
_bigquery_client = None
_cosmos_container = None

MINIMAL_UI_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Cloud Cost Visibility & Alerting Dashboard</title>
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
    .container { width: 100%; max-width: 900px; }
    .card { background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 1.6rem; box-shadow: 0 12px 30px rgba(0,0,0,0.35); margin-bottom: 1.25rem; }
    .badge { display: inline-block; font-size: 0.78rem; font-weight: 600; padding: 0.3rem 0.7rem; border-radius: 999px; background: rgba(56,189,248,0.15); color: var(--accent); border: 1px solid rgba(56,189,248,0.35); margin-bottom: 0.85rem; }
    h1 { margin: 0 0 0.35rem; font-size: 1.45rem; }
    h2 { margin: 0 0 0.75rem; font-size: 1.05rem; }
    p.sub { margin: 0 0 1.25rem; color: var(--muted); font-size: 0.92rem; line-height: 1.45; }
    .kpi-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 0.85rem; margin-bottom: 1.25rem; }
    @media (max-width: 720px) { .kpi-grid { grid-template-columns: repeat(2, 1fr); } }
    .kpi { background: #0f172a; border: 1px solid var(--border); border-radius: 10px; padding: 0.95rem; }
    .kpi-label { font-size: 0.76rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }
    .kpi-val { font-size: 1.35rem; font-weight: 700; margin-top: 0.25rem; }
    .form-grid { display: grid; grid-template-columns: 2fr 1fr 1fr; gap: 0.85rem; }
    @media (max-width: 680px) { .form-grid { grid-template-columns: 1fr; } }
    label { display: block; font-size: 0.82rem; font-weight: 600; margin-bottom: 0.3rem; color: #cbd5e1; }
    select, input { width: 100%; padding: 0.65rem 0.8rem; border-radius: 8px; border: 1px solid var(--border); background: #0f172a; color: var(--text); font-size: 0.9rem; margin-bottom: 0.9rem; }
    .btn-row { display: flex; gap: 0.7rem; flex-wrap: wrap; }
    button { cursor: pointer; border: none; border-radius: 8px; padding: 0.68rem 1rem; font-weight: 600; font-size: 0.86rem; transition: 0.15s ease; }
    .btn-primary { background: var(--accent); color: #0f172a; }
    .btn-primary:hover { background: var(--accent-hover); }
    .btn-warn { background: rgba(245,158,11,0.2); color: #fcd34d; border: 1px solid rgba(245,158,11,0.45); }
    .btn-warn:hover { background: rgba(245,158,11,0.32); }
    .btn-secondary { background: #334155; color: var(--text); }
    .btn-secondary:hover { background: #475569; }
    .bar-row { margin-bottom: 0.75rem; }
    .bar-head { display: flex; justify-content: space-between; font-size: 0.86rem; margin-bottom: 0.28rem; }
    .bar-track { width: 100%; height: 10px; background: #0f172a; border-radius: 999px; overflow: hidden; border: 1px solid var(--border); }
    .bar-fill { height: 100%; background: var(--accent); border-radius: 999px; transition: width 0.3s ease; }
    .alert-item { background: #0f172a; border-left: 4px solid var(--error); border-top: 1px solid var(--border); border-right: 1px solid var(--border); border-bottom: 1px solid var(--border); border-radius: 8px; padding: 0.85rem; margin-bottom: 0.65rem; }
    .banner { margin-top: 0.9rem; padding: 0.75rem 1rem; border-radius: 8px; background: #0f172a; border: 1px solid var(--border); font-size: 0.86rem; display: none; }
    pre { background: #020617; padding: 0.7rem; border-radius: 8px; overflow-x: auto; font-size: 0.76rem; color: #cbd5e1; margin: 0.5rem 0 0; }
    .footer { display: flex; justify-content: space-between; font-size: 0.8rem; color: var(--muted); flex-wrap: wrap; gap: 0.5rem; margin-top: 1rem; }
    .footer a { color: var(--accent); text-decoration: none; }
  </style>
</head>
<body>
  <div class="container">
    <div class="card">
      <div class="badge" id="cloud-badge">Detecting active cloud FinOps backend...</div>
      <h1>Cloud Cost Visibility &amp; Alerting Dashboard</h1>
      <p class="sub">Translates raw cloud compute &amp; storage metrics into non-technical business categories and dispatches automated alerts at <strong>$50</strong>, <strong>$100</strong>, and <strong>$200</strong> thresholds before monthly budgets spiral out of control.</p>

      <div class="kpi-grid">
        <div class="kpi">
          <div class="kpi-label">Current Period Spend</div>
          <div class="kpi-val" id="kpi-spend">$0.00</div>
        </div>
        <div class="kpi">
          <div class="kpi-label">Threshold Status</div>
          <div class="kpi-val" id="kpi-status" style="color:#22c55e">Under $50</div>
        </div>
        <div class="kpi">
          <div class="kpi-label">Alerts Dispatched</div>
          <div class="kpi-val" id="kpi-alerts">0</div>
        </div>
        <div class="kpi">
          <div class="kpi-label">Weekly Trend Delta</div>
          <div class="kpi-val" id="kpi-delta">+0.0%</div>
        </div>
      </div>

      <div class="form-grid">
        <div>
          <label for="raw-service">Technical Cloud Service (Auto-Mapped)</label>
          <select id="raw-service">
            <option value="Virtual Machines">Virtual Machines -> Servers &amp; Compute</option>
            <option value="Compute Engine">Compute Engine -> Servers &amp; Compute</option>
            <option value="Azure SQL">Azure SQL -> Customer Databases &amp; Analytics</option>
            <option value="BigQuery">BigQuery -> Customer Databases &amp; Analytics</option>
            <option value="Blob Storage">Blob Storage -> File Storage &amp; Backups</option>
            <option value="Cloud Storage">Cloud Storage -> File Storage &amp; Backups</option>
            <option value="Load Balancer">Load Balancer -> Networking &amp; Security</option>
          </select>
        </div>
        <div>
          <label for="amount-usd">Spend Amount (USD)</label>
          <input id="amount-usd" type="number" step="0.01" min="1" value="35.00" />
        </div>
        <div>
          <label for="cost-center">Business Tag (cost_center)</label>
          <select id="cost-center">
            <option value="Core-Operations">Core-Operations</option>
            <option value="Customer-Portal">Customer-Portal</option>
            <option value="Analytics-BI">Analytics-BI</option>
          </select>
        </div>
      </div>

      <div class="btn-row">
        <button type="button" class="btn-primary" id="ingest-btn">Record Resource Usage</button>
        <button type="button" class="btn-warn" id="spike-btn">Simulate Runaway VM Spike (+$120)</button>
        <button type="button" class="btn-secondary" id="weekly-btn">Run Weekly Delta Report</button>
        <button type="button" class="btn-secondary" id="reset-btn">Reset Demo Ledger</button>
      </div>

      <div class="banner" id="banner"></div>
    </div>

    <div class="card">
      <h2>Executive Spend Breakdown by Business Category</h2>
      <div id="category-bars"><p class="sub" style="margin:0">Loading cost breakdown...</p></div>
    </div>

    <div class="card">
      <h2>Dispatched Budget Threshold Alerts &amp; Weekly Delta Summary</h2>
      <div id="alerts-feed"><p class="sub" style="margin:0">No budget threshold alerts triggered yet ($50 / $100 / $200).</p></div>
      <div id="weekly-box" style="display:none; margin-top:1rem;">
        <strong>Latest Weekly Comparison Delta Report</strong>
        <pre id="weekly-json"></pre>
      </div>
      <div class="footer">
        <span>Project 003 • <code>multicloud-iac-100</code></span>
        <span><a href="/docs" target="_blank">Swagger API Docs</a> • <a href="/health" target="_blank">Health JSON</a></span>
      </div>
    </div>
  </div>

  <script>
    function showBanner(msg, color) {
      const b = document.getElementById("banner");
      b.style.display = "block";
      b.style.borderColor = color || "#38bdf8";
      b.textContent = msg;
    }

    async function loadHealth() {
      try {
        const res = await fetch("/health");
        const data = await res.json();
        document.getElementById("cloud-badge").textContent =
          `${data.cloud.toUpperCase()} •${data.store_backend} + ${data.automation_backend}`; } catch { document.getElementById("cloud-badge").textContent = "Multi-Cloud FinOps Engine"; } }  async function loadDashboard() { const res = await fetch("/dashboard"); const data = await res.json();  document.getElementById("kpi-spend").textContent = `$${data.total_spend_usd.toFixed(2)}`;
      document.getElementById("kpi-alerts").textContent = data.alerts.length;

      const statusEl = document.getElementById("kpi-status");
      if (data.total_spend_usd >= 200) {
        statusEl.textContent = "CRITICAL (>= $200)";
        statusEl.style.color = "#ef4444";
      } else if (data.total_spend_usd >= 100) {
        statusEl.textContent = "BREACH (>= $100)";
        statusEl.style.color = "#f97316";
      } else if (data.total_spend_usd >= 50) {
        statusEl.textContent = "WARNING (>= $50)";
        statusEl.style.color = "#f59e0b";
      } else {
        statusEl.textContent = "Healthy (< $50)";
        statusEl.style.color = "#22c55e";
      }

      if (data.latest_weekly_report) {
        const d = data.latest_weekly_report.total_delta_pct;
        document.getElementById("kpi-delta").textContent = `${d >= 0 ? "+" : ""}${d.toFixed(1)}%`;
        document.getElementById("weekly-box").style.display = "block";
        document.getElementById("weekly-json").textContent = JSON.stringify(data.latest_weekly_report, null, 2);
      } else {
        document.getElementById("kpi-delta").textContent = "+0.0%";
        document.getElementById("weekly-box").style.display = "none";
      }

      const barsEl = document.getElementById("category-bars");
      const cats = data.by_business_category || {};
      const entries = Object.entries(cats);
      if (entries.length === 0) {
        barsEl.innerHTML = `<p class="sub" style="margin:0">No usage recorded yet. Click <strong>Record Resource Usage</strong> above.</p>`;
      } else {
        const total = Math.max(data.total_spend_usd, 1);
        barsEl.innerHTML = entries.map(([cat, amt]) => {
          const pct = Math.min(100, Math.round((amt / total) * 100));
          return `
            <div class="bar-row">
              <div class="bar-head">
                <strong>${cat}</strong> <span>$${amt.toFixed(2)} (${pct}%)</span>
              </div>
              <div class="bar-track"><div class="bar-fill" style="width:${pct}%"></div></div>
            </div>
          `;
        }).join("");
      }

      const alertsEl = document.getElementById("alerts-feed");
      if (!data.alerts || data.alerts.length === 0) {
        alertsEl.innerHTML = `<p class="sub" style="margin:0">No budget threshold alerts triggered yet ($50 / $100 / $200).</p>`;
      } else {
        alertsEl.innerHTML = data.alerts.map(a => `
          <div class="alert-item">
            <strong>[${a.severity}] Budget Threshold $${a.threshold_usd.toFixed(0)} Crossed</strong> • Total Spend: $${a.cumulative_spend_usd.toFixed(2)}
            <div class="sub" style="margin:0.35rem 0 0">${a.executive_summary}</div> </div> `).join(""); } }  async function ingestUsage(service, amount, costCenter) { const res = await fetch("/costs/ingest", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ raw_service: service, amount_usd: amount, tags: { cost_center: costCenter, environment: "production" } }) }); const data = await res.json(); if (data.newly_triggered_alerts && data.newly_triggered_alerts.length > 0) { const thresholds = data.newly_triggered_alerts.map(x => `$${x.threshold_usd}`).join(", ");
        showBanner(`ALERT DISPATCHED: Crossed ${thresholds} threshold! Mapped '${service}' -> '${data.record.business_category}'.`, "#ef4444"); } else { showBanner(`Recorded $${amount.toFixed(2)} under '${data.record.business_category}' (raw:${service}).`, "#22c55e");
      }
      await loadDashboard();
    }

    document.getElementById("ingest-btn").addEventListener("click", async () => {
      const svc = document.getElementById("raw-service").value;
      const amt = parseFloat(document.getElementById("amount-usd").value || "25");
      const cc = document.getElementById("cost-center").value;
      await ingestUsage(svc, amt, cc);
    });

    document.getElementById("spike-btn").addEventListener("click", async () => {
      await ingestUsage("Virtual Machines", 120.00, "Core-Operations");
    });

    document.getElementById("weekly-btn").addEventListener("click", async () => {
      const res = await fetch("/reports/weekly-delta", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ prior_week_baseline_usd: 42.00 })
      });
      const data = await res.json();
      showBanner(`Weekly Delta Report generated: ${data.headline}`, "#38bdf8");
      await loadDashboard();
    });

    document.getElementById("reset-btn").addEventListener("click", async () => {
      await fetch("/demo/reset", { method: "POST" });
      showBanner("Demo cost ledger reset to $0.00.", "#94a3b8");
      await loadDashboard();
    });

    loadHealth();
    loadDashboard();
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


def get_bigquery_client():
    global _bigquery_client
    if _bigquery_client is None:
        from google.cloud import bigquery
        _bigquery_client = bigquery.Client(project=GCP_PROJECT_ID)
    return _bigquery_client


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


def map_service_to_business_category(raw_service: str, tags: Dict[str, str]) -> str:
    explicit_category = tags.get("business_category")
    if explicit_category:
        return explicit_category.strip()
    normalized = raw_service.strip().lower()
    for key, category in SERVICE_TO_BUSINESS_CATEGORY.items():
        if key in normalized:
            return category
    return "Shared Platform & Other"


def _put_doc(doc_id: str, payload: Dict[str, Any]) -> None:
    try:
        if CLOUD_PROVIDER == "gcp":
            get_firestore_client().collection("finops_state").document(doc_id).set(payload)
            return
        if CLOUD_PROVIDER == "azure":
            cosmos_doc = {**payload, "id": doc_id}
            get_cosmos_container().upsert_item(body=cosmos_doc)
            return
        _memory_store[doc_id] = payload
    except Exception as exc:
        logger.exception("Failed persisting doc_id=%s on cloud=%s", doc_id, CLOUD_PROVIDER)
        raise HTTPException(status_code=502, detail=f"Storage write error ({CLOUD_PROVIDER}): {exc}")


def _list_docs(doc_type: str) -> List[Dict[str, Any]]:
    try:
        if CLOUD_PROVIDER == "gcp":
            docs = get_firestore_client().collection("finops_state").where("doc_type", "==", doc_type).stream()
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
        logger.exception("Failed listing doc_type=%s on cloud=%s", doc_type, CLOUD_PROVIDER)
        raise HTTPException(status_code=502, detail=f"Storage read error ({CLOUD_PROVIDER}): {exc}")


def _delete_all_demo_docs() -> int:
    deleted = 0
    try:
        if CLOUD_PROVIDER == "gcp":
            for doc in get_firestore_client().collection("finops_state").stream():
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
        raise HTTPException(status_code=502, detail=f"Storage reset error ({CLOUD_PROVIDER}): {exc}")


class CostIngestRequest(BaseModel):
    raw_service: str = Field(..., min_length=2, max_length=80)
    amount_usd: float = Field(..., gt=0)
    resource_name: str = Field(default="prod-workload-01", max_length=80)
    tags: Dict[str, str] = Field(default_factory=lambda: {"cost_center": "Core-Operations", "environment": "production"})


class WeeklyDeltaRequest(BaseModel):
    prior_week_baseline_usd: float = Field(default=42.0, gt=0)


def _dispatch_alert_webhook(alert_payload: Dict[str, Any]) -> bool:
    if not ALERT_WEBHOOK_URL:
        return False
    try:
        with httpx.Client(timeout=5.0) as client:
            resp = client.post(ALERT_WEBHOOK_URL, json=alert_payload)
            return resp.status_code < 300
    except Exception as exc:
        logger.warning("Outbound Logic App / Workflow webhook failed: %s", exc)
        return False


@app.get("/")
def root(request: Request) -> Dict[str, Any]:
    base = str(request.base_url).rstrip("/")
    return {
        "service": "Cloud Cost Visibility & Alerting Dashboard",
        "cloud": CLOUD_PROVIDER,
        "thresholds_usd": THRESHOLDS_USD,
        "endpoints": {
            "ui": f"{base}/ui",
            "health": f"{base}/health",
            "docs": f"{base}/docs",
            "dashboard": f"GET {base}/dashboard",
            "ingest_cost": f"POST {base}/costs/ingest",
            "weekly_delta": f"POST {base}/reports/weekly-delta",
        },
    }


@app.get("/ui", response_class=HTMLResponse)
def minimal_ui() -> HTMLResponse:
    return HTMLResponse(content=MINIMAL_UI_HTML, status_code=200)


@app.get("/health")
def health() -> Dict[str, str]:
    backends = {
        "gcp": ("Cloud Firestore + BigQuery", "Cloud Workflows + Monitoring Alerts"),
        "azure": ("Azure Cosmos DB + Log Analytics", "Azure Logic Apps + Monitor Action Group"),
        "local": ("In-Memory FinOps Ledger", "Local Threshold Evaluator"),
    }
    store_name, auto_name = backends.get(CLOUD_PROVIDER, ("Unknown", "Unknown"))
    return {
        "status": "healthy",
        "service": "cloud-cost-visibility-alerting",
        "cloud": CLOUD_PROVIDER,
        "store_backend": store_name,
        "automation_backend": auto_name,
    }


@app.post("/costs/ingest", status_code=201)
def ingest_cost_record(payload: CostIngestRequest) -> Dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    business_category = map_service_to_business_category(payload.raw_service, payload.tags)
    record_id = f"cost-{uuid.uuid4().hex[:10]}"

    record: Dict[str, Any] = {
        "doc_type": "cost_record",
        "record_id": record_id,
        "cloud": CLOUD_PROVIDER,
        "raw_service": payload.raw_service,
        "business_category": business_category,
        "resource_name": payload.resource_name,
        "amount_usd": round(payload.amount_usd, 2),
        "tags": payload.tags,
        "recorded_at": now,
    }
    _put_doc(record_id, record)

    if CLOUD_PROVIDER == "gcp":
        try:
            table_ref = f"{GCP_PROJECT_ID}.{BIGQUERY_DATASET}.{BIGQUERY_TABLE}"
            bq_row = {
                "record_id": record_id,
                "raw_service": payload.raw_service,
                "business_category": business_category,
                "amount_usd": round(payload.amount_usd, 2),
                "cost_center": payload.tags.get("cost_center", "untagged"),
                "recorded_at": now,
            }
            get_bigquery_client().insert_rows_json(table_ref, [bq_row])
        except Exception as exc:
            logger.warning("BigQuery cost stream skipped: %s", exc)

    all_costs = _list_docs("cost_record")
    cumulative_spend = round(sum(float(c.get("amount_usd", 0)) for c in all_costs), 2)

    existing_alerts = _list_docs("budget_alert")
    already_triggered = {float(a.get("threshold_usd", 0)) for a in existing_alerts}

    newly_triggered: List[Dict[str, Any]] = []
    for threshold in THRESHOLDS_USD:
        if cumulative_spend >= threshold and threshold not in already_triggered:
            severity = "CRITICAL" if threshold >= 200 else ("HIGH" if threshold >= 100 else "WARNING")
            alert_id = f"alert-{int(threshold)}-{uuid.uuid4().hex[:6]}"
            summary = (
                f"Cloud spend reached ${cumulative_spend:.2f}, breaching the ${threshold:.0f} budget guardrail. "
                f"Latest driver: {business_category} ({payload.raw_service} +${payload.amount_usd:.2f})."
            )
            html_email = (
                f"<h3>[{severity}] Cloud Budget Alert (${threshold:.0f} Threshold)</h3>"
                f"<p>{summary}</p>"
                f"<p><strong>Cost Center:</strong> {payload.tags.get('cost_center', 'Core-Operations')}</p>"
            )
            alert_doc: Dict[str, Any] = {
                "doc_type": "budget_alert",
                "alert_id": alert_id,
                "cloud": CLOUD_PROVIDER,
                "threshold_usd": threshold,
                "severity": severity,
                "cumulative_spend_usd": cumulative_spend,
                "trigger_category": business_category,
                "executive_summary": summary,
                "html_email_body": html_email,
                "triggered_at": now,
            }
            alert_doc["webhook_dispatched"] = _dispatch_alert_webhook(alert_doc)
            _put_doc(alert_id, alert_doc)
            newly_triggered.append(alert_doc)
            logger.warning(json.dumps({"event": "budget_threshold_breached", **alert_doc}))

    return {
        "record": record,
        "cumulative_spend_usd": cumulative_spend,
        "newly_triggered_alerts": newly_triggered,
    }


@app.post("/reports/weekly-delta")
def generate_weekly_delta_report(payload: WeeklyDeltaRequest) -> Dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    costs = _list_docs("cost_record")
    current_week_usd = round(sum(float(c.get("amount_usd", 0)) for c in costs), 2)
    prior_week_usd = round(payload.prior_week_baseline_usd, 2)

    delta_usd = round(current_week_usd - prior_week_usd, 2)
    delta_pct = round(((current_week_usd - prior_week_usd) / prior_week_usd) * 100.0, 1)
    projected_monthly_usd = round(current_week_usd * 4.3, 2)

    by_category: Dict[str, float] = {}
    for c in costs:
        cat = c.get("business_category", "Shared Platform & Other")
        by_category[cat] = round(by_category.get(cat, 0.0) + float(c.get("amount_usd", 0)), 2)

    top_driver = max(by_category.items(), key=lambda kv: kv[1])[0] if by_category else "None"
    headline = (
        f"7-Day Spend: ${current_week_usd:.2f} vs ${prior_week_usd:.2f} prior week "
        f"({delta_pct:+.1f}%). Top cost driver: {top_driver}. Projected monthly run-rate: ${projected_monthly_usd:.2f}."
    )

    report_doc: Dict[str, Any] = {
        "doc_type": "weekly_report",
        "report_id": f"weekly-{uuid.uuid4().hex[:8]}",
        "cloud": CLOUD_PROVIDER,
        "generated_at": now,
        "current_week_usd": current_week_usd,
        "prior_week_usd": prior_week_usd,
        "total_delta_usd": delta_usd,
        "total_delta_pct": delta_pct,
        "projected_monthly_usd": projected_monthly_usd,
        "top_business_driver": top_driver,
        "by_business_category": by_category,
        "headline": headline,
    }
    _put_doc("latest_weekly_report", report_doc)
    return report_doc


@app.get("/dashboard")
def get_dashboard_summary() -> Dict[str, Any]:
    costs = _list_docs("cost_record")
    alerts = _list_docs("budget_alert")
    reports = _list_docs("weekly_report")

    total_spend = round(sum(float(c.get("amount_usd", 0)) for c in costs), 2)
    by_category: Dict[str, float] = {}
    for c in costs:
        cat = c.get("business_category", "Shared Platform & Other")
        by_category[cat] = round(by_category.get(cat, 0.0) + float(c.get("amount_usd", 0)), 2)

    alerts.sort(key=lambda a: float(a.get("threshold_usd", 0)))
    latest_report = reports[0] if reports else None

    return {
        "cloud": CLOUD_PROVIDER,
        "total_spend_usd": total_spend,
        "thresholds_usd": THRESHOLDS_USD,
        "by_business_category": by_category,
        "alerts": alerts,
        "latest_weekly_report": latest_report,
        "recent_records": costs[-10:],
    }


@app.post("/demo/reset")
def reset_demo_state() -> Dict[str, Any]:
    count = _delete_all_demo_docs()
    return {"status": "reset_complete", "deleted_items": count}
