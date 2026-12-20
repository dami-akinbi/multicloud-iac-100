import json
import logging
import os
import re
import secrets
import string
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import AnyHttpUrl, BaseModel, Field

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger("url-shortener")

CLOUD_PROVIDER = os.getenv("CLOUD_PROVIDER", "local").lower()
GCP_PROJECT_ID = os.getenv("GCP_PROJECT_ID", "damis-project-01")
FIRESTORE_DATABASE = os.getenv("FIRESTORE_DATABASE", "(default)")
FIRESTORE_COLLECTION = os.getenv("FIRESTORE_COLLECTION", "short_links")
BIGQUERY_DATASET = os.getenv("BIGQUERY_DATASET", "url_analytics")
BIGQUERY_TABLE = os.getenv("BIGQUERY_TABLE", "click_events")

AZURE_COSMOS_ENDPOINT = os.getenv("AZURE_COSMOS_ENDPOINT", "")
AZURE_COSMOS_DATABASE = os.getenv("AZURE_COSMOS_DATABASE", "shortenerdb")
AZURE_COSMOS_CONTAINER = os.getenv("AZURE_COSMOS_CONTAINER", "urls")

SLUG_ALPHABET = string.ascii_letters + string.digits
CUSTOM_CODE_PATTERN = re.compile(r"^[a-zA-Z0-9_-]{3,32}$")
RESERVED_PATHS = {"ui", "health", "shorten", "stats", "docs", "openapi.json", "redoc"}

app = FastAPI(
    title="Multi-Cloud URL Shortener & Edge Analytics",
    description="Serverless URL shortener with real-time edge click telemetry across GCP (Firestore + BigQuery) and Azure (Cosmos DB + Log Analytics).",
    version="1.1.0",
)

_memory_store: Dict[str, Dict[str, Any]] = {}
_firestore_client = None
_bigquery_client = None
_cosmos_container = None

