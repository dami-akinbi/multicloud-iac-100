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

MINIMAL_UI_HTML = r"""
<!DOCTYPE html>
<html lang="en" data-theme="light">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Website Uptime &amp; Content Integrity Monitor — PulseGuard</title>
  <style>
    :root {
      --bg: #f4f3f8;
      --surface: #ffffff;
      --surface-2: #eceaf5;
      --surface-hover: #f7f6fc;
      --border: #dcd8ea;
      --border-strong: #c0b8da;
      --text: #141024;
      --text-2: #3b3554;
      --muted: #5f5878;
      --track: #e4e0f0;
      --primary: #6d28d9;
      --primary-hover: #5b21b6;
      --primary-soft: rgba(109, 40, 217, 0.10);
      --hero-1: #5b21b6;
      --hero-2: #4c1d95;
      --hero-3: #2e1065;
      --ok: #047857;
      --ok-soft: rgba(16, 185, 129, 0.13);
      --warn: #b45309;
      --warn-soft: rgba(245, 158, 11, 0.15);
      --err: #b91c1c;
      --err-soft: rgba(220, 38, 38, 0.12);
      --defaced: #9f1239;
      --defaced-soft: rgba(225, 29, 72, 0.13);
      --info: #0369a1;
      --info-soft: rgba(14, 165, 233, 0.13);
      --code-bg: #120e21;
      --code-text: #e6e1f7;
      --shadow-sm: 0 1px 2px rgba(20, 16, 36, 0.05);
      --shadow-lg: 0 24px 58px rgba(20, 16, 36, 0.25);
      --radius: 15px;
      --font: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    }

    html[data-theme="dark"] {
      --bg: #0b0914;
      --surface: #141122;
      --surface-2: #1f1a33;
      --surface-hover: #19152b;
      --border: #2c2545;
      --border-strong: #423868;
      --text: #f3f1fa;
      --text-2: #d2cbe8;
      --muted: #988eb8;
      --track: #241e3a;
      --primary: #a78bfa;
      --primary-hover: #c4b5fd;
      --primary-soft: rgba(167, 139, 250, 0.15);
      --hero-1: #3b0764;
      --hero-2: #2e1065;
      --hero-3: #140b2d;
      --ok: #34d399;
      --ok-soft: rgba(16, 185, 129, 0.17);
      --warn: #fbbf24;
      --warn-soft: rgba(245, 158, 11, 0.18);
      --err: #f87171;
      --err-soft: rgba(239, 68, 68, 0.20);
      --defaced: #fb7185;
      --defaced-soft: rgba(244, 63, 94, 0.20);
      --info: #38bdf8;
      --info-soft: rgba(56, 189, 248, 0.17);
      --code-bg: #07050d;
      --code-text: #dfd9f2;
      --shadow-sm: 0 1px 2px rgba(0, 0, 0, 0.45);
      --shadow-lg: 0 24px 62px rgba(0, 0, 0, 0.72);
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

    /* Topbar */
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
      background: linear-gradient(135deg, #8b5cf6, #5b21b6);
      display: flex;
      align-items: center;
      justify-content: center;
      color: #ffffff;
      box-shadow: 0 4px 12px rgba(109, 40, 217, 0.30);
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
    .tab-count.hot-alert { background: var(--err-soft); color: var(--err); }
    .tab-btn.active .tab-count { background: rgba(109, 40, 217, 0.16); color: var(--primary); }
    html[data-theme="dark"] .tab-btn.active .tab-count { background: rgba(167, 139, 250, 0.22); }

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
    button { font-family: var(--font); cursor: pointer; transition: 0.15s ease; }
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
    html[data-theme="dark"] .btn-primary { color: #1e1b4b; font-weight: 700; }
    .btn-outline { background: var(--surface); border-color: var(--border); color: var(--text); }
    .btn-outline:hover:not(:disabled) { background: var(--surface-2); border-color: var(--border-strong); }
    .btn-ok { background: var(--ok-soft); border-color: rgba(16, 185, 129, 0.36); color: var(--ok); }
    .btn-ok:hover:not(:disabled) { background: rgba(16, 185, 129, 0.22); }
    .btn-warn { background: var(--warn-soft); border-color: rgba(245, 158, 11, 0.38); color: var(--warn); }
    .btn-warn:hover:not(:disabled) { background: rgba(245, 158, 11, 0.25); }
    .btn-defaced { background: var(--defaced-soft); border-color: rgba(225, 29, 72, 0.36); color: var(--defaced); }
    .btn-defaced:hover:not(:disabled) { background: rgba(225, 29, 72, 0.22); }
    .btn-danger { background: var(--err-soft); border-color: rgba(220, 38, 38, 0.36); color: var(--err); }
    .btn-danger:hover:not(:disabled) { background: rgba(220, 38, 38, 0.22); }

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
    .toast-info { border-color: rgba(109, 40, 217, 0.35); background: var(--primary-soft); }
    .toast-ok { border-color: rgba(16, 185, 129, 0.38); background: var(--ok-soft); }
    .toast-warn { border-color: rgba(245, 158, 11, 0.42); background: var(--warn-soft); }
    .toast-err { border-color: rgba(220, 38, 38, 0.45); background: var(--err-soft); }
    .toast-close { background: transparent; border: none; color: var(--muted); font-size: 17px; padding: 0 4px; line-height: 1; }

    /* Hero Card */
    .hero {
      border-radius: 18px;
      padding: 18px 20px 14px;
      background: linear-gradient(135deg, var(--hero-1) 0%, var(--hero-2) 52%, var(--hero-3) 100%);
      color: #ffffff;
      box-shadow: 0 12px 28px rgba(46, 16, 101, 0.28);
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
      background: rgba(255, 255, 255, 0.15);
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
    }
    .seg-btn.active { background: #ffffff; color: #4c1d95; }
    .hero-btn {
      height: 29px;
      padding: 0 11px;
      border-radius: 8px;
      border: 1px solid rgba(255, 255, 255, 0.34);
      background: rgba(255, 255, 255, 0.14);
      color: #ffffff;
      font-family: var(--font);
      font-size: 11.5px;
      font-weight: 600;
      white-space: nowrap;
    }
    .hero-btn:hover:not(:disabled) { background: rgba(255, 255, 255, 0.24); }
    .hero-btn-solid { background: #ffffff; color: #4c1d95; border-color: #ffffff; font-weight: 700; }
    .hero-btn-solid:hover:not(:disabled) { background: #f5f3ff; }

    .chart-svg { width: 100%; height: auto; display: block; }
    .last-bar {
      margin-top: 10px;
      padding: 8px 11px;
      border-radius: 10px;
      background: rgba(0, 0, 0, 0.24);
      border: 1px solid rgba(255, 255, 255, 0.17);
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
    .kpi-val { font-size: 20px; font-weight: 750; letter-spacing: -0.025em; line-height: 1.1; white-space: nowrap; }
    .kpi-chip { font-size: 10.5px; font-weight: 700; padding: 2px 7px; border-radius: 999px; white-space: nowrap; }

    /* Cards & Grids */
    .grid-2 { display: grid; grid-template-columns: minmax(0, 1.05fr) minmax(0, 1fr); gap: 14px; margin-bottom: 14px; }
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

    /* Fault Injection Strip */
    .fault-strip { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
    .fault-btns { display: flex; gap: 7px; flex-wrap: wrap; margin-top: 10px; }
    .hint-line { margin-top: 9px; font-size: 11.3px; color: var(--muted); }

    /* Breakdown Bars */
    .bd-row { margin-bottom: 11px; }
    .bd-row:last-child { margin-bottom: 0; }
    .bd-label { display: flex; justify-content: space-between; font-size: 11.8px; margin-bottom: 4px; gap: 8px; }
    .bd-track { height: 8px; border-radius: 999px; background: var(--track); overflow: hidden; }
    .bd-fill { height: 100%; border-radius: 999px; }

    /* Pills */
    .pill {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      font-size: 10.2px;
      font-weight: 700;
      padding: 2px 7px;
      border-radius: 999px;
      white-space: nowrap;
      text-transform: uppercase;
      letter-spacing: 0.02em;
    }
    .pill-ok { background: var(--ok-soft); color: var(--ok); }
    .pill-warn { background: var(--warn-soft); color: var(--warn); }
    .pill-defaced { background: var(--defaced-soft); color: var(--defaced); }
    .pill-err { background: var(--err-soft); color: var(--err); }
    .pill-info { background: var(--info-soft); color: var(--info); }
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
    .f-input { flex: 1; min-width: 150px; max-width: 250px; }
    .f-input:focus, .f-select:focus { outline: none; border-color: var(--primary); box-shadow: 0 0 0 3px var(--primary-soft); }

    /* Table -> Cards */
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
    .meta-grid {
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 9px;
      padding: 11px 12px;
      border-radius: 12px;
      background: var(--surface-hover);
      border: 1px solid var(--border);
      margin: 12px 0;
    }
    .meta-k { font-size: 10px; text-transform: uppercase; letter-spacing: 0.04em; color: var(--muted); font-weight: 700; }
    .meta-v { font-size: 12px; font-weight: 700; margin-top: 2px; word-break: break-word; }

    .meter-wrap {
      padding: 11px 13px;
      border-radius: 11px;
      background: var(--surface-hover);
      border: 1px solid var(--border);
      margin-bottom: 8px;
    }

    /* Incidents Feed */
    .inc-list { display: flex; flex-direction: column; gap: 10px; }
    .inc-card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-left: 4px solid var(--err);
      border-radius: 12px;
      padding: 13px 15px;
      box-shadow: var(--shadow-sm);
    }
    .inc-card.sev-warn { border-left-color: var(--warn); }
    .inc-card.type-defaced { border-left-color: var(--defaced); }
    .inc-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; margin-bottom: 6px; }
    .inc-summary { font-size: 12.6px; color: var(--text); margin: 0 0 6px; }
    .inc-meta { font-size: 11px; color: var(--muted); display: flex; gap: 12px; flex-wrap: wrap; }

    pre {
      background: var(--code-bg);
      color: var(--code-text);
      padding: 10px 11px;
      border-radius: 9px;
      overflow-x: auto;
      font-family: var(--mono);
      font-size: 11.4px;
      line-height: 1.45;
      margin: 6px 0 0;
    }
    details summary { cursor: pointer; font-size: 12px; font-weight: 600; color: var(--primary); margin-top: 9px; }

    .cap-banner {
      padding: 9px 12px;
      border-radius: 10px;
      border: 1px solid rgba(245, 158, 11, 0.36);
      background: var(--warn-soft);
      color: var(--warn);
      font-size: 12px;
      font-weight: 600;
      margin-bottom: 12px;
    }

    /* Empty State */
    .empty-state { display: flex; flex-direction: column; align-items: center; text-align: center; padding: 24px 14px; color: var(--muted); }
    .empty-state h4 { margin: 0 0 4px; font-size: 13.5px; color: var(--text); }
    .empty-state p { margin: 0 0 11px; font-size: 12px; max-width: 390px; }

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
      background: #141024;
      color: #f3f1fa;
      border: 1px solid #423868;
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
      background: rgba(11, 9, 20, 0.66);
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
    .modal-sm { max-width: 420px; }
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
    .field input[type="text"], .field input[type="number"] {
      width: 100%;
      padding: 8px 10px;
      border-radius: 9px;
      border: 1px solid var(--border-strong);
      background: var(--surface);
      color: var(--text);
      font-family: var(--font);
      font-size: 12.6px;
    }
    .field input:focus { outline: none; border-color: var(--primary); box-shadow: 0 0 0 3px var(--primary-soft); }
    .sla-chips { display: flex; gap: 5px; margin-top: 6px; flex-wrap: wrap; }
    .sla-hint { font-size: 11.2px; margin-top: 6px; padding: 6px 9px; border-radius: 8px; }
    .sla-hint.ok { background: var(--ok-soft); color: var(--ok); }
    .sla-hint.warn { background: var(--warn-soft); color: var(--warn); }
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
            <path d="M22 12h-4l-3 9L9 3l-3 9H2"/>
          </svg>
        </div>
        <div>
          <div class="brand-name">PulseGuard</div>
          <div class="brand-sub">Project 005</div>
        </div>
      </div>

      <nav class="nav-tabs" aria-label="Primary navigation">
        <button type="button" class="tab-btn active" data-tab="overview">Overview</button>
        <button type="button" class="tab-btn" data-tab="monitors">Monitors <span class="tab-count" id="nav-mon-count">0</span></button>
        <button type="button" class="tab-btn" data-tab="incidents">Incidents <span class="tab-count" id="nav-inc-count">0</span></button>
      </nav>

      <div class="top-actions">
        <span class="cloud-pill" id="cloud-pill" title="Detecting synthetic monitoring engine">
          <span class="dot" id="cloud-dot" style="background:#10b981;"></span>
          <span id="cloud-label">LOADING</span>
        </span>
        <button type="button" class="btn btn-icon btn-outline" id="theme-toggle" title="Toggle light/dark theme" aria-label="Toggle light/dark theme">
          <svg id="icon-sun" class="hidden" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l1.41 1.41"/></svg>
          <svg id="icon-moon" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/></svg>
        </button>
        <button type="button" class="btn btn-sm btn-outline" id="sweep-top-btn">Sweep All</button>
        <button type="button" class="btn btn-primary" id="open-add-btn">+ Add Monitor</button>
      </div>
    </div>
    <div class="subbar">
      <span id="backend-desc">Website Uptime, Latency &amp; Content Integrity Monitor</span>
      <span><a href="/docs" target="_blank" rel="noopener">Swagger</a> &bull; <a href="/health" target="_blank" rel="noopener">Health JSON</a></span>
    </div>
  </header>

  <main class="main">
    <div id="toast" class="toast toast-info hidden" role="status">
      <span id="toast-text"></span>
      <button type="button" class="toast-close" id="toast-close" aria-label="Dismiss">&times;</button>
    </div>

    <!-- OVERVIEW TAB -->
    <section id="tab-overview">
      <div class="hero">
        <div class="hero-top">
          <div>
            <h1 class="hero-title">Website Uptime, Latency &amp; Content Integrity Monitor</h1>
            <div class="hero-sub">Synthetic HTTP probing, latency SLA verification, and silent content-defacement detection (even on HTTP 200)</div>
          </div>
          <div class="hero-controls">
            <div class="seg-toggle" role="group" aria-label="Hero visualization">
              <button type="button" class="seg-btn active" data-mode="flow">Probe Flow</button>
              <button type="button" class="seg-btn" data-mode="latency">Latency vs SLA</button>
            </div>
            <button type="button" class="hero-btn" id="hero-sweep-btn">Run Sweep</button>
            <button type="button" class="hero-btn hero-btn-solid" id="hero-add-btn">+ Add Monitor</button>
          </div>
        </div>

        <svg class="chart-svg" id="hero-svg" viewBox="0 0 760 178" role="img" aria-label="Synthetic probe pipeline visualization"></svg>
        <div class="last-bar" id="last-action-bar">
          <span>Synthetic probe engine standing by &mdash; verifies <strong>HTTP status</strong>, <strong>keyword SHA-256</strong>, and <strong>latency SLA</strong>.</span>
          <span class="mono" style="opacity:0.9;">/demo/target ready</span>
        </div>
      </div>

      <div class="kpi-grid">
        <div class="kpi-card">
          <div class="kpi-icon" style="background:var(--primary-soft);color:var(--primary);">
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><line x1="2" y1="12" x2="22" y2="12"/><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/></svg>
          </div>
          <div class="kpi-label">Monitored Endpoints</div>
          <div class="kpi-bottom">
            <div class="kpi-val tabular" id="kpi-monitors">0</div>
            <span class="kpi-chip" style="background:var(--primary-soft);color:var(--primary);" id="kpi-monitors-chip">0 healthy</span>
          </div>
        </div>

        <div class="kpi-card">
          <div class="kpi-icon" style="background:var(--ok-soft);color:var(--ok);">
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="m9 12 2 2 4-4"/></svg>
          </div>
          <div class="kpi-label">Availability SLA</div>
          <div class="kpi-bottom">
            <div class="kpi-val tabular" id="kpi-sla">100.0%</div>
            <span class="kpi-chip" style="background:var(--ok-soft);color:var(--ok);" id="kpi-sla-chip">PASS</span>
          </div>
        </div>

        <div class="kpi-card">
          <div class="kpi-icon" style="background:var(--info-soft);color:var(--info);">
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>
          </div>
          <div class="kpi-label">Avg Latency</div>
          <div class="kpi-bottom">
            <div class="kpi-val tabular" id="kpi-latency">0 ms</div>
            <span class="kpi-chip" style="background:var(--info-soft);color:var(--info);" id="kpi-latency-chip">No checks</span>
          </div>
        </div>

        <div class="kpi-card clickable" id="kpi-incidents-card" title="View logged incident alerts">
          <div class="kpi-icon" style="background:var(--err-soft);color:var(--err);">
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>
          </div>
          <div class="kpi-label">Logged Incidents</div>
          <div class="kpi-bottom">
            <div class="kpi-val tabular" id="kpi-incidents">0</div>
            <span class="kpi-chip" style="background:var(--ok-soft);color:var(--ok);" id="kpi-incidents-chip">All healthy</span>
          </div>
        </div>
      </div>

      <div class="grid-2">
        <div class="card">
          <div class="card-head">
            <div>
              <h2 class="card-title">Endpoint Health Breakdown</h2>
              <p class="card-sub">Click any status bar to filter endpoints in the Monitors tab</p>
            </div>
            <span class="pill pill-neutral tabular" id="health-ratio-pill">0 healthy</span>
          </div>
          <svg class="chart-svg" id="health-svg" viewBox="0 0 460 186" role="img" aria-label="Monitored endpoints by health status"></svg>
        </div>

        <div class="card">
          <div class="card-head">
            <div>
              <h2 class="card-title">Incident Mix &amp; Severity</h2>
              <p class="card-sub">Breakdown across historical alerts stored by the sweep ledger</p>
            </div>
          </div>
          <div id="incident-mix"></div>
        </div>
      </div>

      <div class="card">
        <div class="fault-strip">
          <div>
            <h2 class="card-title">Live Target Fault Injection (<code class="mono">/demo/target</code>)</h2>
            <p class="card-sub">Switches the built-in target endpoint mode and immediately runs a full synthetic sweep</p>
          </div>
          <span class="pill pill-neutral" id="target-mode-pill">Mode: not set this session</span>
        </div>
        <div class="fault-btns">
          <button type="button" class="btn btn-sm btn-ok" id="m-healthy-btn">1. Healthy (200 OK)</button>
          <button type="button" class="btn btn-sm btn-warn" id="m-slow-btn">2. Latency Spike (~550ms)</button>
          <button type="button" class="btn btn-sm btn-defaced" id="m-defaced-btn">3. Silent Defacement</button>
          <button type="button" class="btn btn-sm btn-danger" id="m-down-btn">4. 503 Outage</button>
          <button type="button" class="btn btn-sm btn-outline" id="q-sweep-btn">Run Full Sweep</button>
          <button type="button" class="btn btn-sm btn-outline" id="q-reset-btn">Reset Ledger&hellip;</button>
        </div>
        <div class="hint-line">Tip: <code class="mono">/demo/target</code> slow mode adds ~550 ms delay &mdash; register a target with <strong>&lt;550 ms SLA</strong> (e.g., 400 ms) to trigger <code class="mono">LATENCY_SLA_BREACH</code>.</div>
      </div>
    </section>

    <!-- MONITORS TAB -->
    <section id="tab-monitors" class="hidden">
      <div class="bar-row">
        <input type="text" class="f-input" id="m-search" placeholder="Search name, URL, keyword... (Ctrl+K)" />
        <select class="f-select" id="m-status-filter" aria-label="Filter by status">
          <option value="all">All statuses</option>
          <option value="HEALTHY">HEALTHY</option>
          <option value="LATENCY_SLA_BREACH">LATENCY_SLA_BREACH</option>
          <option value="DEFACEMENT_DETECTED">DEFACEMENT_DETECTED</option>
          <option value="DOWN">DOWN</option>
        </select>
        <button type="button" class="btn btn-sm btn-outline" id="m-export-btn">Export CSV</button>
      </div>

      <div class="table-card">
        <div class="table-head">
          <span id="m-count-label">0 endpoints</span>
          <span class="muted" style="font-size:11px;font-weight:500;">Live HTTP, SLA &amp; keyword status &bull; Keys: j / k</span>
        </div>
        <div id="m-wrap"></div>
      </div>

      <div class="card" id="m-detail"></div>
    </section>

    <!-- INCIDENTS TAB -->
    <section id="tab-incidents" class="hidden">
      <div class="bar-row">
        <input type="text" class="f-input" id="i-search" placeholder="Search incident summary or endpoint..." />
        <select class="f-select" id="i-sev-filter" aria-label="Filter by severity">
          <option value="all">All severities</option>
          <option value="CRITICAL">CRITICAL</option>
          <option value="WARNING">WARNING</option>
        </select>
        <select class="f-select" id="i-type-filter" aria-label="Filter by incident type">
          <option value="all">All incident types</option>
          <option value="DEFACEMENT_DETECTED">DEFACEMENT_DETECTED</option>
          <option value="DOWN">DOWN</option>
          <option value="LATENCY_SLA_BREACH">LATENCY_SLA_BREACH</option>
        </select>
        <button type="button" class="btn btn-sm btn-outline" id="i-export-btn">Export CSV</button>
        <button type="button" class="btn btn-sm btn-outline" id="i-reset-btn">Reset Ledger&hellip;</button>
      </div>

      <div id="i-cap-banner" class="cap-banner hidden"></div>
      <div style="font-size:12px;font-weight:700;margin-bottom:9px;" id="i-count-label">0 incidents shown</div>
      <div id="i-wrap"></div>
    </section>
  </main>

  <footer class="footer">
    <span>Project 005 &bull; <code class="mono">005-website-uptime-content-monitor</code></span>
    <span><a href="/docs" target="_blank" rel="noopener">Swagger API Docs</a> &bull; <a href="/health" target="_blank" rel="noopener">Health JSON</a></span>
  </footer>

  <!-- ADD / EDIT MONITOR MODAL -->
  <div class="modal-backdrop hidden" id="add-modal" role="dialog" aria-modal="true" aria-labelledby="add-modal-title">
    <div class="modal">
      <div class="modal-head">
        <h3 id="add-modal-title">Register &amp; Probe Endpoint</h3>
        <button type="button" class="toast-close" id="close-add-modal" aria-label="Close modal">&times;</button>
      </div>
      <form id="add-form" novalidate>
        <div class="modal-body">
          <div style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:0.04em;color:var(--muted);margin-bottom:6px;">Scenario Presets</div>
          <div class="preset-grid">
            <button type="button" class="preset-chip" data-preset="demo400">Storefront (400 ms SLA)<span>Triggers slow, defaced &amp; 503 faults</span></button>
            <button type="button" class="preset-chip" data-preset="strict200">Strict SLA (200 ms)<span>Ultra-sensitive latency monitor</span></button>
            <button type="button" class="preset-chip" data-preset="localsim">Local Sim Target<span>local://demo-target (zero network)</span></button>
            <button type="button" class="preset-chip" data-preset="custom">Custom HTTPS Site<span>Enter any external URL &amp; keyword</span></button>
          </div>

          <div id="f-err" class="form-error hidden" role="alert"></div>

          <div class="field-row">
            <div class="field">
              <label for="f-name">Endpoint Label</label>
              <input id="f-name" type="text" value="Storefront Checkout Portal" maxlength="100" required />
            </div>
            <div class="field">
              <label for="f-keyword">Required Content Keyword</label>
              <input id="f-keyword" type="text" value="STOREFRONT_OPERATIONAL" maxlength="200" placeholder="Leave blank for HTTP-only" />
            </div>
          </div>

          <div class="field">
            <label for="f-url">Target URL</label>
            <input id="f-url" type="text" value="" maxlength="500" placeholder="https://example.com/health" required />
          </div>

          <div class="field">
            <label for="f-sla">
              <span>Max Latency SLA (ms)</span>
              <span class="muted" style="font-weight:500;font-size:11px;">Range: 50 &ndash; 15000 ms</span>
            </label>
            <input id="f-sla" type="number" min="50" max="15000" value="400" required />
            <div class="sla-chips">
              <button type="button" class="btn btn-xs btn-outline sla-pick" data-sla="200">200 ms</button>
              <button type="button" class="btn btn-xs btn-outline sla-pick" data-sla="400">400 ms</button>
              <button type="button" class="btn btn-xs btn-outline sla-pick" data-sla="1000">1000 ms</button>
              <button type="button" class="btn btn-xs btn-outline sla-pick" data-sla="2000">2000 ms</button>
            </div>
            <div id="f-sla-hint" class="sla-hint hidden"></div>
          </div>

          <div style="font-size:11.2px;color:var(--muted);">Keeping the same <strong>Endpoint Label</strong> and <strong>Target URL</strong> updates the existing monitor&rsquo;s SLA/keyword while preserving its check history.</div>
        </div>
        <div class="modal-foot">
          <button type="button" class="btn btn-outline" id="cancel-add-modal">Cancel</button>
          <button type="submit" class="btn btn-primary" id="f-submit">Register &amp; Probe Now</button>
        </div>
      </form>
    </div>
  </div>

  <!-- RESET CONFIRM MODAL -->
  <div class="modal-backdrop hidden" id="reset-modal" role="dialog" aria-modal="true" aria-labelledby="reset-modal-title">
    <div class="modal modal-sm">
      <div class="modal-head">
        <h3 id="reset-modal-title">Reset Monitor Ledger?</h3>
        <button type="button" class="toast-close" id="close-reset-modal" aria-label="Close modal">&times;</button>
      </div>
      <div class="modal-body">
        <p style="margin:0;font-size:13px;color:var(--text-2);">This calls <code class="mono">POST /demo/reset</code>, clears every registered endpoint and incident record in the active cloud database, and resets <code class="mono">/demo/target</code> back to <code class="mono">healthy</code>.</p>
      </div>
      <div class="modal-foot">
        <button type="button" class="btn btn-outline" id="cancel-reset-modal">Cancel</button>
        <button type="button" class="btn btn-danger" id="confirm-reset-btn">Clear Ledger</button>
      </div>
    </div>
  </div>

  <div class="tooltip" id="tooltip"></div>

  <script>
    (function () {
      const state = {
        tab: "overview",
        heroMode: "flow",
        health: null,
        data: { cloud: "local", total_monitors: 0, availability_sla_pct: 100.0, avg_latency_ms: 0, incident_count: 0, monitors: [], incidents: [] },
        selected: null,
        targetMode: null,
        mSearch: "",
        mStatusFilter: "all",
        iSearch: "",
        iSevFilter: "all",
        iTypeFilter: "all"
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

      function fmtDateTime(iso) {
        if (!iso) return "-";
        const d = new Date(iso);
        if (isNaN(d.getTime())) return String(iso);
        return d.toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit" });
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

      function statusPill(st) {
        if (st === "HEALTHY") return '<span class="pill pill-ok">HEALTHY</span>';
        if (st === "LATENCY_SLA_BREACH") return '<span class="pill pill-warn">LATENCY_SLA_BREACH</span>';
        if (st === "DEFACEMENT_DETECTED") return '<span class="pill pill-defaced">DEFACEMENT_DETECTED</span>';
        if (st === "DOWN") return '<span class="pill pill-err">DOWN</span>';
        return '<span class="pill pill-neutral">' + esc(st || "PENDING") + '</span>';
      }

      function httpPill(code) {
        const n = Number(code);
        if (code == null || code === "" || isNaN(n)) return '<span class="pill pill-neutral">HTTP -</span>';
        if (n >= 200 && n < 300) return '<span class="pill pill-ok">HTTP ' + n + '</span>';
        if (n >= 300 && n < 400) return '<span class="pill pill-warn">HTTP ' + n + '</span>';
        return '<span class="pill pill-err">HTTP ' + n + '</span>';
      }

      function latencyPill(lat, sla) {
        if (lat == null) return '<span class="pill pill-neutral">- / ' + fmtNum(sla) + ' ms</span>';
        const l = Math.round(Number(lat));
        const s = Number(sla || 500);
        const cls = l > s ? "pill-warn" : "pill-ok";
        return '<span class="pill ' + cls + ' tabular">' + fmtNum(l) + ' / ' + fmtNum(s) + ' ms</span>';
      }

      function sevPill(sev) {
        return sev === "CRITICAL"
          ? '<span class="pill pill-err">CRITICAL</span>'
          : '<span class="pill pill-warn">' + esc(sev || "WARNING") + '</span>';
      }

      /* Theme */
      function applyTheme(t) {
        const next = t === "dark" ? "dark" : "light";
        document.documentElement.setAttribute("data-theme", next);
        try { localStorage.setItem("pulseguard_theme", next); } catch {}
        $("icon-sun").classList.toggle("hidden", next !== "dark");
        $("icon-moon").classList.toggle("hidden", next === "dark");
      }

      /* Toast & Bar */
      let toastTimer = null;
      function showToast(htmlMsg, kind) {
        const el = $("toast");
        el.className = "toast toast-" + (kind || "info");
        $("toast-text").innerHTML = htmlMsg;
        if (toastTimer) clearTimeout(toastTimer);
        if (kind !== "err") toastTimer = setTimeout(() => el.classList.add("hidden"), 7500);
      }

      function setLastBar(leftHtml, rightText) {
        $("last-action-bar").innerHTML = "<span>" + leftHtml + '</span><span class="mono" style="opacity:0.9;">' + esc(rightText || "") + "</span>";
      }

      /* Tooltip */
      const tip = $("tooltip");
      function showTip(evt, html) { tip.innerHTML = html; tip.classList.add("visible"); moveTip(evt); }
      function moveTip(evt) {
        const w = tip.offsetWidth || 160, h = tip.offsetHeight || 48;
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
        $("tab-overview").classList.toggle("hidden", tab !== "overview");
        $("tab-monitors").classList.toggle("hidden", tab !== "monitors");
        $("tab-incidents").classList.toggle("hidden", tab !== "incidents");
      }

      function countsByStatus() {
        const out = { HEALTHY: 0, LATENCY_SLA_BREACH: 0, DEFACEMENT_DETECTED: 0, DOWN: 0 };
        (state.data.monitors || []).forEach((m) => {
          if (out[m.last_status] != null) out[m.last_status] += 1;
        });
        return out;
      }

      function filteredMonitors() {
        const q = state.mSearch.trim().toLowerCase();
        return (state.data.monitors || []).filter((m) => {
          if (state.mStatusFilter !== "all" && m.last_status !== state.mStatusFilter) return false;
          if (!q) return true;
          const hay = [m.monitor_id, m.name, m.url, m.expected_keyword, m.last_status].join(" ").toLowerCase();
          return hay.indexOf(q) >= 0;
        });
      }

      function filteredIncidents() {
        const q = state.iSearch.trim().toLowerCase();
        return (state.data.incidents || []).filter((inc) => {
          if (state.iSevFilter !== "all" && inc.severity !== state.iSevFilter) return false;
          if (state.iTypeFilter !== "all" && inc.incident_type !== state.iTypeFilter) return false;
          if (!q) return true;
          const hay = [inc.incident_id, inc.monitor_name, inc.url, inc.incident_type, inc.severity, inc.summary].join(" ").toLowerCase();
          return hay.indexOf(q) >= 0;
        });
      }

      /* KPIs */
      function renderKPIs() {
        const total = state.data.total_monitors || 0;
        const cs = countsByStatus();
        const degraded = cs.LATENCY_SLA_BREACH + cs.DEFACEMENT_DETECTED + cs.DOWN;
        const sla = Number(state.data.availability_sla_pct == null ? 100 : state.data.availability_sla_pct);
        const avgLat = Number(state.data.avg_latency_ms || 0);
        const incCount = state.data.incident_count || 0;
        const totalChecks = (state.data.monitors || []).reduce((acc, m) => acc + Number(m.total_checks || 0), 0);

        $("nav-mon-count").textContent = String(total);
        const incBadge = $("nav-inc-count");
        incBadge.textContent = String(incCount);
        incBadge.classList.toggle("hot-alert", degraded > 0 || incCount > 0);

        $("kpi-monitors").textContent = fmtNum(total);
        $("kpi-monitors-chip").textContent = cs.HEALTHY + " healthy";

        const slaEl = $("kpi-sla");
        slaEl.textContent = sla.toFixed(1) + "%";
        slaEl.style.color = sla >= 99.0 ? "var(--ok)" : "var(--err)";
        const slaChip = $("kpi-sla-chip");
        if (totalChecks === 0) {
          slaChip.textContent = "No checks";
          slaChip.style.background = "var(--surface-2)";
          slaChip.style.color = "var(--muted)";
        } else if (sla >= 99.0) {
          slaChip.textContent = "SLA PASS";
          slaChip.style.background = "var(--ok-soft)";
          slaChip.style.color = "var(--ok)";
        } else {
          slaChip.textContent = "BELOW 99%";
          slaChip.style.background = "var(--err-soft)";
          slaChip.style.color = "var(--err)";
        }

        $("kpi-latency").textContent = Math.round(avgLat) + " ms";
        $("kpi-latency-chip").textContent = totalChecks + " check" + (totalChecks === 1 ? "" : "s");

        const incEl = $("kpi-incidents");
        incEl.textContent = fmtNum(incCount);
        incEl.style.color = degraded > 0 ? "var(--err)" : (incCount > 0 ? "var(--warn)" : "var(--ok)");
        const ic = $("kpi-incidents-chip");
        if (degraded > 0) {
          ic.textContent = degraded + " degraded now";
          ic.style.background = "var(--err-soft)";
          ic.style.color = "var(--err)";
        } else if (incCount > 0) {
          ic.textContent = "All recovered";
          ic.style.background = "var(--warn-soft)";
          ic.style.color = "var(--warn)";
        } else {
          ic.textContent = "All healthy";
          ic.style.background = "var(--ok-soft)";
          ic.style.color = "var(--ok)";
        }
      }

      /* Hero SVG */
      function renderHero() {
        const svg = $("hero-svg");
        const W = 760, H = 178;
        const monitors = state.data.monitors || [];
        const cs = countsByStatus();
        const incCount = state.data.incident_count || 0;

        if (state.heroMode === "latency") {
          const pad = { t: 26, r: 22, b: 40, l: 48 };
          const plotW = W - pad.l - pad.r;
          const plotH = H - pad.t - pad.b;

          if (!monitors.length) {
            svg.innerHTML = '<text x="' + (W / 2) + '" y="' + (H / 2) + '" text-anchor="middle" fill="rgba(255,255,255,0.9)" font-size="12.5" font-weight="600">Register an endpoint to plot observed latency against its SLA ceiling</text>';
            return;
          }

          const items = monitors.slice(0, 6).map((m) => {
            const rawName = String(m.name || "endpoint");
            const lbl = rawName.length > 15 ? rawName.slice(0, 13) + ".." : rawName;
            return {
              lbl: lbl,
              lat: Number(m.last_latency_ms || 0),
              sla: Number(m.max_latency_ms || 500),
              status: m.last_status || "PENDING"
            };
          });
          const rawMax = Math.max.apply(null, items.map((x) => Math.max(x.lat, x.sla)).concat([100]));
          const axis = intAxis(rawMax, 4);
          const yScale = (v) => pad.t + plotH - (v / axis.max) * plotH;

          let out = "";
          axis.ticks.forEach((tv) => {
            const y = yScale(tv);
            out += '<line x1="' + pad.l + '" y1="' + y.toFixed(1) + '" x2="' + (W - pad.r) + '" y2="' + y.toFixed(1) + '" stroke="rgba(255,255,255,0.18)" stroke-dasharray="3 4"/>';
            out += '<text x="' + (pad.l - 8) + '" y="' + (y + 3.5).toFixed(1) + '" text-anchor="end" fill="rgba(255,255,255,0.88)" font-size="10">' + tv + '</text>';
          });
          const slotW = plotW / items.length;
          const barW = Math.min(54, slotW * 0.50);
          items.forEach((it, idx) => {
            const cx = pad.l + idx * slotW + slotW / 2;
            const x = cx - barW / 2;
            const yLat = yScale(it.lat);
            const hLat = Math.max(4, yScale(0) - yLat);
            const ySla = yScale(it.sla);
            const fill = it.status === "DOWN" ? "#fca5a5" : (it.status === "DEFACEMENT_DETECTED" ? "#fda4af" : (it.lat > it.sla ? "#fcd34d" : "#6ee7b7"));
            out += '<rect x="' + x.toFixed(1) + '" y="' + yLat.toFixed(1) + '" width="' + barW.toFixed(1) + '" height="' + hLat.toFixed(1) + '" rx="5" fill="' + fill + '"/>';
            out += '<line x1="' + (x - 8).toFixed(1) + '" y1="' + ySla.toFixed(1) + '" x2="' + (x + barW + 8).toFixed(1) + '" y2="' + ySla.toFixed(1) + '" stroke="#ffffff" stroke-width="2" stroke-dasharray="4 3"/>';
            out += '<text x="' + cx.toFixed(1) + '" y="' + Math.max(13, yLat - 6).toFixed(1) + '" text-anchor="middle" fill="#ffffff" font-size="10.2" font-weight="700">' + Math.round(it.lat) + ' ms</text>';
            out += '<text x="' + (x + barW + 11).toFixed(1) + '" y="' + (ySla + 3).toFixed(1) + '" fill="rgba(255,255,255,0.82)" font-size="9">SLA ' + it.sla + '</text>';
            out += '<text x="' + cx.toFixed(1) + '" y="' + (H - 14) + '" text-anchor="middle" fill="rgba(255,255,255,0.9)" font-size="10">' + esc(it.lbl) + '</text>';
          });
          out += '<rect x="' + (W - 216) + '" y="4" width="9" height="9" rx="2" fill="#6ee7b7"/><text x="' + (W - 202) + '" y="12" fill="#fff" font-size="10" font-weight="600">Latency</text>';
          out += '<line x1="' + (W - 142) + '" y1="8.5" x2="' + (W - 122) + '" y2="8.5" stroke="#fff" stroke-width="2" stroke-dasharray="4 3"/><text x="' + (W - 117) + '" y="12" fill="#fff" font-size="10" font-weight="600">SLA Ceiling</text>';
          svg.innerHTML = out;
          return;
        }

        const total = state.data.total_monitors || 0;
        const avgLat = Math.round(Number(state.data.avg_latency_ms || 0));
        const nodes = [
          { x: 10, y: 45, w: 122, h: 86, k: "TARGETS", t: "Endpoints", m: fmtNum(total) + " active", accent: "rgba(255,255,255,0.34)", numCol: "#ede9fe", tgt: "mon:all" },
          { x: 162, y: 45, w: 124, h: 86, k: "REACHABILITY", t: "HTTP Probe", m: cs.DOWN > 0 ? cs.DOWN + " down" : "All up", accent: cs.DOWN > 0 ? "#fca5a5" : "#6ee7b7", numCol: cs.DOWN > 0 ? "#fca5a5" : "#6ee7b7", tgt: cs.DOWN > 0 ? "mon:DOWN" : "mon:all" },
          { x: 316, y: 45, w: 124, h: 86, k: "INTEGRITY", t: "Keyword Hash", m: cs.DEFACEMENT_DETECTED > 0 ? cs.DEFACEMENT_DETECTED + " defaced" : "Clean", accent: cs.DEFACEMENT_DETECTED > 0 ? "#fda4af" : "#7dd3fc", numCol: cs.DEFACEMENT_DETECTED > 0 ? "#fda4af" : "#bae6fd", tgt: cs.DEFACEMENT_DETECTED > 0 ? "mon:DEFACEMENT_DETECTED" : "mon:all" },
          { x: 470, y: 45, w: 124, h: 86, k: "LATENCY SLA", t: "Speed Check", m: avgLat + " ms avg", accent: cs.LATENCY_SLA_BREACH > 0 ? "#fcd34d" : "#c4b5fd", numCol: cs.LATENCY_SLA_BREACH > 0 ? "#fde68a" : "#ddd6fe", tgt: cs.LATENCY_SLA_BREACH > 0 ? "mon:LATENCY_SLA_BREACH" : "mon:all" },
          { x: 624, y: 45, w: 126, h: 86, k: "DISPATCH", t: "Alert Log", m: fmtNum(incCount) + " logged", accent: incCount > 0 ? "#fca5a5" : "#6ee7b7", numCol: incCount > 0 ? "#fca5a5" : "#6ee7b7", tgt: "tab:incidents" }
        ];

        let out = '<defs><marker id="pgArr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M 0 1 L 10 5 L 0 9 z" fill="rgba(255,255,255,0.84)"/></marker></defs>';
        out += '<line x1="132" y1="88" x2="158" y2="88" stroke="rgba(255,255,255,0.78)" stroke-width="2" marker-end="url(#pgArr)"/>';
        out += '<line x1="286" y1="88" x2="312" y2="88" stroke="rgba(255,255,255,0.78)" stroke-width="2" marker-end="url(#pgArr)"/>';
        out += '<line x1="440" y1="88" x2="466" y2="88" stroke="rgba(255,255,255,0.78)" stroke-width="2" marker-end="url(#pgArr)"/>';
        out += '<line x1="594" y1="88" x2="620" y2="88" stroke="rgba(255,255,255,0.78)" stroke-width="2" marker-end="url(#pgArr)"/>';

        nodes.forEach((n) => {
          const cx = n.x + n.w / 2;
          out += '<g class="pf-node" data-tgt="' + n.tgt + '" style="cursor:pointer;">';
          out += '<rect x="' + n.x + '" y="' + n.y + '" width="' + n.w + '" height="' + n.h + '" rx="13" fill="rgba(16,8,36,0.38)" stroke="' + n.accent + '" stroke-width="1.6"/>';
          out += '<text x="' + cx + '" y="' + (n.y + 22) + '" text-anchor="middle" fill="rgba(255,255,255,0.78)" font-size="8.8" font-weight="700" letter-spacing="0.06em">' + esc(n.k) + '</text>';
          out += '<text x="' + cx + '" y="' + (n.y + 44) + '" text-anchor="middle" fill="#ffffff" font-size="12" font-weight="700">' + esc(n.t) + '</text>';
          out += '<text x="' + cx + '" y="' + (n.y + 66) + '" text-anchor="middle" fill="' + n.numCol + '" font-size="12" font-weight="700">' + esc(n.m) + '</text>';
          out += '</g>';
        });
        svg.innerHTML = out;
        svg.querySelectorAll(".pf-node").forEach((el) => {
          el.addEventListener("click", () => {
            const tgt = el.dataset.tgt;
            if (tgt === "tab:incidents") { setTab("incidents"); return; }
            state.mStatusFilter = tgt.indexOf("mon:") === 0 ? tgt.split(":")[1] : "all";
            $("m-status-filter").value = state.mStatusFilter;
            setTab("monitors");
            renderMonitors();
          });
        });
      }

      /* Health Distribution Chart */
      function renderHealthChart() {
        const cs = countsByStatus();
        $("health-ratio-pill").textContent = cs.HEALTHY + " healthy / " + (state.data.total_monitors || 0) + " total";
        const bars = [
          { key: "HEALTHY", lines: ["Healthy", "(2xx OK)"], val: cs.HEALTHY, color: "#10b981" },
          { key: "LATENCY_SLA_BREACH", lines: ["SLA", "Breach"], val: cs.LATENCY_SLA_BREACH, color: "#f59e0b" },
          { key: "DEFACEMENT_DETECTED", lines: ["Content", "Defaced"], val: cs.DEFACEMENT_DETECTED, color: "#e11d48" },
          { key: "DOWN", lines: ["Down /", "5xx"], val: cs.DOWN, color: "#dc2626" }
        ];
        const svg = $("health-svg");
        const W = 460, H = 186;
        const pad = { t: 18, r: 16, b: 42, l: 36 };
        const plotW = W - pad.l - pad.r;
        const plotH = H - pad.t - pad.b;
        const axis = intAxis(Math.max.apply(null, bars.map((b) => b.val).concat([0])), 4);
        const yScale = (v) => pad.t + plotH - (v / axis.max) * plotH;

        let out = "";
        axis.ticks.forEach((tv) => {
          const y = yScale(tv);
          out += '<line x1="' + pad.l + '" y1="' + y.toFixed(1) + '" x2="' + (W - pad.r) + '" y2="' + y.toFixed(1) + '" stroke="var(--border)" stroke-width="1"/>';
          out += '<text x="' + (pad.l - 8) + '" y="' + (y + 3.5).toFixed(1) + '" text-anchor="end" fill="var(--muted)" font-size="10.5">' + tv + '</text>';
        });
        const slotW = plotW / bars.length;
        const barW = Math.min(54, slotW * 0.56);
        bars.forEach((b, idx) => {
          const cx = pad.l + idx * slotW + slotW / 2;
          const x = cx - barW / 2;
          const y = yScale(b.val);
          const bh = b.val > 0 ? Math.max(6, yScale(0) - y) : 2;
          const by = b.val > 0 ? y : yScale(0) - 2;
          out += '<rect class="h-bar" data-status="' + b.key + '" x="' + x.toFixed(1) + '" y="' + by.toFixed(1) + '" width="' + barW.toFixed(1) + '" height="' + bh.toFixed(1) + '" rx="6" fill="' + b.color + '" style="cursor:pointer;"/>';
          out += '<text x="' + cx.toFixed(1) + '" y="' + Math.max(12, by - 5).toFixed(1) + '" text-anchor="middle" fill="var(--text-2)" font-size="11.5" font-weight="700">' + b.val + '</text>';
          out += '<text x="' + cx.toFixed(1) + '" y="' + (H - 23) + '" text-anchor="middle" fill="var(--muted)" font-size="10.2" font-weight="600">' +
            b.lines.map((ln, li) => '<tspan x="' + cx.toFixed(1) + '" dy="' + (li === 0 ? 0 : 12) + '">' + esc(ln) + '</tspan>').join("") + '</text>';
        });
        svg.innerHTML = out;
        svg.querySelectorAll(".h-bar").forEach((el) => {
          el.addEventListener("click", () => {
            state.mStatusFilter = el.dataset.status;
            $("m-status-filter").value = el.dataset.status;
            setTab("monitors");
            renderMonitors();
          });
          el.addEventListener("mouseenter", (e) => {
            const b = bars.find((x) => x.key === el.dataset.status);
            showTip(e, "<strong>" + esc(el.dataset.status) + "</strong><br/>Endpoints: <strong>" + (b ? b.val : 0) + "</strong>");
          });
          el.addEventListener("mousemove", moveTip);
          el.addEventListener("mouseleave", hideTip);
        });
      }

      /* Incident Mix */
      function renderIncidentMix() {
        const incs = state.data.incidents || [];
        const total = incs.length;
        const defs = [
          { k: "DEFACEMENT_DETECTED", label: "DEFACEMENT_DETECTED", color: "var(--defaced)" },
          { k: "DOWN", label: "DOWN (HTTP >=400 / 0)", color: "var(--err)" },
          { k: "LATENCY_SLA_BREACH", label: "LATENCY_SLA_BREACH", color: "var(--warn)" }
        ];
        const counts = { DEFACEMENT_DETECTED: 0, DOWN: 0, LATENCY_SLA_BREACH: 0 };
        let dispatched = 0;
        incs.forEach((i) => {
          if (counts[i.incident_type] != null) counts[i.incident_type] += 1;
          if (i.webhook_dispatched) dispatched += 1;
        });
        const max = Math.max(1, counts.DEFACEMENT_DETECTED, counts.DOWN, counts.LATENCY_SLA_BREACH);
        const capNote = (state.data.incident_count || 0) > incs.length
          ? "Showing latest " + incs.length + " of " + state.data.incident_count + " logged alerts."
          : "Webhook dispatched on " + dispatched + " of " + total + " shown alert" + (total === 1 ? "" : "s") + ".";

        $("incident-mix").innerHTML = defs.map((d) => {
          const val = counts[d.k];
          const pct = total > 0 ? Math.round((val / total) * 100) : 0;
          return '<div class="bd-row">' +
            '<div class="bd-label"><span class="mono" style="font-weight:600;font-size:11.2px;">' + esc(d.label) + '</span><strong class="tabular">' + val + ' (' + pct + '%)</strong></div>' +
            '<div class="bd-track"><div class="bd-fill" style="width:' + (val > 0 ? ((val / max) * 100).toFixed(1) : 0) + '%;background:' + d.color + ';"></div></div>' +
          '</div>';
        }).join("") +
        '<div style="margin-top:12px;font-size:11.3px;color:var(--muted);">' + esc(capNote) + '</div>';
      }

      /* Target Mode Pill */
      function renderTargetModePill() {
        const el = $("target-mode-pill");
        if (!state.targetMode) {
          el.textContent = "Mode: not set this session";
          el.className = "pill pill-neutral";
          return;
        }
        const map = {
          healthy: { t: "Mode: healthy (200 OK)", c: "pill-ok" },
          slow: { t: "Mode: slow (~550ms)", c: "pill-warn" },
          defaced: { t: "Mode: defaced", c: "pill-defaced" },
          down: { t: "Mode: down (503)", c: "pill-err" }
        };
        const info = map[state.targetMode] || { t: "Mode: " + state.targetMode, c: "pill-neutral" };
        el.textContent = info.t;
        el.className = "pill " + info.c;
      }

      /* Monitors Tab */
      function renderMonitors() {
        const list = filteredMonitors();
        $("m-count-label").textContent = list.length + (list.length === 1 ? " endpoint" : " endpoints");
        if (list.length && !list.some((m) => m.monitor_id === state.selected)) state.selected = list[0].monitor_id;
        if (!list.length) state.selected = null;

        const wrap = $("m-wrap");
        if (!list.length) {
          wrap.innerHTML = '<div class="empty-state"><h4>No monitored endpoints match</h4><p>Adjust filters or click <strong>+ Add Monitor</strong> to register and probe a web endpoint.</p></div>';
        } else {
          wrap.innerHTML =
            '<table class="data-table"><thead><tr>' +
              '<th>Endpoint</th><th>Status</th><th>HTTP</th><th>Latency / SLA</th><th>Checks</th><th>Actions</th>' +
            '</tr></thead><tbody>' +
            list.map((m) => {
              const sel = m.monitor_id === state.selected;
              const tot = Number(m.total_checks || 0);
              const ok = Number(m.healthy_checks || 0);
              return '<tr class="m-row' + (sel ? ' selected' : '') + '" data-id="' + esc(m.monitor_id) + '">' +
                '<td data-span="2"><div style="font-weight:700;font-size:12.4px;">' + esc(m.name) + '</div><div class="mono muted" style="font-size:10.6px;word-break:break-all;">' + esc(m.url) + '</div></td>' +
                '<td data-label="Status">' + statusPill(m.last_status) + '</td>' +
                '<td data-label="HTTP">' + httpPill(m.last_http_status) + '</td>' +
                '<td data-label="Latency / SLA">' + latencyPill(m.last_latency_ms, m.max_latency_ms) + '</td>' +
                '<td data-label="Checks" class="tabular">' + ok + ' / ' + tot + '</td>' +
                '<td data-label="Actions" data-span="2"><div class="cell-actions">' +
                  '<button type="button" class="btn btn-xs btn-outline m-insp" data-id="' + esc(m.monitor_id) + '">Inspect</button>' +
                  '<button type="button" class="btn btn-xs btn-primary m-probe" data-id="' + esc(m.monitor_id) + '">Probe Now</button>' +
                '</div></td>' +
              '</tr>';
            }).join("") +
            '</tbody></table>';

          wrap.querySelectorAll(".m-row").forEach((tr) => {
            tr.addEventListener("click", (e) => {
              if (e.target.closest("button")) return;
              state.selected = tr.dataset.id;
              renderMonitors();
            });
          });
          wrap.querySelectorAll(".m-insp").forEach((b) => b.addEventListener("click", () => { state.selected = b.dataset.id; renderMonitors(); }));
          wrap.querySelectorAll(".m-probe").forEach((b) => b.addEventListener("click", () => probeMonitor(b.dataset.id, b)));
        }

        const det = $("m-detail");
        const rec = (state.data.monitors || []).find((m) => m.monitor_id === state.selected);
        if (!rec) {
          det.innerHTML = '<div class="empty-state" style="padding:18px 10px;"><h4>Select a monitored endpoint above</h4><p style="margin:0;">Inspect its content SHA-256 hash, SLA latency headroom, check ratio, or re-probe immediately.</p></div>';
          return;
        }
        const lat = Number(rec.last_latency_ms || 0);
        const sla = Math.max(1, Number(rec.max_latency_ms || 500));
        const pct = Math.min(100, Math.round((lat / sla) * 100));
        const meterCol = lat > sla ? "var(--warn)" : (rec.last_status === "HEALTHY" ? "var(--ok)" : "var(--err)");
        const tot = Number(rec.total_checks || 0);
        const ok = Number(rec.healthy_checks || 0);
        const passPct = tot > 0 ? ((ok / tot) * 100).toFixed(1) : "100.0";

        det.innerHTML =
          '<div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">' +
            '<div style="display:flex;align-items:center;gap:7px;flex-wrap:wrap;">' +
              '<h3 style="margin:0;font-size:15.5px;">' + esc(rec.name) + '</h3>' +
              statusPill(rec.last_status) +
              httpPill(rec.last_http_status) +
              latencyPill(rec.last_latency_ms, rec.max_latency_ms) +
            '</div>' +
            '<div class="cell-actions">' +
              '<button type="button" class="btn btn-sm btn-outline" id="det-edit-btn">Edit SLA / Re-register</button>' +
              '<button type="button" class="btn btn-sm btn-primary" id="det-probe-btn">Probe Now</button>' +
            '</div>' +
          '</div>' +
          '<div class="meta-grid">' +
            '<div><div class="meta-k">Monitor ID</div><div class="meta-v mono">' + esc(rec.monitor_id) + '</div></div>' +
            '<div><div class="meta-k">Required Keyword</div><div class="meta-v mono">' + esc(rec.expected_keyword || "(HTTP-only)") + '</div></div>' +
            '<div><div class="meta-k">Checks Passed</div><div class="meta-v tabular">' + ok + ' / ' + tot + ' (' + passPct + '%)</div></div>' +
            '<div><div class="meta-k">Last Content SHA-256</div><div class="meta-v mono" title="' + esc(rec.last_content_sha256) + '">' + esc(String(rec.last_content_sha256 || "-").slice(0, 22)) + (rec.last_content_sha256 ? '&hellip;' : '') + '</div></div>' +
            '<div><div class="meta-k">Last Checked</div><div class="meta-v tabular">' + esc(fmtDateTime(rec.last_checked_at)) + '</div></div>' +
            '<div><div class="meta-k">Target URL</div><div class="meta-v mono" style="font-size:11px;">' + esc(rec.url) + '</div></div>' +
          '</div>' +
          '<div class="meter-wrap">' +
            '<div class="bd-label"><span><strong>Latency vs. SLA Budget</strong></span><span class="tabular"><strong>' + Math.round(lat) + ' ms</strong> / ' + sla + ' ms (' + Math.round((lat / sla) * 100) + '%)</span></div>' +
            '<div class="bd-track"><div class="bd-fill" style="width:' + pct + '%;background:' + meterCol + ';"></div></div>' +
          '</div>' +
          '<details><summary>Inspect raw monitor record JSON</summary><pre>' + esc(JSON.stringify(rec, null, 2)) + '</pre></details>';

        $("det-probe-btn").addEventListener("click", (e) => probeMonitor(rec.monitor_id, e.currentTarget));
        $("det-edit-btn").addEventListener("click", () => openAddModal(rec));
      }

      /* Incidents Tab */
      function renderIncidents() {
        const allShown = state.data.incidents || [];
        const totalInc = state.data.incident_count || 0;
        const cap = $("i-cap-banner");
        if (totalInc > allShown.length) {
          cap.textContent = "Showing the latest " + allShown.length + " of " + totalInc + " logged incidents (API caps the feed at 15 most recent records).";
          cap.classList.remove("hidden");
        } else {
          cap.classList.add("hidden");
        }

        const list = filteredIncidents();
        $("i-count-label").textContent = list.length + " incident" + (list.length === 1 ? "" : "s") + " shown";
        const wrap = $("i-wrap");
        if (!list.length) {
          wrap.innerHTML = '<div class="card"><div class="empty-state"><h4>No incident alerts match</h4><p>All monitored endpoints are passing SLA and content-integrity checks, or your current filter matched zero records.</p></div></div>';
          return;
        }

        wrap.innerHTML = '<div class="inc-list">' + list.map((inc) => {
          const cardCls = "inc-card" + (inc.severity === "WARNING" ? " sev-warn" : "") + (inc.incident_type === "DEFACEMENT_DETECTED" ? " type-defaced" : "");
          return '<div class="' + cardCls + '">' +
            '<div class="inc-head">' +
              '<div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">' +
                sevPill(inc.severity) +
                statusPill(inc.incident_type) +
                '<strong style="font-size:13px;">' + esc(inc.monitor_name) + '</strong>' +
              '</div>' +
              '<span class="pill ' + (inc.webhook_dispatched ? "pill-ok" : "pill-neutral") + '">' + (inc.webhook_dispatched ? "Webhook sent" : "Logged only") + '</span>' +
            '</div>' +
            '<p class="inc-summary">' + esc(inc.summary) + '</p>' +
            '<div class="inc-meta">' +
              '<span class="mono">' + esc(inc.incident_id) + '</span>' +
              '<span>HTTP: <strong>' + esc(inc.http_status == null ? "-" : inc.http_status) + '</strong></span>' +
              '<span class="tabular">Latency: <strong>' + Math.round(Number(inc.latency_ms || 0)) + ' ms</strong></span>' +
              '<span class="tabular">' + esc(fmtDateTime(inc.created_at)) + '</span>' +
            '</div>' +
            '<details><summary>Inspect raw incident JSON</summary><pre>' + esc(JSON.stringify(inc, null, 2)) + '</pre></details>' +
          '</div>';
        }).join("") + '</div>';
      }

      function renderAll() {
        renderKPIs();
        renderHero();
        renderHealthChart();
        renderIncidentMix();
        renderTargetModePill();
        renderMonitors();
        renderIncidents();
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
          $("cloud-pill").title = data.storage_backend + " + " + data.automation_backend;
          $("backend-desc").textContent = cloud + " \u2022 " + data.storage_backend + " + " + data.automation_backend;
        } catch {
          $("cloud-label").textContent = "OFFLINE";
          $("cloud-dot").style.background = "#ef4444";
        }
      }

      async function loadStatus(showErr) {
        try {
          const res = await fetch("/status");
          const data = await readJson(res);
          if (!res.ok) throw new Error(data.detail || "Status request failed");
          state.data = data;
          renderAll();
        } catch (err) {
          if (showErr) showToast(esc(err.message || "Error loading monitor status."), "err");
        }
      }

      async function registerMonitor(body, btnEl, errEl) {
        if (!body.name || body.name.length < 2) {
          errEl.textContent = "Endpoint label must be at least 2 characters.";
          errEl.classList.remove("hidden"); return false;
        }
        if (!body.url || body.url.length < 8) {
          errEl.textContent = "Target URL must be at least 8 characters (http://, https://, or local://demo-target).";
          errEl.classList.remove("hidden"); return false;
        }
        errEl.classList.add("hidden");

        const prev = btnEl.textContent;
        btnEl.disabled = true; btnEl.textContent = "Probing...";
        try {
          const res = await fetch("/monitors", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body)
          });
          const data = await readJson(res);
          if (!res.ok) throw new Error(data.detail || "Registration failed");
          state.selected = data.monitor.monitor_id;
          const ok = data.probe.status === "HEALTHY";
          const msg = "Probed '" + data.monitor.name + "': " + data.probe.status + " (" + Math.round(data.probe.latency_ms) + " ms / " + data.monitor.max_latency_ms + " ms SLA).";
          showToast(esc(msg), ok ? "ok" : "warn");
          setLastBar("<strong>Monitor:</strong> " + esc(msg), "HTTP " + data.probe.http_status);
          await loadStatus(false);
          return true;
        } catch (err) {
          errEl.textContent = err.message || "Registration error.";
          errEl.classList.remove("hidden");
          return false;
        } finally {
          btnEl.disabled = false; btnEl.textContent = prev;
        }
      }

      async function probeMonitor(monitorId, btnEl) {
        const prev = btnEl ? btnEl.textContent : "";
        if (btnEl) { btnEl.disabled = true; btnEl.textContent = "Probing..."; }
        try {
          const res = await fetch("/monitors/" + encodeURIComponent(monitorId) + "/check", { method: "POST" });
          const data = await readJson(res);
          if (!res.ok) throw new Error(data.detail || "Probe failed");
          const ok = data.probe.status === "HEALTHY";
          const msg = "Probe on '" + data.monitor.name + "': " + data.probe.status + " (" + Math.round(data.probe.latency_ms) + " ms).";
          showToast(esc(msg), ok ? "ok" : "err");
          setLastBar("<strong>Single Probe:</strong> " + esc(msg), "HTTP " + data.probe.http_status);
          state.selected = data.monitor.monitor_id;
          await loadStatus(false);
        } catch (err) {
          showToast(esc(err.message || "Probe error."), "err");
        } finally {
          if (btnEl) { btnEl.disabled = false; btnEl.textContent = prev; }
        }
      }

      async function runSweep(btnEl) {
        const prev = btnEl ? btnEl.textContent : "";
        if (btnEl) { btnEl.disabled = true; btnEl.textContent = "Sweeping..."; }
        try {
          const res = await fetch("/sweeps/run", { method: "POST" });
          const data = await readJson(res);
          if (!res.ok) throw new Error(data.detail || "Sweep failed");
          const msg = "Sweep finished: " + data.checked_count + " checked, " + data.incidents_triggered + " incident" + (data.incidents_triggered === 1 ? "" : "s") + " triggered.";
          showToast(esc(msg), data.incidents_triggered > 0 ? "warn" : "ok");
          setLastBar("<strong>Sweep:</strong> " + esc(msg), data.incidents_triggered + " alerts");
          await loadStatus(false);
        } catch (err) {
          showToast(esc(err.message || "Sweep error."), "err");
        } finally {
          if (btnEl) { btnEl.disabled = false; btnEl.textContent = prev; }
        }
      }

      async function setModeAndSweep(mode, label, btnEl) {
        const prev = btnEl.textContent;
        btnEl.disabled = true; btnEl.textContent = "Injecting...";
        try {
          const mRes = await fetch("/demo/target/mode", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ mode: mode })
          });
          if (!mRes.ok) throw new Error("Failed to switch /demo/target mode");
          state.targetMode = mode;

          const sRes = await fetch("/sweeps/run", { method: "POST" });
          const sweep = await readJson(sRes);
          if (!sRes.ok) throw new Error(sweep.detail || "Sweep failed");

          let extra = "";
          if (mode === "slow" && sweep.incidents_triggered === 0) {
            const mons = state.data.monitors || [];
            if (mons.length && mons.every((m) => Number(m.max_latency_ms || 0) >= 550)) {
              extra = " (All registered SLAs are >=550 ms; lower SLA to e.g. 400 ms to breach slow mode.)";
            }
          }
          const msg = "Target -> '" + label + "'. Sweep: " + sweep.checked_count + " checked, " + sweep.incidents_triggered + " alert" + (sweep.incidents_triggered === 1 ? "" : "s") + " triggered." + extra;
          showToast(esc(msg), mode === "healthy" ? "ok" : (mode === "slow" ? "warn" : "err"));
          setLastBar("<strong>Fault Injection:</strong> " + esc(label), sweep.incidents_triggered + " new alerts");
          await loadStatus(false);
        } catch (err) {
          showToast(esc(err.message || "Fault injection error."), "err");
        } finally {
          btnEl.disabled = false; btnEl.textContent = prev;
        }
      }

      async function confirmReset() {
        const btn = $("confirm-reset-btn");
        btn.disabled = true; btn.textContent = "Clearing...";
        try {
          const res = await fetch("/demo/reset", { method: "POST" });
          const data = await readJson(res);
          if (!res.ok) throw new Error(data.detail || "Reset failed");
          state.selected = null;
          state.targetMode = "healthy";
          closeResetModal();
          showToast("Monitor ledger cleared (" + fmtNum(data.deleted_items) + " records removed) and target reset to healthy.", "info");
          setLastBar("Ledger reset completed.", "0 endpoints");
          await loadStatus(false);
        } catch (err) {
          showToast(esc(err.message || "Reset failed."), "err");
        } finally {
          btn.disabled = false; btn.textContent = "Clear Ledger";
        }
      }

      function exportCsv(filename, headers, rows) {
        const q = (v) => '"' + String(v == null ? "" : v).replace(/"/g, '""') + '"';
        const lines = [headers.join(",")];
        rows.forEach((r) => lines.push(r.map(q).join(",")));
        const blob = new Blob([lines.join(String.fromCharCode(10))], { type: "text/csv;charset=utf-8;" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url; a.download = filename;
        document.body.appendChild(a); a.click(); a.remove(); URL.revokeObjectURL(url);
      }

      /* Modals & Presets */
      function updateSlaHint() {
        const url = $("f-url").value.trim().toLowerCase();
        const sla = parseInt($("f-sla").value, 10) || 0;
        const hint = $("f-sla-hint");
        if (url.indexOf("/demo/target") >= 0 || url.indexOf("local://demo-target") >= 0) {
          if (sla >= 550 && url.indexOf("/demo/target") >= 0) {
            hint.textContent = "Note: /demo/target slow mode adds ~550 ms delay — set SLA below 550 ms (e.g., 400 ms) to trigger LATENCY_SLA_BREACH.";
            hint.className = "sla-hint warn";
          } else {
            hint.textContent = "Good: slow mode (~550 ms or SLA+240 ms) will trigger LATENCY_SLA_BREACH at this threshold.";
            hint.className = "sla-hint ok";
          }
        } else {
          hint.className = "sla-hint hidden";
        }
      }

      function applyPreset(name) {
        $("f-err").classList.add("hidden");
        const demoUrl = window.location.origin + "/demo/target";
        if (name === "strict200") {
          $("f-name").value = "Storefront Strict SLA";
          $("f-url").value = demoUrl;
          $("f-keyword").value = "STOREFRONT_OPERATIONAL";
          $("f-sla").value = "200";
        } else if (name === "localsim") {
          $("f-name").value = "Local Simulator Target";
          $("f-url").value = "local://demo-target";
          $("f-keyword").value = "STOREFRONT_OPERATIONAL";
          $("f-sla").value = "400";
        } else if (name === "custom") {
          $("f-name").value = "";
          $("f-url").value = "https://";
          $("f-keyword").value = "";
          $("f-sla").value = "1000";
        } else {
          $("f-name").value = "Storefront Checkout Portal";
          $("f-url").value = demoUrl;
          $("f-keyword").value = "STOREFRONT_OPERATIONAL";
          $("f-sla").value = "400";
        }
        updateSlaHint();
      }

      function openAddModal(prefill) {
        $("f-err").classList.add("hidden");
        if (prefill) {
          $("add-modal-title").textContent = "Update / Re-register Monitor";
          $("f-submit").textContent = "Save & Probe Now";
          $("f-name").value = prefill.name || "";
          $("f-url").value = prefill.url || "";
          $("f-keyword").value = prefill.expected_keyword || "";
          $("f-sla").value = String(prefill.max_latency_ms || 400);
        } else {
          $("add-modal-title").textContent = "Register & Probe Endpoint";
          $("f-submit").textContent = "Register & Probe Now";
          if (!$("f-url").value) $("f-url").value = window.location.origin + "/demo/target";
        }
        updateSlaHint();
        $("add-modal").classList.remove("hidden");
      }

      const closeAddModal = () => $("add-modal").classList.add("hidden");
      const openResetModal = () => $("reset-modal").classList.remove("hidden");
      const closeResetModal = () => $("reset-modal").classList.add("hidden");

      /* Wire UI */
      document.querySelectorAll(".tab-btn").forEach((b) => b.addEventListener("click", () => setTab(b.dataset.tab)));
      $("theme-toggle").addEventListener("click", () => applyTheme(document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark"));
      $("toast-close").addEventListener("click", () => $("toast").classList.add("hidden"));
      $("kpi-incidents-card").addEventListener("click", () => setTab("incidents"));

      document.querySelectorAll(".seg-btn").forEach((b) => {
        b.addEventListener("click", () => {
          state.heroMode = b.dataset.mode;
          document.querySelectorAll(".seg-btn").forEach((x) => x.classList.toggle("active", x === b));
          renderHero();
        });
      });

      $("open-add-btn").addEventListener("click", () => openAddModal(null));
      $("hero-add-btn").addEventListener("click", () => openAddModal(null));
      $("close-add-modal").addEventListener("click", closeAddModal);
      $("cancel-add-modal").addEventListener("click", closeAddModal);
      $("add-modal").addEventListener("click", (e) => { if (e.target === $("add-modal")) closeAddModal(); });

      $("q-reset-btn").addEventListener("click", openResetModal);
      $("i-reset-btn").addEventListener("click", openResetModal);
      $("close-reset-modal").addEventListener("click", closeResetModal);
      $("cancel-reset-modal").addEventListener("click", closeResetModal);
      $("reset-modal").addEventListener("click", (e) => { if (e.target === $("reset-modal")) closeResetModal(); });
      $("confirm-reset-btn").addEventListener("click", confirmReset);

      document.querySelectorAll(".preset-chip").forEach((b) => b.addEventListener("click", () => applyPreset(b.dataset.preset)));
      document.querySelectorAll(".sla-pick").forEach((b) => b.addEventListener("click", () => { $("f-sla").value = b.dataset.sla; updateSlaHint(); }));
      $("f-sla").addEventListener("input", updateSlaHint);
      $("f-url").addEventListener("input", updateSlaHint);

      $("add-form").addEventListener("submit", async (e) => {
        e.preventDefault();
        const slaVal = Math.min(15000, Math.max(50, parseInt($("f-sla").value, 10) || 500));
        const ok = await registerMonitor({
          name: $("f-name").value.trim(),
          url: $("f-url").value.trim(),
          expected_keyword: $("f-keyword").value.trim(),
          max_latency_ms: slaVal
        }, $("f-submit"), $("f-err"));
        if (ok) closeAddModal();
      });

      $("sweep-top-btn").addEventListener("click", (e) => runSweep(e.currentTarget));
      $("hero-sweep-btn").addEventListener("click", (e) => runSweep(e.currentTarget));
      $("q-sweep-btn").addEventListener("click", (e) => runSweep(e.currentTarget));

      $("m-healthy-btn").addEventListener("click", (e) => setModeAndSweep("healthy", "Healthy (200 OK)", e.currentTarget));
      $("m-slow-btn").addEventListener("click", (e) => setModeAndSweep("slow", "Latency Spike (~550ms)", e.currentTarget));
      $("m-defaced-btn").addEventListener("click", (e) => setModeAndSweep("defaced", "Silent Defacement", e.currentTarget));
      $("m-down-btn").addEventListener("click", (e) => setModeAndSweep("down", "503 Outage", e.currentTarget));

      $("m-search").addEventListener("input", (e) => { state.mSearch = e.target.value; renderMonitors(); });
      $("m-status-filter").addEventListener("change", (e) => { state.mStatusFilter = e.target.value; renderMonitors(); });
      $("i-search").addEventListener("input", (e) => { state.iSearch = e.target.value; renderIncidents(); });
      $("i-sev-filter").addEventListener("change", (e) => { state.iSevFilter = e.target.value; renderIncidents(); });
      $("i-type-filter").addEventListener("change", (e) => { state.iTypeFilter = e.target.value; renderIncidents(); });

      $("m-export-btn").addEventListener("click", () => {
        const list = state.data.monitors || [];
        if (!list.length) { showToast("No monitors to export.", "warn"); return; }
        exportCsv(
          "pulseguard-monitors.csv",
          ["monitor_id", "name", "url", "expected_keyword", "max_latency_ms", "last_status", "last_http_status", "last_latency_ms", "healthy_checks", "total_checks", "last_checked_at"],
          list.map((m) => [m.monitor_id, m.name, m.url, m.expected_keyword, m.max_latency_ms, m.last_status, m.last_http_status, m.last_latency_ms, m.healthy_checks, m.total_checks, m.last_checked_at])
        );
      });
      $("i-export-btn").addEventListener("click", () => {
        const list = state.data.incidents || [];
        if (!list.length) { showToast("No incidents to export.", "warn"); return; }
        exportCsv(
          "pulseguard-incidents.csv",
          ["incident_id", "created_at", "severity", "incident_type", "monitor_name", "url", "http_status", "latency_ms", "webhook_dispatched", "summary"],
          list.map((i) => [i.incident_id, i.created_at, i.severity, i.incident_type, i.monitor_name, i.url, i.http_status, i.latency_ms, i.webhook_dispatched, i.summary])
        );
      });

      document.addEventListener("keydown", (e) => {
        const tag = (document.activeElement && document.activeElement.tagName) || "";
        const typing = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";
        if (e.key === "Escape") { closeAddModal(); closeResetModal(); return; }
        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
          e.preventDefault(); setTab("monitors"); $("m-search").focus(); return;
        }
        if (!typing && state.tab === "monitors" && (e.key === "j" || e.key === "k")) {
          const list = filteredMonitors();
          if (!list.length) return;
          const idx = Math.max(0, list.findIndex((x) => x.monitor_id === state.selected));
          const next = e.key === "j" ? Math.min(list.length - 1, idx + 1) : Math.max(0, idx - 1);
          state.selected = list[next].monitor_id;
          renderMonitors();
        }
      });

      /* Init */
      $("f-url").value = window.location.origin + "/demo/target";
      try { applyTheme(localStorage.getItem("pulseguard_theme") || "light"); } catch { applyTheme("light"); }
      loadHealth();
      loadStatus(true);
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
