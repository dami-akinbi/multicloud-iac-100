import json
import logging
import math
import os
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger("predictive-inventory-forecast")

CLOUD_PROVIDER = os.getenv("CLOUD_PROVIDER", "local").lower()
GCP_PROJECT_ID = os.getenv("GCP_PROJECT_ID", "damis-project-01")
GCP_REGION = os.getenv("GCP_REGION", "us-central1")
BIGQUERY_DATASET = os.getenv("BIGQUERY_DATASET", "inventory_forecast_007")
BIGQUERY_TABLE = os.getenv("BIGQUERY_TABLE", "sku_events")
VERTEX_GEMINI_MODEL = os.getenv("VERTEX_GEMINI_MODEL", "gemini-2.0-flash")
ENABLE_LIVE_LLM = os.getenv("ENABLE_LIVE_LLM", "false").lower() == "true"

AZURE_COSMOS_ENDPOINT = os.getenv("AZURE_COSMOS_ENDPOINT", "")
AZURE_COSMOS_DATABASE = os.getenv("AZURE_COSMOS_DATABASE", "inventorydb")
AZURE_COSMOS_CONTAINER = os.getenv("AZURE_COSMOS_CONTAINER", "sku_forecasts")
AZURE_OPENAI_ENDPOINT = os.getenv("AZURE_OPENAI_ENDPOINT", "")
AZURE_OPENAI_DEPLOYMENT = os.getenv("AZURE_OPENAI_DEPLOYMENT", "gpt-4o-mini")

REORDER_WEBHOOK_URL = os.getenv("REORDER_WEBHOOK_URL", "")

app = FastAPI(
    title="AI-Powered Predictive Inventory & Forecasting",
    description="Demand velocity forecasting, stockout risk scoring, optimal reorder quantity sizing, and automated procurement alerts across GCP and Azure.",
    version="1.0.0",
)

_memory_store: Dict[str, Dict[str, Any]] = {}
_bq_client = None
_cosmos_container = None