MINIMAL_UI_HTML = r"""
<!DOCTYPE html>
<html lang="en" data-theme="light">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Multi-Cloud URL Shortener &amp; Edge Analytics</title>
  <style>
    :root {
      --bg: #f4f5fb;
      --surface: #ffffff;
      --surface-2: #eef0f8;
      --surface-hover: #f8f9fd;
      --border: #dfe3f0;
      --border-strong: #c7cde3;
      --text: #111827;
      --text-2: #374151;
      --muted: #64748b;
      --track: #e6e9f5;
      --primary: #4f46e5;
      --primary-hover: #4338ca;
      --primary-soft: rgba(79, 70, 229, 0.10);
      --hero-1: #6366f1;
      --hero-2: #4f46e5;
      --hero-3: #312e81;
      --cyan: #0891b2;
      --cyan-soft: rgba(8, 145, 178, 0.11);
      --success: #059669;
      --success-soft: rgba(16, 185, 129, 0.12);
      --warn: #d97706;
      --warn-soft: rgba(245, 158, 11, 0.14);
      --danger: #dc2626;
      --danger-soft: rgba(239, 68, 68, 0.12);
      --code-bg: #0e1222;
      --code-text: #dce2f5;
      --shadow-sm: 0 1px 2px rgba(17, 24, 39, 0.04);
      --shadow-lg: 0 24px 56px rgba(15, 23, 42, 0.22);
      --radius: 16px;
      --font: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    }

    html[data-theme="dark"] {
      --bg: #0b0d17;
      --surface: #121627;
      --surface-2: #1b2139;
      --surface-hover: #171c31;
      --border: #242b47;
      --border-strong: #353f64;
      --text: #f1f5f9;
      --text-2: #cbd5e1;
      --muted: #8f9bb8;
      --track: #1f2642;
      --primary: #818cf8;
      --primary-hover: #a5b4fc;
      --primary-soft: rgba(129, 140, 248, 0.16);
      --hero-1: #3730a3;
      --hero-2: #312e81;
      --hero-3: #1e1b4b;
      --cyan: #22d3ee;
      --cyan-soft: rgba(34, 211, 238, 0.14);
      --success: #34d399;
      --success-soft: rgba(16, 185, 129, 0.16);
      --warn: #fbbf24;
      --warn-soft: rgba(245, 158, 11, 0.17);
      --danger: #f87171;
      --danger-soft: rgba(239, 68, 68, 0.18);
      --code-bg: #060811;
      --code-text: #cbd5e1;
      --shadow-sm: 0 1px 2px rgba(0, 0, 0, 0.35);
      --shadow-lg: 0 24px 60px rgba(0, 0, 0, 0.62);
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

    /* Top Navigation Shell */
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
      gap: 14px;
      flex-wrap: wrap;
    }
    .brand { display: flex; align-items: center; gap: 9px; flex-shrink: 0; }
    .brand-icon {
      width: 32px;
      height: 32px;
      border-radius: 10px;
      background: linear-gradient(135deg, #6366f1, #4338ca);
      display: flex;
      align-items: center;
      justify-content: center;
      color: #ffffff;
      box-shadow: 0 4px 12px rgba(79, 70, 229, 0.30);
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
      padding: 7px 12px;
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
    .tab-btn.active .tab-count { background: rgba(79, 70, 229, 0.18); color: var(--primary); }

    .top-actions { display: flex; align-items: center; gap: 7px; margin-left: auto; flex-wrap: wrap; }
    .cloud-pill {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      height: 31px;
      padding: 0 11px;
      border-radius: 999px;
      border: 1px solid var(--border);
      background: var(--surface-2);
      font-size: 11px;
      font-weight: 700;
      color: var(--text-2);
      white-space: nowrap;
      max-width: 110px;
      overflow: hidden;
      text-overflow: ellipsis;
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

    /* Buttons */
    button, .btn-link { font-family: var(--font); cursor: pointer; transition: 0.15s ease; }
    .btn {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 6px;
      height: 33px;
      padding: 0 13px;
      border-radius: 10px;
      font-size: 12.5px;
      font-weight: 600;
      border: 1px solid transparent;
      white-space: nowrap;
      text-decoration: none;
    }
    .btn:disabled { opacity: 0.55; cursor: not-allowed; }
    .btn-sm { height: 29px; padding: 0 10px; font-size: 11.5px; border-radius: 8px; }
    .btn-xs { height: 25px; padding: 0 8px; font-size: 11px; border-radius: 7px; }
    .btn-icon { width: 33px; padding: 0; }
    .btn-primary { background: var(--primary); color: #ffffff; }
    .btn-primary:hover:not(:disabled) { background: var(--primary-hover); }
    html[data-theme="dark"] .btn-primary { color: #0f172a; font-weight: 700; }
    .btn-outline { background: var(--surface); border-color: var(--border); color: var(--text); }
    .btn-outline:hover:not(:disabled) { background: var(--surface-2); border-color: var(--border-strong); }
    .btn-cyan { background: var(--cyan-soft); border-color: rgba(8, 145, 178, 0.34); color: var(--cyan); }
    .btn-cyan:hover:not(:disabled) { background: rgba(8, 145, 178, 0.20); }
    .btn-danger-ghost { background: transparent; border-color: var(--border); color: var(--muted); }
    .btn-danger-ghost:hover:not(:disabled) { border-color: rgba(239, 68, 68, 0.42); background: var(--danger-soft); color: var(--danger); }
    .btn-danger { background: var(--danger); color: #ffffff; }

    /* Main Layout */
    .main { max-width: 1240px; margin: 0 auto; padding: 18px 20px 30px; }

    /* Toast */
    .toast {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      padding: 10px 14px;
      border-radius: 12px;
      border: 1px solid var(--border);
      background: var(--surface);
      margin-bottom: 14px;
      font-size: 12.5px;
    }
    .toast-info { border-color: rgba(79, 70, 229, 0.35); background: var(--primary-soft); }
    .toast-success { border-color: rgba(16, 185, 129, 0.38); background: var(--success-soft); }
    .toast-warn { border-color: rgba(245, 158, 11, 0.42); background: var(--warn-soft); }
    .toast-error { border-color: rgba(239, 68, 68, 0.45); background: var(--danger-soft); }
    .toast-close { background: transparent; border: none; color: var(--muted); font-size: 16px; padding: 0 4px; line-height: 1; }
    .toast a { color: inherit; font-weight: 700; }

    /* Hero Banner with Inline Quick Shorten + Chart */
    .hero {
      border-radius: 18px;
      padding: 20px 22px 14px;
      background: linear-gradient(135deg, var(--hero-1) 0%, var(--hero-2) 50%, var(--hero-3) 100%);
      color: #ffffff;
      box-shadow: 0 12px 30px rgba(49, 46, 129, 0.28);
      margin-bottom: 18px;
    }
    .hero-top {
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 12px;
      flex-wrap: wrap;
      margin-bottom: 12px;
    }
    .hero-title { margin: 0; font-size: 17px; font-weight: 750; letter-spacing: -0.02em; }
    .hero-sub { font-size: 12px; opacity: 0.90; margin-top: 2px; }
    .seg-toggle {
      display: inline-flex;
      background: rgba(255, 255, 255, 0.16);
      border: 1px solid rgba(255, 255, 255, 0.26);
      border-radius: 999px;
      padding: 2px;
      gap: 2px;
    }
    .seg-btn {
      border: none;
      background: transparent;
      color: rgba(255, 255, 255, 0.92);
      font-family: var(--font);
      font-size: 11.5px;
      font-weight: 600;
      padding: 4px 11px;
      border-radius: 999px;
      cursor: pointer;
    }
    .seg-btn.active { background: #ffffff; color: #3730a3; }

    .quick-bar {
      display: grid;
      grid-template-columns: 1.7fr 0.85fr auto;
      gap: 8px;
      background: rgba(255, 255, 255, 0.13);
      border: 1px solid rgba(255, 255, 255, 0.24);
      border-radius: 12px;
      padding: 8px;
      margin-bottom: 14px;
    }
    .q-input {
      height: 36px;
      border-radius: 8px;
      border: 1px solid rgba(255, 255, 255, 0.25);
      background: rgba(15, 23, 42, 0.24);
      color: #ffffff;
      padding: 0 11px;
      font-family: var(--font);
      font-size: 12.5px;
      min-width: 0;
    }
    .q-input::placeholder { color: rgba(255, 255, 255, 0.72); }
    .q-input:focus { outline: none; border-color: #ffffff; background: rgba(15, 23, 42, 0.36); }
    .q-btn {
      height: 36px;
      padding: 0 16px;
      border-radius: 8px;
      border: none;
      background: #ffffff;
      color: #3730a3;
      font-family: var(--font);
      font-size: 12.5px;
      font-weight: 700;
      white-space: nowrap;
    }
    .q-btn:hover:not(:disabled) { background: #eef2ff; }
    .q-btn:disabled { opacity: 0.65; cursor: not-allowed; }

    .hero-chart-wrap { position: relative; }
    .chart-svg { width: 100%; height: auto; display: block; }
    .hero-empty {
      position: absolute;
      inset: 0;
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 10px;
    }
    .hero-empty-pill {
      background: rgba(15, 23, 42, 0.42);
      backdrop-filter: blur(6px);
      border: 1px solid rgba(255, 255, 255, 0.28);
      border-radius: 13px;
      padding: 11px 16px;
      text-align: center;
      max-width: 380px;
      font-size: 12px;
    }
    .hero-empty-pill p { margin: 0 0 8px; }

    /* KPIs & Cards */
    .kpi-grid {
      display: grid;
      grid-template-columns: repeat(4, minmax(0, 1fr));
      gap: 13px;
      margin-bottom: 16px;
    }
    .kpi-card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 15px 16px;
      box-shadow: var(--shadow-sm);
      display: flex;
      flex-direction: column;
      gap: 8px;
      min-width: 0;
    }
    .kpi-icon {
      width: 36px;
      height: 36px;
      border-radius: 11px;
      display: flex;
      align-items: center;
      justify-content: center;
    }
    .kpi-label { font-size: 11.5px; font-weight: 600; color: var(--muted); }
    .kpi-bottom { display: flex; align-items: baseline; justify-content: space-between; gap: 6px; flex-wrap: wrap; }
    .kpi-val { font-size: 21px; font-weight: 750; letter-spacing: -0.025em; line-height: 1.1; overflow: hidden; text-overflow: ellipsis; }
    .kpi-chip { font-size: 10.5px; font-weight: 700; padding: 2px 7px; border-radius: 999px; white-space: nowrap; }

    .card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 17px 18px;
      box-shadow: var(--shadow-sm);
      min-width: 0;
    }
    .card-head {
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 10px;
      margin-bottom: 12px;
      flex-wrap: wrap;
    }
    .card-title { margin: 0; font-size: 14px; font-weight: 700; }
    .card-sub { margin: 2px 0 0; font-size: 11.5px; color: var(--muted); }

    .grid-2 { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.08fr); gap: 14px; }

    /* Pills */
    .pill {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      font-size: 10.5px;
      font-weight: 700;
      padding: 2px 7px;
      border-radius: 999px;
      white-space: nowrap;
    }
    .pill-indigo { background: var(--primary-soft); color: var(--primary); }
    .pill-cyan { background: var(--cyan-soft); color: var(--cyan); }
    .pill-ok { background: var(--success-soft); color: var(--success); }
    .pill-warn { background: var(--warn-soft); color: var(--warn); }
    .pill-err { background: var(--danger-soft); color: var(--danger); }
    .pill-neutral { background: var(--surface-2); color: var(--text-2); border: 1px solid var(--border); }

    /* Event Feed */
    .ev-list { display: flex; flex-direction: column; gap: 8px; }
    .ev-item {
      border: 1px solid var(--border);
      border-radius: 11px;
      padding: 10px 12px;
      background: var(--surface-hover);
      display: flex;
      flex-direction: column;
      gap: 4px;
    }
    .ev-top { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
    .ev-meta { font-size: 11px; color: var(--muted); display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }

    /* Filter / Track Bars */
    .bar-row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 13px; }
    .f-input {
      height: 33px;
      padding: 0 11px;
      border-radius: 9px;
      border: 1px solid var(--border);
      background: var(--surface);
      color: var(--text);
      font-family: var(--font);
      font-size: 12px;
      min-width: 150px;
      flex: 1;
      max-width: 260px;
    }
    .f-input:focus { outline: none; border-color: var(--primary); box-shadow: 0 0 0 3px var(--primary-soft); }

    /* Responsive Non-Clipping Table -> Cards */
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
    .data-table td {
      padding: 10px 13px;
      border-bottom: 1px solid var(--border);
      font-size: 12px;
      vertical-align: middle;
    }
    .data-table tr:last-child td { border-bottom: none; }
    .data-table tbody tr { cursor: pointer; transition: background 0.12s ease; }
    .data-table tbody tr:hover { background: var(--surface-hover); }
    .data-table tbody tr.selected { background: var(--primary-soft); }
    .data-table tbody tr.selected td:first-child { box-shadow: inset 3px 0 0 var(--primary); }
    .dest-cell { max-width: 240px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--muted); font-size: 11.5px; }
    .short-a { color: var(--primary); font-weight: 700; text-decoration: none; }
    .short-a:hover { text-decoration: underline; }
    .cell-actions { display: flex; gap: 5px; flex-wrap: wrap; }

    /* Inspector */
    .detail-grid { display: grid; grid-template-columns: minmax(0, 1.15fr) minmax(0, 1fr); gap: 15px; align-items: start; }
    .meta-grid {
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 9px;
      padding: 11px 12px;
      border-radius: 12px;
      background: var(--surface-hover);
      border: 1px solid var(--border);
      margin: 10px 0 12px;
    }
    .meta-k { font-size: 10px; text-transform: uppercase; letter-spacing: 0.04em; color: var(--muted); font-weight: 700; }
    .meta-v { font-size: 12.5px; font-weight: 700; margin-top: 2px; word-break: break-word; }
    .spark-panel {
      border: 1px solid var(--border);
      background: var(--surface-hover);
      border-radius: 12px;
      padding: 12px 13px;
    }
    .bd-row { margin-bottom: 8px; }
    .bd-row:last-child { margin-bottom: 0; }
    .bd-label { display: flex; justify-content: space-between; font-size: 11.5px; margin-bottom: 3px; gap: 8px; }
    .bd-track { height: 7px; border-radius: 999px; background: var(--track); overflow: hidden; }
    .bd-fill { height: 100%; border-radius: 999px; background: var(--primary); }

    pre {
      background: var(--code-bg);
      color: var(--code-text);
      padding: 11px;
      border-radius: 10px;
      overflow-x: auto;
      font-family: var(--mono);
      font-size: 11.5px;
      line-height: 1.45;
      margin: 8px 0 0;
    }
    details summary { cursor: pointer; font-size: 12px; font-weight: 600; color: var(--primary); margin-top: 10px; }

    /* Empty State */
    .empty-state {
      display: flex;
      flex-direction: column;
      align-items: center;
      text-align: center;
      padding: 24px 14px;
      color: var(--muted);
    }
    .empty-state h4 { margin: 0 0 4px; font-size: 13.5px; color: var(--text); }
    .empty-state p { margin: 0 0 11px; font-size: 12px; max-width: 310px; }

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
      background: #0f172a;
      color: #f8fafc;
      border: 1px solid #334155;
      border-radius: 9px;
      padding: 8px 10px;
      font-size: 11.5px;
      box-shadow: 0 10px 26px rgba(0, 0, 0, 0.36);
      opacity: 0;
      transition: opacity 0.1s ease;
    }
    .tooltip.visible { opacity: 1; }

    /* Modals */
    .modal-backdrop {
      position: fixed;
      inset: 0;
      z-index: 100;
      background: rgba(11, 13, 23, 0.58);
      backdrop-filter: blur(3px);
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 14px;
    }
    .modal {
      width: 100%;
      max-width: 520px;
      max-height: 92vh;
      overflow-y: auto;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 16px;
      box-shadow: var(--shadow-lg);
    }
    .modal-sm { max-width: 400px; }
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
    .field { margin-bottom: 11px; }
    .field label { display: block; font-size: 12px; font-weight: 600; color: var(--text-2); margin-bottom: 4px; }
    .field input {
      width: 100%;
      padding: 8px 10px;
      border-radius: 9px;
      border: 1px solid var(--border-strong);
      background: var(--surface);
      color: var(--text);
      font-family: var(--font);
      font-size: 13px;
    }
    .field input:focus { outline: none; border-color: var(--primary); box-shadow: 0 0 0 3px var(--primary-soft); }
    .field-hint { font-size: 11px; color: var(--muted); margin-top: 3px; }
    .form-error {
      padding: 8px 10px;
      border-radius: 8px;
      background: var(--danger-soft);
      border: 1px solid rgba(239, 68, 68, 0.40);
      color: var(--danger);
      font-size: 12px;
      margin-bottom: 10px;
    }

    /* Responsive Breakpoints (split-screen friendly) */
    @media (max-width: 900px) {
      .grid-2, .detail-grid { grid-template-columns: 1fr; }
      .nav-tabs { order: 3; width: 100%; margin-left: 0; overflow-x: auto; padding-top: 2px; }
      .quick-bar { grid-template-columns: 1fr; }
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
      .dest-cell { max-width: 100%; }
    }
    @media (max-width: 680px) {
      .kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
      .meta-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
      .topbar-inner, .subbar, .main, .footer { padding-left: 14px; padding-right: 14px; }
    }
    @media (max-width: 480px) {
      .preset-grid, .meta-grid { grid-template-columns: 1fr; }
    }
  </style>
</head>
<body>
  <header class="topbar">
    <div class="topbar-inner">
      <div class="brand">
        <div class="brand-icon" aria-hidden="true">
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
            <path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/>
            <path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>
          </svg>
        </div>
        <div>
          <div class="brand-name">LinkPulse</div>
          <div class="brand-sub">Project 001</div>
        </div>
      </div>

      <nav class="nav-tabs" aria-label="Primary navigation">
        <button type="button" class="tab-btn active" data-tab="overview">Overview</button>
        <button type="button" class="tab-btn" data-tab="links">Links <span class="tab-count" id="nav-links-count">0</span></button>
        <button type="button" class="tab-btn" data-tab="telemetry">Telemetry <span class="tab-count" id="nav-ev-count">0</span></button>
      </nav>

      <div class="top-actions">
        <span class="cloud-pill" id="cloud-pill" title="Detecting runtime backend">
          <span class="dot" id="cloud-dot" style="background:#10b981;"></span>
          <span id="cloud-label">LOADING</span>
        </span>
        <button type="button" class="btn btn-icon btn-outline" id="theme-toggle" title="Toggle light/dark theme" aria-label="Toggle light/dark theme">
          <svg id="icon-sun" class="hidden" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l1.41 1.41"/></svg>
          <svg id="icon-moon" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/></svg>
        </button>
        <button type="button" class="btn btn-sm btn-outline" id="refresh-all-btn" title="Refresh stats for tracked links">Sync</button>
        <button type="button" class="btn btn-primary" id="open-new-btn">+ New Link</button>
      </div>
    </div>
    <div class="subbar">
      <span id="backend-desc">Multi-Cloud URL Shortener &amp; Edge Analytics</span>
      <span><a href="/docs" target="_blank" rel="noopener" style="color:var(--primary);text-decoration:none;font-weight:600;">Swagger</a> &bull; <a href="/health" target="_blank" rel="noopener" style="color:var(--primary);text-decoration:none;font-weight:600;">Health JSON</a></span>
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
            <h1 class="hero-title">Multi-Cloud URL Shortener &amp; Edge Telemetry</h1>
            <div class="hero-sub">Create instant HTTP 302 redirects and observe live click analytics across clouds</div>
          </div>
          <div class="seg-toggle" role="group" aria-label="Hero chart view">
            <button type="button" class="seg-btn active" data-mode="timeline">Click Timeline</button>
            <button type="button" class="seg-btn" data-mode="links">By Link</button>
          </div>
        </div>

        <form class="quick-bar" id="quick-form" novalidate>
          <input class="q-input" id="q-url" type="url" placeholder="Paste destination URL (e.g. https://www.linkedin.com/in/damilolaakinbi/)" />
          <input class="q-input" id="q-alias" type="text" placeholder="Optional alias (3-32 chars)" maxlength="32" />
          <button class="q-btn" id="q-submit" type="submit">Shorten URL</button>
        </form>

        <div class="hero-chart-wrap">
          <svg class="chart-svg" id="hero-svg" viewBox="0 0 760 184" role="img" aria-label="Edge click telemetry chart"></svg>
          <div class="hero-empty hidden" id="hero-empty">
            <div class="hero-empty-pill">
              <p>No redirect clicks recorded for tracked links yet. Shorten a URL above or track an existing alias (such as <strong>dami-demo</strong>).</p>
              <div style="display:flex;gap:7px;justify-content:center;flex-wrap:wrap;">
                <button type="button" class="btn btn-sm" style="background:#fff;color:#3730a3;" id="hero-track-btn">Track Existing Alias</button>
                <button type="button" class="btn btn-sm" style="background:rgba(255,255,255,0.2);color:#fff;border-color:rgba(255,255,255,0.35);" id="hero-preset-btn">Try Presets</button>
              </div>
            </div>
          </div>
        </div>
      </div>

      <div class="kpi-grid">
        <div class="kpi-card">
          <div class="kpi-icon" style="background:var(--primary-soft);color:var(--primary);">
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/></svg>
          </div>
          <div class="kpi-label">Tracked Links</div>
          <div class="kpi-bottom">
            <div class="kpi-val tabular" id="kpi-links">0</div>
            <span class="kpi-chip" style="background:var(--primary-soft);color:var(--primary);" id="kpi-links-chip">Local list</span>
          </div>
        </div>

        <div class="kpi-card">
          <div class="kpi-icon" style="background:var(--cyan-soft);color:var(--cyan);">
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 12h-4l-3 9L9 3l-3 9H2"/></svg>
          </div>
          <div class="kpi-label">Total Edge Clicks</div>
          <div class="kpi-bottom">
            <div class="kpi-val tabular" id="kpi-clicks">0</div>
            <span class="kpi-chip" style="background:var(--cyan-soft);color:var(--cyan);" id="kpi-clicks-chip">302 hits</span>
          </div>
        </div>

        <div class="kpi-card">
          <div class="kpi-icon" style="background:var(--success-soft);color:var(--success);">
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/></svg>
          </div>
          <div class="kpi-label" id="kpi-bq-label">BQ Verified Clicks</div>
          <div class="kpi-bottom">
            <div class="kpi-val tabular" id="kpi-bq">—</div>
            <span class="kpi-chip" style="background:var(--success-soft);color:var(--success);" id="kpi-bq-chip">Standby</span>
          </div>
        </div>

        <div class="kpi-card">
          <div class="kpi-icon" style="background:var(--warn-soft);color:var(--warn);">
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="23 6 13.5 15.5 8.5 10.5 1 18"/><polyline points="17 6 23 6 23 12"/></svg>
          </div>
          <div class="kpi-label">Top Short Link</div>
          <div class="kpi-bottom">
            <div class="kpi-val mono" style="font-size:17px;" id="kpi-top">—</div>
            <span class="kpi-chip" style="background:var(--warn-soft);color:var(--warn);" id="kpi-top-chip">0 clicks</span>
          </div>
        </div>
      </div>

      <div class="grid-2">
        <div class="card">
          <div class="card-head">
            <div>
              <h2 class="card-title">Clicks by Short Link</h2>
              <p class="card-sub">Click a bar to inspect telemetry for that alias</p>
            </div>
          </div>
          <svg class="chart-svg" id="bar-svg" viewBox="0 0 460 196" role="img" aria-label="Total clicks per short link"></svg>
        </div>

        <div class="card">
          <div class="card-head">
            <div>
              <h2 class="card-title">Recent Edge Redirects</h2>
              <p class="card-sub">Latest captured click metadata across tracked links</p>
            </div>
            <button type="button" class="btn btn-sm btn-outline" id="goto-tel-btn">Full Log &rarr;</button>
          </div>
          <div id="ov-events"></div>
        </div>
      </div>
    </section>

    <!-- LINKS TAB -->
    <section id="tab-links" class="hidden">
      <div class="bar-row">
        <input type="text" class="f-input" id="track-input" placeholder="Track existing alias (e.g. dami-demo)" maxlength="32" />
        <button type="button" class="btn btn-sm btn-cyan" id="track-btn">Track Code</button>
        <input type="text" class="f-input" id="f-search" placeholder="Search tracked links... (Ctrl+K)" />
        <button type="button" class="btn btn-sm btn-outline" id="export-links-btn">Export CSV</button>
        <button type="button" class="btn btn-sm btn-danger-ghost" id="open-clear-btn">Clear List</button>
      </div>

      <div class="table-card">
        <div class="table-head">
          <span id="links-count-label">0 links</span>
          <span class="muted" style="font-size:11px;font-weight:500;">Tracked per browser origin &bull; Keys: j / k</span>
        </div>
        <div id="links-wrap"></div>
      </div>

      <div class="card" id="link-detail"></div>
    </section>

    <!-- TELEMETRY TAB -->
    <section id="tab-telemetry" class="hidden">
      <div class="grid-2" style="margin-bottom:14px;">
        <div class="card">
          <div class="card-head">
            <div>
              <h2 class="card-title">Browsers &amp; Clients</h2>
              <p class="card-sub">Parsed from captured HTTP User-Agent headers</p>
            </div>
          </div>
          <div id="tel-browsers"></div>
        </div>
        <div class="card">
          <div class="card-head">
            <div>
              <h2 class="card-title">Traffic Referrers</h2>
              <p class="card-sub">Direct hits vs. referring domains</p>
            </div>
          </div>
          <div id="tel-referrers"></div>
        </div>
      </div>

      <div class="table-card">
        <div class="table-head">
          <span id="tel-count-label">0 click events</span>
          <div style="display:flex;gap:8px;align-items:center;">
            <input type="text" class="f-input" id="tel-filter" style="height:28px;min-width:140px;max-width:200px;" placeholder="Filter alias, region..." />
            <button type="button" class="btn btn-xs btn-outline" id="export-events-btn">Export Events CSV</button>
          </div>
        </div>
        <div id="tel-wrap"></div>
      </div>
    </section>
  </main>

  <footer class="footer">
    <span>Project 001 &bull; <code class="mono">001-multicloud-url-shortener</code></span>
    <span><a href="/docs" target="_blank" rel="noopener">Swagger API Docs</a> &bull; <a href="/health" target="_blank" rel="noopener">Health JSON</a></span>
  </footer>

  <!-- NEW LINK MODAL -->
  <div class="modal-backdrop hidden" id="new-modal" role="dialog" aria-modal="true" aria-labelledby="new-modal-title">
    <div class="modal">
      <div class="modal-head">
        <h3 id="new-modal-title">Create Short Link</h3>
        <button type="button" class="toast-close" id="close-new-btn" aria-label="Close modal">&times;</button>
      </div>
      <form id="modal-form" novalidate>
        <div class="modal-body">
          <div style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:0.04em;color:var(--muted);margin-bottom:6px;">1-Click Portfolio Presets</div>
          <div class="preset-grid">
            <button type="button" class="preset-chip" data-preset="gh">GitHub Repo<span>multicloud-iac-100</span></button>
            <button type="button" class="preset-chip" data-preset="li">LinkedIn Profile<span>damilolaakinbi</span></button>
            <button type="button" class="preset-chip" data-preset="docs">FastAPI Docs<span>Self-link to /docs</span></button>
            <button type="button" class="preset-chip" data-preset="health">Health Endpoint<span>Self-link to /health</span></button>
          </div>

          <div id="form-error" class="form-error hidden" role="alert"></div>

          <div class="field">
            <label for="m-url">Destination URL</label>
            <input id="m-url" type="url" placeholder="https://github.com/dami-akinbi/multicloud-iac-100" required />
          </div>
          <div class="field">
            <label for="m-alias">Custom Alias (Optional)</label>
            <input id="m-alias" type="text" maxlength="32" placeholder="e.g. dami-demo" />
            <div class="field-hint">3–32 chars (letters, numbers, -, _). Leave blank for an auto-generated 6-char slug.</div>
          </div>
        </div>
        <div class="modal-foot">
          <button type="button" class="btn btn-outline" id="cancel-new-btn">Cancel</button>
          <button type="submit" class="btn btn-primary" id="m-submit">Shorten URL</button>
        </div>
      </form>
    </div>
  </div>

  <!-- CLEAR LOCAL TRACKED LIST MODAL -->
  <div class="modal-backdrop hidden" id="clear-modal" role="dialog" aria-modal="true" aria-labelledby="clear-modal-title">
    <div class="modal modal-sm">
      <div class="modal-head">
        <h3 id="clear-modal-title">Clear Tracked Link List?</h3>
        <button type="button" class="toast-close" id="close-clear-btn" aria-label="Close modal">&times;</button>
      </div>
      <div class="modal-body">
        <p style="margin:0;font-size:12.5px;color:var(--text-2);">Removes saved aliases from this browser&apos;s <code class="mono">localStorage</code> dashboard view. Existing short links in Firestore / Cosmos DB stay active and can be re-tracked anytime via <strong>Track Code</strong>.</p>
      </div>
      <div class="modal-foot">
        <button type="button" class="btn btn-outline" id="cancel-clear-btn">Cancel</button>
        <button type="button" class="btn btn-danger" id="confirm-clear-btn">Clear View</button>
      </div>
    </div>
  </div>

  <div class="tooltip" id="tooltip"></div>

  <script>
    (function () {
      const RESERVED = ["ui", "health", "shorten", "stats", "docs", "openapi.json", "redoc"];
      const ALIAS_RE = /^[a-zA-Z0-9_-]{3,32}$/;
      const STORE_KEY = "linkpulse_001_codes:" + window.location.origin;

      const state = {
        tab: "overview",
        heroMode: "timeline",
        health: null,
        codes: [],
        records: {},
        missing: {},
        selected: null,
        search: "",
        telFilter: ""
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

      function safeHttpUrl(u) {
        const s = String(u || "").trim();
        return /^https?:\/\//i.test(s) ? s : "#";
      }

      function shortUrl(code) {
        return window.location.origin + "/" + encodeURIComponent(code);
      }

      function fmtNum(v) {
        return Number(v || 0).toLocaleString("en-US");
      }

      function fmtTime(iso) {
        if (!iso) return "-";
        const d = new Date(iso);
        if (isNaN(d.getTime())) return String(iso);
        return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
      }

      function fmtDateTime(iso) {
        if (!iso) return "-";
        const d = new Date(iso);
        if (isNaN(d.getTime())) return String(iso);
        return d.toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
      }

      function parseUA(ua) {
        const s = String(ua || "unknown");
        const low = s.toLowerCase();
        let browser = "Other";
        if (low.indexOf("curl/") >= 0) browser = "curl";
        else if (low.indexOf("python") >= 0 || low.indexOf("httpx") >= 0) browser = "Python Client";
        else if (low.indexOf("edg/") >= 0) browser = "Edge";
        else if (low.indexOf("chrome/") >= 0 && low.indexOf("chromium") < 0) browser = "Chrome";
        else if (low.indexOf("firefox/") >= 0) browser = "Firefox";
        else if (low.indexOf("safari/") >= 0 && low.indexOf("chrome/") < 0) browser = "Safari";
        else if (low.indexOf("bot") >= 0 || low.indexOf("spider") >= 0) browser = "Bot";

        let os = "";
        if (low.indexOf("windows") >= 0) os = "Windows";
        else if (low.indexOf("iphone") >= 0 || low.indexOf("ipad") >= 0) os = "iOS";
        else if (low.indexOf("android") >= 0) os = "Android";
        else if (low.indexOf("mac os x") >= 0 || low.indexOf("macintosh") >= 0) os = "macOS";
        else if (low.indexOf("linux") >= 0) os = "Linux";
        return os ? browser + " / " + os : browser;
      }

      function parseRef(ref) {
        const s = String(ref || "direct").trim();
        if (!s || s.toLowerCase() === "direct") return "direct";
        try { return new URL(s).hostname || s; } catch { return s.slice(0, 32); }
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

      /* Storage */
      function loadStoredCodes() {
        try {
          const raw = localStorage.getItem(STORE_KEY);
          if (!raw) return [];
          const arr = JSON.parse(raw);
          return Array.isArray(arr) ? arr.filter((c) => typeof c === "string" && c.length > 0) : [];
        } catch { return []; }
      }
      function saveStoredCodes() {
        try { localStorage.setItem(STORE_KEY, JSON.stringify(state.codes)); } catch {}
      }

      /* Theme */
      function applyTheme(t) {
        const next = t === "dark" ? "dark" : "light";
        document.documentElement.setAttribute("data-theme", next);
        try { localStorage.setItem("linkpulse_theme", next); } catch {}
        $("icon-sun").classList.toggle("hidden", next !== "dark");
        $("icon-moon").classList.toggle("hidden", next === "dark");
      }

      /* Toast */
      let toastTimer = null;
      function showToast(htmlMsg, kind) {
        const el = $("toast");
        el.className = "toast toast-" + (kind || "info");
        $("toast-text").innerHTML = htmlMsg;
        if (toastTimer) clearTimeout(toastTimer);
        if (kind !== "error") {
          toastTimer = setTimeout(() => el.classList.add("hidden"), 7000);
        }
      }

      /* Tooltip */
      const tip = $("tooltip");
      function showTip(evt, html) {
        tip.innerHTML = html;
        tip.classList.add("visible");
        moveTip(evt);
      }
      function moveTip(evt) {
        const pad = 12;
        const w = tip.offsetWidth || 180;
        const h = tip.offsetHeight || 54;
        let x = evt.clientX + pad;
        let y = evt.clientY - h / 2;
        if (x + w > window.innerWidth - 10) x = evt.clientX - w - pad;
        if (y < 10) y = 10;
        tip.style.left = x + "px";
        tip.style.top = y + "px";
      }
      function hideTip() { tip.classList.remove("visible"); }

      /* Tabs */
      function setTab(tab) {
        state.tab = tab;
        document.querySelectorAll(".tab-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
        $("tab-overview").classList.toggle("hidden", tab !== "overview");
        $("tab-links").classList.toggle("hidden", tab !== "links");
        $("tab-telemetry").classList.toggle("hidden", tab !== "telemetry");
      }

      /* Data helpers */
      function activeRecords() {
        return state.codes.map((c) => state.records[c]).filter(Boolean);
      }
      function allEvents() {
        const list = [];
        activeRecords().forEach((r) => {
          (r.recent_events || []).forEach((ev) => list.push(ev));
        });
        list.sort((a, b) => new Date(b.clicked_at || 0).getTime() - new Date(a.clicked_at || 0).getTime());
        return list;
      }
      function filteredCodes() {
        const q = state.search.trim().toLowerCase();
        if (!q) return state.codes.slice();
        return state.codes.filter((c) => {
          const r = state.records[c];
          const hay = (c + " " + (r ? r.target_url : "")).toLowerCase();
          return hay.indexOf(q) >= 0;
        });
      }

      /* Render KPIs */
      function renderKPIs() {
        const recs = activeRecords();
        const evs = allEvents();
        const totalClicks = recs.reduce((acc, r) => acc + Number(r.total_clicks || 0), 0);
        const cloud = (state.health && state.health.cloud ? state.health.cloud : "local").toLowerCase();

        $("nav-links-count").textContent = String(state.codes.length);
        $("nav-ev-count").textContent = String(evs.length);

        $("kpi-links").textContent = fmtNum(state.codes.length);
        $("kpi-links-chip").textContent = state.codes.length === 0 ? "Empty" : "Tracked";

        $("kpi-clicks").textContent = fmtNum(totalClicks);
        $("kpi-clicks-chip").textContent = evs.length + " logged";

        if (cloud === "gcp") {
          $("kpi-bq-label").textContent = "BQ Verified Clicks";
          const hasBq = recs.some((r) => r.bigquery_verified_clicks !== null && r.bigquery_verified_clicks !== undefined);
          if (hasBq) {
            const bqSum = recs.reduce((acc, r) => acc + Number(r.bigquery_verified_clicks || 0), 0);
            $("kpi-bq").textContent = fmtNum(bqSum);
            $("kpi-bq-chip").textContent = bqSum === totalClicks ? "In sync" : "Streaming";
          } else {
            $("kpi-bq").textContent = "—";
            $("kpi-bq-chip").textContent = recs.length ? "Pending" : "Standby";
          }
        } else {
          $("kpi-bq-label").textContent = "Store Sync";
          $("kpi-bq").textContent = recs.length ? "Live" : "—";
          $("kpi-bq-chip").textContent = cloud === "azure" ? "Cosmos DB" : "In-Memory";
        }

        const top = recs.slice().sort((a, b) => Number(b.total_clicks || 0) - Number(a.total_clicks || 0))[0];
        if (top) {
          $("kpi-top").textContent = top.code.length > 12 ? top.code.slice(0, 11) + ".." : top.code;
          $("kpi-top-chip").textContent = fmtNum(top.total_clicks) + (top.total_clicks === 1 ? " click" : " clicks");
        } else {
          $("kpi-top").textContent = "—";
          $("kpi-top-chip").textContent = "0 clicks";
        }
      }

      /* Render Hero Chart */
      function renderHero() {
        const svg = $("hero-svg");
        const W = 760, H = 184;
        const recs = activeRecords();
        const evs = allEvents().slice().reverse();

        if (state.heroMode === "links") {
          if (recs.length === 0) {
            svg.innerHTML = emptyHeroGrid(W, H);
            $("hero-empty").classList.remove("hidden");
            return;
          }
          $("hero-empty").classList.add("hidden");
          const rows = recs.slice().sort((a, b) => Number(b.total_clicks || 0) - Number(a.total_clicks || 0)).slice(0, 5);
          const pad = { t: 14, r: 68, b: 24, l: 108 };
          const plotW = W - pad.l - pad.r;
          const plotH = H - pad.t - pad.b;
          const axis = intAxis(Math.max(...rows.map((r) => Number(r.total_clicks || 0)), 0), 4);
          const xScale = (v) => pad.l + (v / axis.max) * plotW;

          let out = "";
          axis.ticks.forEach((tv) => {
            const x = xScale(tv);
            out += '<line x1="' + x.toFixed(1) + '" y1="' + pad.t + '" x2="' + x.toFixed(1) + '" y2="' + (H - pad.b) + '" stroke="rgba(255,255,255,0.18)" stroke-dasharray="3 4"/>';
            out += '<text x="' + x.toFixed(1) + '" y="' + (H - 8) + '" text-anchor="middle" fill="rgba(255,255,255,0.85)" font-size="10.5">' + tv + '</text>';
          });
          const slotH = plotH / rows.length;
          const barH = Math.min(22, Math.max(12, slotH * 0.56));
          rows.forEach((r, i) => {
            const cy = pad.t + i * slotH + slotH / 2;
            const y = cy - barH / 2;
            const c = Number(r.total_clicks || 0);
            const bw = c > 0 ? Math.max(6, xScale(c) - pad.l) : 3;
            const lbl = r.code.length > 14 ? r.code.slice(0, 14) : r.code;
            out += '<text x="' + (pad.l - 10) + '" y="' + (cy + 3.5).toFixed(1) + '" text-anchor="end" fill="#ffffff" font-size="11" font-weight="600">' + esc(lbl) + '</text>';
            out += '<rect x="' + pad.l + '" y="' + y.toFixed(1) + '" width="' + plotW + '" height="' + barH.toFixed(1) + '" rx="5" fill="rgba(255,255,255,0.13)"/>';
            out += '<rect class="h-bar" data-code="' + esc(r.code) + '" x="' + pad.l + '" y="' + y.toFixed(1) + '" width="' + bw.toFixed(1) + '" height="' + barH.toFixed(1) + '" rx="5" fill="#67e8f9" style="cursor:pointer;"/>';
            out += '<text x="' + (W - pad.r + 10) + '" y="' + (cy + 3.5).toFixed(1) + '" fill="#ffffff" font-size="11" font-weight="700">' + c + (r.bigquery_verified_clicks != null ? ' (' + r.bigquery_verified_clicks + ' BQ)' : '') + '</text>';
          });
          svg.innerHTML = out;
          svg.querySelectorAll(".h-bar").forEach((el) => {
            el.addEventListener("click", () => {
              state.selected = el.dataset.code;
              setTab("links");
              renderLinks();
            });
          });
          return;
        }

        if (evs.length === 0) {
          svg.innerHTML = emptyHeroGrid(W, H);
          $("hero-empty").classList.remove("hidden");
          return;
        }
        $("hero-empty").classList.add("hidden");

        const ptsRaw = [{ label: "Start", val: 0, code: "" }];
        evs.forEach((ev, idx) => {
          ptsRaw.push({ label: fmtTime(ev.clicked_at), val: idx + 1, code: ev.code });
        });
        const pad = { t: 16, r: 22, b: 26, l: 42 };
        const plotW = W - pad.l - pad.r;
        const plotH = H - pad.t - pad.b;
        const axis = intAxis(ptsRaw[ptsRaw.length - 1].val, 4);
        const yScale = (v) => pad.t + plotH - (v / axis.max) * plotH;
        const xScale = (i) => pad.l + (i / Math.max(1, ptsRaw.length - 1)) * plotW;

        let out = '<defs><linearGradient id="lpArea" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#ffffff" stop-opacity="0.34"/><stop offset="100%" stop-color="#ffffff" stop-opacity="0.02"/></linearGradient></defs>';
        axis.ticks.forEach((tv) => {
          const y = yScale(tv);
          out += '<line x1="' + pad.l + '" y1="' + y.toFixed(1) + '" x2="' + (W - pad.r) + '" y2="' + y.toFixed(1) + '" stroke="rgba(255,255,255,0.18)" stroke-dasharray="3 4"/>';
          out += '<text x="' + (pad.l - 8) + '" y="' + (y + 3.5).toFixed(1) + '" text-anchor="end" fill="rgba(255,255,255,0.84)" font-size="10.5">' + tv + '</text>';
        });
        const pts = ptsRaw.map((p, i) => ({ x: xScale(i), y: yScale(p.val), label: p.label, val: p.val, code: p.code }));
        const line = smoothPath(pts);
        const area = line + ' L' + pts[pts.length - 1].x.toFixed(1) + ',' + yScale(0).toFixed(1) + ' L' + pts[0].x.toFixed(1) + ',' + yScale(0).toFixed(1) + ' Z';
        out += '<path d="' + area + '" fill="url(#lpArea)"/>';
        out += '<path d="' + line + '" fill="none" stroke="#ffffff" stroke-width="2.7" stroke-linecap="round"/>';

        const step = Math.max(1, Math.ceil(pts.length / 7));
        pts.forEach((p, i) => {
          if (i === 0 || i === pts.length - 1 || i % step === 0) {
            out += '<text x="' + p.x.toFixed(1) + '" y="' + (H - 8) + '" text-anchor="middle" fill="rgba(255,255,255,0.86)" font-size="10">' + esc(p.label) + '</text>';
          }
          out += '<circle cx="' + p.x.toFixed(1) + '" cy="' + p.y.toFixed(1) + '" r="3.8" fill="#67e8f9" stroke="#ffffff" stroke-width="1.8"/>';
          out += '<circle class="tp-hit" data-i="' + i + '" cx="' + p.x.toFixed(1) + '" cy="' + p.y.toFixed(1) + '" r="11" fill="transparent" style="cursor:pointer;"/>';
        });
        svg.innerHTML = out;
        svg.querySelectorAll(".tp-hit").forEach((el) => {
          const p = pts[Number(el.dataset.i)];
          const html = '<strong>' + esc(p.label) + '</strong><br/>Cumulative clicks: <strong>' + p.val + '</strong>' + (p.code ? '<br/>Alias: ' + esc(p.code) : '');
          el.addEventListener("mouseenter", (e) => showTip(e, html));
          el.addEventListener("mousemove", moveTip);
          el.addEventListener("mouseleave", hideTip);
        });
      }

      function emptyHeroGrid(W, H) {
        const pad = { t: 16, r: 22, b: 26, l: 42 };
        const plotH = H - pad.t - pad.b;
        let out = "";
        [0, 1, 2, 3, 4].forEach((tv) => {
          const y = pad.t + plotH - (tv / 4) * plotH;
          out += '<line x1="' + pad.l + '" y1="' + y.toFixed(1) + '" x2="' + (W - pad.r) + '" y2="' + y.toFixed(1) + '" stroke="rgba(255,255,255,0.18)" stroke-dasharray="3 4"/>';
          out += '<text x="' + (pad.l - 8) + '" y="' + (y + 3.5).toFixed(1) + '" text-anchor="end" fill="rgba(255,255,255,0.75)" font-size="10.5">' + tv + '</text>';
        });
        return out;
      }

      /* Overview Bar Chart (clean short/wrapped labels) */
      function renderBarChart() {
        const svg = $("bar-svg");
        const recs = activeRecords().slice().sort((a, b) => Number(b.total_clicks || 0) - Number(a.total_clicks || 0)).slice(0, 4);
        const W = 460, H = 196;
        const pad = { t: 18, r: 16, b: 42, l: 34 };
        const plotW = W - pad.l - pad.r;
        const plotH = H - pad.t - pad.b;
        const axis = intAxis(recs.length ? Math.max(...recs.map((r) => Number(r.total_clicks || 0))) : 0, 4);
        const yScale = (v) => pad.t + plotH - (v / axis.max) * plotH;

        let out = "";
        axis.ticks.forEach((tv) => {
          const y = yScale(tv);
          out += '<line x1="' + pad.l + '" y1="' + y.toFixed(1) + '" x2="' + (W - pad.r) + '" y2="' + y.toFixed(1) + '" stroke="var(--border)" stroke-width="1"/>';
          out += '<text x="' + (pad.l - 7) + '" y="' + (y + 3.5).toFixed(1) + '" text-anchor="end" fill="var(--muted)" font-size="10.5">' + tv + '</text>';
        });

        if (recs.length === 0) {
          out += '<text x="' + (W / 2) + '" y="' + (pad.t + plotH / 2) + '" text-anchor="middle" fill="var(--muted)" font-size="12">Shorten or track a link to compare clicks</text>';
          svg.innerHTML = out;
          return;
        }

        const colors = ["#6366f1", "#06b6d4", "#10b981", "#f59e0b"];
        const slotW = plotW / recs.length;
        const barW = Math.min(62, Math.max(30, slotW * 0.56));
        recs.forEach((r, i) => {
          const c = Number(r.total_clicks || 0);
          const cx = pad.l + i * slotW + slotW / 2;
          const x = cx - barW / 2;
          const y = yScale(c);
          const h = c > 0 ? Math.max(5, yScale(0) - y) : 2;
          const barY = c > 0 ? y : yScale(0) - 2;
          out += '<rect class="ov-bar" data-code="' + esc(r.code) + '" x="' + x.toFixed(1) + '" y="' + barY.toFixed(1) + '" width="' + barW.toFixed(1) + '" height="' + h.toFixed(1) + '" rx="6" fill="' + colors[i % colors.length] + '" style="cursor:pointer;"/>';
          out += '<text x="' + cx.toFixed(1) + '" y="' + Math.max(12, barY - 5).toFixed(1) + '" text-anchor="middle" fill="var(--text-2)" font-size="11.5" font-weight="700">' + c + '</text>';
          const parts = r.code.length > 10 ? [r.code.slice(0, 10), r.code.slice(10, 20)] : [r.code];
          out += '<text x="' + cx.toFixed(1) + '" y="' + (H - 24) + '" text-anchor="middle" fill="var(--muted)" font-size="10.5" font-weight="600">' +
            parts.map((ln, idx) => '<tspan x="' + cx.toFixed(1) + '" dy="' + (idx === 0 ? 0 : 12) + '">' + esc(ln) + '</tspan>').join("") + '</text>';
        });
        svg.innerHTML = out;
        svg.querySelectorAll(".ov-bar").forEach((el) => {
          el.addEventListener("click", () => {
            state.selected = el.dataset.code;
            setTab("links");
            renderLinks();
          });
        });
      }

      /* Overview Recent Events */
      function renderOverviewEvents() {
        const evs = allEvents().slice(0, 5);
        const box = $("ov-events");
        if (evs.length === 0) {
          box.innerHTML = '<div class="empty-state"><h4>No redirects captured yet</h4><p>Open any created short link to fire a live HTTP 302 redirect, then press <strong>Sync</strong>.</p></div>';
          return;
        }
        box.innerHTML = '<div class="ev-list">' + evs.map((ev) =>
          '<div class="ev-item">' +
            '<div class="ev-top"><span class="mono pill pill-indigo">/' + esc(ev.code) + '</span><span class="muted tabular" style="font-size:11px;">' + esc(fmtDateTime(ev.clicked_at)) + '</span></div>' +
            '<div class="ev-meta"><span>' + esc(parseUA(ev.user_agent)) + '</span><span>&bull;</span><span>Ref: ' + esc(parseRef(ev.referer)) + '</span><span>&bull;</span><span>' + esc(ev.edge_region || ev.cloud || "-") + '</span></div>' +
          '</div>'
        ).join("") + '</div>';
      }

      /* Sparkline for Link Inspector */
      function buildSpark(evs) {
        const ordered = (evs || []).slice().sort((a, b) => new Date(a.clicked_at || 0).getTime() - new Date(b.clicked_at || 0).getTime());
        const W = 380, H = 122;
        const pad = { t: 14, r: 16, b: 22, l: 32 };
        const plotW = W - pad.l - pad.r;
        const plotH = H - pad.t - pad.b;
        const axis = intAxis(ordered.length, 3);
        const yScale = (v) => pad.t + plotH - (v / axis.max) * plotH;
        let out = "";
        axis.ticks.forEach((tv) => {
          const y = yScale(tv);
          out += '<line x1="' + pad.l + '" y1="' + y.toFixed(1) + '" x2="' + (W - pad.r) + '" y2="' + y.toFixed(1) + '" stroke="var(--border)"/>';
          out += '<text x="' + (pad.l - 6) + '" y="' + (y + 3.5).toFixed(1) + '" text-anchor="end" fill="var(--muted)" font-size="9.5">' + tv + '</text>';
        });
        if (ordered.length === 0) {
          out += '<text x="' + (W / 2) + '" y="' + (pad.t + plotH / 2) + '" text-anchor="middle" fill="var(--muted)" font-size="11">No clicks recorded yet</text>';
        } else {
          const pts = [{ x: pad.l, y: yScale(0) }].concat(ordered.map((_, i) => ({
            x: pad.l + ((i + 1) / ordered.length) * plotW,
            y: yScale(i + 1)
          })));
          out += '<path d="' + smoothPath(pts) + '" fill="none" stroke="var(--primary)" stroke-width="2.3" stroke-linecap="round"/>';
          out += '<circle cx="' + pts[pts.length - 1].x.toFixed(1) + '" cy="' + pts[pts.length - 1].y.toFixed(1) + '" r="3.4" fill="var(--cyan)"/>';
          out += '<text x="' + pad.l + '" y="' + (H - 5) + '" fill="var(--muted)" font-size="9.5">Start</text>';
          out += '<text x="' + (W - pad.r) + '" y="' + (H - 5) + '" text-anchor="end" fill="var(--muted)" font-size="9.5">' + esc(fmtTime(ordered[ordered.length - 1].clicked_at)) + '</text>';
        }
        return '<svg class="chart-svg" viewBox="0 0 ' + W + ' ' + H + '">' + out + '</svg>';
      }

      /* Links Tab */
      function renderLinks() {
        const list = filteredCodes();
        $("links-count-label").textContent = list.length + (list.length === 1 ? " link" : " links");
        if (list.length && list.indexOf(state.selected) < 0) state.selected = list[0];
        if (!list.length) state.selected = null;

        const wrap = $("links-wrap");
        if (list.length === 0) {
          wrap.innerHTML = '<div class="empty-state"><h4>' + (state.codes.length ? 'No matching links' : 'No tracked links yet') + '</h4><p>' + (state.codes.length ? 'Clear the search box to see all links.' : 'Create a short link from the Overview tab, click + New Link, or enter an existing alias above (such as dami-demo).') + '</p></div>';
        } else {
          wrap.innerHTML =
            '<table class="data-table"><thead><tr>' +
              '<th>Short Link</th><th>Destination</th><th>Clicks</th><th>Status</th><th>Actions</th>' +
            '</tr></thead><tbody>' +
            list.map((c) => {
              const r = state.records[c];
              const isMiss = Boolean(state.missing[c]);
              const sel = c === state.selected;
              const url = shortUrl(c);
              return '<tr class="lk-row' + (sel ? ' selected' : '') + '" data-code="' + esc(c) + '">' +
                '<td data-span="2"><a class="short-a mono" href="' + esc(url) + '" target="_blank" rel="noopener noreferrer">/' + esc(c) + '</a><div class="muted" style="font-size:10.5px;">' + (r ? esc(fmtDateTime(r.created_at)) : 'Unfetched') + '</div></td>' +
                '<td data-label="Destination"><div class="dest-cell" title="' + (r ? esc(r.target_url) : '') + '">' + (r ? esc(r.target_url) : (isMiss ? 'Not found on backend' : 'Loading...')) + '</div></td>' +
                '<td data-label="Clicks" class="tabular"><strong>' + (r ? fmtNum(r.total_clicks) : '-') + '</strong>' + (r && r.bigquery_verified_clicks != null ? '<div class="muted" style="font-size:10.5px;">BQ: ' + r.bigquery_verified_clicks + '</div>' : '') + '</td>' +
                '<td data-label="Status">' + (isMiss ? '<span class="pill pill-err">404</span>' : r ? '<span class="pill pill-ok">' + esc(r.cloud.toUpperCase()) + '</span>' : '<span class="pill pill-neutral">Syncing</span>') + '</td>' +
                '<td data-label="Actions" data-span="2"><div class="cell-actions">' +
                  '<button type="button" class="btn btn-xs btn-outline lk-copy" data-code="' + esc(c) + '">Copy</button>' +
                  '<button type="button" class="btn btn-xs btn-outline lk-ref" data-code="' + esc(c) + '">Refresh</button>' +
                  '<button type="button" class="btn btn-xs btn-danger-ghost lk-rm" data-code="' + esc(c) + '">Untrack</button>' +
                '</div></td>' +
              '</tr>';
            }).join("") +
            '</tbody></table>';

          wrap.querySelectorAll(".lk-row").forEach((tr) => {
            tr.addEventListener("click", (e) => {
              if (e.target.closest("a,button")) return;
              state.selected = tr.dataset.code;
              renderLinks();
            });
          });
          wrap.querySelectorAll(".lk-copy").forEach((b) => b.addEventListener("click", () => copyText(shortUrl(b.dataset.code))));
          wrap.querySelectorAll(".lk-ref").forEach((b) => b.addEventListener("click", () => fetchStats(b.dataset.code, true)));
          wrap.querySelectorAll(".lk-rm").forEach((b) => b.addEventListener("click", () => untrackCode(b.dataset.code)));
        }

        const det = $("link-detail");
        const rec = state.selected ? state.records[state.selected] : null;
        if (!rec) {
          det.innerHTML = '<div class="empty-state" style="padding:18px 12px;"><h4>Select a link above</h4><p style="margin:0;">Inspect its click timeline, captured headers, BigQuery verification, and raw JSON stats.</p></div>';
          return;
        }
        const liveUrl = shortUrl(rec.code);
        det.innerHTML =
          '<div class="detail-grid">' +
            '<div>' +
              '<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:6px;">' +
                '<h3 class="mono" style="margin:0;font-size:17px;">/' + esc(rec.code) + '</h3>' +
                '<span class="pill pill-indigo">' + esc((rec.cloud || "").toUpperCase()) + '</span>' +
                (rec.bigquery_verified_clicks != null ? '<span class="pill pill-ok">BQ Verified: ' + rec.bigquery_verified_clicks + '</span>' : '') +
              '</div>' +
              '<div style="font-size:12px;word-break:break-all;margin-bottom:8px;"><a class="short-a" href="' + esc(safeHttpUrl(rec.target_url)) + '" target="_blank" rel="noopener noreferrer">' + esc(rec.target_url) + '</a></div>' +
              '<div class="meta-grid">' +
                '<div><div class="meta-k">Total Clicks</div><div class="meta-v tabular">' + fmtNum(rec.total_clicks) + '</div></div>' +
                '<div><div class="meta-k">Recent Logged</div><div class="meta-v tabular">' + fmtNum((rec.recent_events || []).length) + ' / 25</div></div>' +
                '<div><div class="meta-k">Created</div><div class="meta-v">' + esc(fmtDateTime(rec.created_at)) + '</div></div>' +
              '</div>' +
              '<div style="display:flex;gap:7px;flex-wrap:wrap;">' +
                '<a class="btn btn-sm btn-primary" href="' + esc(liveUrl) + '" target="_blank" rel="noopener noreferrer">Open 302 Link</a>' +
                '<button type="button" class="btn btn-sm btn-outline" id="d-copy">Copy Short URL</button>' +
                '<button type="button" class="btn btn-sm btn-cyan" id="d-sync">Refresh Stats</button>' +
              '</div>' +
              '<details><summary>Inspect raw /stats JSON</summary><pre>' + esc(JSON.stringify(rec, null, 2)) + '</pre></details>' +
            '</div>' +
            '<div class="spark-panel">' +
              '<div style="font-size:11.5px;font-weight:700;margin-bottom:6px;display:flex;justify-content:space-between;"><span>Click Timeline</span><span class="muted" style="font-weight:500;">Cumulative</span></div>' +
              buildSpark(rec.recent_events || []) +
            '</div>' +
          '</div>';
        $("d-copy").addEventListener("click", () => copyText(liveUrl));
        $("d-sync").addEventListener("click", () => fetchStats(rec.code, true));
      }

      /* Telemetry Tab */
      function renderBreakdown(elId, counts, color) {
        const el = $(elId);
        const entries = Object.entries(counts).sort((a, b) => b[1] - a[1]);
        if (!entries.length) {
          el.innerHTML = '<div class="muted" style="font-size:12px;padding:12px 0;">No redirect telemetry yet.</div>';
          return;
        }
        const total = entries.reduce((a, e) => a + e[1], 0);
        const max = entries[0][1];
        el.innerHTML = entries.slice(0, 6).map(([k, v]) =>
          '<div class="bd-row">' +
            '<div class="bd-label"><span>' + esc(k) + '</span><strong class="tabular">' + v + ' (' + Math.round((v / total) * 100) + '%)</strong></div>' +
            '<div class="bd-track"><div class="bd-fill" style="width:' + ((v / max) * 100).toFixed(1) + '%;background:' + color + ';"></div></div>' +
          '</div>'
        ).join("");
      }

      function renderTelemetry() {
        const evs = allEvents();
        const browsers = {};
        const refs = {};
        evs.forEach((ev) => {
          const b = parseUA(ev.user_agent);
          const rf = parseRef(ev.referer);
          browsers[b] = (browsers[b] || 0) + 1;
          refs[rf] = (refs[rf] || 0) + 1;
        });
        renderBreakdown("tel-browsers", browsers, "var(--primary)");
        renderBreakdown("tel-referrers", refs, "var(--cyan)");

        const q = state.telFilter.trim().toLowerCase();
        const shown = q ? evs.filter((ev) => [ev.code, ev.edge_region, ev.referer, ev.user_agent, ev.client_ip].join(" ").toLowerCase().indexOf(q) >= 0) : evs;
        $("tel-count-label").textContent = shown.length + (shown.length === 1 ? " click event" : " click events");

        const wrap = $("tel-wrap");
        if (!shown.length) {
          wrap.innerHTML = '<div class="empty-state"><h4>No click events match</h4><p style="margin:0;">Click a shortened URL to trigger a 302 redirect and stream telemetry.</p></div>';
          return;
        }
        wrap.innerHTML =
          '<table class="data-table"><thead><tr>' +
            '<th>Alias</th><th>Timestamp</th><th>Client</th><th>Referrer</th><th>Edge / IP</th>' +
          '</tr></thead><tbody>' +
          shown.slice(0, 60).map((ev) =>
            '<tr>' +
              '<td data-label="Alias"><span class="mono pill pill-indigo">/' + esc(ev.code) + '</span></td>' +
              '<td data-label="Timestamp" class="tabular">' + esc(fmtDateTime(ev.clicked_at)) + '</td>' +
              '<td data-label="Client">' + esc(parseUA(ev.user_agent)) + '</td>' +
              '<td data-label="Referrer">' + esc(parseRef(ev.referer)) + '</td>' +
              '<td data-label="Edge / IP" class="mono" style="font-size:11px;">' + esc((ev.edge_region || ev.cloud || "-") + " • " + (ev.client_ip || "-")) + '</td>' +
            '</tr>'
          ).join("") +
          '</tbody></table>';
      }

      function renderAll() {
        renderKPIs();
        renderHero();
        renderBarChart();
        renderOverviewEvents();
        renderLinks();
        renderTelemetry();
      }

      /* Actions */
      function copyText(txt) {
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(txt).then(() => showToast("Copied <strong>" + esc(txt) + "</strong>", "info")).catch(() => showToast("Select and copy manually.", "warn"));
        } else {
          showToast("Clipboard unavailable; copy manually: " + esc(txt), "warn");
        }
      }

      function addCode(code) {
        if (!code) return;
        state.codes = [code].concat(state.codes.filter((c) => c !== code));
        state.selected = code;
        saveStoredCodes();
      }

      function untrackCode(code) {
        state.codes = state.codes.filter((c) => c !== code);
        delete state.records[code];
        delete state.missing[code];
        if (state.selected === code) state.selected = state.codes[0] || null;
        saveStoredCodes();
        renderAll();
      }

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
          $("cloud-pill").title = data.store_backend + " + " + data.analytics_backend;
          $("backend-desc").textContent = cloud + " \u2022 " + data.store_backend + " + " + data.analytics_backend;
          renderKPIs();
        } catch {
          $("cloud-label").textContent = "OFFLINE";
          $("cloud-dot").style.background = "#ef4444";
        }
      }

      async function fetchStats(code, notify) {
        try {
          const res = await fetch("/stats/" + encodeURIComponent(code));
          const data = await readJson(res);
          if (res.status === 404) {
            state.missing[code] = true;
            if (notify) showToast("Alias <strong>/" + esc(code) + "</strong> was not found (404).", "warn");
            renderAll();
            return false;
          }
          if (!res.ok) throw new Error(data.detail || "Stats fetch failed");
          delete state.missing[code];
          state.records[code] = data;
          if (notify) showToast("Synced <strong>/" + esc(code) + "</strong> (" + data.total_clicks + " clicks).", "success");
          renderAll();
          return true;
        } catch (err) {
          if (notify) showToast(esc(err.message || "Sync failed."), "error");
          return false;
        }
      }

      async function syncAll() {
        const btn = $("refresh-all-btn");
        btn.disabled = true;
        btn.textContent = "Syncing...";
        await Promise.all(state.codes.map((c) => fetchStats(c, false)));
        btn.disabled = false;
        btn.textContent = "Sync";
      }

      function validateLinkInput(urlRaw, aliasRaw) {
        const url = urlRaw.trim();
        const alias = aliasRaw.trim();
        if (!/^https?:\/\/.+/i.test(url)) return { error: "Destination URL must start with http:// or https://." };
        if (alias) {
          if (RESERVED.indexOf(alias.toLowerCase()) >= 0) return { error: "Alias '" + alias + "' is a reserved route." };
          if (!ALIAS_RE.test(alias)) return { error: "Alias must be 3–32 chars (letters, numbers, -, _)." };
        }
        return { url: url, alias: alias };
      }

      async function createShortLink(urlRaw, aliasRaw, btnEl, errEl) {
        const v = validateLinkInput(urlRaw, aliasRaw);
        if (v.error) {
          if (errEl) { errEl.textContent = v.error; errEl.classList.remove("hidden"); }
          else showToast(esc(v.error), "error");
          return false;
        }
        if (errEl) errEl.classList.add("hidden");
        const prevTxt = btnEl.textContent;
        btnEl.disabled = true;
        btnEl.textContent = "Shortening...";
        try {
          const payload = v.alias ? { url: v.url, custom_code: v.alias } : { url: v.url };
          const res = await fetch("/shorten", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload)
          });
          const data = await readJson(res);
          if (!res.ok) throw new Error(data.detail || "Unable to shorten URL.");
          addCode(data.code);
          await fetchStats(data.code, false);
          const link = shortUrl(data.code);
          showToast('Created <a href="' + esc(link) + '" target="_blank" rel="noopener noreferrer">' + esc(link) + '</a> — click it to fire a 302 redirect, then press Sync.', "success");
          return true;
        } catch (err) {
          if (errEl) { errEl.textContent = err.message || "Request failed."; errEl.classList.remove("hidden"); }
          else showToast(esc(err.message || "Request failed."), "error");
          return false;
        } finally {
          btnEl.disabled = false;
          btnEl.textContent = prevTxt;
        }
      }

      function downloadCsv(filename, lines) {
        const blob = new Blob([lines.join(String.fromCharCode(10))], { type: "text/csv;charset=utf-8;" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        a.remove();
        URL.revokeObjectURL(url);
      }

      /* Wire UI */
      document.querySelectorAll(".tab-btn").forEach((b) => b.addEventListener("click", () => setTab(b.dataset.tab)));
      $("goto-tel-btn").addEventListener("click", () => setTab("telemetry"));
      $("theme-toggle").addEventListener("click", () => applyTheme(document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark"));
      $("toast-close").addEventListener("click", () => $("toast").classList.add("hidden"));
      $("refresh-all-btn").addEventListener("click", syncAll);

      document.querySelectorAll(".seg-btn").forEach((b) => {
        b.addEventListener("click", () => {
          state.heroMode = b.dataset.mode;
          document.querySelectorAll(".seg-btn").forEach((x) => x.classList.toggle("active", x === b));
          renderHero();
        });
      });

      $("quick-form").addEventListener("submit", async (e) => {
        e.preventDefault();
        const ok = await createShortLink($("q-url").value, $("q-alias").value, $("q-submit"), null);
        if (ok) { $("q-url").value = ""; $("q-alias").value = ""; }
      });

      const openNew = () => { $("form-error").classList.add("hidden"); $("new-modal").classList.remove("hidden"); $("m-url").focus(); };
      const closeNew = () => $("new-modal").classList.add("hidden");
      $("open-new-btn").addEventListener("click", openNew);
      $("hero-preset-btn").addEventListener("click", openNew);
      $("close-new-btn").addEventListener("click", closeNew);
      $("cancel-new-btn").addEventListener("click", closeNew);
      $("new-modal").addEventListener("click", (e) => { if (e.target === $("new-modal")) closeNew(); });

      $("hero-track-btn").addEventListener("click", () => { setTab("links"); $("track-input").focus(); });

      document.querySelectorAll(".preset-chip").forEach((b) => {
        b.addEventListener("click", () => {
          const p = b.dataset.preset;
          if (p === "gh") { $("m-url").value = "https://github.com/dami-akinbi/multicloud-iac-100"; $("m-alias").value = "repo-100"; }
          else if (p === "li") { $("m-url").value = "https://www.linkedin.com/in/damilolaakinbi/"; $("m-alias").value = "dami-li"; }
          else if (p === "docs") { $("m-url").value = window.location.origin + "/docs"; $("m-alias").value = "api-docs"; }
          else if (p === "health") { $("m-url").value = window.location.origin + "/health"; $("m-alias").value = "svc-health"; }
          $("form-error").classList.add("hidden");
        });
      });

      $("modal-form").addEventListener("submit", async (e) => {
        e.preventDefault();
        const ok = await createShortLink($("m-url").value, $("m-alias").value, $("m-submit"), $("form-error"));
        if (ok) { $("m-url").value = ""; $("m-alias").value = ""; closeNew(); }
      });

      $("track-btn").addEventListener("click", async () => {
        const code = $("track-input").value.trim();
        if (!code) { showToast("Enter an existing short alias to track.", "warn"); return; }
        const ok = await fetchStats(code, true);
        if (ok) { addCode(code); $("track-input").value = ""; renderAll(); }
      });
      $("track-input").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); $("track-btn").click(); } });

      $("f-search").addEventListener("input", (e) => { state.search = e.target.value; renderLinks(); });
      $("tel-filter").addEventListener("input", (e) => { state.telFilter = e.target.value; renderTelemetry(); });

      $("export-links-btn").addEventListener("click", () => {
        const recs = activeRecords();
        if (!recs.length) { showToast("No tracked links to export.", "warn"); return; }
        const q = (v) => '"' + String(v == null ? "" : v).replace(/"/g, '""') + '"';
        const lines = ["code,target_url,cloud,total_clicks,bigquery_verified_clicks,created_at"];
        recs.forEach((r) => lines.push([q(r.code), q(r.target_url), q(r.cloud), r.total_clicks, r.bigquery_verified_clicks == null ? "" : r.bigquery_verified_clicks, q(r.created_at)].join(",")));
        downloadCsv("linkpulse-links.csv", lines);
      });

      $("export-events-btn").addEventListener("click", () => {
        const evs = allEvents();
        if (!evs.length) { showToast("No click events to export.", "warn"); return; }
        const q = (v) => '"' + String(v == null ? "" : v).replace(/"/g, '""') + '"';
        const lines = ["code,clicked_at,client,referer,edge_region,client_ip,cloud"];
        evs.forEach((ev) => lines.push([q(ev.code), q(ev.clicked_at), q(parseUA(ev.user_agent)), q(parseRef(ev.referer)), q(ev.edge_region), q(ev.client_ip), q(ev.cloud)].join(",")));
        downloadCsv("linkpulse-click-events.csv", lines);
      });

      $("open-clear-btn").addEventListener("click", () => $("clear-modal").classList.remove("hidden"));
      ["close-clear-btn", "cancel-clear-btn"].forEach((id) => $(id).addEventListener("click", () => $("clear-modal").classList.add("hidden")));
      $("clear-modal").addEventListener("click", (e) => { if (e.target === $("clear-modal")) $("clear-modal").classList.add("hidden"); });
      $("confirm-clear-btn").addEventListener("click", () => {
        state.codes = []; state.records = {}; state.missing = {}; state.selected = null;
        saveStoredCodes();
        $("clear-modal").classList.add("hidden");
        showToast("Cleared browser tracked link list.", "info");
        renderAll();
      });

      document.addEventListener("keydown", (e) => {
        const tag = (document.activeElement && document.activeElement.tagName) || "";
        const typing = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";
        if (e.key === "Escape") { closeNew(); $("clear-modal").classList.add("hidden"); return; }
        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
          e.preventDefault(); setTab("links"); $("f-search").focus(); return;
        }
        if (!typing && state.tab === "links" && (e.key === "j" || e.key === "k")) {
          const list = filteredCodes();
          if (!list.length) return;
          const idx = Math.max(0, list.indexOf(state.selected));
          const next = e.key === "j" ? Math.min(list.length - 1, idx + 1) : Math.max(0, idx - 1);
          state.selected = list[next];
          renderLinks();
        }
      });

      /* Init */
      try { applyTheme(localStorage.getItem("linkpulse_theme") || "light"); } catch { applyTheme("light"); }
      state.codes = loadStoredCodes();
      loadHealth();
      renderAll();
      if (state.codes.length) syncAll();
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


class ShortenRequest(BaseModel):
    url: AnyHttpUrl
    custom_code: Optional[str] = Field(
        default=None,
        description="Optional custom slug (3-32 alphanumeric characters, hyphens, or underscores)",
    )


class ShortenResponse(BaseModel):
    code: str
    short_url: str
    target_url: str
    created_at: str
    cloud: str


def _generate_code(length: int = 6) -> str:
    while True:
        candidate = "".join(secrets.choice(SLUG_ALPHABET) for _ in range(length))
        if candidate.lower() not in RESERVED_PATHS:
            return candidate


def _get_link(code: str) -> Optional[Dict[str, Any]]:
    try:
        if CLOUD_PROVIDER == "gcp":
            doc = get_firestore_client().collection(FIRESTORE_COLLECTION).document(code).get()
            return doc.to_dict() if doc.exists else None

        if CLOUD_PROVIDER == "azure":
            from azure.cosmos.exceptions import CosmosResourceNotFoundError
            try:
                return get_cosmos_container().read_item(item=code, partition_key=code)
            except CosmosResourceNotFoundError:
                return None

        return _memory_store.get(code)
    except Exception as exc:
        logger.exception("Storage read failure for code=%s on cloud=%s", code, CLOUD_PROVIDER)
        raise HTTPException(status_code=502, detail=f"Storage read error ({CLOUD_PROVIDER}): {exc}")


def _save_link(record: Dict[str, Any]) -> None:
    code = record["code"]
    try:
        if CLOUD_PROVIDER == "gcp":
            get_firestore_client().collection(FIRESTORE_COLLECTION).document(code).set(record)
            return

        if CLOUD_PROVIDER == "azure":
            cosmos_doc = {**record, "id": code}
            get_cosmos_container().create_item(body=cosmos_doc)
            return

        _memory_store[code] = record
    except Exception as exc:
        logger.exception("Storage write failure for code=%s on cloud=%s", code, CLOUD_PROVIDER)
        raise HTTPException(status_code=502, detail=f"Storage write error ({CLOUD_PROVIDER}): {exc}")


def _record_click(code: str, record: Dict[str, Any], event: Dict[str, Any]) -> None:
    updated_clicks = int(record.get("clicks", 0)) + 1
    recent_events = list(record.get("recent_events", []))
    recent_events.append(event)
    recent_events = recent_events[-25:]

    logger.info(json.dumps({"event_type": "edge_click", **event}))

    try:
        if CLOUD_PROVIDER == "gcp":
            get_firestore_client().collection(FIRESTORE_COLLECTION).document(code).update(
                {"clicks": updated_clicks, "recent_events": recent_events}
            )
            table_ref = f"{GCP_PROJECT_ID}.{BIGQUERY_DATASET}.{BIGQUERY_TABLE}"
            errors = get_bigquery_client().insert_rows_json(table_ref, [event])
            if errors:
                logger.warning(json.dumps({"warning": "bigquery_insert_errors", "details": errors}))
            return

        if CLOUD_PROVIDER == "azure":
            cosmos_doc = {
                **record,
                "id": code,
                "clicks": updated_clicks,
                "recent_events": recent_events,
            }
            get_cosmos_container().upsert_item(body=cosmos_doc)
            return

        record["clicks"] = updated_clicks
        record["recent_events"] = recent_events
    except Exception as exc:
        logger.exception("Telemetry update failed for code=%s on cloud=%s: %s", code, CLOUD_PROVIDER, exc)


@app.get("/")
def root(request: Request) -> Dict[str, Any]:
    base = str(request.base_url).rstrip("/")
    return {
        "service": "Multi-Cloud URL Shortener & Edge Analytics",
        "cloud": CLOUD_PROVIDER,
        "endpoints": {
            "ui": f"{base}/ui",
            "health": f"{base}/health",
            "docs": f"{base}/docs",
            "shorten": f"POST {base}/shorten",
            "redirect": f"GET {base}/{{code}}",
            "stats": f"GET {base}/stats/{{code}}",
        },
    }


@app.get("/ui", response_class=HTMLResponse)
def minimal_ui() -> HTMLResponse:
    return HTMLResponse(content=MINIMAL_UI_HTML, status_code=200)


@app.get("/health")
def health() -> Dict[str, str]:
    backends = {
        "gcp": ("Cloud Firestore", "BigQuery + Cloud Logging"),
        "azure": ("Azure Cosmos DB (Serverless)", "Azure Log Analytics Workspace"),
        "local": ("In-Memory Store", "Structured Stdout Telemetry"),
    }
    store_name, analytics_name = backends.get(CLOUD_PROVIDER, ("Unknown", "Unknown"))
    return {
        "status": "healthy",
        "service": "multicloud-url-shortener",
        "cloud": CLOUD_PROVIDER,
        "store_backend": store_name,
        "analytics_backend": analytics_name,
    }


@app.post("/shorten", response_model=ShortenResponse, status_code=201)
def shorten_url(payload: ShortenRequest, request: Request) -> ShortenResponse:
    if payload.custom_code:
        code = payload.custom_code.strip()
        if code.lower() in RESERVED_PATHS or not CUSTOM_CODE_PATTERN.match(code):
            raise HTTPException(
                status_code=400,
                detail="Invalid custom_code: must be 3-32 chars (letters, numbers, -, _) and not a reserved route.",
            )
        if _get_link(code) is not None:
            raise HTTPException(status_code=409, detail=f"Short code '{code}' is already in use.")
    else:
        code = _generate_code()
        while _get_link(code) is not None:
            code = _generate_code()

    created_at = datetime.now(timezone.utc).isoformat()
    target_url = str(payload.url)
    record = {
        "code": code,
        "target_url": target_url,
        "created_at": created_at,
        "clicks": 0,
        "recent_events": [],
    }
    _save_link(record)

    base_url = str(request.base_url).rstrip("/")
    return ShortenResponse(
        code=code,
        short_url=f"{base_url}/{code}",
        target_url=target_url,
        created_at=created_at,
        cloud=CLOUD_PROVIDER,
    )


@app.get("/stats/{code}")
def get_stats(code: str) -> Dict[str, Any]:
    record = _get_link(code)
    if record is None:
        raise HTTPException(status_code=404, detail="Short URL not found")

    bq_clicks: Optional[int] = None
    if CLOUD_PROVIDER == "gcp":
        try:
            query = f"""
                SELECT COUNT(*) AS total
                FROM `{GCP_PROJECT_ID}.{BIGQUERY_DATASET}.{BIGQUERY_TABLE}`
                WHERE code = @code
            """
            from google.cloud import bigquery
            job_config = bigquery.QueryJobConfig(
                query_parameters=[bigquery.ScalarQueryParameter("code", "STRING", code)]
            )
            rows = list(get_bigquery_client().query(query, job_config=job_config).result())
            if rows:
                bq_clicks = int(rows[0].total)
        except Exception as exc:
            logger.warning(json.dumps({"warning": "bigquery_query_skipped", "error": str(exc)}))

    return {
        "code": record["code"],
        "target_url": record["target_url"],
        "created_at": record["created_at"],
        "cloud": CLOUD_PROVIDER,
        "total_clicks": record.get("clicks", 0),
        "bigquery_verified_clicks": bq_clicks,
        "recent_events": record.get("recent_events", []),
    }


@app.get("/{code}")
def redirect_to_target(code: str, request: Request) -> RedirectResponse:
    record = _get_link(code)
    if record is None:
        raise HTTPException(status_code=404, detail="Short URL not found")

    forwarded_for = request.headers.get("x-forwarded-for", "")
    client_ip = forwarded_for.split(",")[0].strip() if forwarded_for else (
        request.client.host if request.client else "unknown"
    )
    edge_region = (
        request.headers.get("x-cloud-trace-context")
        and os.getenv("CLOUD_RUN_REGION", "us-central1")
        or request.headers.get("x-azure-ref")
        and os.getenv("AZURE_REGION", "eastus")
        or CLOUD_PROVIDER
    )

    event = {
        "code": code,
        "target_url": record["target_url"],
        "clicked_at": datetime.now(timezone.utc).isoformat(),
        "user_agent": request.headers.get("user-agent", "unknown"),
        "referer": request.headers.get("referer", "direct"),
        "client_ip": client_ip,
        "edge_region": edge_region,
        "cloud": CLOUD_PROVIDER,
    }
    _record_click(code, record, event)
    return RedirectResponse(url=record["target_url"], status_code=302)
