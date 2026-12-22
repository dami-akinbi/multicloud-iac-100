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

MINIMAL_UI_HTML = r"""
<!DOCTYPE html>
<html lang="en" data-theme="light">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Event-Driven Webhook Processor &amp; DLQ — RelayGate</title>
  <style>
    :root {
      --bg: #f6f4ef;
      --surface: #ffffff;
      --surface-2: #efeae1;
      --surface-hover: #faf8f4;
      --border: #e3dcd0;
      --border-strong: #cfc5b4;
      --text: #1c1917;
      --text-2: #44403c;
      --muted: #6b635b;
      --track: #e9e3d8;
      --primary: #c2410c;
      --primary-hover: #9a3412;
      --primary-soft: rgba(194, 65, 12, 0.10);
      --hero-1: #b45309;
      --hero-2: #9a3412;
      --hero-3: #5c1d0c;
      --ok: #047857;
      --ok-soft: rgba(16, 185, 129, 0.13);
      --replayed: #0369a1;
      --replayed-soft: rgba(14, 165, 233, 0.13);
      --warn: #b45309;
      --warn-soft: rgba(245, 158, 11, 0.16);
      --err: #b91c1c;
      --err-soft: rgba(220, 38, 38, 0.12);
      --code-bg: #151210;
      --code-text: #ede6dc;
      --shadow-sm: 0 1px 2px rgba(28, 25, 23, 0.05);
      --shadow-lg: 0 24px 58px rgba(28, 25, 23, 0.25);
      --radius: 15px;
      --font: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    }

    html[data-theme="dark"] {
      --bg: #0f0d0b;
      --surface: #181512;
      --surface-2: #241f1b;
      --surface-hover: #1e1a16;
      --border: #322b24;
      --border-strong: #473d33;
      --text: #f5f2ed;
      --text-2: #d6cec4;
      --muted: #9e9489;
      --track: #26201b;
      --primary: #fb923c;
      --primary-hover: #fdba74;
      --primary-soft: rgba(251, 146, 60, 0.15);
      --hero-1: #78350f;
      --hero-2: #7c2d12;
      --hero-3: #431407;
      --ok: #34d399;
      --ok-soft: rgba(16, 185, 129, 0.17);
      --replayed: #38bdf8;
      --replayed-soft: rgba(56, 189, 248, 0.17);
      --warn: #fbbf24;
      --warn-soft: rgba(245, 158, 11, 0.18);
      --err: #f87171;
      --err-soft: rgba(239, 68, 68, 0.19);
      --code-bg: #090807;
      --code-text: #dfd7cc;
      --shadow-sm: 0 1px 2px rgba(0, 0, 0, 0.36);
      --shadow-lg: 0 24px 62px rgba(0, 0, 0, 0.65);
    }

    * { box-sizing: border-box; }
    html, body { margin: 0; padding: 0; }
    body {
      font-family: var(--font);
      background: var(--bg);
      color: var(--text);
      font-size: 13.5px;
      line-height: 1.45;
      -webkit-font-smoothing: antialiased;
    }

    .tabular { font-variant-numeric: tabular-nums; }
    .mono { font-family: var(--mono); }
    .muted { color: var(--muted); }
    .hidden { display: none !important; }

    /* Top Bar */
    .topbar {
      background: var(--surface);
      border-bottom: 1px solid var(--border);
      position: sticky;
      top: 0;
      z-index: 40;
    }
    .topbar-inner {
      max-width: 1240px;
      margin: 0 auto;
      padding: 11px 20px;
      display: flex;
      align-items: center;
      gap: 12px;
      flex-wrap: wrap;
    }
    .brand { display: flex; align-items: center; gap: 9px; flex-shrink: 0; }
    .brand-icon {
      width: 32px;
      height: 32px;
      border-radius: 10px;
      background: linear-gradient(135deg, #ea580c, #9a3412);
      display: flex;
      align-items: center;
      justify-content: center;
      color: #ffffff;
      box-shadow: 0 4px 12px rgba(194, 65, 12, 0.28);
    }
    .brand-name { font-size: 14.5px; font-weight: 750; letter-spacing: -0.015em; line-height: 1.15; }
    .brand-sub { font-size: 10.5px; color: var(--muted); }

    .nav-tabs { display: flex; align-items: center; gap: 4px; margin-left: 8px; }
    .tab-btn {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      border: none;
      background: transparent;
      color: var(--text-2);
      font-family: var(--font);
      font-size: 12.5px;
      font-weight: 600;
      padding: 7px 11px;
      border-radius: 9px;
      cursor: pointer;
      white-space: nowrap;
      transition: background 0.15s ease, color 0.15s ease;
    }
    .tab-btn:hover { background: var(--surface-2); color: var(--text); }
    .tab-btn.active { background: var(--primary-soft); color: var(--primary); }
    .tab-count {
      font-size: 10.5px;
      font-weight: 700;
      padding: 1px 6px;
      border-radius: 999px;
      background: var(--surface-2);
      color: var(--text-2);
    }
    .tab-count.dlq-hot { background: var(--err-soft); color: var(--err); }
    .tab-btn.active .tab-count { background: rgba(194, 65, 12, 0.18); color: var(--primary); }

    .top-actions { display: flex; align-items: center; gap: 6px; margin-left: auto; flex-wrap: wrap; }
    .cloud-pill {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      height: 31px;
      padding: 0 10px;
      border-radius: 999px;
      border: 1px solid var(--border);
      background: var(--surface-2);
      font-size: 11px;
      font-weight: 700;
      color: var(--text-2);
      white-space: nowrap;
    }
    .dot { width: 7px; height: 7px; border-radius: 50%; flex-shrink: 0; }

    .subbar {
      max-width: 1240px;
      margin: 0 auto;
      padding: 0 20px 9px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      font-size: 11.5px;
      color: var(--muted);
      flex-wrap: wrap;
    }
    .subbar a { color: var(--primary); text-decoration: none; font-weight: 600; }
    .subbar a:hover { text-decoration: underline; }

    /* Buttons */
    button, .btn-link { font-family: var(--font); cursor: pointer; transition: 0.15s ease; }
    .btn {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 5px;
      height: 32px;
      padding: 0 12px;
      border-radius: 9px;
      font-size: 12px;
      font-weight: 600;
      border: 1px solid transparent;
      white-space: nowrap;
      text-decoration: none;
    }
    .btn:disabled { opacity: 0.55; cursor: not-allowed; }
    .btn-sm { height: 28px; padding: 0 10px; font-size: 11.5px; border-radius: 8px; }
    .btn-xs { height: 25px; padding: 0 8px; font-size: 11px; border-radius: 7px; }
    .btn-icon { width: 32px; padding: 0; }
    .btn-primary { background: var(--primary); color: #ffffff; }
    .btn-primary:hover:not(:disabled) { background: var(--primary-hover); }
    html[data-theme="dark"] .btn-primary { color: #1c1008; font-weight: 700; }
    .btn-outline { background: var(--surface); border-color: var(--border); color: var(--text); }
    .btn-outline:hover:not(:disabled) { background: var(--surface-2); border-color: var(--border-strong); }
    .btn-outline.active-poll { border-color: var(--ok); color: var(--ok); background: var(--ok-soft); }
    .btn-danger { background: var(--err-soft); border-color: rgba(220, 38, 38, 0.35); color: var(--err); }
    .btn-danger:hover:not(:disabled) { background: rgba(220, 38, 38, 0.22); }
    .btn-ok { background: var(--ok-soft); border-color: rgba(16, 185, 129, 0.35); color: var(--ok); }
    .btn-ok:hover:not(:disabled) { background: rgba(16, 185, 129, 0.22); }
    .btn-warn { background: var(--warn-soft); border-color: rgba(245, 158, 11, 0.38); color: var(--warn); }
    .btn-warn:hover:not(:disabled) { background: rgba(245, 158, 11, 0.25); }

    /* Main */
    .main { max-width: 1240px; margin: 0 auto; padding: 18px 20px 28px; }

    /* Toast */
    .toast {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      padding: 10px 14px;
      border-radius: 11px;
      border: 1px solid var(--border);
      background: var(--surface);
      margin-bottom: 14px;
      font-size: 12.5px;
    }
    .toast-info { border-color: rgba(194, 65, 12, 0.35); background: var(--primary-soft); }
    .toast-ok { border-color: rgba(16, 185, 129, 0.38); background: var(--ok-soft); }
    .toast-warn { border-color: rgba(245, 158, 11, 0.42); background: var(--warn-soft); }
    .toast-err { border-color: rgba(220, 38, 38, 0.45); background: var(--err-soft); }
    .toast-close { background: transparent; border: none; color: var(--muted); font-size: 17px; padding: 0 4px; line-height: 1; }

    /* Hero Pipeline Card */
    .hero {
      border-radius: 18px;
      padding: 18px 20px 14px;
      background: linear-gradient(135deg, var(--hero-1) 0%, var(--hero-2) 52%, var(--hero-3) 100%);
      color: #ffffff;
      box-shadow: 0 12px 28px rgba(92, 29, 12, 0.28);
      margin-bottom: 16px;
    }
    .hero-top {
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 12px;
      flex-wrap: wrap;
      margin-bottom: 12px;
    }
    .hero-title { margin: 0; font-size: 16.5px; font-weight: 750; letter-spacing: -0.02em; }
    .hero-sub { font-size: 11.8px; opacity: 0.90; margin-top: 2px; }
    .hero-controls { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; }
    .seg-toggle {
      display: inline-flex;
      background: rgba(255, 255, 255, 0.16);
      border: 1px solid rgba(255, 255, 255, 0.28);
      border-radius: 999px;
      padding: 2px;
      gap: 2px;
    }
    .seg-btn {
      border: none;
      background: transparent;
      color: rgba(255, 255, 255, 0.94);
      font-family: var(--font);
      font-size: 11px;
      font-weight: 600;
      padding: 4px 10px;
      border-radius: 999px;
      cursor: pointer;
    }
    .seg-btn.active { background: #ffffff; color: #7c2d12; }
    .hero-btn {
      height: 29px;
      padding: 0 11px;
      border-radius: 8px;
      border: 1px solid rgba(255, 255, 255, 0.34);
      background: rgba(255, 255, 255, 0.15);
      color: #ffffff;
      font-family: var(--font);
      font-size: 11.5px;
      font-weight: 600;
      white-space: nowrap;
    }
    .hero-btn:hover:not(:disabled) { background: rgba(255, 255, 255, 0.26); }
    .hero-btn-solid { background: #ffffff; color: #7c2d12; border-color: #ffffff; font-weight: 700; }
    .hero-btn-solid:hover:not(:disabled) { background: #fff7ed; }

    .chart-svg { width: 100%; height: auto; display: block; }
    .last-bar {
      margin-top: 10px;
      padding: 8px 11px;
      border-radius: 10px;
      background: rgba(0, 0, 0, 0.22);
      border: 1px solid rgba(255, 255, 255, 0.18);
      font-size: 11.5px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      flex-wrap: wrap;
    }

    /* KPIs */
    .kpi-grid {
      display: grid;
      grid-template-columns: repeat(4, minmax(0, 1fr));
      gap: 12px;
      margin-bottom: 16px;
    }
    .kpi-card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 14px 15px;
      box-shadow: var(--shadow-sm);
      display: flex;
      flex-direction: column;
      gap: 7px;
      min-width: 0;
    }
    .kpi-card.clickable { cursor: pointer; transition: border-color 0.15s ease; }
    .kpi-card.clickable:hover { border-color: var(--primary); }
    .kpi-icon {
      width: 34px;
      height: 34px;
      border-radius: 10px;
      display: flex;
      align-items: center;
      justify-content: center;
    }
    .kpi-label { font-size: 11.5px; font-weight: 600; color: var(--muted); }
    .kpi-bottom { display: flex; align-items: baseline; justify-content: space-between; gap: 6px; flex-wrap: wrap; }
    .kpi-val { font-size: 21px; font-weight: 750; letter-spacing: -0.025em; line-height: 1.1; }
    .kpi-chip { font-size: 10.5px; font-weight: 700; padding: 2px 7px; border-radius: 999px; white-space: nowrap; }

    /* Cards & Grids */
    .grid-2 { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.04fr); gap: 14px; margin-bottom: 14px; }
    .card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 16px 17px;
      box-shadow: var(--shadow-sm);
      min-width: 0;
    }
    .card-head {
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 10px;
      margin-bottom: 11px;
      flex-wrap: wrap;
    }
    .card-title { margin: 0; font-size: 13.8px; font-weight: 700; }
    .card-sub { margin: 2px 0 0; font-size: 11.5px; color: var(--muted); }

    /* Quick Dispatch Strip */
    .quick-strip {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      flex-wrap: wrap;
    }
    .quick-btns { display: flex; gap: 7px; flex-wrap: wrap; }

    /* Breakdown Bars */
    .bd-row { margin-bottom: 9px; }
    .bd-row:last-child { margin-bottom: 0; }
    .bd-label { display: flex; justify-content: space-between; font-size: 11.5px; margin-bottom: 3px; gap: 8px; }
    .bd-track { height: 7px; border-radius: 999px; background: var(--track); overflow: hidden; }
    .bd-fill { height: 100%; border-radius: 999px; background: var(--primary); }

    /* Status Pills */
    .pill {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      font-size: 10.5px;
      font-weight: 700;
      padding: 2px 7px;
      border-radius: 999px;
      white-space: nowrap;
      text-transform: uppercase;
      letter-spacing: 0.02em;
    }
    .pill-ok { background: var(--ok-soft); color: var(--ok); }
    .pill-replayed { background: var(--replayed-soft); color: var(--replayed); }
    .pill-queued { background: var(--warn-soft); color: var(--warn); }
    .pill-dlq { background: var(--err-soft); color: var(--err); }
    .pill-neutral { background: var(--surface-2); color: var(--text-2); border: 1px solid var(--border); text-transform: none; }

    /* Filter Bar */
    .bar-row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 13px; }
    .f-input, .f-select {
      height: 32px;
      padding: 0 10px;
      border-radius: 9px;
      border: 1px solid var(--border);
      background: var(--surface);
      color: var(--text);
      font-family: var(--font);
      font-size: 12px;
    }
    .f-input { flex: 1; min-width: 150px; max-width: 260px; }
    .f-input:focus, .f-select:focus { outline: none; border-color: var(--primary); box-shadow: 0 0 0 3px var(--primary-soft); }

    /* Responsive Table -> Cards */
    .table-card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      overflow: hidden;
      box-shadow: var(--shadow-sm);
      margin-bottom: 14px;
    }
    .table-head {
      padding: 10px 15px;
      border-bottom: 1px solid var(--border);
      display: flex;
      align-items: center;
      justify-content: space-between;
      font-size: 12px;
      font-weight: 700;
      gap: 8px;
      flex-wrap: wrap;
    }
    .data-table { width: 100%; border-collapse: collapse; }
    .data-table th {
      text-align: left;
      font-size: 10.5px;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      color: var(--muted);
      padding: 9px 13px;
      border-bottom: 1px solid var(--border);
      background: var(--surface-hover);
      white-space: nowrap;
    }
    .data-table td { padding: 10px 13px; border-bottom: 1px solid var(--border); font-size: 12px; vertical-align: middle; }
    .data-table tr:last-child td { border-bottom: none; }
    .data-table tbody tr { cursor: pointer; transition: background 0.12s ease; }
    .data-table tbody tr:hover { background: var(--surface-hover); }
    .data-table tbody tr.selected { background: var(--primary-soft); }
    .data-table tbody tr.selected td:first-child { box-shadow: inset 3px 0 0 var(--primary); }
    .cell-actions { display: flex; gap: 5px; flex-wrap: wrap; }

    /* Inspector */
    .lifecycle { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; margin: 10px 0 12px; }
    .lc-step {
      padding: 3px 9px;
      border-radius: 999px;
      font-size: 11px;
      font-weight: 700;
      border: 1px solid var(--border);
      background: var(--surface-2);
      color: var(--muted);
    }
    .lc-done { border-color: rgba(16, 185, 129, 0.38); background: var(--ok-soft); color: var(--ok); }
    .lc-warn { border-color: rgba(245, 158, 11, 0.42); background: var(--warn-soft); color: var(--warn); }
    .lc-err { border-color: rgba(220, 38, 38, 0.42); background: var(--err-soft); color: var(--err); }
    .lc-arrow { color: var(--muted); font-size: 12px; }

    .meta-grid {
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 9px;
      padding: 11px 12px;
      border-radius: 12px;
      background: var(--surface-hover);
      border: 1px solid var(--border);
      margin-bottom: 12px;
    }
    .meta-k { font-size: 10px; text-transform: uppercase; letter-spacing: 0.04em; color: var(--muted); font-weight: 700; }
    .meta-v { font-size: 12.2px; font-weight: 700; margin-top: 2px; word-break: break-word; }

    pre {
      background: var(--code-bg);
      color: var(--code-text);
      padding: 11px;
      border-radius: 10px;
      overflow-x: auto;
      font-family: var(--mono);
      font-size: 11.4px;
      line-height: 1.45;
      margin: 7px 0 0;
    }
    details summary { cursor: pointer; font-size: 12px; font-weight: 600; color: var(--primary); margin-top: 9px; }

    /* DLQ Cards */
    .dlq-grid { display: flex; flex-direction: column; gap: 11px; }
    .dlq-card {
      background: var(--surface);
      border: 1px solid rgba(220, 38, 38, 0.34);
      border-left: 4px solid var(--err);
      border-radius: 13px;
      padding: 14px 16px;
      box-shadow: var(--shadow-sm);
    }
    .dlq-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; margin-bottom: 6px; }
    .dlq-reason {
      font-size: 11.8px;
      color: var(--err);
      background: var(--err-soft);
      border-radius: 8px;
      padding: 6px 10px;
      margin: 7px 0;
      word-break: break-word;
    }

    /* Empty State */
    .empty-state { display: flex; flex-direction: column; align-items: center; text-align: center; padding: 24px 14px; color: var(--muted); }
    .empty-state h4 { margin: 0 0 4px; font-size: 13.5px; color: var(--text); }
    .empty-state p { margin: 0 0 11px; font-size: 12px; max-width: 340px; }

    /* Footer */
    .footer {
      max-width: 1240px;
      margin: 0 auto;
      padding: 14px 20px 26px;
      border-top: 1px solid var(--border);
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 8px;
      font-size: 11.5px;
      color: var(--muted);
    }
    .footer a { color: var(--primary); text-decoration: none; font-weight: 500; }
    .footer a:hover { text-decoration: underline; }

    /* Tooltip */
    .tooltip {
      position: fixed;
      z-index: 130;
      pointer-events: none;
      background: #1c1917;
      color: #f5f2ed;
      border: 1px solid #44403c;
      border-radius: 9px;
      padding: 7px 10px;
      font-size: 11.5px;
      box-shadow: 0 10px 26px rgba(0, 0, 0, 0.38);
      opacity: 0;
      transition: opacity 0.1s ease;
    }
    .tooltip.visible { opacity: 1; }

    /* Modal */
    .modal-backdrop {
      position: fixed;
      inset: 0;
      z-index: 100;
      background: rgba(15, 13, 11, 0.62);
      backdrop-filter: blur(3px);
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 14px;
    }
    .modal {
      width: 100%;
      max-width: 560px;
      max-height: 92vh;
      overflow-y: auto;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 16px;
      box-shadow: var(--shadow-lg);
    }
    .modal-head {
      padding: 14px 18px;
      border-bottom: 1px solid var(--border);
      display: flex;
      align-items: center;
      justify-content: space-between;
    }
    .modal-head h3 { margin: 0; font-size: 15px; }
    .modal-body { padding: 15px 18px; }
    .modal-foot {
      padding: 12px 18px;
      border-top: 1px solid var(--border);
      background: var(--surface-hover);
      display: flex;
      justify-content: flex-end;
      gap: 8px;
    }
    .preset-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 7px; margin-bottom: 13px; }
    .preset-chip {
      text-align: left;
      border: 1px solid var(--border);
      background: var(--surface-hover);
      color: var(--text);
      padding: 8px 10px;
      border-radius: 9px;
      font-size: 11.5px;
      font-weight: 600;
    }
    .preset-chip:hover { border-color: var(--primary); background: var(--primary-soft); color: var(--primary); }
    .preset-chip span { display: block; font-size: 10.5px; font-weight: 500; color: var(--muted); margin-top: 1px; }
    .field-row { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
    .field { margin-bottom: 11px; }
    .field label { display: flex; justify-content: space-between; align-items: center; font-size: 12px; font-weight: 600; color: var(--text-2); margin-bottom: 4px; }
    .field input, .field select, .field textarea {
      width: 100%;
      padding: 8px 10px;
      border-radius: 9px;
      border: 1px solid var(--border-strong);
      background: var(--surface);
      color: var(--text);
      font-family: var(--font);
      font-size: 12.8px;
    }
    .field textarea { font-family: var(--mono); font-size: 11.8px; min-height: 110px; resize: vertical; }
    .field input:focus, .field select:focus, .field textarea:focus { outline: none; border-color: var(--primary); box-shadow: 0 0 0 3px var(--primary-soft); }
    .form-error {
      padding: 8px 10px;
      border-radius: 8px;
      background: var(--err-soft);
      border: 1px solid rgba(220, 38, 38, 0.42);
      color: var(--err);
      font-size: 12px;
      margin-bottom: 10px;
    }

    /* Responsive Breakpoints */
    @media (max-width: 900px) {
      .grid-2 { grid-template-columns: 1fr; }
      .nav-tabs { order: 3; width: 100%; margin-left: 0; overflow-x: auto; padding-top: 2px; }
    }
    @media (max-width: 860px) {
      .data-table thead { display: none; }
      .data-table, .data-table tbody, .data-table tr, .data-table td { display: block; width: 100%; }
      .data-table tbody tr {
        padding: 12px 14px;
        border-bottom: 1px solid var(--border);
        display: grid;
        grid-template-columns: 1fr 1fr;
        gap: 8px 12px;
      }
      .data-table tbody tr:last-child { border-bottom: none; }
      .data-table tbody tr.selected td:first-child { box-shadow: none; }
      .data-table tbody tr.selected { box-shadow: inset 3px 0 0 var(--primary); }
      .data-table td { padding: 0; border: none; }
      .data-table td[data-span="2"] { grid-column: 1 / -1; }
      .data-table td[data-label]::before {
        content: attr(data-label);
        display: block;
        font-size: 9.5px;
        font-weight: 700;
        text-transform: uppercase;
        letter-spacing: 0.04em;
        color: var(--muted);
        margin-bottom: 2px;
      }
    }
    @media (max-width: 680px) {
      .kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
      .meta-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
      .topbar-inner, .subbar, .main, .footer { padding-left: 14px; padding-right: 14px; }
    }
    @media (max-width: 480px) {
      .preset-grid, .field-row, .meta-grid { grid-template-columns: 1fr; }
    }
  </style>
</head>
<body>
  <header class="topbar">
    <div class="topbar-inner">
      <div class="brand">
        <div class="brand-icon" aria-hidden="true">
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
            <polyline points="16 3 21 3 21 8"/><line x1="4" y1="20" x2="21" y2="3"/>
            <polyline points="21 16 21 21 16 21"/><line x1="15" y1="15" x2="21" y2="21"/>
            <line x1="4" y1="4" x2="9" y2="9"/>
          </svg>
        </div>
        <div>
          <div class="brand-name">RelayGate</div>
          <div class="brand-sub">Project 002</div>
        </div>
      </div>

      <nav class="nav-tabs" aria-label="Primary navigation">
        <button type="button" class="tab-btn active" data-tab="pipeline">Pipeline</button>
        <button type="button" class="tab-btn" data-tab="events">Events <span class="tab-count" id="nav-ev-count">0</span></button>
        <button type="button" class="tab-btn" data-tab="dlq">DLQ <span class="tab-count" id="nav-dlq-count">0</span></button>
      </nav>

      <div class="top-actions">
        <span class="cloud-pill" id="cloud-pill" title="Detecting runtime broker and store">
          <span class="dot" id="cloud-dot" style="background:#10b981;"></span>
          <span id="cloud-label">LOADING</span>
        </span>
        <button type="button" class="btn btn-icon btn-outline" id="theme-toggle" title="Toggle light/dark theme" aria-label="Toggle light/dark theme">
          <svg id="icon-sun" class="hidden" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l1.41 1.41"/></svg>
          <svg id="icon-moon" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/></svg>
        </button>
        <button type="button" class="btn btn-sm btn-outline" id="autopoll-btn" title="Auto-refresh events every 3 seconds">Auto-Poll: Off</button>
        <button type="button" class="btn btn-sm btn-warn hidden" id="drain-btn" title="Manually drain Azure Service Bus queue &amp; DLQ">Drain Queue</button>
        <button type="button" class="btn btn-sm btn-outline" id="sync-btn">Sync</button>
        <button type="button" class="btn btn-primary" id="open-dispatch-btn">+ Dispatch</button>
      </div>
    </div>
    <div class="subbar">
      <span id="backend-desc">Event-Driven Webhook Processor &amp; Dead-Letter Queue</span>
      <span><a href="/docs" target="_blank" rel="noopener">Swagger</a> &bull; <a href="/health" target="_blank" rel="noopener">Health JSON</a></span>
    </div>
  </header>

  <main class="main">
    <div id="toast" class="toast toast-info hidden" role="status">
      <span id="toast-text"></span>
      <button type="button" class="toast-close" id="toast-close" aria-label="Dismiss">&times;</button>
    </div>

    <!-- PIPELINE TAB -->
    <section id="tab-pipeline">
      <div class="hero">
        <div class="hero-top">
          <div>
            <h1 class="hero-title">Event-Driven Webhook Processor &amp; DLQ</h1>
            <div class="hero-sub">HMAC-SHA256 ingestion, async queue decoupling, retry isolation, and Dead-Letter Queue replay</div>
          </div>
          <div class="hero-controls">
            <div class="seg-toggle" role="group" aria-label="Hero visualization">
              <button type="button" class="seg-btn active" data-mode="topology">Flow Topology</button>
              <button type="button" class="seg-btn" data-mode="trend">Delivery Trend</button>
            </div>
            <button type="button" class="hero-btn" id="hero-poison-btn">Poison Pill</button>
            <button type="button" class="hero-btn hero-btn-solid" id="hero-dispatch-btn">+ Dispatch</button>
          </div>
        </div>

        <svg class="chart-svg" id="hero-svg" viewBox="0 0 760 190" role="img" aria-label="Webhook processing pipeline"></svg>
        <div class="last-bar" id="last-dispatch-bar">
          <span>Ready to dispatch HMAC-SHA256 signed webhooks through the async broker.</span>
          <span class="mono" style="opacity:0.86;">X-Webhook-Signature: sha256=...</span>
        </div>
      </div>

      <div class="kpi-grid">
        <div class="kpi-card">
          <div class="kpi-icon" style="background:var(--primary-soft);color:var(--primary);">
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 12h-4l-3 9L9 3l-3 9H2"/></svg>
          </div>
          <div class="kpi-label">Total Ingested</div>
          <div class="kpi-bottom">
            <div class="kpi-val tabular" id="kpi-total">0</div>
            <span class="kpi-chip" style="background:var(--primary-soft);color:var(--primary);" id="kpi-total-chip">Last 30 max</span>
          </div>
        </div>

        <div class="kpi-card">
          <div class="kpi-icon" style="background:var(--ok-soft);color:var(--ok);">
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/></svg>
          </div>
          <div class="kpi-label">Processed</div>
          <div class="kpi-bottom">
            <div class="kpi-val tabular" id="kpi-proc">0</div>
            <span class="kpi-chip" style="background:var(--ok-soft);color:var(--ok);" id="kpi-proc-chip">0% rate</span>
          </div>
        </div>

        <div class="kpi-card">
          <div class="kpi-icon" style="background:var(--warn-soft);color:var(--warn);">
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>
          </div>
          <div class="kpi-label">In Flight / Queued</div>
          <div class="kpi-bottom">
            <div class="kpi-val tabular" id="kpi-queued">0</div>
            <span class="kpi-chip" style="background:var(--warn-soft);color:var(--warn);" id="kpi-queued-chip">Idle</span>
          </div>
        </div>

        <div class="kpi-card clickable" id="kpi-dlq-card" title="Open DLQ Quarantine tab">
          <div class="kpi-icon" style="background:var(--err-soft);color:var(--err);">
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>
          </div>
          <div class="kpi-label">Dead-Lettered (DLQ)</div>
          <div class="kpi-bottom">
            <div class="kpi-val tabular" id="kpi-dlq">0</div>
            <span class="kpi-chip" style="background:var(--err-soft);color:var(--err);" id="kpi-dlq-chip">Clean</span>
          </div>
        </div>
      </div>

      <div class="grid-2">
        <div class="card">
          <div class="card-head">
            <div>
              <h2 class="card-title">Event Status Breakdown</h2>
              <p class="card-sub">Click any bar to filter the Events audit table</p>
            </div>
          </div>
          <svg class="chart-svg" id="bar-svg" viewBox="0 0 460 196" role="img" aria-label="Webhook event counts by status"></svg>
        </div>

        <div class="card">
          <div class="card-head">
            <div>
              <h2 class="card-title">Event Types &amp; Retries</h2>
              <p class="card-sub">Distribution across ingested webhook types</p>
            </div>
            <span class="pill pill-neutral tabular" id="avg-attempts">Avg attempts: —</span>
          </div>
          <div id="type-breakdown"></div>
        </div>
      </div>

      <div class="card">
        <div class="quick-strip">
          <div>
            <h2 class="card-title">Quick Scenario Tests</h2>
            <p class="card-sub">Trigger real signed requests against <code class="mono">POST /webhooks/ingest</code> with one click</p>
          </div>
          <div class="quick-btns">
            <button type="button" class="btn btn-sm btn-ok" id="q-valid-btn">Valid Payment (202)</button>
            <button type="button" class="btn btn-sm btn-outline" id="q-tamper-btn">Tampered HMAC (401)</button>
            <button type="button" class="btn btn-sm btn-danger" id="q-poison-btn">Poison Pill &rarr; DLQ</button>
          </div>
        </div>
      </div>
    </section>

    <!-- EVENTS TAB -->
    <section id="tab-events" class="hidden">
      <div class="bar-row">
        <input type="text" class="f-input" id="ev-search" placeholder="Search event ID, type, source... (Ctrl+K)" />
        <select class="f-select" id="ev-status-filter" aria-label="Filter by status">
          <option value="all">All statuses</option>
          <option value="processed">processed</option>
          <option value="replayed_and_processed">replayed_and_processed</option>
          <option value="queued">queued</option>
          <option value="dead_lettered">dead_lettered</option>
        </select>
        <select class="f-select" id="ev-type-filter" aria-label="Filter by event type">
          <option value="all">All event types</option>
        </select>
        <button type="button" class="btn btn-sm btn-outline" id="export-csv-btn">Export CSV</button>
      </div>

      <div class="table-card">
        <div class="table-head">
          <span id="ev-count-label">0 events</span>
          <span class="muted" style="font-size:11px;font-weight:500;">Live broker &amp; database audit &bull; Keys: j / k</span>
        </div>
        <div id="ev-wrap"></div>
      </div>

      <div class="card" id="ev-detail"></div>
    </section>

    <!-- DLQ TAB -->
    <section id="tab-dlq" class="hidden">
      <div class="card" style="margin-bottom:14px;">
        <div class="quick-strip">
          <div>
            <h2 class="card-title">Dead-Letter Queue Quarantine</h2>
            <p class="card-sub" id="dlq-summary-text">0 quarantined events awaiting replay</p>
          </div>
          <div class="quick-btns">
            <button type="button" class="btn btn-sm btn-danger" id="dlq-sim-btn">Simulate Poison Pill</button>
            <button type="button" class="btn btn-sm btn-primary" id="replay-all-btn" disabled>Replay All DLQ</button>
          </div>
        </div>
      </div>
      <div id="dlq-wrap"></div>
    </section>
  </main>

  <footer class="footer">
    <span>Project 002 &bull; <code class="mono">002-event-driven-webhook-processor</code></span>
    <span><a href="/docs" target="_blank" rel="noopener">Swagger API Docs</a> &bull; <a href="/health" target="_blank" rel="noopener">Health JSON</a></span>
  </footer>

  <!-- DISPATCH MODAL -->
  <div class="modal-backdrop hidden" id="dispatch-modal" role="dialog" aria-modal="true" aria-labelledby="dispatch-modal-title">
    <div class="modal">
      <div class="modal-head">
        <h3 id="dispatch-modal-title">Dispatch Signed Webhook</h3>
        <button type="button" class="toast-close" id="close-modal-btn" aria-label="Close modal">&times;</button>
      </div>
      <form id="dispatch-form" novalidate>
        <div class="modal-body">
          <div style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:0.04em;color:var(--muted);margin-bottom:6px;">Scenario Presets</div>
          <div class="preset-grid">
            <button type="button" class="preset-chip" data-preset="payment">payment.succeeded<span>Normal async processing (202)</span></button>
            <button type="button" class="preset-chip" data-preset="order">order.fulfilled<span>EMEA fulfillment event (202)</span></button>
            <button type="button" class="preset-chip" data-preset="poison">poison.pill<span>Exhaust retries &rarr; DLQ</span></button>
            <button type="button" class="preset-chip" data-preset="tamper">Tampered HMAC<span>Verify HTTP 401 rejection</span></button>
          </div>

          <div id="m-err" class="form-error hidden" role="alert"></div>

          <div class="field-row">
            <div class="field">
              <label for="m-type">Event Type</label>
              <input id="m-type" type="text" value="payment.succeeded" maxlength="64" required />
            </div>
            <div class="field">
              <label for="m-source">Source</label>
              <input id="m-source" type="text" value="relaygate-live-ui" maxlength="64" required />
            </div>
          </div>

          <div class="field">
            <label for="m-sig">HMAC-SHA256 Signature Mode</label>
            <select id="m-sig">
              <option value="valid">Valid X-Webhook-Signature (Authorized)</option>
              <option value="invalid">Tampered Signature (Test HTTP 401 Rejection)</option>
            </select>
          </div>

          <div class="field">
            <label for="m-payload">
              <span>Webhook JSON Payload</span>
              <button type="button" class="btn btn-xs btn-outline" id="format-json-btn">Format JSON</button>
            </label>
            <textarea id="m-payload">{"order_id": "ORD-2026-8841", "amount_usd": 249.00, "customer": "enterprise-client"}</textarea>
          </div>

          <details style="margin-top:4px;">
            <summary>Advanced: Signing Secret Override</summary>
            <div class="field" style="margin-top:8px;margin-bottom:0;">
              <label for="m-secret">Shared Demo Secret</label>
              <input id="m-secret" type="text" value="whsec_multicloud_demo_secret" />
            </div>
          </details>
        </div>
        <div class="modal-foot">
          <button type="button" class="btn btn-outline" id="cancel-modal-btn">Cancel</button>
          <button type="submit" class="btn btn-primary" id="m-submit">Dispatch Webhook</button>
        </div>
      </form>
    </div>
  </div>

  <div class="tooltip" id="tooltip"></div>

  <script>
    (function () {
      const state = {
        tab: "pipeline",
        heroMode: "topology",
        health: null,
        events: [],
        summary: { total: 0, processed: 0, queued: 0, dead_lettered: 0 },
        selected: null,
        search: "",
        statusFilter: "all",
        typeFilter: "all",
        autoPoll: false,
        pollHandle: null,
        burstRemaining: 0
      };

      const $ = (id) => document.getElementById(id);

      function esc(str) {
        return String(str == null ? "" : str)
          .replace(/&/g, "&amp;")
          .replace(/</g, "&lt;")
          .replace(/>/g, "&gt;")
          .replace(/"/g, "&quot;")
          .replace(/'/g, "&#39;");
      }

      function fmtNum(v) { return Number(v || 0).toLocaleString("en-US"); }

      function fmtTime(iso) {
        if (!iso) return "-";
        const d = new Date(iso);
        if (isNaN(d.getTime())) return String(iso);
        return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
      }

      function fmtDateTime(iso) {
        if (!iso) return "-";
        const d = new Date(iso);
        if (isNaN(d.getTime())) return String(iso);
        return d.toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
      }

      function statusPill(status) {
        if (status === "processed") return '<span class="pill pill-ok">processed</span>';
        if (status === "replayed_and_processed") return '<span class="pill pill-replayed">replayed</span>';
        if (status === "dead_lettered") return '<span class="pill pill-dlq">dead_lettered</span>';
        return '<span class="pill pill-queued">' + esc(status || "queued") + '</span>';
      }

      function intAxis(maxVal, want) {
        const m = Math.max(0, Number(maxVal || 0));
        const target = want || 4;
        if (m <= 4) return { max: 4, ticks: [0, 1, 2, 3, 4] };
        const raw = m / target;
        const mag = Math.pow(10, Math.floor(Math.log10(raw)));
        const norm = raw / mag;
        const step = Math.max(1, Math.round((norm <= 1 ? 1 : norm <= 2 ? 2 : norm <= 5 ? 5 : 10) * mag));
        const max = Math.ceil(m / step) * step;
        const ticks = [];
        for (let v = 0; v <= max; v += step) ticks.push(v);
        return { max: max, ticks: ticks };
      }

      function smoothPath(pts) {
        if (!pts.length) return "";
        if (pts.length === 1) return "M" + pts[0].x.toFixed(1) + "," + pts[0].y.toFixed(1);
        let d = "M" + pts[0].x.toFixed(1) + "," + pts[0].y.toFixed(1);
        for (let i = 1; i < pts.length; i++) {
          const p0 = pts[i - 1], p1 = pts[i];
          const dx = (p1.x - p0.x) * 0.4;
          d += " C" + (p0.x + dx).toFixed(1) + "," + p0.y.toFixed(1) + " " + (p1.x - dx).toFixed(1) + "," + p1.y.toFixed(1) + " " + p1.x.toFixed(1) + "," + p1.y.toFixed(1);
        }
        return d;
      }

      /* Theme */
      function applyTheme(t) {
        const next = t === "dark" ? "dark" : "light";
        document.documentElement.setAttribute("data-theme", next);
        try { localStorage.setItem("relaygate_theme", next); } catch {}
        $("icon-sun").classList.toggle("hidden", next !== "dark");
        $("icon-moon").classList.toggle("hidden", next === "dark");
      }

      /* Toast & Last Dispatch Bar */
      let toastTimer = null;
      function showToast(htmlMsg, kind) {
        const el = $("toast");
        el.className = "toast toast-" + (kind || "info");
        $("toast-text").innerHTML = htmlMsg;
        if (toastTimer) clearTimeout(toastTimer);
        if (kind !== "err") toastTimer = setTimeout(() => el.classList.add("hidden"), 7000);
      }

      function setLastBar(leftHtml, rightText) {
        $("last-dispatch-bar").innerHTML = "<span>" + leftHtml + '</span><span class="mono" style="opacity:0.9;">' + esc(rightText || "") + "</span>";
      }

      /* Tooltip */
      const tip = $("tooltip");
      function showTip(evt, html) { tip.innerHTML = html; tip.classList.add("visible"); moveTip(evt); }
      function moveTip(evt) {
        const w = tip.offsetWidth || 170, h = tip.offsetHeight || 50;
        let x = evt.clientX + 12, y = evt.clientY - h / 2;
        if (x + w > window.innerWidth - 10) x = evt.clientX - w - 12;
        if (y < 10) y = 10;
        tip.style.left = x + "px"; tip.style.top = y + "px";
      }
      function hideTip() { tip.classList.remove("visible"); }

      /* Tabs */
      function setTab(tab) {
        state.tab = tab;
        document.querySelectorAll(".tab-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
        $("tab-pipeline").classList.toggle("hidden", tab !== "pipeline");
        $("tab-events").classList.toggle("hidden", tab !== "events");
        $("tab-dlq").classList.toggle("hidden", tab !== "dlq");
      }

      /* HMAC-SHA256 */
      async function computeHmacHex(secret, message) {
        if (!window.crypto || !window.crypto.subtle) {
          throw new Error("WebCrypto API requires HTTPS or localhost to compute HMAC-SHA256.");
        }
        const enc = new TextEncoder();
        const key = await window.crypto.subtle.importKey(
          "raw", enc.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]
        );
        const sig = await window.crypto.subtle.sign("HMAC", key, enc.encode(message));
        return Array.from(new Uint8Array(sig)).map((b) => b.toString(16).padStart(2, "0")).join("");
      }

      /* Auto-poll */
      function updatePollBtn() {
        const btn = $("autopoll-btn");
        btn.classList.toggle("active-poll", state.autoPoll);
        btn.textContent = state.autoPoll ? "Auto-Poll: On" : "Auto-Poll: Off";
      }

      function ensurePollLoop() {
        if (state.pollHandle) return;
        state.pollHandle = setInterval(async () => {
          if (state.autoPoll || state.burstRemaining > 0) {
            await loadEvents(false);
            if (state.burstRemaining > 0) {
              state.burstRemaining--;
              if (state.summary.queued === 0 && state.burstRemaining < 4) state.burstRemaining = 0;
            }
          }
          if (!state.autoPoll && state.burstRemaining <= 0) {
            clearInterval(state.pollHandle);
            state.pollHandle = null;
          }
        }, 3000);
      }

      function startBurstPoll() {
        state.burstRemaining = 7;
        ensurePollLoop();
      }

      /* Filtering */
      function filteredEvents() {
        const q = state.search.trim().toLowerCase();
        return state.events.filter((ev) => {
          if (state.statusFilter !== "all" && ev.status !== state.statusFilter) return false;
          if (state.typeFilter !== "all" && ev.event_type !== state.typeFilter) return false;
          if (!q) return true;
          const hay = [ev.event_id, ev.event_type, ev.source, ev.status, ev.dlq_reason].join(" ").toLowerCase();
          return hay.indexOf(q) >= 0;
        });
      }

      function countsByStatus() {
        const c = { processed: 0, replayed_and_processed: 0, queued: 0, dead_lettered: 0 };
        state.events.forEach((ev) => {
          if (c[ev.status] !== undefined) c[ev.status]++;
        });
        return c;
      }

      /* KPIs */
      function renderKPIs() {
        const total = state.summary.total || 0;
        const proc = state.summary.processed || 0;
        const queued = state.summary.queued || 0;
        const dlq = state.summary.dead_lettered || 0;
        const pct = total > 0 ? Math.round((proc / total) * 100) : 0;

        $("nav-ev-count").textContent = String(total);
        const dlqBadge = $("nav-dlq-count");
        dlqBadge.textContent = String(dlq);
        dlqBadge.classList.toggle("dlq-hot", dlq > 0);

        $("kpi-total").textContent = fmtNum(total);
        $("kpi-total-chip").textContent = total >= 30 ? "Latest 30" : "Live audit";

        $("kpi-proc").textContent = fmtNum(proc);
        $("kpi-proc-chip").textContent = pct + "% rate";

        $("kpi-queued").textContent = fmtNum(queued);
        $("kpi-queued-chip").textContent = queued > 0 ? "In flight" : "Idle";

        $("kpi-dlq").textContent = fmtNum(dlq);
        $("kpi-dlq-chip").textContent = dlq > 0 ? "Replay ready" : "Clean";
      }

      /* Hero SVG: Flow Topology vs Delivery Trend */
      function renderHero() {
        const svg = $("hero-svg");
        const W = 760, H = 190;

        if (state.heroMode === "trend") {
          const ordered = state.events.slice().reverse();
          const pad = { t: 22, r: 24, b: 34, l: 42 };
          const plotW = W - pad.l - pad.r;
          const plotH = H - pad.t - pad.b;

          let pCount = 0, dCount = 0;
          const series = [{ lbl: "Start", p: 0, d: 0 }];
          ordered.forEach((ev) => {
            if (ev.status === "processed" || ev.status === "replayed_and_processed") pCount++;
            else if (ev.status === "dead_lettered") dCount++;
            series.push({ lbl: fmtTime(ev.received_at), p: pCount, d: dCount });
          });

          const maxVal = Math.max(pCount, dCount, 0);
          const axis = intAxis(maxVal, 4);
          const yScale = (v) => pad.t + plotH - (v / axis.max) * plotH;
          const xScale = (i) => pad.l + (i / Math.max(1, series.length - 1)) * plotW;

          let out = "";
          axis.ticks.forEach((tv) => {
            const y = yScale(tv);
            out += '<line x1="' + pad.l + '" y1="' + y.toFixed(1) + '" x2="' + (W - pad.r) + '" y2="' + y.toFixed(1) + '" stroke="rgba(255,255,255,0.18)" stroke-dasharray="3 4"/>';
            out += '<text x="' + (pad.l - 8) + '" y="' + (y + 3.5).toFixed(1) + '" text-anchor="end" fill="rgba(255,255,255,0.88)" font-size="10.5">' + tv + '</text>';
          });

          if (series.length <= 1) {
            out += '<text x="' + (W / 2) + '" y="' + (pad.t + plotH / 2) + '" text-anchor="middle" fill="rgba(255,255,255,0.9)" font-size="12.5" font-weight="600">Dispatch webhooks to plot cumulative Processed vs. DLQ trend</text>';
          } else {
            const pPts = series.map((s, i) => ({ x: xScale(i), y: yScale(s.p) }));
            const dPts = series.map((s, i) => ({ x: xScale(i), y: yScale(s.d) }));
            out += '<path d="' + smoothPath(pPts) + '" fill="none" stroke="#6ee7b7" stroke-width="2.7" stroke-linecap="round"/>';
            out += '<path d="' + smoothPath(dPts) + '" fill="none" stroke="#fca5a5" stroke-width="2.4" stroke-dasharray="6 4" stroke-linecap="round"/>';
            const step = Math.max(1, Math.ceil(series.length / 6));
            series.forEach((s, i) => {
              if (i === 0 || i === series.length - 1 || i % step === 0) {
                out += '<text x="' + xScale(i).toFixed(1) + '" y="' + (H - 12) + '" text-anchor="middle" fill="rgba(255,255,255,0.85)" font-size="10">' + esc(s.lbl) + '</text>';
              }
            });
            out += '<circle cx="' + (W - 210) + '" cy="10" r="4" fill="#6ee7b7"/><text x="' + (W - 201) + '" y="14" fill="#ffffff" font-size="10.5" font-weight="600">Processed (' + pCount + ')</text>';
            out += '<circle cx="' + (W - 102) + '" cy="10" r="4" fill="#fca5a5"/><text x="' + (W - 93) + '" y="14" fill="#ffffff" font-size="10.5" font-weight="600">DLQ (' + dCount + ')</text>';
          }
          svg.innerHTML = out;
          return;
        }

        /* Flow Topology SVG */
        const cloud = state.health && state.health.cloud ? state.health.cloud.toLowerCase() : "local";
        const brokerName = cloud === "gcp" ? "Cloud Pub/Sub" : cloud === "azure" ? "Service Bus" : "Async Broker";
        const storeName = cloud === "gcp" ? "Firestore" : cloud === "azure" ? "Cosmos DB" : "In-Memory";
        const s = state.summary;
        const maxAtt = state.events.reduce((m, e) => Math.max(m, Number(e.delivery_attempts || 0)), 0);

        const nodes = [
          { x: 10, y: 55, w: 118, h: 78, k: "INGESTION", t: "Webhook API", m: fmtNum(s.total) + " received", accent: "rgba(255,255,255,0.34)", target: "events:all" },
          { x: 156, y: 55, w: 122, h: 78, k: "SECURITY", t: "HMAC-SHA256", m: "401 gate", accent: "#fde68a", target: "modal" },
          { x: 306, y: 55, w: 136, h: 78, k: "QUEUE", t: brokerName, m: fmtNum(s.queued) + " queued", accent: s.queued > 0 ? "#fcd34d" : "rgba(255,255,255,0.34)", target: "events:queued" },
          { x: 470, y: 55, w: 118, h: 78, k: "CONSUMER", t: storeName, m: (maxAtt > 0 ? "max " + maxAtt + "x try" : "retry ready"), accent: "rgba(255,255,255,0.34)", target: "events:all" },
          { x: 624, y: 16, w: 126, h: 68, k: "SUCCEEDED", t: "Processed", m: fmtNum(s.processed), accent: "#6ee7b7", target: "events:processed" },
          { x: 624, y: 106, w: 126, h: 68, k: "QUARANTINE", t: "DLQ Sink", m: fmtNum(s.dead_lettered), accent: s.dead_lettered > 0 ? "#fca5a5" : "rgba(255,255,255,0.38)", target: "dlq" }
        ];

        let out = '<defs>' +
          '<marker id="rgArr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M 0 1 L 10 5 L 0 9 z" fill="rgba(255,255,255,0.82)"/></marker>' +
          '<marker id="rgArrOk" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M 0 1 L 10 5 L 0 9 z" fill="#6ee7b7"/></marker>' +
          '<marker id="rgArrErr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M 0 1 L 10 5 L 0 9 z" fill="#fca5a5"/></marker>' +
        '</defs>';

        out += '<line x1="128" y1="94" x2="152" y2="94" stroke="rgba(255,255,255,0.75)" stroke-width="2" marker-end="url(#rgArr)"/>';
        out += '<line x1="278" y1="94" x2="302" y2="94" stroke="rgba(255,255,255,0.75)" stroke-width="2" marker-end="url(#rgArr)"/>';
        out += '<line x1="442" y1="94" x2="466" y2="94" stroke="rgba(255,255,255,0.75)" stroke-width="2" marker-end="url(#rgArr)"/>';
        out += '<path d="M 588 84 C 606 84, 606 50, 620 50" fill="none" stroke="#6ee7b7" stroke-width="2.2" marker-end="url(#rgArrOk)"/>';
        out += '<path d="M 588 106 C 606 106, 606 140, 620 140" fill="none" stroke="#fca5a5" stroke-width="2.2" stroke-dasharray="5 3" marker-end="url(#rgArrErr)"/>';

        nodes.forEach((n) => {
          const cx = n.x + n.w / 2;
          const big = n.target === "events:processed" || n.target === "dlq";
          out += '<g class="topo-node" data-target="' + n.target + '" style="cursor:pointer;">';
          out += '<rect x="' + n.x + '" y="' + n.y + '" width="' + n.w + '" height="' + n.h + '" rx="12" fill="rgba(18,12,8,0.34)" stroke="' + n.accent + '" stroke-width="1.6"/>';
          out += '<text x="' + cx + '" y="' + (n.y + 19) + '" text-anchor="middle" fill="rgba(255,255,255,0.78)" font-size="8.8" font-weight="700" letter-spacing="0.06em">' + esc(n.k) + '</text>';
          out += '<text x="' + cx + '" y="' + (n.y + 38) + '" text-anchor="middle" fill="#ffffff" font-size="11.5" font-weight="700">' + esc(n.t) + '</text>';
          out += '<text x="' + cx + '" y="' + (n.y + (big ? 58 : 60)) + '" text-anchor="middle" fill="' + (n.target === "events:processed" ? "#6ee7b7" : n.target === "dlq" && s.dead_lettered > 0 ? "#fca5a5" : "#fed7aa") + '" font-size="' + (big ? "14" : "10.8") + '" font-weight="700">' + esc(n.m) + '</text>';
          out += '</g>';
        });
        svg.innerHTML = out;
        svg.querySelectorAll(".topo-node").forEach((el) => {
          el.addEventListener("click", () => {
            const tgt = el.dataset.target;
            if (tgt === "modal") openModal();
            else if (tgt === "dlq") setTab("dlq");
            else if (tgt.indexOf("events:") === 0) {
              state.statusFilter = tgt.split(":")[1];
              $("ev-status-filter").value = state.statusFilter;
              setTab("events");
              renderEvents();
            }
          });
        });
      }

      /* Status Breakdown Bar Chart */
      function renderBarChart() {
        const svg = $("bar-svg");
        const counts = countsByStatus();
        const bars = [
          { key: "processed", lines: ["Processed"], val: counts.processed, color: "#10b981" },
          { key: "replayed_and_processed", lines: ["Replayed"], val: counts.replayed_and_processed, color: "#0ea5e9" },
          { key: "queued", lines: ["Queued"], val: counts.queued, color: "#f59e0b" },
          { key: "dead_lettered", lines: ["Dead-", "Lettered"], val: counts.dead_lettered, color: "#ef4444" }
        ];
        const W = 460, H = 196;
        const pad = { t: 18, r: 14, b: 44, l: 34 };
        const plotW = W - pad.l - pad.r;
        const plotH = H - pad.t - pad.b;
        const axis = intAxis(Math.max.apply(null, bars.map((b) => b.val).concat([0])), 4);
        const yScale = (v) => pad.t + plotH - (v / axis.max) * plotH;

        let out = "";
        axis.ticks.forEach((tv) => {
          const y = yScale(tv);
          out += '<line x1="' + pad.l + '" y1="' + y.toFixed(1) + '" x2="' + (W - pad.r) + '" y2="' + y.toFixed(1) + '" stroke="var(--border)" stroke-width="1"/>';
          out += '<text x="' + (pad.l - 7) + '" y="' + (y + 3.5).toFixed(1) + '" text-anchor="end" fill="var(--muted)" font-size="10.5">' + tv + '</text>';
        });
        const slotW = plotW / bars.length;
        const barW = Math.min(60, slotW * 0.56);
        bars.forEach((b, i) => {
          const cx = pad.l + i * slotW + slotW / 2;
          const x = cx - barW / 2;
          const y = yScale(b.val);
          const h = b.val > 0 ? Math.max(6, yScale(0) - y) : 2;
          const by = b.val > 0 ? y : yScale(0) - 2;
          out += '<rect class="st-bar" data-status="' + b.key + '" x="' + x.toFixed(1) + '" y="' + by.toFixed(1) + '" width="' + barW.toFixed(1) + '" height="' + h.toFixed(1) + '" rx="6" fill="' + b.color + '" style="cursor:pointer;"/>';
          out += '<text x="' + cx.toFixed(1) + '" y="' + Math.max(12, by - 5).toFixed(1) + '" text-anchor="middle" fill="var(--text-2)" font-size="11.5" font-weight="700">' + b.val + '</text>';
          out += '<text x="' + cx.toFixed(1) + '" y="' + (H - 25) + '" text-anchor="middle" fill="var(--muted)" font-size="10.5" font-weight="600">' +
            b.lines.map((ln, idx) => '<tspan x="' + cx.toFixed(1) + '" dy="' + (idx === 0 ? 0 : 12) + '">' + esc(ln) + '</tspan>').join("") + '</text>';
        });
        svg.innerHTML = out;
        svg.querySelectorAll(".st-bar").forEach((el) => {
          el.addEventListener("click", () => {
            state.statusFilter = el.dataset.status;
            $("ev-status-filter").value = state.statusFilter;
            setTab("events");
            renderEvents();
          });
          el.addEventListener("mouseenter", (e) => {
            const found = bars.find((x) => x.key === el.dataset.status);
            showTip(e, "<strong>" + esc(el.dataset.status) + "</strong><br/>Events: <strong>" + (found ? found.val : 0) + "</strong>");
          });
          el.addEventListener("mousemove", moveTip);
          el.addEventListener("mouseleave", hideTip);
        });
      }

      /* Event Type Breakdown */
      function renderTypeBreakdown() {
        const el = $("type-breakdown");
        const counts = {};
        let attSum = 0, attN = 0;
        state.events.forEach((ev) => {
          counts[ev.event_type] = (counts[ev.event_type] || 0) + 1;
          if (ev.delivery_attempts != null) { attSum += Number(ev.delivery_attempts); attN++; }
        });
        $("avg-attempts").textContent = "Avg attempts: " + (attN > 0 ? (attSum / attN).toFixed(1) : "—");
        const entries = Object.entries(counts).sort((a, b) => b[1] - a[1]);
        if (!entries.length) {
          el.innerHTML = '<div class="empty-state" style="padding:18px 10px;"><p style="margin:0;">No webhook events ingested yet. Use the quick scenario buttons below or click <strong>+ Dispatch</strong>.</p></div>';
          return;
        }
        const total = state.events.length;
        const max = entries[0][1];
        el.innerHTML = entries.slice(0, 6).map(([k, v]) =>
          '<div class="bd-row">' +
            '<div class="bd-label"><span class="mono" style="font-weight:600;">' + esc(k) + '</span><strong class="tabular">' + v + ' (' + Math.round((v / total) * 100) + '%)</strong></div>' +
            '<div class="bd-track"><div class="bd-fill" style="width:' + ((v / max) * 100).toFixed(1) + '%;background:' + (k === "poison.pill" ? "var(--err)" : "var(--primary)") + ';"></div></div>' +
          '</div>'
        ).join("");
      }

      function populateTypeFilter() {
        const sel = $("ev-type-filter");
        const cur = state.typeFilter;
        const types = Array.from(new Set(state.events.map((e) => e.event_type))).sort();
        sel.innerHTML = '<option value="all">All event types</option>' +
          types.map((t) => '<option value="' + esc(t) + '">' + esc(t) + '</option>').join("");
        if (types.indexOf(cur) >= 0) sel.value = cur;
        else { state.typeFilter = "all"; sel.value = "all"; }
      }

      /* Events Tab */
      function renderEvents() {
        const list = filteredEvents();
        $("ev-count-label").textContent = list.length + (list.length === 1 ? " event" : " events");
        if (list.length && !list.some((e) => e.event_id === state.selected)) state.selected = list[0].event_id;
        if (!list.length) state.selected = null;

        const wrap = $("ev-wrap");
        if (!list.length) {
          wrap.innerHTML = '<div class="empty-state"><h4>No matching webhook events</h4><p>Clear filters or dispatch a signed webhook from the Pipeline tab.</p></div>';
        } else {
          wrap.innerHTML =
            '<table class="data-table"><thead><tr>' +
              '<th>Event</th><th>Source</th><th>Status</th><th>Attempts</th><th>Received</th><th>Actions</th>' +
            '</tr></thead><tbody>' +
            list.map((ev) => {
              const sel = ev.event_id === state.selected;
              return '<tr class="ev-row' + (sel ? ' selected' : '') + '" data-id="' + esc(ev.event_id) + '">' +
                '<td data-span="2"><div class="mono" style="font-weight:700;font-size:12px;">' + esc(ev.event_type) + '</div><div class="muted mono" style="font-size:10.5px;">' + esc(ev.event_id) + '</div></td>' +
                '<td data-label="Source">' + esc(ev.source || "-") + '</td>' +
                '<td data-label="Status">' + statusPill(ev.status) + '</td>' +
                '<td data-label="Attempts" class="tabular">' + fmtNum(ev.delivery_attempts) + '</td>' +
                '<td data-label="Received" class="tabular">' + esc(fmtDateTime(ev.received_at)) + '</td>' +
                '<td data-label="Actions" data-span="2"><div class="cell-actions">' +
                  '<button type="button" class="btn btn-xs btn-outline ev-insp" data-id="' + esc(ev.event_id) + '">Inspect</button>' +
                  (ev.status === "dead_lettered" ? '<button type="button" class="btn btn-xs btn-danger ev-replay" data-id="' + esc(ev.event_id) + '">Replay DLQ</button>' : '') +
                '</div></td>' +
              '</tr>';
            }).join("") +
            '</tbody></table>';

          wrap.querySelectorAll(".ev-row").forEach((tr) => {
            tr.addEventListener("click", (e) => {
              if (e.target.closest("button")) return;
              state.selected = tr.dataset.id;
              renderEvents();
            });
          });
          wrap.querySelectorAll(".ev-insp").forEach((b) => b.addEventListener("click", () => { state.selected = b.dataset.id; renderEvents(); }));
          wrap.querySelectorAll(".ev-replay").forEach((b) => b.addEventListener("click", () => replayEvent(b.dataset.id, b)));
        }

        const det = $("ev-detail");
        const rec = state.events.find((e) => e.event_id === state.selected);
        if (!rec) {
          det.innerHTML = '<div class="empty-state" style="padding:18px 10px;"><h4>Select an event above</h4><p style="margin:0;">Inspect its delivery lifecycle, retry count, DLQ reason, and signed payload.</p></div>';
          return;
        }
        const isDlq = rec.status === "dead_lettered";
        const isDone = rec.status === "processed" || rec.status === "replayed_and_processed";
        det.innerHTML =
          '<div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">' +
            '<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">' +
              '<h3 class="mono" style="margin:0;font-size:15.5px;">' + esc(rec.event_type) + '</h3>' +
              '<span class="pill pill-neutral mono">' + esc(rec.event_id) + '</span>' +
              statusPill(rec.status) +
            '</div>' +
            (isDlq ? '<button type="button" class="btn btn-sm btn-primary" id="det-replay-btn">Replay from DLQ</button>' : '') +
          '</div>' +
          '<div class="lifecycle">' +
            '<span class="lc-step lc-done">Received</span><span class="lc-arrow">&rarr;</span>' +
            '<span class="lc-step ' + (rec.status === "queued" ? "lc-warn" : "lc-done") + '">Queued</span><span class="lc-arrow">&rarr;</span>' +
            '<span class="lc-step ' + (rec.delivery_attempts > 1 ? "lc-warn" : isDone ? "lc-done" : "") + '">Attempts: ' + fmtNum(rec.delivery_attempts) + '</span><span class="lc-arrow">&rarr;</span>' +
            '<span class="lc-step ' + (isDlq ? "lc-err" : isDone ? "lc-done" : "") + '">' + (isDlq ? "Dead-Lettered" : isDone ? (rec.replayed ? "Replayed &amp; Processed" : "Processed") : "Awaiting Worker") + '</span>' +
          '</div>' +
          '<div class="meta-grid">' +
            '<div><div class="meta-k">Source</div><div class="meta-v">' + esc(rec.source || "-") + '</div></div>' +
            '<div><div class="meta-k">Cloud</div><div class="meta-v">' + esc((rec.cloud || "").toUpperCase()) + '</div></div>' +
            '<div><div class="meta-k">Received At</div><div class="meta-v tabular">' + esc(fmtDateTime(rec.received_at)) + '</div></div>' +
            '<div><div class="meta-k">Processed At</div><div class="meta-v tabular">' + esc(fmtDateTime(rec.processed_at)) + '</div></div>' +
            '<div><div class="meta-k">Dead-Lettered At</div><div class="meta-v tabular">' + esc(fmtDateTime(rec.dead_lettered_at)) + '</div></div>' +
            '<div><div class="meta-k">DLQ Reason</div><div class="meta-v">' + esc(rec.dlq_reason || "—") + '</div></div>' +
          '</div>' +
          '<strong style="font-size:11.5px;color:var(--text-2);">Webhook Payload</strong>' +
          '<pre>' + esc(JSON.stringify(rec.payload || {}, null, 2)) + '</pre>' +
          '<details><summary>Inspect full database record JSON</summary><pre>' + esc(JSON.stringify(rec, null, 2)) + '</pre></details>';
        if (isDlq && $("det-replay-btn")) {
          $("det-replay-btn").addEventListener("click", (e) => replayEvent(rec.event_id, e.currentTarget));
        }
      }

      /* DLQ Tab */
      function renderDLQ() {
        const items = state.events.filter((e) => e.status === "dead_lettered");
        const attTotal = items.reduce((acc, e) => acc + Number(e.delivery_attempts || 0), 0);
        $("dlq-summary-text").textContent = items.length + " quarantined event" + (items.length === 1 ? "" : "s") +
          (items.length ? " • " + attTotal + " total failed attempts absorbed" : " — pipeline healthy");
        $("replay-all-btn").disabled = items.length === 0;

        const wrap = $("dlq-wrap");
        if (!items.length) {
          wrap.innerHTML = '<div class="card"><div class="empty-state"><h4>Dead-Letter Queue is clean</h4><p>No poison-pill payloads are quarantined right now. Click <strong>Simulate Poison Pill</strong> to watch retries exhaust and route into DLQ quarantine.</p></div></div>';
          return;
        }
        wrap.innerHTML = '<div class="dlq-grid">' + items.map((ev) =>
          '<div class="dlq-card">' +
            '<div class="dlq-head">' +
              '<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">' +
                '<strong class="mono">' + esc(ev.event_type) + '</strong>' +
                '<span class="pill pill-neutral mono">' + esc(ev.event_id) + '</span>' +
                '<span class="pill pill-dlq">' + fmtNum(ev.delivery_attempts) + ' attempts</span>' +
              '</div>' +
              '<button type="button" class="btn btn-sm btn-primary dlq-rep-btn" data-id="' + esc(ev.event_id) + '">Replay from DLQ</button>' +
            '</div>' +
            '<div class="muted" style="font-size:11.5px;">Source: ' + esc(ev.source || "-") + ' &bull; Quarantined: ' + esc(fmtDateTime(ev.dead_lettered_at || ev.received_at)) + '</div>' +
            '<div class="dlq-reason">' + esc(ev.dlq_reason || "Max delivery attempts exceeded") + '</div>' +
            '<pre>' + esc(JSON.stringify(ev.payload || {}, null, 2)) + '</pre>' +
          '</div>'
        ).join("") + '</div>';
        wrap.querySelectorAll(".dlq-rep-btn").forEach((b) => b.addEventListener("click", () => replayEvent(b.dataset.id, b)));
      }

      function renderAll() {
        renderKPIs();
        renderHero();
        renderBarChart();
        renderTypeBreakdown();
        populateTypeFilter();
        renderEvents();
        renderDLQ();
      }

      /* API Actions */
      async function readJson(res) {
        const txt = await res.text();
        try { return JSON.parse(txt); } catch { return { detail: txt || res.statusText }; }
      }

      async function loadHealth() {
        try {
          const res = await fetch("/health");
          const data = await res.json();
          state.health = data;
          const cloud = String(data.cloud || "local").toUpperCase();
          $("cloud-label").textContent = cloud;
          $("cloud-pill").title = data.broker_backend + " + " + data.store_backend;
          $("backend-desc").textContent = cloud + " \u2022 " + data.broker_backend + " + " + data.store_backend;
          $("drain-btn").classList.toggle("hidden", cloud !== "AZURE");
          renderHero();
        } catch {
          $("cloud-label").textContent = "OFFLINE";
          $("cloud-dot").style.background = "#ef4444";
        }
      }

      async function loadEvents(showErr) {
        try {
          const res = await fetch("/events");
          const data = await readJson(res);
          if (!res.ok) throw new Error(data.detail || "Unable to fetch events");
          state.events = data.events || [];
          state.summary = data.summary || { total: state.events.length, processed: 0, queued: 0, dead_lettered: 0 };
          renderAll();
        } catch (err) {
          if (showErr) showToast(esc(err.message || "Error loading events."), "err");
        }
      }

      async function dispatchWebhook(opts, btnEl, errEl) {
        let parsedPayload;
        try {
          parsedPayload = typeof opts.payload === "string" ? JSON.parse(opts.payload) : opts.payload;
        } catch {
          const msg = "Invalid JSON in Webhook Payload box.";
          if (errEl) { errEl.textContent = msg; errEl.classList.remove("hidden"); }
          else showToast(msg, "err");
          return false;
        }
        if (errEl) errEl.classList.add("hidden");

        const bodyObj = { event_type: opts.eventType, source: opts.source, payload: parsedPayload };
        const rawBody = JSON.stringify(bodyObj);
        let sigHex;
        try {
          sigHex = opts.sigMode === "valid"
            ? await computeHmacHex(opts.secret || "whsec_multicloud_demo_secret", rawBody)
            : "0000deadbeefinvalid0000";
        } catch (err) {
          const msg = err.message || "HMAC signing failed.";
          if (errEl) { errEl.textContent = msg; errEl.classList.remove("hidden"); }
          else showToast(esc(msg), "err");
          return false;
        }

        const prev = btnEl ? btnEl.textContent : "";
        if (btnEl) { btnEl.disabled = true; btnEl.textContent = "Sending..."; }
        try {
          const res = await fetch("/webhooks/ingest", {
            method: "POST",
            headers: { "Content-Type": "application/json", "X-Webhook-Signature": "sha256=" + sigHex },
            body: rawBody
          });
          const data = await readJson(res);
          if (!res.ok) {
            const msg = "HTTP " + res.status + " Rejected: " + (data.detail || "Unauthorized");
            showToast(esc(msg), res.status === 401 ? "warn" : "err");
            setLastBar("<strong>Last Dispatch:</strong> " + esc(msg), opts.eventType);
            return false;
          }
          const msg = "HTTP " + res.status + " Accepted \u2022 " + data.event_id + " \u2022 " + (data.broker || "Broker") + " (" + data.status + ")";
          showToast(esc(msg), "ok");
          setLastBar("<strong>Last Dispatch:</strong> " + esc(msg), opts.eventType);
          await loadEvents(false);
          if (data.status === "queued") startBurstPoll();
          return true;
        } catch (err) {
          showToast(esc(err.message || "Network error during dispatch."), "err");
          return false;
        } finally {
          if (btnEl) { btnEl.disabled = false; btnEl.textContent = prev; }
        }
      }

      async function replayEvent(eventId, btnEl) {
        const prev = btnEl ? btnEl.textContent : "";
        if (btnEl) { btnEl.disabled = true; btnEl.textContent = "Replaying..."; }
        try {
          const res = await fetch("/dlq/" + encodeURIComponent(eventId) + "/replay", { method: "POST" });
          const data = await readJson(res);
          if (!res.ok) throw new Error(data.detail || "Replay failed");
          showToast("Replayed <strong>" + esc(eventId) + "</strong> &rarr; " + esc(data.status), "ok");
          setLastBar("<strong>DLQ Replay:</strong> " + esc(eventId) + " &rarr; " + esc(data.status), "replayed_and_processed");
          await loadEvents(false);
          return true;
        } catch (err) {
          showToast(esc(err.message || "Replay failed."), "err");
          return false;
        } finally {
          if (btnEl) { btnEl.disabled = false; btnEl.textContent = prev; }
        }
      }

      async function replayAllDLQ() {
        const items = state.events.filter((e) => e.status === "dead_lettered");
        if (!items.length) return;
        const btn = $("replay-all-btn");
        btn.disabled = true;
        let ok = 0;
        for (let i = 0; i < items.length; i++) {
          btn.textContent = "Replaying " + (i + 1) + "/" + items.length + "...";
          if (await replayEvent(items[i].event_id, null)) ok++;
        }
        btn.textContent = "Replay All DLQ";
        showToast("Batch replay finished: " + ok + "/" + items.length + " processed.", ok === items.length ? "ok" : "warn");
        await loadEvents(false);
      }

      async function drainAzureQueue() {
        const btn = $("drain-btn");
        btn.disabled = true;
        btn.textContent = "Draining...";
        try {
          const res = await fetch("/workers/azure-drain", { method: "POST" });
          const data = await readJson(res);
          if (!res.ok) throw new Error(data.detail || "Drain failed");
          showToast("Azure Service Bus drain complete: processed=" + (data.processed || 0) + ", dead_lettered=" + (data.dead_lettered || 0), "ok");
          await loadEvents(false);
        } catch (err) {
          showToast(esc(err.message || "Drain failed."), "err");
        } finally {
          btn.disabled = false;
          btn.textContent = "Drain Queue";
        }
      }

      function downloadCsv() {
        if (!state.events.length) { showToast("No events to export.", "warn"); return; }
        const q = (v) => '"' + String(v == null ? "" : v).replace(/"/g, '""') + '"';
        const lines = ["event_id,event_type,source,cloud,status,delivery_attempts,received_at,processed_at,dead_lettered_at,dlq_reason"];
        state.events.forEach((ev) => lines.push([
          q(ev.event_id), q(ev.event_type), q(ev.source), q(ev.cloud), q(ev.status),
          ev.delivery_attempts || 0, q(ev.received_at), q(ev.processed_at), q(ev.dead_lettered_at), q(ev.dlq_reason)
        ].join(",")));
        const blob = new Blob([lines.join(String.fromCharCode(10))], { type: "text/csv;charset=utf-8;" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url; a.download = "relaygate-webhook-events.csv";
        document.body.appendChild(a); a.click(); a.remove(); URL.revokeObjectURL(url);
      }

      /* Presets */
      function applyPreset(name) {
        $("m-err").classList.add("hidden");
        if (name === "poison") {
          $("m-type").value = "poison.pill";
          $("m-sig").value = "valid";
          $("m-payload").value = JSON.stringify({ order_id: "ORD-ERR-999", simulate_failure: true, reason: "Downstream ledger timeout simulation" }, null, 2);
        } else if (name === "order") {
          $("m-type").value = "order.fulfilled";
          $("m-sig").value = "valid";
          $("m-payload").value = JSON.stringify({ order_id: "ORD-2026-9012", carrier: "DHL-Express", region: "EMEA" }, null, 2);
        } else if (name === "tamper") {
          $("m-type").value = "payment.succeeded";
          $("m-sig").value = "invalid";
          $("m-payload").value = JSON.stringify({ order_id: "ORD-401-SEC", amount_usd: 9999.00, note: "HMAC tamper verification" }, null, 2);
        } else {
          $("m-type").value = "payment.succeeded";
          $("m-sig").value = "valid";
          $("m-payload").value = JSON.stringify({ order_id: "ORD-2026-8841", amount_usd: 249.00, customer: "enterprise-client" }, null, 2);
        }
      }

      const openModal = () => { $("m-err").classList.add("hidden"); $("dispatch-modal").classList.remove("hidden"); };
      const closeModal = () => $("dispatch-modal").classList.add("hidden");

      /* Wire UI */
      document.querySelectorAll(".tab-btn").forEach((b) => b.addEventListener("click", () => setTab(b.dataset.tab)));
      $("kpi-dlq-card").addEventListener("click", () => setTab("dlq"));
      $("theme-toggle").addEventListener("click", () => applyTheme(document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark"));
      $("toast-close").addEventListener("click", () => $("toast").classList.add("hidden"));
      $("sync-btn").addEventListener("click", async () => {
        $("sync-btn").disabled = true; $("sync-btn").textContent = "Syncing...";
        await loadEvents(true);
        $("sync-btn").disabled = false; $("sync-btn").textContent = "Sync";
      });
      $("autopoll-btn").addEventListener("click", () => {
        state.autoPoll = !state.autoPoll;
        updatePollBtn();
        if (state.autoPoll) ensurePollLoop();
      });
      $("drain-btn").addEventListener("click", drainAzureQueue);

      document.querySelectorAll(".seg-btn").forEach((b) => {
        b.addEventListener("click", () => {
          state.heroMode = b.dataset.mode;
          document.querySelectorAll(".seg-btn").forEach((x) => x.classList.toggle("active", x === b));
          renderHero();
        });
      });

      $("open-dispatch-btn").addEventListener("click", openModal);
      $("hero-dispatch-btn").addEventListener("click", openModal);
      $("close-modal-btn").addEventListener("click", closeModal);
      $("cancel-modal-btn").addEventListener("click", closeModal);
      $("dispatch-modal").addEventListener("click", (e) => { if (e.target === $("dispatch-modal")) closeModal(); });

      document.querySelectorAll(".preset-chip").forEach((b) => b.addEventListener("click", () => applyPreset(b.dataset.preset)));

      $("format-json-btn").addEventListener("click", () => {
        try {
          $("m-payload").value = JSON.stringify(JSON.parse($("m-payload").value), null, 2);
          $("m-err").classList.add("hidden");
        } catch {
          $("m-err").textContent = "Cannot format: invalid JSON.";
          $("m-err").classList.remove("hidden");
        }
      });

      $("dispatch-form").addEventListener("submit", async (e) => {
        e.preventDefault();
        const ok = await dispatchWebhook({
          eventType: $("m-type").value.trim(),
          source: $("m-source").value.trim() || "relaygate-live-ui",
          sigMode: $("m-sig").value,
          secret: $("m-secret").value,
          payload: $("m-payload").value
        }, $("m-submit"), $("m-err"));
        if (ok) closeModal();
      });

      const sendPoison = (btn) => dispatchWebhook({
        eventType: "poison.pill", source: "relaygate-live-ui", sigMode: "valid",
        secret: "whsec_multicloud_demo_secret",
        payload: { order_id: "ORD-ERR-999", simulate_failure: true, reason: "Downstream ledger timeout simulation" }
      }, btn, null);

      $("q-valid-btn").addEventListener("click", (e) => dispatchWebhook({
        eventType: "payment.succeeded", source: "relaygate-live-ui", sigMode: "valid",
        secret: "whsec_multicloud_demo_secret",
        payload: { order_id: "ORD-2026-8841", amount_usd: 249.00, customer: "enterprise-client" }
      }, e.currentTarget, null));

      $("q-tamper-btn").addEventListener("click", (e) => dispatchWebhook({
        eventType: "payment.succeeded", source: "relaygate-live-ui", sigMode: "invalid",
        secret: "whsec_multicloud_demo_secret",
        payload: { order_id: "ORD-401-SEC", amount_usd: 9999.00, note: "HMAC tamper verification" }
      }, e.currentTarget, null));

      $("q-poison-btn").addEventListener("click", (e) => sendPoison(e.currentTarget));
      $("hero-poison-btn").addEventListener("click", (e) => sendPoison(e.currentTarget));
      $("dlq-sim-btn").addEventListener("click", (e) => sendPoison(e.currentTarget));
      $("replay-all-btn").addEventListener("click", replayAllDLQ);

      $("ev-search").addEventListener("input", (e) => { state.search = e.target.value; renderEvents(); });
      $("ev-status-filter").addEventListener("change", (e) => { state.statusFilter = e.target.value; renderEvents(); });
      $("ev-type-filter").addEventListener("change", (e) => { state.typeFilter = e.target.value; renderEvents(); });
      $("export-csv-btn").addEventListener("click", downloadCsv);

      document.addEventListener("keydown", (e) => {
        const tag = (document.activeElement && document.activeElement.tagName) || "";
        const typing = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";
        if (e.key === "Escape") { closeModal(); return; }
        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
          e.preventDefault(); setTab("events"); $("ev-search").focus(); return;
        }
        if (!typing && state.tab === "events" && (e.key === "j" || e.key === "k")) {
          const list = filteredEvents();
          if (!list.length) return;
          const idx = Math.max(0, list.findIndex((x) => x.event_id === state.selected));
          const next = e.key === "j" ? Math.min(list.length - 1, idx + 1) : Math.max(0, idx - 1);
          state.selected = list[next].event_id;
          renderEvents();
        }
      });

      /* Init */
      try { applyTheme(localStorage.getItem("relaygate_theme") || "light"); } catch { applyTheme("light"); }
      loadHealth();
      loadEvents(true);
    })();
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