MINIMAL_UI_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>AI-Powered Predictive Inventory &amp; Forecasting</title>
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
    .container { width: 100%; max-width: 980px; }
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
    .form-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 0.85rem; }
    @media (max-width: 760px) { .form-grid { grid-template-columns: 1fr; } }
    label { display: block; font-size: 0.8rem; font-weight: 600; margin-bottom: 0.3rem; color: #cbd5e1; }
    input { width: 100%; padding: 0.62rem 0.78rem; border-radius: 8px; border: 1px solid var(--border); background: #0f172a; color: var(--text); font-size: 0.88rem; margin-bottom: 0.85rem; }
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
    .sku-item { background: #0f172a; border: 1px solid var(--border); border-radius: 10px; padding: 1rem; margin-bottom: 0.8rem; }
    .sku-head { display: flex; justify-content: space-between; align-items: center; gap: 0.5rem; flex-wrap: wrap; margin-bottom: 0.45rem; }
    .pill { font-size: 0.71rem; font-weight: 700; padding: 0.2rem 0.55rem; border-radius: 999px; text-transform: uppercase; margin-left: 0.35rem; }
    .pill-crit { background: rgba(239,68,68,0.22); color: #fca5a5; }
    .pill-warn { background: rgba(245,158,11,0.2); color: #fcd34d; }
    .pill-over { background: rgba(168,85,247,0.2); color: #d8b4fe; }
    .pill-ok { background: rgba(34,197,94,0.18); color: #86efac; }
    .pill-info { background: rgba(56,189,248,0.18); color: #7dd3fc; }
    .ai-box { background: #020617; border: 1px solid #1e293b; border-left: 3px solid var(--accent); padding: 0.7rem 0.85rem; border-radius: 8px; font-size: 0.82rem; color: #e2e8f0; margin-top: 0.55rem; white-space: pre-wrap; }
    .banner { margin-top: 0.85rem; padding: 0.75rem 1rem; border-radius: 8px; background: #0f172a; border: 1px solid var(--border); font-size: 0.86rem; display: none; }
    .footer { display: flex; justify-content: space-between; font-size: 0.8rem; color: var(--muted); flex-wrap: wrap; gap: 0.5rem; margin-top: 1rem; }
    .footer a { color: var(--accent); text-decoration: none; }
  </style>
</head>
<body>
  <div class="container">
    <div class="card">
      <div class="badge" id="cloud-badge">Detecting forecasting engine...</div>
      <h1>AI-Powered Predictive Inventory &amp; Forecasting</h1>
      <p class="sub">Forecasts 7-day and 30-day SKU demand velocity from historical daily sales trends and seasonality multipliers, detects imminent stockouts vs. excess capital tie-up, sizes optimal purchase orders, and dispatches automated procurement alerts.</p>

      <div class="kpi-grid">
        <div class="kpi">
          <div class="kpi-label">Monitored SKUs</div>
          <div class="kpi-val" id="kpi-skus">0</div>
        </div>
        <div class="kpi">
          <div class="kpi-label">Stockout Risk SKUs</div>
          <div class="kpi-val" style="color:#ef4444" id="kpi-risk">0</div>
        </div>
        <div class="kpi">
          <div class="kpi-label">Recommended Reorder</div>
          <div class="kpi-val" style="color:#f59e0b" id="kpi-units">0 units</div>
        </div>
        <div class="kpi">
          <div class="kpi-label">Est. PO Capital</div>
          <div class="kpi-val" style="color:#22c55e" id="kpi-spend">$0.00</div>
        </div>
      </div>

      <div style="font-size:0.76rem; color:var(--muted); margin-bottom:0.4rem; font-weight:600;">1-CLICK SUPPLY-CHAIN SCENARIOS:</div>
      <div class="preset-row">
        <button type="button" class="btn-preset" id="preset-crit">1. CRITICAL Stockout: GPU Server Blade</button>
        <button type="button" class="btn-preset" id="preset-warn">2. REORDER Soon: Cold-Chain Sensor</button>
        <button type="button" class="btn-preset" id="preset-over">3. OVERSTOCK Risk: Legacy USB-C Dock</button>
        <button type="button" class="btn-preset" id="preset-opt">4. OPTIMAL Stock: Enterprise NVMe SSD</button>
      </div>

      <div class="form-grid">
        <div>
          <label for="sku-code">SKU Code</label>
          <input id="sku-code" type="text" value="SKU-GPU-900" />
        </div>
        <div>
          <label for="prod-name">Product Name</label>
          <input id="prod-name" type="text" value="AI Inference GPU Server Blade" />
        </div>
        <div>
          <label for="category">Warehouse Category</label>
          <input id="category" type="text" value="Compute-Hardware" />
        </div>
        <div>
          <label for="curr-stock">Current On-Hand Stock (Units)</label>
          <input id="curr-stock" type="number" value="18" />
        </div>
        <div>
          <label for="lead-time">Supplier Lead Time (Days)</label>
          <input id="lead-time" type="number" value="5" />
        </div>
        <div>
          <label for="unit-cost">Unit Cost (USD)</label>
          <input id="unit-cost" type="number" step="0.01" value="1250.00" />
        </div>
      </div>

      <div class="form-grid" style="grid-template-columns: 2fr 1fr;">
        <div>
          <label for="sales-hist">Last 7 Days Daily Unit Sales (Comma-Separated)</label>
          <input id="sales-hist" type="text" value="6, 7, 8, 9, 11, 13, 15" />
        </div>
        <div>
          <label for="seasonality">Seasonality Multiplier (e.g. 1.0 = Normal, 1.3 = Peak)</label>
          <input id="seasonality" type="number" step="0.05" value="1.15" />
        </div>
      </div>

      <div class="btn-row">
        <button type="button" class="btn-primary" id="forecast-btn">Run Demand Forecast &amp; Reorder Optimizer</button>
        <button type="button" class="btn-secondary" id="digest-btn">Dispatch Procurement Digest</button>
        <button type="button" class="btn-secondary" id="reset-btn">Reset Inventory Ledger</button>
      </div>

      <div class="banner" id="banner"></div>
    </div>

    <div class="card">
      <h2>SKU Demand Forecasts, Stockout Risk &amp; AI Procurement Recommendations</h2>
      <div id="sku-feed"><p class="sub" style="margin:0">Loading predictive inventory forecasts...</p></div>
      <div class="footer">
        <span>Project 007 &bull; <code>multicloud-iac-100</code></span>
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
          data.cloud.toUpperCase() + " \u2022 " + data.analytics_backend + " + " + data.ai_backend;
      } catch (err) {
        document.getElementById("cloud-badge").textContent = "AI-Powered Predictive Inventory & Forecasting";
      }
    }

    async function loadInventory() {
      try {
        var res = await fetch("/inventory");
        if (!res.ok) {
          throw new Error("Inventory request failed (" + res.status + ")");
        }
        var data = await res.json();

        document.getElementById("kpi-skus").textContent = data.total_skus;
        document.getElementById("kpi-risk").textContent = data.at_risk_count;
        document.getElementById("kpi-units").textContent = data.recommended_po_units + " units";
        document.getElementById("kpi-spend").textContent = "$" + Number(data.recommended_po_spend_usd).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

        var feed = document.getElementById("sku-feed");
        if (!data.skus || data.skus.length === 0) {
          feed.innerHTML = '<p class="sub" style="margin:0">No SKUs analyzed yet. Click a 1-click supply-chain scenario above or enter custom sales history.</p>';
          return;
        }

        var html = "";
        for (var i = 0; i < data.skus.length; i++) {
          var s = data.skus[i];
          var riskClass = s.stockout_risk === "CRITICAL_STOCKOUT" ? "pill-crit" : (s.stockout_risk === "REORDER_SOON" ? "pill-warn" : (s.stockout_risk === "OVERSTOCK_CAPITAL_RISK" ? "pill-over" : "pill-ok"));
          var poClass = s.po_status === "PO_APPROVED" ? "pill-ok" : "pill-info";
          var actionHtml = "";
          if (s.recommended_order_qty > 0 && s.po_status !== "PO_APPROVED") {
            actionHtml = '<button type="button" class="btn-approve po-btn" data-sku="' + escapeHtml(s.sku_code) + '">Approve PO (+' + s.recommended_order_qty + ' units)</button>';
          }

          html += '<div class="sku-item">' +
            '<div class="sku-head">' +
              '<div>' +
                '<strong>' + escapeHtml(s.product_name) + '</strong> (<code>' + escapeHtml(s.sku_code) + '</code>)' +
                '<span class="pill ' + riskClass + '">' + escapeHtml(s.stockout_risk) + '</span>' +
                '<span class="pill ' + poClass + '">' + escapeHtml(s.po_status) + '</span>' +
              '</div>' +
              '<div>' + actionHtml + '</div>' +
            '</div>' +
            '<div class="sub" style="margin:0; font-size:0.82rem;">' +
              'On-Hand: <strong>' + s.current_stock + ' units</strong> &bull; Forecast Demand: <strong>' + s.forecasted_daily_demand + ' units/day</strong> (30d: ' + s.projected_30d_demand + ') &bull; Days of Supply: <strong>' + s.days_of_supply + 'd</strong> (Lead Time: ' + s.lead_time_days + 'd) &bull; Recommended PO: <strong>' + s.recommended_order_qty + ' units ($' + Number(s.estimated_po_cost_usd).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ')</strong>' +
            '</div>' +
            '<div class="ai-box"><strong>AI Supply-Chain Action Brief (' + escapeHtml(s.inference_source) + '):</strong>\n' + escapeHtml(s.ai_recommendation) + '</div>' +
          '</div>';
        }
        feed.innerHTML = html;

        var poBtns = feed.querySelectorAll(".po-btn");
        for (var j = 0; j < poBtns.length; j++) {
          poBtns[j].addEventListener("click", function () {
            approvePo(this.getAttribute("data-sku"));
          });
        }
      } catch (err) {
        showBanner("Failed to load inventory ledger: " + err.message, "#ef4444");
      }
    }

    async function approvePo(skuCode) {
      try {
        var res = await fetch("/skus/" + encodeURIComponent(skuCode) + "/approve-po", { method: "POST" });
        var data = await res.json();
        if (!res.ok) {
          throw new Error(data.detail || "PO approval failed");
        }
        showBanner("Purchase Order approved for " + data.sku.sku_code + " -> replenished +" + data.added_units + " units (New On-Hand: " + data.sku.current_stock + ").", "#22c55e");
        await loadInventory();
      } catch (err) {
        showBanner("PO approval error: " + err.message, "#ef4444");
      }
    }

    document.getElementById("forecast-btn").addEventListener("click", async function () {
      try {
        showBanner("Computing demand velocity, days-of-supply & reorder sizing...", "#38bdf8");
        var rawHist = document.getElementById("sales-hist").value.split(",");
        var salesArr = [];
        for (var i = 0; i < rawHist.length; i++) {
          var v = parseFloat(rawHist[i].trim());
          if (!isNaN(v) && v >= 0) {
            salesArr.push(v);
          }
        }
        var res = await fetch("/forecasts/analyze", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            sku_code: document.getElementById("sku-code").value,
            product_name: document.getElementById("prod-name").value,
            category: document.getElementById("category").value,
            current_stock: parseInt(document.getElementById("curr-stock").value, 10),
            daily_sales_history: salesArr,
            lead_time_days: parseInt(document.getElementById("lead-time").value, 10),
            unit_cost_usd: parseFloat(document.getElementById("unit-cost").value),
            seasonality_multiplier: parseFloat(document.getElementById("seasonality").value)
          })
        });
        var data = await res.json();
        if (!res.ok) {
          throw new Error(data.detail || "Forecast failed");
        }
        var risk = data.sku.stockout_risk;
        var color = risk === "CRITICAL_STOCKOUT" ? "#ef4444" : (risk === "REORDER_SOON" ? "#f59e0b" : "#22c55e");
        showBanner("Forecast complete -> " + data.sku.sku_code + ": " + risk + " (" + data.sku.days_of_supply + "d supply) | Recommended PO: " + data.sku.recommended_order_qty + " units.", color);
        await loadInventory();
      } catch (err) {
        showBanner("Forecast error: " + err.message, "#ef4444");
      }
    });

    document.getElementById("digest-btn").addEventListener("click", async function () {
      try {
        showBanner("Dispatching procurement & stockout digest...", "#38bdf8");
        var res = await fetch("/reports/procurement-digest", { method: "POST" });
        var data = await res.json();
        showBanner("Procurement Digest dispatched: " + data.headline, "#38bdf8");
      } catch (err) {
        showBanner("Digest error: " + err.message, "#ef4444");
      }
    });

    document.getElementById("reset-btn").addEventListener("click", async function () {
      await fetch("/demo/reset", { method: "POST" });
      showBanner("Inventory forecast ledger reset.", "#94a3b8");
      await loadInventory();
    });

    document.getElementById("preset-crit").addEventListener("click", function () {
      document.getElementById("sku-code").value = "SKU-GPU-900";
      document.getElementById("prod-name").value = "AI Inference GPU Server Blade";
      document.getElementById("category").value = "Compute-Hardware";
      document.getElementById("curr-stock").value = "18";
      document.getElementById("lead-time").value = "5";
      document.getElementById("unit-cost").value = "1250.00";
      document.getElementById("sales-hist").value = "6, 7, 8, 9, 11, 13, 15";
      document.getElementById("seasonality").value = "1.15";
    });

    document.getElementById("preset-warn").addEventListener("click", function () {
      document.getElementById("sku-code").value = "SKU-IOT-410";
      document.getElementById("prod-name").value = "Smart Cold-Chain Telemetry Sensor";
      document.getElementById("category").value = "IoT-Logistics";
      document.getElementById("curr-stock").value = "145";
      document.getElementById("lead-time").value = "7";
      document.getElementById("unit-cost").value = "45.00";
      document.getElementById("sales-hist").value = "11, 12, 13, 14, 15, 16, 17";
      document.getElementById("seasonality").value = "1.20";
    });

    document.getElementById("preset-over").addEventListener("click", function () {
      document.getElementById("sku-code").value = "SKU-DOCK-102";
      document.getElementById("prod-name").value = "Legacy USB-C Desk Dock";
      document.getElementById("category").value = "Peripherals";
      document.getElementById("curr-stock").value = "920";
      document.getElementById("lead-time").value = "4";
      document.getElementById("unit-cost").value = "38.00";
      document.getElementById("sales-hist").value = "14, 12, 11, 9, 8, 7, 6";
      document.getElementById("seasonality").value = "0.90";
    });

    document.getElementById("preset-opt").addEventListener("click", function () {
      document.getElementById("sku-code").value = "SKU-NVME-4TB";
      document.getElementById("prod-name").value = "Enterprise NVMe SSD 4TB";
      document.getElementById("category").value = "Storage-Media";
      document.getElementById("curr-stock").value = "310";
      document.getElementById("lead-time").value = "5";
      document.getElementById("unit-cost").value = "210.00";
      document.getElementById("sales-hist").value = "10, 11, 10, 11, 10, 11, 11";
      document.getElementById("seasonality").value = "1.00";
    });

    loadHealth();
    loadInventory();
  </script>
</body>
</html>
"""


def get_bq_client():
    global _bq_client
    if _bq_client is None:
        from google.cloud import bigquery
        _bq_client = bigquery.Client(project=GCP_PROJECT_ID)
    return _bq_client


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


def _bq_table_fqn() -> str:
    return f"`{GCP_PROJECT_ID}.{BIGQUERY_DATASET}.{BIGQUERY_TABLE}`"


def _put_sku_doc(sku_code: str, payload: Dict[str, Any]) -> None:
    try:
        if CLOUD_PROVIDER == "gcp":
            table_id = f"{GCP_PROJECT_ID}.{BIGQUERY_DATASET}.{BIGQUERY_TABLE}"
            row = {
                "event_id": f"evt-{int(time.time() * 1000)}",
                "sku_code": sku_code,
                "event_type": "SKU_FORECAST",
                "payload_json": json.dumps(payload),
                "event_ts": datetime.now(timezone.utc).isoformat(),
            }
            errors = get_bq_client().insert_rows_json(table_id, [row])
            if errors:
                raise RuntimeError(f"BigQuery insert errors: {errors}")
            return
        if CLOUD_PROVIDER == "azure":
            cosmos_doc = {**payload, "id": sku_code}
            get_cosmos_container().upsert_item(body=cosmos_doc)
            return
        _memory_store[sku_code] = payload
    except Exception as exc:
        logger.exception("Write error for sku_code=%s", sku_code)
        raise HTTPException(status_code=502, detail=f"Inventory write error ({CLOUD_PROVIDER}): {exc}")


def _list_sku_docs() -> List[Dict[str, Any]]:
    try:
        if CLOUD_PROVIDER == "gcp":
            query = f"SELECT sku_code, event_type, payload_json, event_ts FROM {_bq_table_fqn()} ORDER BY event_ts ASC"
            rows = get_bq_client().query(query).result()
            state: Dict[str, Dict[str, Any]] = {}
            for r in rows:
                if r.event_type == "RESET_ALL":
                    state.clear()
                elif r.event_type == "SKU_FORECAST" and r.payload_json:
                    state[r.sku_code] = json.loads(r.payload_json)
            return list(state.values())
        if CLOUD_PROVIDER == "azure":
            items = list(
                get_cosmos_container().query_items(
                    query="SELECT * FROM c WHERE c.doc_type = @dtype",
                    parameters=[{"name": "@dtype", "value": "sku_forecast"}],
                    enable_cross_partition_query=True,
                )
            )
            for item in items:
                for k in list(item.keys()):
                    if k.startswith("_"):
                        del item[k]
            return items
        return list(_memory_store.values())
    except Exception as exc:
        logger.exception("List error on cloud=%s", CLOUD_PROVIDER)
        raise HTTPException(status_code=502, detail=f"Inventory query error ({CLOUD_PROVIDER}): {exc}")


def _get_sku_doc(sku_code: str) -> Optional[Dict[str, Any]]:
    for item in _list_sku_docs():
        if item.get("sku_code") == sku_code:
            return item
    return None


def _reset_inventory() -> int:
    try:
        if CLOUD_PROVIDER == "gcp":
            existing = _list_sku_docs()
            table_id = f"{GCP_PROJECT_ID}.{BIGQUERY_DATASET}.{BIGQUERY_TABLE}"
            row = {
                "event_id": f"rst-{int(time.time() * 1000)}",
                "sku_code": "__RESET__",
                "event_type": "RESET_ALL",
                "payload_json": "{}",
                "event_ts": datetime.now(timezone.utc).isoformat(),
            }
            errors = get_bq_client().insert_rows_json(table_id, [row])
            if errors:
                raise RuntimeError(f"BigQuery reset marker error: {errors}")
            return len(existing)
        if CLOUD_PROVIDER == "azure":
            items = list(
                get_cosmos_container().query_items(
                    query="SELECT c.id FROM c",
                    enable_cross_partition_query=True,
                )
            )
            for item in items:
                get_cosmos_container().delete_item(item=item["id"], partition_key=item["id"])
            return len(items)
        count = len(_memory_store)
        _memory_store.clear()
        return count
    except Exception as exc:
        logger.exception("Reset error on cloud=%s", CLOUD_PROVIDER)
        raise HTTPException(status_code=502, detail=f"Inventory reset error ({CLOUD_PROVIDER}): {exc}")


class ForecastRequest(BaseModel):
    sku_code: str = Field(..., min_length=2, max_length=60)
    product_name: str = Field(..., min_length=2, max_length=140)
    category: str = Field(default="General-Inventory", max_length=80)
    current_stock: int = Field(..., ge=0)
    daily_sales_history: List[float] = Field(..., min_length=2, max_length=60)
    lead_time_days: int = Field(default=5, ge=1, le=90)
    unit_cost_usd: float = Field(default=50.0, gt=0)
    seasonality_multiplier: float = Field(default=1.0, gt=0.1, le=5.0)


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
                    return {"ai_recommendation": text.strip(), "inference_source": f"Vertex AI ({VERTEX_GEMINI_MODEL})"}
        elif CLOUD_PROVIDER == "azure" and AZURE_OPENAI_ENDPOINT:
            from azure.identity import DefaultAzureCredential

            token = DefaultAzureCredential().get_token("https://cognitiveservices.azure.com/.default").token
            url = f"{AZURE_OPENAI_ENDPOINT.rstrip('/')}/openai/deployments/{AZURE_OPENAI_DEPLOYMENT}/chat/completions?api-version=2024-06-01"
            with httpx.Client(timeout=8.0) as client:
                resp = client.post(
                    url,
                    headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                    json={"messages": [{"role": "user", "content": prompt_text}], "max_tokens": 200},
                )
                if resp.status_code == 200:
                    text = resp.json()["choices"][0]["message"]["content"]
                    return {"ai_recommendation": text.strip(), "inference_source": f"Azure OpenAI ({AZURE_OPENAI_DEPLOYMENT})"}
    except Exception as exc:
        logger.warning("Live LLM call fell back to deterministic supply-chain model: %s", exc)
    return None


def _compute_forecast_and_policy(payload: ForecastRequest) -> Tuple[float, float, float, float, str, int, float, str, str]:
    hist = payload.daily_sales_history
    n = len(hist)
    weights = [i + 1 for i in range(n)]
    wma = sum(h * w for h, w in zip(hist, weights)) / float(sum(weights))

    slope = (hist[-1] - hist[0]) / float(max(1, n - 1))
    projected_base = max(0.5, wma + (slope * 1.5))
    forecasted_daily = round(projected_base * payload.seasonality_multiplier, 2)
    projected_7d = round(forecasted_daily * 7.0, 1)
    projected_30d = round(forecasted_daily * 30.0, 1)

    days_of_supply = round(payload.current_stock / max(0.1, forecasted_daily), 1)
    safety_stock = math.ceil(forecasted_daily * max(2.0, payload.lead_time_days * 0.5))
    target_cycle_stock = math.ceil((forecasted_daily * (30 + payload.lead_time_days)) + safety_stock)

    if days_of_supply <= payload.lead_time_days:
        risk = "CRITICAL_STOCKOUT"
        order_qty = max(1, target_cycle_stock - payload.current_stock)
        default_advice = (
            f"URGENT EXPEDITE: {payload.product_name} ({payload.sku_code}) will deplete in {days_of_supply} days, "
            f"which is shorter than the {payload.lead_time_days}-day supplier lead time. "
            f"Issue an expedited PO for {order_qty} units immediately to restore 30-day cycle + safety stock."
        )
    elif days_of_supply <= payload.lead_time_days + 5:
        risk = "REORDER_SOON"
        order_qty = max(1, target_cycle_stock - payload.current_stock)
        default_advice = (
            f"SAFETY BUFFER BREACHED: {payload.product_name} has {days_of_supply} days of supply remaining against a "
            f"{payload.lead_time_days}-day lead time. Schedule a standard replenishment PO of {order_qty} units today."
        )
    elif days_of_supply > 60:
        risk = "OVERSTOCK_CAPITAL_RISK"
        order_qty = 0
        excess_units = max(0, payload.current_stock - math.ceil(forecasted_daily * 45))
        default_advice = (
            f"WORKING CAPITAL ALERT: {payload.product_name} holds {days_of_supply} days of stock (~{excess_units} excess units). "
            f"Freeze automated reorders and run a promotional bundle to release tied-up warehouse capital."
        )
    else:
        risk = "OPTIMAL"
        order_qty = 0
        default_advice = (
            f"HEALTHY COVERAGE: {payload.product_name} maintains {days_of_supply} days of supply at {forecasted_daily} units/day velocity. "
            f"No replenishment PO required until inventory drops below {math.ceil(forecasted_daily * (payload.lead_time_days + 5))} units."
        )

    po_cost = round(order_qty * payload.unit_cost_usd, 2)
    prompt = (
        f"As a supply chain planner, write a concise 2-sentence action brief for {payload.product_name} ({payload.sku_code}): "
        f"status={risk}, on_hand={payload.current_stock}, forecast_daily={forecasted_daily}, days_of_supply={days_of_supply}d, "
        f"lead_time={payload.lead_time_days}d, recommended_po_units={order_qty}."
    )
    llm_out = _try_live_cloud_llm(prompt)
    if llm_out:
        return forecasted_daily, projected_7d, projected_30d, days_of_supply, risk, order_qty, po_cost, llm_out["ai_recommendation"], llm_out["inference_source"]

    engine_label = {
        "gcp": "BigQuery ML + Vertex AI Forecast Engine (GCP)",
        "azure": "Azure AI Demand & Reorder Policy Engine (Azure)",
    }.get(CLOUD_PROVIDER, "Predictive Demand & Reorder Engine")
    return forecasted_daily, projected_7d, projected_30d, days_of_supply, risk, order_qty, po_cost, default_advice, engine_label


def _dispatch_reorder_webhook(payload: Dict[str, Any]) -> bool:
    if not REORDER_WEBHOOK_URL:
        return False
    try:
        with httpx.Client(timeout=5.0) as client:
            resp = client.post(REORDER_WEBHOOK_URL, json=payload)
            return resp.status_code < 300
    except Exception as exc:
        logger.warning("Outbound Logic App / Workflow reorder webhook skipped: %s", exc)
        return False


@app.get("/")
def root(request: Request) -> Dict[str, Any]:
    base = str(request.base_url).rstrip("/")
    return {
        "service": "AI-Powered Predictive Inventory & Forecasting",
        "cloud": CLOUD_PROVIDER,
        "endpoints": {
            "ui": f"{base}/ui",
            "health": f"{base}/health",
            "docs": f"{base}/docs",
            "inventory": f"GET {base}/inventory",
            "analyze": f"POST {base}/forecasts/analyze",
            "procurement_digest": f"POST {base}/reports/procurement-digest",
        },
    }


@app.get("/ui", response_class=HTMLResponse)
def minimal_ui() -> HTMLResponse:
    return HTMLResponse(content=MINIMAL_UI_HTML, status_code=200)


@app.get("/health")
def health() -> Dict[str, str]:
    backends = {
        "gcp": ("BigQuery Data Warehouse", "Vertex AI / Gemini + Cloud Workflows"),
        "azure": ("Azure Cosmos DB Serverless", "Azure AI Services + Azure Logic Apps"),
        "local": ("In-Memory SKU Ledger", "Predictive Demand Engine"),
    }
    analytics_name, ai_name = backends.get(CLOUD_PROVIDER, ("Unknown", "Unknown"))
    return {
        "status": "healthy",
        "service": "ai-predictive-inventory-forecasting",
        "cloud": CLOUD_PROVIDER,
        "analytics_backend": analytics_name,
        "ai_backend": ai_name,
    }


@app.post("/forecasts/analyze", status_code=201)
def analyze_sku_forecast(payload: ForecastRequest) -> Dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    sku_code = payload.sku_code.strip().upper()

    (
        forecasted_daily,
        projected_7d,
        projected_30d,
        days_of_supply,
        risk,
        order_qty,
        po_cost,
        ai_recommendation,
        inference_source,
    ) = _compute_forecast_and_policy(payload)

    needs_reorder = risk in ("CRITICAL_STOCKOUT", "REORDER_SOON")
    sku_doc: Dict[str, Any] = {
        "doc_type": "sku_forecast",
        "sku_code": sku_code,
        "product_name": payload.product_name.strip(),
        "category": payload.category.strip(),
        "cloud": CLOUD_PROVIDER,
        "current_stock": payload.current_stock,
        "daily_sales_history": payload.daily_sales_history,
        "lead_time_days": payload.lead_time_days,
        "unit_cost_usd": round(payload.unit_cost_usd, 2),
        "seasonality_multiplier": payload.seasonality_multiplier,
        "forecasted_daily_demand": forecasted_daily,
        "projected_7d_demand": projected_7d,
        "projected_30d_demand": projected_30d,
        "days_of_supply": days_of_supply,
        "stockout_risk": risk,
        "recommended_order_qty": order_qty,
        "estimated_po_cost_usd": po_cost,
        "po_status": "REORDER_ALERTED" if needs_reorder else "NO_PO_NEEDED",
        "ai_recommendation": ai_recommendation,
        "inference_source": inference_source,
        "updated_at": now,
    }

    if needs_reorder:
        sku_doc["webhook_dispatched"] = _dispatch_reorder_webhook(sku_doc)
    else:
        sku_doc["webhook_dispatched"] = False

    _put_sku_doc(sku_code, sku_doc)
    logger.info(json.dumps({"event": "sku_forecasted", "sku_code": sku_code, "stockout_risk": risk, "order_qty": order_qty}))
    return {"sku": sku_doc}


@app.post("/skus/{sku_code}/approve-po")
def approve_purchase_order(sku_code: str) -> Dict[str, Any]:
    normalized = sku_code.strip().upper()
    doc = _get_sku_doc(normalized)
    if not doc:
        raise HTTPException(status_code=404, detail=f"SKU '{normalized}' not found")

    added_units = int(doc.get("recommended_order_qty", 0))
    doc["current_stock"] = int(doc.get("current_stock", 0)) + added_units
    doc["days_of_supply"] = round(doc["current_stock"] / max(0.1, float(doc.get("forecasted_daily_demand", 1.0))), 1)
    doc["stockout_risk"] = "OPTIMAL"
    doc["recommended_order_qty"] = 0
    doc["estimated_po_cost_usd"] = 0.0
    doc["po_status"] = "PO_APPROVED"
    doc["updated_at"] = datetime.now(timezone.utc).isoformat()

    _put_sku_doc(normalized, doc)
    return {"sku": doc, "added_units": added_units}


@app.post("/reports/procurement-digest")
def generate_procurement_digest() -> Dict[str, Any]:
    skus = _list_sku_docs()
    at_risk = [s for s in skus if s.get("stockout_risk") in ("CRITICAL_STOCKOUT", "REORDER_SOON")]
    total_units = sum(int(s.get("recommended_order_qty", 0)) for s in skus)
    total_spend = round(sum(float(s.get("estimated_po_cost_usd", 0.0)) for s in skus), 2)

    headline = (
        f"Supply-Chain Procurement Digest: {len(skus)} SKUs forecasted, "
        f"{len(at_risk)} stockout-risk items requiring {total_units} reorder units (${total_spend:,.2f} PO capital)."
    )
    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "cloud": CLOUD_PROVIDER,
        "total_skus": len(skus),
        "at_risk_skus": len(at_risk),
        "recommended_po_units": total_units,
        "recommended_po_spend_usd": total_spend,
        "headline": headline,
    }
    summary["webhook_dispatched"] = _dispatch_reorder_webhook(summary)
    return summary


@app.get("/inventory")
def get_inventory_summary() -> Dict[str, Any]:
    skus = _list_sku_docs()
    risk_order = {"CRITICAL_STOCKOUT": 0, "REORDER_SOON": 1, "OVERSTOCK_CAPITAL_RISK": 2, "OPTIMAL": 3}
    skus.sort(key=lambda x: (risk_order.get(x.get("stockout_risk", "OPTIMAL"), 9), x.get("sku_code", "")))

    at_risk_count = sum(1 for s in skus if s.get("stockout_risk") in ("CRITICAL_STOCKOUT", "REORDER_SOON"))
    total_units = sum(int(s.get("recommended_order_qty", 0)) for s in skus)
    total_spend = round(sum(float(s.get("estimated_po_cost_usd", 0.0)) for s in skus), 2)

    return {
        "cloud": CLOUD_PROVIDER,
        "total_skus": len(skus),
        "at_risk_count": at_risk_count,
        "recommended_po_units": total_units,
        "recommended_po_spend_usd": total_spend,
        "skus": skus,
    }


@app.post("/demo/reset")
def reset_demo_inventory() -> Dict[str, Any]:
    cleared = _reset_inventory()
    return {"status": "reset_complete", "cleared_skus": cleared}
