import hashlib
import json
import logging
import os
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger("multitier-backup-dr")

CLOUD_PROVIDER = os.getenv("CLOUD_PROVIDER", "local").lower()
GCP_PROJECT_ID = os.getenv("GCP_PROJECT_ID", "damis-project-01")
GCP_BACKUP_BUCKET = os.getenv("GCP_BACKUP_BUCKET", "")
FIRESTORE_DATABASE = os.getenv("FIRESTORE_DATABASE", "(default)")

AZURE_STORAGE_ACCOUNT_URL = os.getenv("AZURE_STORAGE_ACCOUNT_URL", "")
AZURE_COSMOS_ENDPOINT = os.getenv("AZURE_COSMOS_ENDPOINT", "")
AZURE_COSMOS_DATABASE = os.getenv("AZURE_COSMOS_DATABASE", "backupdb")
AZURE_COSMOS_CONTAINER = os.getenv("AZURE_COSMOS_CONTAINER", "backup_items")

# Optional downstream Logic App / Cloud Workflow HTTP webhook URL for morning email confirmation
DIGEST_WEBHOOK_URL = os.getenv("DIGEST_WEBHOOK_URL", "")
VALID_CONTAINERS = ("documents", "database-dumps", "app-assets")

app = FastAPI(
    title="Automated Multi-Tier Backup & Disaster Recovery System",
    description="Geo-redundant multi-container backup pipeline with object versioning, ransomware overwrite recovery, Hot -> Cool (30d) -> Archive (90d) lifecycle tiering, and daily morning verification digests.",
    version="1.0.0",
)

_memory_store: Dict[str, Dict[str, Any]] = {}
_gcs_client = None
_firestore_client = None
_blob_service_client = None
_cosmos_container = None

MINIMAL_UI_HTML = r"""
<!DOCTYPE html>
<html lang="en" data-theme="light">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Automated Multi-Tier Backup &amp; Disaster Recovery — AegisVault</title>
  <style>
    :root {
      --bg: #f1f5f6;
      --surface: #ffffff;
      --surface-2: #e6eeef;
      --surface-hover: #f6fafa;
      --border: #d5e0e2;
      --border-strong: #b8cacd;
      --text: #0f172a;
      --text-2: #334155;
      --muted: #52646b;
      --track: #dde7e9;
      --primary: #0f766e;
      --primary-hover: #115e59;
      --primary-soft: rgba(15, 118, 110, 0.10);
      --hero-1: #0f766e;
      --hero-2: #115e59;
      --hero-3: #134e4a;
      --hot: #0369a1;
      --hot-soft: rgba(14, 165, 233, 0.13);
      --cool: #b45309;
      --cool-soft: rgba(245, 158, 11, 0.15);
      --arch: #6d28d9;
      --arch-soft: rgba(139, 92, 246, 0.13);
      --ok: #047857;
      --ok-soft: rgba(16, 185, 129, 0.13);
      --restored: #0f766e;
      --restored-soft: rgba(20, 184, 166, 0.15);
      --err: #b91c1c;
      --err-soft: rgba(220, 38, 38, 0.12);
      --code-bg: #0c1719;
      --code-text: #dcebec;
      --shadow-sm: 0 1px 2px rgba(15, 23, 42, 0.05);
      --shadow-lg: 0 24px 58px rgba(15, 23, 42, 0.24);
      --radius: 15px;
      --font: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    }

    html[data-theme="dark"] {
      --bg: #071113;
      --surface: #0f1c1f;
      --surface-2: #172a2e;
      --surface-hover: #132327;
      --border: #21373c;
      --border-strong: #325158;
      --text: #eef6f6;
      --text-2: #c6dadb;
      --muted: #8fa9ac;
      --track: #1b2f34;
      --primary: #2dd4bf;
      --primary-hover: #5eead4;
      --primary-soft: rgba(45, 212, 191, 0.14);
      --hero-1: #134e4a;
      --hero-2: #0d3b3e;
      --hero-3: #062023;
      --hot: #38bdf8;
      --hot-soft: rgba(56, 189, 248, 0.16);
      --cool: #fbbf24;
      --cool-soft: rgba(245, 158, 11, 0.17);
      --arch: #c4b5fd;
      --arch-soft: rgba(167, 139, 250, 0.17);
      --ok: #34d399;
      --ok-soft: rgba(16, 185, 129, 0.16);
      --restored: #2dd4bf;
      --restored-soft: rgba(45, 212, 191, 0.16);
      --err: #f87171;
      --err-soft: rgba(239, 68, 68, 0.19);
      --code-bg: #040a0b;
      --code-text: #d4e8e9;
      --shadow-sm: 0 1px 2px rgba(0, 0, 0, 0.42);
      --shadow-lg: 0 24px 62px rgba(0, 0, 0, 0.68);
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
      background: linear-gradient(135deg, #14b8a6, #0f766e);
      display: flex;
      align-items: center;
      justify-content: center;
      color: #ffffff;
      box-shadow: 0 4px 12px rgba(15, 118, 110, 0.28);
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
    .tab-btn.active .tab-count { background: rgba(15, 118, 110, 0.16); color: var(--primary); }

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
    html[data-theme="dark"] .btn-primary { color: #042f2e; font-weight: 700; }
    .btn-outline { background: var(--surface); border-color: var(--border); color: var(--text); }
    .btn-outline:hover:not(:disabled) { background: var(--surface-2); border-color: var(--border-strong); }
    .btn-danger { background: var(--err-soft); border-color: rgba(220, 38, 38, 0.36); color: var(--err); }
    .btn-danger:hover:not(:disabled) { background: rgba(220, 38, 38, 0.22); }
    .btn-ok { background: var(--ok-soft); border-color: rgba(16, 185, 129, 0.38); color: var(--ok); }
    .btn-ok:hover:not(:disabled) { background: rgba(16, 185, 129, 0.22); }
    .btn-cool { background: var(--cool-soft); border-color: rgba(245, 158, 11, 0.38); color: var(--cool); }
    .btn-cool:hover:not(:disabled) { background: rgba(245, 158, 11, 0.25); }
    .btn-arch { background: var(--arch-soft); border-color: rgba(139, 92, 246, 0.38); color: var(--arch); }
    .btn-arch:hover:not(:disabled) { background: rgba(139, 92, 246, 0.24); }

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
    .toast-info { border-color: rgba(15, 118, 110, 0.35); background: var(--primary-soft); }
    .toast-ok { border-color: rgba(16, 185, 129, 0.38); background: var(--ok-soft); }
    .toast-warn { border-color: rgba(245, 158, 11, 0.42); background: var(--cool-soft); }
    .toast-err { border-color: rgba(220, 38, 38, 0.45); background: var(--err-soft); }
    .toast-close { background: transparent; border: none; color: var(--muted); font-size: 17px; padding: 0 4px; line-height: 1; }

    /* Hero Card */
    .hero {
      border-radius: 18px;
      padding: 18px 20px 14px;
      background: linear-gradient(135deg, var(--hero-1) 0%, var(--hero-2) 52%, var(--hero-3) 100%);
      color: #ffffff;
      box-shadow: 0 12px 28px rgba(13, 59, 62, 0.26);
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
    .seg-btn.active { background: #ffffff; color: #115e59; }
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
    .hero-btn-solid { background: #ffffff; color: #115e59; border-color: #ffffff; font-weight: 700; }
    .hero-btn-solid:hover:not(:disabled) { background: #f0fdfa; }

    .chart-svg { width: 100%; height: auto; display: block; }
    .last-bar {
      margin-top: 10px;
      padding: 8px 11px;
      border-radius: 10px;
      background: rgba(0, 0, 0, 0.22);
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

    /* Quick Strip */
    .quick-strip { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
    .quick-btns { display: flex; gap: 7px; flex-wrap: wrap; }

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
    .pill-hot { background: var(--hot-soft); color: var(--hot); }
    .pill-cool { background: var(--cool-soft); color: var(--cool); }
    .pill-archive { background: var(--arch-soft); color: var(--arch); }
    .pill-ok { background: var(--ok-soft); color: var(--ok); }
    .pill-restored { background: var(--restored-soft); color: var(--restored); }
    .pill-err { background: var(--err-soft); color: var(--err); }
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
    .f-input { flex: 1; min-width: 150px; max-width: 240px; }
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

    /* Inspector & Version Timeline */
    .meta-grid {
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 9px;
      padding: 11px 12px;
      border-radius: 12px;
      background: var(--surface-hover);
      border: 1px solid var(--border);
      margin: 12px 0 14px;
    }
    .meta-k { font-size: 10px; text-transform: uppercase; letter-spacing: 0.04em; color: var(--muted); font-weight: 700; }
    .meta-v { font-size: 12px; font-weight: 700; margin-top: 2px; word-break: break-word; }

    .ver-list { display: flex; flex-direction: column; gap: 9px; margin-top: 8px; }
    .ver-item {
      border: 1px solid var(--border);
      border-left: 3px solid var(--ok);
      border-radius: 11px;
      padding: 10px 12px;
      background: var(--surface-hover);
    }
    .ver-item.is-corrupt { border-left-color: var(--err); background: var(--err-soft); }
    .ver-item.is-active { border-color: var(--primary); border-left-color: var(--primary); }
    .ver-item.is-active.is-corrupt { border-color: var(--err); border-left-color: var(--err); }
    .ver-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; margin-bottom: 4px; }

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
    details summary { cursor: pointer; font-size: 12px; font-weight: 600; color: var(--primary); margin-top: 10px; }

    /* Digest Email Card */
    .email-card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      overflow: hidden;
      box-shadow: var(--shadow-sm);
    }
    .email-head {
      padding: 13px 16px;
      background: var(--surface-hover);
      border-bottom: 1px solid var(--border);
      font-size: 12px;
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 6px 14px;
    }
    .email-body { padding: 16px 18px; }
    .email-banner {
      padding: 10px 12px;
      border-radius: 10px;
      background: var(--ok-soft);
      border: 1px solid rgba(16, 185, 129, 0.32);
      color: var(--ok);
      font-weight: 700;
      font-size: 12.8px;
      margin-bottom: 14px;
    }
    .digest-stats { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; margin-bottom: 14px; }
    .d-stat { background: var(--surface-hover); border: 1px solid var(--border); border-radius: 10px; padding: 10px 12px; }
    .d-stat-k { font-size: 10px; text-transform: uppercase; letter-spacing: 0.04em; color: var(--muted); font-weight: 700; }
    .d-stat-v { font-size: 18px; font-weight: 750; margin-top: 2px; }

    /* Empty State */
    .empty-state { display: flex; flex-direction: column; align-items: center; text-align: center; padding: 24px 14px; color: var(--muted); }
    .empty-state h4 { margin: 0 0 4px; font-size: 13.5px; color: var(--text); }
    .empty-state p { margin: 0 0 11px; font-size: 12px; max-width: 360px; }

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
      color: #f1f5f9;
      border: 1px solid #334155;
      border-radius: 9px;
      padding: 7px 10px;
      font-size: 11.5px;
      box-shadow: 0 10px 26px rgba(0, 0, 0, 0.36);
      opacity: 0;
      transition: opacity 0.1s ease;
    }
    .tooltip.visible { opacity: 1; }

    /* Modal */
    .modal-backdrop {
      position: fixed;
      inset: 0;
      z-index: 100;
      background: rgba(7, 17, 19, 0.64);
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
    .field input[type="text"], .field input[type="number"], .field select, .field textarea {
      width: 100%;
      padding: 8px 10px;
      border-radius: 9px;
      border: 1px solid var(--border-strong);
      background: var(--surface);
      color: var(--text);
      font-family: var(--font);
      font-size: 12.6px;
    }
    .field textarea { font-family: var(--mono); font-size: 11.8px; min-height: 92px; resize: vertical; }
    .field input:focus, .field select:focus, .field textarea:focus { outline: none; border-color: var(--primary); box-shadow: 0 0 0 3px var(--primary-soft); }
    .age-chips { display: flex; gap: 5px; margin-top: 5px; }
    .check-row {
      display: flex;
      align-items: center;
      gap: 8px;
      padding: 9px 11px;
      border-radius: 9px;
      border: 1px solid rgba(220, 38, 38, 0.30);
      background: var(--err-soft);
      color: var(--err);
      font-size: 12px;
      font-weight: 600;
      cursor: pointer;
    }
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
      .meta-grid, .email-head, .digest-stats { grid-template-columns: repeat(2, minmax(0, 1fr)); }
      .topbar-inner, .subbar, .main, .footer { padding-left: 14px; padding-right: 14px; }
    }
    @media (max-width: 480px) {
      .preset-grid, .field-row, .meta-grid, .email-head, .digest-stats { grid-template-columns: 1fr; }
    }
  </style>
</head>
<body>
  <header class="topbar">
    <div class="topbar-inner">
      <div class="brand">
        <div class="brand-icon" aria-hidden="true">
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
            <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>
            <path d="m9 12 2 2 4-4"/>
          </svg>
        </div>
        <div>
          <div class="brand-name">AegisVault</div>
          <div class="brand-sub">Project 004</div>
        </div>
      </div>

      <nav class="nav-tabs" aria-label="Primary navigation">
        <button type="button" class="tab-btn active" data-tab="overview">Overview</button>
        <button type="button" class="tab-btn" data-tab="vault">Vault <span class="tab-count" id="nav-vault-count">0</span></button>
        <button type="button" class="tab-btn" data-tab="digests">Digests</button>
      </nav>

      <div class="top-actions">
        <span class="cloud-pill" id="cloud-pill" title="Detecting runtime storage and automation engine">
          <span class="dot" id="cloud-dot" style="background:#10b981;"></span>
          <span id="cloud-label">LOADING</span>
        </span>
        <button type="button" class="btn btn-icon btn-outline" id="theme-toggle" title="Toggle light/dark theme" aria-label="Toggle light/dark theme">
          <svg id="icon-sun" class="hidden" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l1.41 1.41"/></svg>
          <svg id="icon-moon" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/></svg>
        </button>
        <button type="button" class="btn btn-sm btn-outline" id="sync-btn">Sync</button>
        <button type="button" class="btn btn-primary" id="open-backup-btn">+ Backup File</button>
      </div>
    </div>
    <div class="subbar">
      <span id="backend-desc">Automated Multi-Tier Backup &amp; Disaster Recovery</span>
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
            <h1 class="hero-title">Automated Multi-Tier Backup &amp; Disaster Recovery</h1>
            <div class="hero-sub">Geo-redundant storage, object versioning for ransomware rollback, and Hot &rarr; Cool (30d) &rarr; Archive (90d) lifecycle tiering</div>
          </div>
          <div class="hero-controls">
            <div class="seg-toggle" role="group" aria-label="Hero visualization">
              <button type="button" class="seg-btn active" data-mode="flow">Lifecycle Flow</button>
              <button type="button" class="seg-btn" data-mode="versions">Version Ledger</button>
            </div>
            <button type="button" class="hero-btn" id="hero-ransom-btn">Ransomware Test</button>
            <button type="button" class="hero-btn hero-btn-solid" id="hero-backup-btn">+ Backup File</button>
          </div>
        </div>

        <svg class="chart-svg" id="hero-svg" viewBox="0 0 760 176" role="img" aria-label="Multi-tier backup lifecycle flow"></svg>
        <div class="last-bar" id="last-action-bar">
          <span>Geo-redundant object versioning ready across <strong>documents</strong>, <strong>database-dumps</strong>, and <strong>app-assets</strong>.</span>
          <span class="mono" style="opacity:0.88;">Hot &lt;30d &bull; Cool 30-89d &bull; Archive 90d+</span>
        </div>
      </div>

      <div class="kpi-grid">
        <div class="kpi-card">
          <div class="kpi-icon" style="background:var(--primary-soft);color:var(--primary);">
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg>
          </div>
          <div class="kpi-label">Protected Files</div>
          <div class="kpi-bottom">
            <div class="kpi-val tabular" id="kpi-files">0</div>
            <span class="kpi-chip" style="background:var(--primary-soft);color:var(--primary);" id="kpi-files-chip">3 vaults</span>
          </div>
        </div>

        <div class="kpi-card">
          <div class="kpi-icon" style="background:var(--hot-soft);color:var(--hot);">
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/></svg>
          </div>
          <div class="kpi-label">Version Snapshots</div>
          <div class="kpi-bottom">
            <div class="kpi-val tabular" id="kpi-versions">0</div>
            <span class="kpi-chip" style="background:var(--hot-soft);color:var(--hot);" id="kpi-versions-chip">0.0 avg/file</span>
          </div>
        </div>

        <div class="kpi-card">
          <div class="kpi-icon" style="background:var(--ok-soft);color:var(--ok);">
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><line x1="2" y1="12" x2="22" y2="12"/><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/></svg>
          </div>
          <div class="kpi-label">Replication</div>
          <div class="kpi-bottom">
            <div class="kpi-val" id="kpi-repl">—</div>
            <span class="kpi-chip" style="background:var(--ok-soft);color:var(--ok);" id="kpi-repl-chip">Detecting</span>
          </div>
        </div>

        <div class="kpi-card clickable" id="kpi-alerts-card" title="Filter Vault to overwritten alerts">
          <div class="kpi-icon" style="background:var(--err-soft);color:var(--err);">
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>
          </div>
          <div class="kpi-label">Integrity Alerts</div>
          <div class="kpi-bottom">
            <div class="kpi-val tabular" id="kpi-alerts">0</div>
            <span class="kpi-chip" style="background:var(--ok-soft);color:var(--ok);" id="kpi-alerts-chip">Healthy</span>
          </div>
        </div>
      </div>

      <div class="grid-2">
        <div class="card">
          <div class="card-head">
            <div>
              <h2 class="card-title">Lifecycle Tier Distribution</h2>
              <p class="card-sub">Click any tier bar to inspect matching objects in the Vault</p>
            </div>
            <span class="pill pill-neutral tabular" id="tier-ratio-pill">0H / 0C / 0A</span>
          </div>
          <svg class="chart-svg" id="tier-svg" viewBox="0 0 460 186" role="img" aria-label="Backup files by lifecycle tier"></svg>
        </div>

        <div class="card">
          <div class="card-head">
            <div>
              <h2 class="card-title">Container Breakdown</h2>
              <p class="card-sub">Protected files distributed across the three backup containers</p>
            </div>
          </div>
          <div id="container-breakdown"></div>
        </div>
      </div>

      <div class="card">
        <div class="quick-strip">
          <div>
            <h2 class="card-title">Quick Scenario Actions</h2>
            <p class="card-sub">Exercise tier classification, ransomware overwrite recovery, and digest dispatch in one click</p>
          </div>
          <div class="quick-btns">
            <button type="button" class="btn btn-sm btn-outline" id="q-hot-btn">Backup Hot (0d)</button>
            <button type="button" class="btn btn-sm btn-cool" id="q-cool-btn">Backup Cool (45d)</button>
            <button type="button" class="btn btn-sm btn-arch" id="q-archive-btn">Backup Archive (120d)</button>
            <button type="button" class="btn btn-sm btn-danger" id="q-ransom-btn">Ransomware Sim</button>
            <button type="button" class="btn btn-sm btn-ok" id="q-digest-btn">Run Digest</button>
            <button type="button" class="btn btn-sm btn-outline" id="q-reset-btn">Reset Vault&hellip;</button>
          </div>
        </div>
      </div>
    </section>

    <!-- VAULT TAB -->
    <section id="tab-vault" class="hidden">
      <div class="bar-row">
        <input type="text" class="f-input" id="v-search" placeholder="Search file name, container, ID... (Ctrl+K)" />
        <select class="f-select" id="v-container-filter" aria-label="Filter by container">
          <option value="all">All containers</option>
          <option value="documents">documents</option>
          <option value="database-dumps">database-dumps</option>
          <option value="app-assets">app-assets</option>
        </select>
        <select class="f-select" id="v-tier-filter" aria-label="Filter by tier">
          <option value="all">All tiers</option>
          <option value="Hot">Hot (0-29d)</option>
          <option value="Cool">Cool (30-89d)</option>
          <option value="Archive">Archive (90d+)</option>
        </select>
        <select class="f-select" id="v-status-filter" aria-label="Filter by status">
          <option value="all">All statuses</option>
          <option value="PROTECTED">PROTECTED</option>
          <option value="OVERWRITTEN_ALERT">OVERWRITTEN_ALERT</option>
          <option value="RESTORED_CLEAN">RESTORED_CLEAN</option>
        </select>
        <button type="button" class="btn btn-sm btn-outline" id="export-csv-btn">Export CSV</button>
      </div>

      <div class="table-card">
        <div class="table-head">
          <span id="v-count-label">0 objects</span>
          <span class="muted" style="font-size:11px;font-weight:500;">Versioned objects &amp; integrity status &bull; Keys: j / k</span>
        </div>
        <div id="v-wrap"></div>
      </div>

      <div class="card" id="v-detail"></div>
    </section>

    <!-- DIGESTS TAB -->
    <section id="tab-digests" class="hidden">
      <div class="card" style="margin-bottom:14px;">
        <div class="quick-strip">
          <div>
            <h2 class="card-title">Morning Administrator Execution Confirmation Report</h2>
            <p class="card-sub">Generates a daily summary snapshot and dispatches to the optional Logic App / Cloud Workflow webhook</p>
          </div>
          <div class="quick-btns">
            <span class="pill pill-neutral" id="d-webhook-chip">No digest yet</span>
            <button type="button" class="btn btn-sm btn-outline" id="d-copy-btn" disabled>Copy Summary</button>
            <button type="button" class="btn btn-sm btn-primary" id="d-trigger-btn">Trigger Morning Digest</button>
            <button type="button" class="btn btn-sm btn-outline" id="d-reset-btn">Reset Vault&hellip;</button>
          </div>
        </div>
      </div>
      <div id="d-content"></div>
    </section>
  </main>

  <footer class="footer">
    <span>Project 004 &bull; <code class="mono">004-automated-multitier-backup-dr</code></span>
    <span><a href="/docs" target="_blank" rel="noopener">Swagger API Docs</a> &bull; <a href="/health" target="_blank" rel="noopener">Health JSON</a></span>
  </footer>

  <!-- BACKUP MODAL -->
  <div class="modal-backdrop hidden" id="backup-modal" role="dialog" aria-modal="true" aria-labelledby="backup-modal-title">
    <div class="modal">
      <div class="modal-head">
        <h3 id="backup-modal-title">Protect Backup Object</h3>
        <button type="button" class="toast-close" id="close-backup-modal" aria-label="Close modal">&times;</button>
      </div>
      <form id="backup-form" novalidate>
        <div class="modal-body">
          <div style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:0.04em;color:var(--muted);margin-bottom:6px;">Scenario Presets</div>
          <div class="preset-grid">
            <button type="button" class="preset-chip" data-preset="hot">Ledger SQL (Hot 0d)<span>database-dumps &bull; active tier</span></button>
            <button type="button" class="preset-chip" data-preset="cool">Audit PDF (Cool 45d)<span>documents &bull; &ge;30d lifecycle</span></button>
            <button type="button" class="preset-chip" data-preset="archive">Legacy Archive (120d)<span>app-assets &bull; &ge;90d cold storage</span></button>
            <button type="button" class="preset-chip" data-preset="ransom">Ransomware Overwrite<span>Creates corrupted version for rollback</span></button>
          </div>

          <div id="m-err" class="form-error hidden" role="alert"></div>

          <div class="field-row">
            <div class="field">
              <label for="m-container">Storage Container</label>
              <select id="m-container">
                <option value="documents">documents (Contracts &amp; Records)</option>
                <option value="database-dumps" selected>database-dumps (DB Snapshots)</option>
                <option value="app-assets">app-assets (Configs &amp; Media)</option>
              </select>
            </div>
            <div class="field">
              <label for="m-name">Backup File Name</label>
              <input id="m-name" type="text" value="customer-ledger-2026-12.sql" maxlength="120" required />
            </div>
          </div>

          <div class="field">
            <label for="m-age">
              <span>Retention Age (days)</span>
              <span class="pill pill-hot" id="m-tier-live">Hot tier</span>
            </label>
            <input id="m-age" type="number" min="0" max="3650" value="0" />
            <div class="age-chips">
              <button type="button" class="btn btn-xs btn-outline age-pick" data-age="0">0d (Hot)</button>
              <button type="button" class="btn btn-xs btn-outline age-pick" data-age="45">45d (Cool)</button>
              <button type="button" class="btn btn-xs btn-outline age-pick" data-age="120">120d (Archive)</button>
            </div>
          </div>

          <div class="field">
            <label for="m-content">File Content / Snapshot Payload</label>
            <textarea id="m-content">-- Verified production ledger snapshot | checksum=OK | rows=48,920</textarea>
          </div>

          <label class="check-row" for="m-ransom">
            <input id="m-ransom" type="checkbox" style="width:auto;margin:0;" />
            Simulate ransomware overwrite (preserve prior clean snapshot as previous version)
          </label>
        </div>
        <div class="modal-foot">
          <button type="button" class="btn btn-outline" id="cancel-backup-modal">Cancel</button>
          <button type="submit" class="btn btn-primary" id="m-submit">Backup File Now</button>
        </div>
      </form>
    </div>
  </div>

  <!-- RESET CONFIRM MODAL -->
  <div class="modal-backdrop hidden" id="reset-modal" role="dialog" aria-modal="true" aria-labelledby="reset-modal-title">
    <div class="modal modal-sm">
      <div class="modal-head">
        <h3 id="reset-modal-title">Reset Demo Vault?</h3>
        <button type="button" class="toast-close" id="close-reset-modal" aria-label="Close modal">&times;</button>
      </div>
      <div class="modal-body">
        <p style="margin:0;font-size:13px;color:var(--text-2);">This calls <code class="mono">POST /demo/reset</code> and clears every backup metadata record and saved digest in the active cloud database.</p>
      </div>
      <div class="modal-foot">
        <button type="button" class="btn btn-outline" id="cancel-reset-modal">Cancel</button>
        <button type="button" class="btn btn-danger" id="confirm-reset-btn">Clear Vault</button>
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
        vault: { total_files: 0, total_versions: 0, by_container: {}, by_tier: { Hot: 0, Cool: 0, Archive: 0 }, files: [], latest_digest: null },
        selected: null,
        search: "",
        containerFilter: "all",
        tierFilter: "all",
        statusFilter: "all"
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

      function fmtBytes(n) {
        const b = Number(n || 0);
        if (b < 1024) return b + " B";
        if (b < 1048576) return (b / 1024).toFixed(1) + " KB";
        return (b / 1048576).toFixed(2) + " MB";
      }

      function fmtDateTime(iso) {
        if (!iso) return "-";
        const d = new Date(iso);
        if (isNaN(d.getTime())) return String(iso);
        return d.toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
      }

      function classifyTier(days) {
        const d = Number(days || 0);
        if (d >= 90) return "Archive";
        if (d >= 30) return "Cool";
        return "Hot";
      }

      /* Mirrors main.py clean_candidates restore target selection */
      function getRestoreTarget(f) {
        const versions = f && Array.isArray(f.versions) ? f.versions : [];
        if (versions.length < 2) return null;
        const prior = versions.slice(0, -1);
        const clean = prior.filter((v) => !v.is_corrupted);
        return clean.length ? clean[clean.length - 1] : prior[prior.length - 1];
      }

      function tierPill(tier, ageDays) {
        const cls = tier === "Archive" ? "pill-archive" : tier === "Cool" ? "pill-cool" : "pill-hot";
        const suffix = ageDays != null ? " (" + ageDays + "d)" : "";
        return '<span class="pill ' + cls + '">' + esc(tier + suffix) + '</span>';
      }

      function statusPill(status) {
        if (status === "OVERWRITTEN_ALERT") return '<span class="pill pill-err">OVERWRITTEN_ALERT</span>';
        if (status === "RESTORED_CLEAN") return '<span class="pill pill-restored">RESTORED_CLEAN</span>';
        return '<span class="pill pill-ok">' + esc(status || "PROTECTED") + '</span>';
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

      function shortRepl(mode) {
        const m = String(mode || "");
        if (m.indexOf("GRS") >= 0) return { val: "GRS", chip: "Geo-Redundant" };
        if (m.indexOf("Multi-Region") >= 0) return { val: "Multi-Region", chip: m.indexOf("US") >= 0 ? "US" : "Active" };
        if (m.indexOf("Simulated") >= 0) return { val: "Simulated", chip: "Local GRS" };
        return { val: m || "—", chip: "Vault" };
      }

      /* Theme */
      function applyTheme(t) {
        const next = t === "dark" ? "dark" : "light";
        document.documentElement.setAttribute("data-theme", next);
        try { localStorage.setItem("aegisvault_theme", next); } catch {}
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
        if (kind !== "err") toastTimer = setTimeout(() => el.classList.add("hidden"), 7000);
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
        $("tab-vault").classList.toggle("hidden", tab !== "vault");
        $("tab-digests").classList.toggle("hidden", tab !== "digests");
      }

      function filteredFiles() {
        const q = state.search.trim().toLowerCase();
        return (state.vault.files || []).filter((f) => {
          if (state.containerFilter !== "all" && f.container !== state.containerFilter) return false;
          if (state.tierFilter !== "all" && f.storage_tier !== state.tierFilter) return false;
          if (state.statusFilter !== "all" && f.status !== state.statusFilter) return false;
          if (!q) return true;
          const hay = [f.file_id, f.file_name, f.container, f.storage_tier, f.status, f.active_sha256].join(" ").toLowerCase();
          return hay.indexOf(q) >= 0;
        });
      }

      function countAlerts() {
        return (state.vault.files || []).filter((f) => f.status === "OVERWRITTEN_ALERT").length;
      }

      /* KPIs */
      function renderKPIs() {
        const files = state.vault.total_files || 0;
        const vers = state.vault.total_versions || 0;
        const avg = files > 0 ? (vers / files).toFixed(1) : "0.0";
        const alerts = countAlerts();
        const repl = shortRepl(state.health && state.health.replication_mode);

        const navCount = $("nav-vault-count");
        navCount.textContent = String(files);
        navCount.classList.toggle("hot-alert", alerts > 0);

        $("kpi-files").textContent = fmtNum(files);
        $("kpi-versions").textContent = fmtNum(vers);
        $("kpi-versions-chip").textContent = avg + " avg/file";

        $("kpi-repl").textContent = repl.val;
        $("kpi-repl-chip").textContent = repl.chip;
        if (state.health && state.health.replication_mode) {
          $("kpi-repl").title = state.health.replication_mode;
        }

        $("kpi-alerts").textContent = fmtNum(alerts);
        const ac = $("kpi-alerts-chip");
        if (alerts > 0) {
          ac.textContent = "Recover now";
          ac.style.background = "var(--err-soft)";
          ac.style.color = "var(--err)";
        } else {
          ac.textContent = "Healthy";
          ac.style.background = "var(--ok-soft)";
          ac.style.color = "var(--ok)";
        }
      }

      /* Hero SVG: Lifecycle Flow vs Version Ledger */
      function renderHero() {
        const svg = $("hero-svg");
        const W = 760, H = 176;
        const byTier = state.vault.by_tier || { Hot: 0, Cool: 0, Archive: 0 };
        const files = state.vault.files || [];
        const alerts = countAlerts();

        if (state.heroMode === "versions") {
          const pad = { t: 22, r: 22, b: 38, l: 40 };
          const plotW = W - pad.l - pad.r;
          const plotH = H - pad.t - pad.b;

          if (!files.length) {
            svg.innerHTML = '<text x="' + (W / 2) + '" y="' + (H / 2) + '" text-anchor="middle" fill="rgba(255,255,255,0.9)" font-size="12.5" font-weight="600">Protect backup files to visualize clean vs. corrupted version snapshots</text>';
            return;
          }

          const items = files.slice(0, 7).map((f) => {
            const vs = Array.isArray(f.versions) ? f.versions : [];
            const corrupt = vs.filter((v) => v.is_corrupted).length;
            const clean = Math.max(0, (f.version_count || vs.length) - corrupt);
            const rawName = String(f.file_name || "file");
            const lbl = rawName.length > 14 ? rawName.slice(0, 12) + ".." : rawName;
            return { lbl: lbl, full: f.container + "/" + rawName, clean: clean, corrupt: corrupt, total: clean + corrupt };
          });

          const axis = intAxis(Math.max.apply(null, items.map((x) => x.total).concat([0])), 4);
          const yScale = (v) => pad.t + plotH - (v / axis.max) * plotH;

          let out = "";
          axis.ticks.forEach((tv) => {
            const y = yScale(tv);
            out += '<line x1="' + pad.l + '" y1="' + y.toFixed(1) + '" x2="' + (W - pad.r) + '" y2="' + y.toFixed(1) + '" stroke="rgba(255,255,255,0.18)" stroke-dasharray="3 4"/>';
            out += '<text x="' + (pad.l - 8) + '" y="' + (y + 3.5).toFixed(1) + '" text-anchor="end" fill="rgba(255,255,255,0.88)" font-size="10.5">' + tv + '</text>';
          });
          const slotW = plotW / items.length;
          const barW = Math.min(52, slotW * 0.56);
          items.forEach((it, idx) => {
            const cx = pad.l + idx * slotW + slotW / 2;
            const x = cx - barW / 2;
            const hClean = (it.clean / axis.max) * plotH;
            const hCorr = (it.corrupt / axis.max) * plotH;
            const yClean = yScale(it.clean);
            const yCorr = yClean - hCorr;
            if (it.clean > 0) out += '<rect x="' + x.toFixed(1) + '" y="' + yClean.toFixed(1) + '" width="' + barW.toFixed(1) + '" height="' + Math.max(4, hClean).toFixed(1) + '" rx="' + (it.corrupt > 0 ? "0" : "5") + '" fill="#5eead4"/>';
            if (it.corrupt > 0) out += '<rect x="' + x.toFixed(1) + '" y="' + yCorr.toFixed(1) + '" width="' + barW.toFixed(1) + '" height="' + Math.max(4, hCorr).toFixed(1) + '" rx="5" fill="#fca5a5"/>';
            out += '<text x="' + cx.toFixed(1) + '" y="' + Math.max(13, (it.corrupt > 0 ? yCorr : yClean) - 5).toFixed(1) + '" text-anchor="middle" fill="#ffffff" font-size="10.5" font-weight="700">v' + it.total + '</text>';
            out += '<text x="' + cx.toFixed(1) + '" y="' + (H - 14) + '" text-anchor="middle" fill="rgba(255,255,255,0.88)" font-size="10">' + esc(it.lbl) + '</text>';
          });
          out += '<rect x="' + (W - 196) + '" y="4" width="9" height="9" rx="2" fill="#5eead4"/><text x="' + (W - 182) + '" y="12" fill="#fff" font-size="10.2" font-weight="600">Clean</text>';
          out += '<rect x="' + (W - 122) + '" y="4" width="9" height="9" rx="2" fill="#fca5a5"/><text x="' + (W - 108) + '" y="12" fill="#fff" font-size="10.2" font-weight="600">Corrupted</text>';
          svg.innerHTML = out;
          return;
        }

        const replShort = shortRepl(state.health && state.health.replication_mode).val;
        const nodes = [
          { x: 10, y: 44, w: 122, h: 86, k: "INGESTION", t: "3 Containers", m: fmtNum(state.vault.total_files) + " files", accent: "rgba(255,255,255,0.34)", numCol: "#ccfbf1", tgt: "vault:all" },
          { x: 162, y: 44, w: 124, h: 86, k: "0-29 DAYS", t: "Hot Tier", m: fmtNum(byTier.Hot) + " objects", accent: "#7dd3fc", numCol: "#7dd3fc", tgt: "tier:Hot" },
          { x: 316, y: 44, w: 124, h: 86, k: "30-89 DAYS", t: "Cool Tier", m: fmtNum(byTier.Cool) + " objects", accent: "#fcd34d", numCol: "#fde68a", tgt: "tier:Cool" },
          { x: 470, y: 44, w: 124, h: 86, k: "90+ DAYS", t: "Archive Tier", m: fmtNum(byTier.Archive) + " objects", accent: "#d8b4fe", numCol: "#e9d5ff", tgt: "tier:Archive" },
          { x: 624, y: 44, w: 126, h: 86, k: alerts > 0 ? alerts + " ALERT" : "VERSIONED", t: replShort, m: fmtNum(state.vault.total_versions) + " snaps", accent: alerts > 0 ? "#fca5a5" : "#6ee7b7", numCol: alerts > 0 ? "#fca5a5" : "#6ee7b7", tgt: alerts > 0 ? "status:OVERWRITTEN_ALERT" : "vault:all" }
        ];

        let out = '<defs><marker id="avArr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M 0 1 L 10 5 L 0 9 z" fill="rgba(255,255,255,0.84)"/></marker></defs>';
        out += '<line x1="132" y1="87" x2="158" y2="87" stroke="rgba(255,255,255,0.78)" stroke-width="2" marker-end="url(#avArr)"/>';
        out += '<line x1="286" y1="87" x2="312" y2="87" stroke="rgba(255,255,255,0.78)" stroke-width="2" marker-end="url(#avArr)"/>';
        out += '<line x1="440" y1="87" x2="466" y2="87" stroke="rgba(255,255,255,0.78)" stroke-width="2" marker-end="url(#avArr)"/>';
        out += '<line x1="594" y1="87" x2="620" y2="87" stroke="rgba(255,255,255,0.78)" stroke-width="2" marker-end="url(#avArr)"/>';

        nodes.forEach((n) => {
          const cx = n.x + n.w / 2;
          out += '<g class="lc-node" data-tgt="' + n.tgt + '" style="cursor:pointer;">';
          out += '<rect x="' + n.x + '" y="' + n.y + '" width="' + n.w + '" height="' + n.h + '" rx="13" fill="rgba(6,28,30,0.36)" stroke="' + n.accent + '" stroke-width="1.6"/>';
          out += '<text x="' + cx + '" y="' + (n.y + 22) + '" text-anchor="middle" fill="rgba(255,255,255,0.78)" font-size="8.8" font-weight="700" letter-spacing="0.06em">' + esc(n.k) + '</text>';
          out += '<text x="' + cx + '" y="' + (n.y + 44) + '" text-anchor="middle" fill="#ffffff" font-size="12" font-weight="700">' + esc(n.t) + '</text>';
          out += '<text x="' + cx + '" y="' + (n.y + 66) + '" text-anchor="middle" fill="' + n.numCol + '" font-size="12.5" font-weight="700">' + esc(n.m) + '</text>';
          out += '</g>';
        });
        svg.innerHTML = out;
        svg.querySelectorAll(".lc-node").forEach((el) => {
          el.addEventListener("click", () => {
            const tgt = el.dataset.tgt;
            state.tierFilter = "all"; state.statusFilter = "all"; state.containerFilter = "all";
            if (tgt.indexOf("tier:") === 0) state.tierFilter = tgt.split(":")[1];
            else if (tgt.indexOf("status:") === 0) state.statusFilter = tgt.split(":")[1];
            $("v-tier-filter").value = state.tierFilter;
            $("v-status-filter").value = state.statusFilter;
            $("v-container-filter").value = "all";
            setTab("vault");
            renderVault();
          });
        });
      }

      /* Tier Distribution Bar Chart */
      function renderTierChart() {
        const byTier = state.vault.by_tier || { Hot: 0, Cool: 0, Archive: 0 };
        const h = byTier.Hot || 0, c = byTier.Cool || 0, a = byTier.Archive || 0;
        $("tier-ratio-pill").textContent = h + "H / " + c + "C / " + a + "A";

        const bars = [
          { key: "Hot", lines: ["Hot", "(0-29d)"], val: h, color: "#0ea5e9" },
          { key: "Cool", lines: ["Cool", "(30-89d)"], val: c, color: "#f59e0b" },
          { key: "Archive", lines: ["Archive", "(90d+)"], val: a, color: "#8b5cf6" }
        ];
        const svg = $("tier-svg");
        const W = 460, H = 186;
        const pad = { t: 18, r: 16, b: 42, l: 36 };
        const plotW = W - pad.l - pad.r;
        const plotH = H - pad.t - pad.b;
        const axis = intAxis(Math.max(h, c, a, 0), 4);
        const yScale = (v) => pad.t + plotH - (v / axis.max) * plotH;

        let out = "";
        axis.ticks.forEach((tv) => {
          const y = yScale(tv);
          out += '<line x1="' + pad.l + '" y1="' + y.toFixed(1) + '" x2="' + (W - pad.r) + '" y2="' + y.toFixed(1) + '" stroke="var(--border)" stroke-width="1"/>';
          out += '<text x="' + (pad.l - 8) + '" y="' + (y + 3.5).toFixed(1) + '" text-anchor="end" fill="var(--muted)" font-size="10.5">' + tv + '</text>';
        });
        const slotW = plotW / bars.length;
        const barW = Math.min(68, slotW * 0.50);
        bars.forEach((b, idx) => {
          const cx = pad.l + idx * slotW + slotW / 2;
          const x = cx - barW / 2;
          const y = yScale(b.val);
          const bh = b.val > 0 ? Math.max(6, yScale(0) - y) : 2;
          const by = b.val > 0 ? y : yScale(0) - 2;
          out += '<rect class="t-bar" data-tier="' + b.key + '" x="' + x.toFixed(1) + '" y="' + by.toFixed(1) + '" width="' + barW.toFixed(1) + '" height="' + bh.toFixed(1) + '" rx="7" fill="' + b.color + '" style="cursor:pointer;"/>';
          out += '<text x="' + cx.toFixed(1) + '" y="' + Math.max(12, by - 5).toFixed(1) + '" text-anchor="middle" fill="var(--text-2)" font-size="11.5" font-weight="700">' + b.val + '</text>';
          out += '<text x="' + cx.toFixed(1) + '" y="' + (H - 23) + '" text-anchor="middle" fill="var(--muted)" font-size="10.5" font-weight="600">' +
            b.lines.map((ln, li) => '<tspan x="' + cx.toFixed(1) + '" dy="' + (li === 0 ? 0 : 12) + '">' + esc(ln) + '</tspan>').join("") + '</text>';
        });
        svg.innerHTML = out;
        svg.querySelectorAll(".t-bar").forEach((el) => {
          el.addEventListener("click", () => {
            state.tierFilter = el.dataset.tier;
            $("v-tier-filter").value = el.dataset.tier;
            setTab("vault");
            renderVault();
          });
          el.addEventListener("mouseenter", (e) => {
            const f = bars.find((x) => x.key === el.dataset.tier);
            showTip(e, "<strong>" + esc(el.dataset.tier) + " Tier</strong><br/>Files: <strong>" + (f ? f.val : 0) + "</strong>");
          });
          el.addEventListener("mousemove", moveTip);
          el.addEventListener("mouseleave", hideTip);
        });
      }

      /* Container Breakdown */
      function renderContainerBreakdown() {
        const bc = state.vault.by_container || {};
        const defs = [
          { k: "documents", label: "documents (Contracts & Records)", color: "var(--hot)" },
          { k: "database-dumps", label: "database-dumps (Nightly DB)", color: "var(--primary)" },
          { k: "app-assets", label: "app-assets (Configs & Media)", color: "var(--arch)" }
        ];
        const total = Math.max(0, state.vault.total_files || 0);
        const max = Math.max(1, bc["documents"] || 0, bc["database-dumps"] || 0, bc["app-assets"] || 0);
        $("container-breakdown").innerHTML = defs.map((d) => {
          const val = bc[d.k] || 0;
          const pct = total > 0 ? Math.round((val / total) * 100) : 0;
          return '<div class="bd-row">' +
            '<div class="bd-label"><span class="mono" style="font-weight:600;">' + esc(d.label) + '</span><strong class="tabular">' + val + ' (' + pct + '%)</strong></div>' +
            '<div class="bd-track"><div class="bd-fill" style="width:' + (val > 0 ? ((val / max) * 100).toFixed(1) : 0) + '%;background:' + d.color + ';"></div></div>' +
          '</div>';
        }).join("") +
        '<div style="margin-top:12px;font-size:11.3px;color:var(--muted);">Object versioning preserves prior snapshots on every overwrite across all three containers.</div>';
      }

      /* Vault Tab */
      function renderVault() {
        const list = filteredFiles();
        $("v-count-label").textContent = list.length + (list.length === 1 ? " object" : " objects");
        if (list.length && !list.some((f) => f.file_id === state.selected)) state.selected = list[0].file_id;
        if (!list.length) state.selected = null;

        const wrap = $("v-wrap");
        if (!list.length) {
          wrap.innerHTML = '<div class="empty-state"><h4>No backup objects match</h4><p>Adjust filters or click <strong>+ Backup File</strong> to protect an object in geo-redundant storage.</p></div>';
        } else {
          wrap.innerHTML =
            '<table class="data-table"><thead><tr>' +
              '<th>Object</th><th>Tier</th><th>Status</th><th>Versions</th><th>Updated</th><th>Actions</th>' +
            '</tr></thead><tbody>' +
            list.map((f) => {
              const sel = f.file_id === state.selected;
              const target = getRestoreTarget(f);
              return '<tr class="v-row' + (sel ? ' selected' : '') + '" data-id="' + esc(f.file_id) + '">' +
                '<td data-span="2"><div class="mono" style="font-weight:700;font-size:12px;">' + esc(f.file_name) + '</div><div class="muted" style="font-size:10.8px;">' + esc(f.container) + ' &bull; <span class="mono">' + esc(f.file_id) + '</span></div></td>' +
                '<td data-label="Tier">' + tierPill(f.storage_tier, f.age_days) + '</td>' +
                '<td data-label="Status">' + statusPill(f.status) + '</td>' +
                '<td data-label="Versions" class="tabular">v' + fmtNum(f.version_count) + '</td>' +
                '<td data-label="Updated" class="tabular">' + esc(fmtDateTime(f.updated_at)) + '</td>' +
                '<td data-label="Actions" data-span="2"><div class="cell-actions">' +
                  '<button type="button" class="btn btn-xs btn-outline v-insp" data-id="' + esc(f.file_id) + '">Inspect</button>' +
                  (target ? '<button type="button" class="btn btn-xs btn-ok v-rest" data-id="' + esc(f.file_id) + '">Restore v' + target.version_number + '</button>' : '') +
                '</div></td>' +
              '</tr>';
            }).join("") +
            '</tbody></table>';

          wrap.querySelectorAll(".v-row").forEach((tr) => {
            tr.addEventListener("click", (e) => {
              if (e.target.closest("button")) return;
              state.selected = tr.dataset.id;
              renderVault();
            });
          });
          wrap.querySelectorAll(".v-insp").forEach((b) => b.addEventListener("click", () => { state.selected = b.dataset.id; renderVault(); }));
          wrap.querySelectorAll(".v-rest").forEach((b) => b.addEventListener("click", () => restoreObject(b.dataset.id, b)));
        }

        const det = $("v-detail");
        const rec = (state.vault.files || []).find((f) => f.file_id === state.selected);
        if (!rec) {
          det.innerHTML = '<div class="empty-state" style="padding:18px 10px;"><h4>Select a protected object above</h4><p style="margin:0;">Inspect its version snapshot timeline, SHA-256 checksums, ransomware status, and restore clean snapshots.</p></div>';
          return;
        }
        const target = getRestoreTarget(rec);
        const versions = (rec.versions || []).slice().reverse();
        const restoreLabel = target
          ? (target.is_corrupted ? "Restore Prior v" + target.version_number : "Restore Clean v" + target.version_number)
          : "";

        det.innerHTML =
          '<div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;">' +
            '<div style="display:flex;align-items:center;gap:7px;flex-wrap:wrap;">' +
              '<h3 class="mono" style="margin:0;font-size:15px;">' + esc(rec.container + "/" + rec.file_name) + '</h3>' +
              tierPill(rec.storage_tier, rec.age_days) +
              statusPill(rec.status) +
            '</div>' +
            '<div class="cell-actions">' +
              '<button type="button" class="btn btn-sm btn-danger" id="det-ransom-btn">Simulate Ransomware</button>' +
              (target ? '<button type="button" class="btn btn-sm btn-ok" id="det-restore-btn">' + esc(restoreLabel) + '</button>' : '') +
            '</div>' +
          '</div>' +
          '<div class="meta-grid">' +
            '<div><div class="meta-k">File ID</div><div class="meta-v mono">' + esc(rec.file_id) + '</div></div>' +
            '<div><div class="meta-k">Active Version</div><div class="meta-v tabular">v' + fmtNum(rec.version_count) + '</div></div>' +
            '<div><div class="meta-k">Cloud Version ID</div><div class="meta-v mono">' + esc(rec.active_cloud_version_id || "-") + '</div></div>' +
            '<div><div class="meta-k">SHA-256 Digest</div><div class="meta-v mono" title="' + esc(rec.active_sha256) + '">' + esc(String(rec.active_sha256 || "").slice(0, 22)) + '&hellip;</div></div>' +
            '<div><div class="meta-k">Retention Age</div><div class="meta-v tabular">' + fmtNum(rec.age_days) + ' days (' + esc(rec.storage_tier) + ')</div></div>' +
            '<div><div class="meta-k">Last Updated</div><div class="meta-v tabular">' + esc(fmtDateTime(rec.updated_at)) + '</div></div>' +
          '</div>' +
          '<strong style="font-size:12px;color:var(--text-2);">Object Version History Timeline (' + versions.length + ' snapshot' + (versions.length === 1 ? '' : 's') + ')</strong>' +
          '<div class="ver-list">' +
            versions.map((v) => {
              const isAct = v.version_number === rec.version_count;
              const cls = "ver-item" + (v.is_corrupted ? " is-corrupt" : "") + (isAct ? " is-active" : "");
              return '<div class="' + cls + '">' +
                '<div class="ver-head">' +
                  '<div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">' +
                    '<strong class="mono">v' + v.version_number + '</strong>' +
                    (isAct ? '<span class="pill pill-neutral">ACTIVE</span>' : '') +
                    (v.is_corrupted ? '<span class="pill pill-err">CORRUPTED</span>' : '<span class="pill pill-ok">CLEAN</span>') +
                    (v.restored_from_version ? '<span class="pill pill-restored">Restored from v' + v.restored_from_version + '</span>' : '') +
                  '</div>' +
                  '<span class="muted tabular" style="font-size:10.8px;">' + esc(fmtBytes(v.size_bytes)) + ' &bull; ' + esc(fmtDateTime(v.created_at)) + '</span>' +
                '</div>' +
                '<div class="muted mono" style="font-size:10.6px;">Cloud Ver: ' + esc(v.cloud_version_id || "-") + ' &bull; SHA-256: ' + esc(String(v.sha256 || "").slice(0, 18)) + '&hellip;</div>' +
                '<pre>' + esc(v.content_full || v.content_preview || "") + '</pre>' +
              '</div>';
            }).join("") +
          '</div>' +
          '<details><summary>Inspect raw vault record JSON</summary><pre>' + esc(JSON.stringify(rec, null, 2)) + '</pre></details>';

        $("det-ransom-btn").addEventListener("click", (e) => uploadBackup({
          container: rec.container,
          file_name: rec.file_name,
          content: "ENCRYPTED_BY_RANSOMWARE_LOCKBIT_SIMULATION_0x99FA",
          age_days: rec.age_days || 0,
          simulate_ransomware: true
        }, e.currentTarget, null));

        if (target && $("det-restore-btn")) {
          $("det-restore-btn").addEventListener("click", (e) => restoreObject(rec.file_id, e.currentTarget));
        }
      }

      /* Digests Tab */
      function renderDigest() {
        const d = state.vault.latest_digest;
        const chip = $("d-webhook-chip");
        const copyBtn = $("d-copy-btn");
        const wrap = $("d-content");

        if (!d) {
          chip.textContent = "No digest yet";
          chip.className = "pill pill-neutral";
          copyBtn.disabled = true;
          wrap.innerHTML = '<div class="card"><div class="empty-state"><h4>No morning digest generated yet</h4><p>Click <strong>Trigger Morning Digest</strong> to verify every protected container and lifecycle tier in one report.</p></div></div>';
          return;
        }

        copyBtn.disabled = false;
        chip.textContent = d.webhook_dispatched ? "Webhook dispatched" : "Stored in vault";
        chip.className = "pill " + (d.webhook_dispatched ? "pill-ok" : "pill-neutral");
        const bc = d.by_container || {};
        const bt = d.by_tier || {};

        wrap.innerHTML =
          '<div class="email-card">' +
            '<div class="email-head">' +
              '<div><span class="muted">Subject:</span> <strong>Daily Multi-Tier Backup &amp; DR Verification</strong></div>' +
              '<div><span class="muted">Digest ID:</span> <code class="mono">' + esc(d.digest_id) + '</code></div>' +
              '<div><span class="muted">Cloud Engine:</span> <strong>' + esc(String(d.cloud || "").toUpperCase()) + '</strong></div>' +
              '<div><span class="muted">Generated At:</span> <strong class="tabular">' + esc(fmtDateTime(d.generated_at)) + '</strong></div>' +
            '</div>' +
            '<div class="email-body">' +
              '<div class="email-banner">' + esc(d.headline) + '</div>' +
              '<div class="digest-stats">' +
                '<div class="d-stat"><div class="d-stat-k">Files Protected</div><div class="d-stat-v tabular">' + fmtNum(d.total_files_protected) + '</div></div>' +
                '<div class="d-stat"><div class="d-stat-k">Version Snapshots</div><div class="d-stat-v tabular">' + fmtNum(d.total_version_snapshots) + '</div></div>' +
                '<div class="d-stat"><div class="d-stat-k">Outbound Webhook</div><div class="d-stat-v" style="font-size:15px;">' + (d.webhook_dispatched ? "Sent" : "Not configured") + '</div></div>' +
              '</div>' +
              '<div class="grid-2" style="margin-bottom:0;">' +
                '<div style="background:var(--surface-hover);border:1px solid var(--border);border-radius:11px;padding:12px 14px;">' +
                  '<strong style="font-size:12px;">By Container</strong>' +
                  '<div class="bd-label" style="margin-top:8px;"><span class="mono">documents</span><strong class="tabular">' + fmtNum(bc["documents"]) + '</strong></div>' +
                  '<div class="bd-label"><span class="mono">database-dumps</span><strong class="tabular">' + fmtNum(bc["database-dumps"]) + '</strong></div>' +
                  '<div class="bd-label"><span class="mono">app-assets</span><strong class="tabular">' + fmtNum(bc["app-assets"]) + '</strong></div>' +
                '</div>' +
                '<div style="background:var(--surface-hover);border:1px solid var(--border);border-radius:11px;padding:12px 14px;">' +
                  '<strong style="font-size:12px;">By Lifecycle Tier</strong>' +
                  '<div class="bd-label" style="margin-top:8px;"><span>Hot (0-29d)</span><strong class="tabular">' + fmtNum(bt.Hot) + '</strong></div>' +
                  '<div class="bd-label"><span>Cool (30-89d)</span><strong class="tabular">' + fmtNum(bt.Cool) + '</strong></div>' +
                  '<div class="bd-label"><span>Archive (90d+)</span><strong class="tabular">' + fmtNum(bt.Archive) + '</strong></div>' +
                '</div>' +
              '</div>' +
              '<details><summary>Inspect full digest JSON payload</summary><pre>' + esc(JSON.stringify(d, null, 2)) + '</pre></details>' +
            '</div>' +
          '</div>';
      }

      function renderAll() {
        renderKPIs();
        renderHero();
        renderTierChart();
        renderContainerBreakdown();
        renderVault();
        renderDigest();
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
          renderKPIs();
          renderHero();
        } catch {
          $("cloud-label").textContent = "OFFLINE";
          $("cloud-dot").style.background = "#ef4444";
        }
      }

      async function loadVault(showErr) {
        try {
          const res = await fetch("/vault");
          const data = await readJson(res);
          if (!res.ok) throw new Error(data.detail || "Unable to load vault");
          state.vault = data;
          renderAll();
        } catch (err) {
          if (showErr) showToast(esc(err.message || "Error loading vault."), "err");
        }
      }

      async function uploadBackup(body, btnEl, errEl) {
        if (!body.file_name || body.file_name.trim().length < 2) {
          const msg = "Backup file name must be at least 2 characters.";
          if (errEl) { errEl.textContent = msg; errEl.classList.remove("hidden"); } else showToast(msg, "err");
          return false;
        }
        if (!body.content || !body.content.trim()) {
          const msg = "Snapshot payload cannot be empty.";
          if (errEl) { errEl.textContent = msg; errEl.classList.remove("hidden"); } else showToast(msg, "err");
          return false;
        }
        if (errEl) errEl.classList.add("hidden");

        const prev = btnEl ? btnEl.textContent : "";
        if (btnEl) { btnEl.disabled = true; btnEl.textContent = "Working..."; }
        try {
          const res = await fetch("/backups/upload", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body)
          });
          const data = await readJson(res);
          if (!res.ok) throw new Error(data.detail || "Backup upload failed");
          const f = data.file;
          state.selected = f.file_id;
          if (body.simulate_ransomware) {
            const msg = "Ransomware overwrite recorded on " + f.container + "/" + f.file_name + " (v" + f.version_count + "). Prior clean version preserved.";
            showToast(esc(msg), "warn");
            setLastBar("<strong>Alert:</strong> " + esc(msg), "OVERWRITTEN_ALERT");
          } else {
            const msg = "Protected " + f.container + "/" + f.file_name + " in " + f.storage_tier + " tier (v" + f.version_count + ").";
            showToast(esc(msg), "ok");
            setLastBar("<strong>Last Backup:</strong> " + esc(msg), "SHA-256 " + String(f.active_sha256 || "").slice(0, 12));
          }
          await loadVault(false);
          return true;
        } catch (err) {
          const msg = err.message || "Backup request failed.";
          if (errEl) { errEl.textContent = msg; errEl.classList.remove("hidden"); } else showToast(esc(msg), "err");
          return false;
        } finally {
          if (btnEl) { btnEl.disabled = false; btnEl.textContent = prev; }
        }
      }

      async function restoreObject(fileId, btnEl) {
        const prev = btnEl ? btnEl.textContent : "";
        if (btnEl) { btnEl.disabled = true; btnEl.textContent = "Restoring..."; }
        try {
          const res = await fetch("/backups/" + encodeURIComponent(fileId) + "/restore", { method: "POST" });
          const data = await readJson(res);
          if (!res.ok) throw new Error(data.detail || "Restore failed");
          const f = data.file;
          const msg = "Restored " + f.container + "/" + f.file_name + " from clean v" + data.restored_from_version + " -> active v" + f.version_count + " (RESTORED_CLEAN).";
          showToast(esc(msg), "ok");
          setLastBar("<strong>Recovered:</strong> " + esc(msg), "v" + f.version_count);
          state.selected = f.file_id;
          await loadVault(false);
        } catch (err) {
          showToast(esc(err.message || "Restore error."), "err");
        } finally {
          if (btnEl) { btnEl.disabled = false; btnEl.textContent = prev; }
        }
      }

      async function triggerDigest(btnEl) {
        const prev = btnEl ? btnEl.textContent : "";
        if (btnEl) { btnEl.disabled = true; btnEl.textContent = "Generating..."; }
        try {
          const res = await fetch("/reports/daily-digest", { method: "POST" });
          const data = await readJson(res);
          if (!res.ok) throw new Error(data.detail || "Digest generation failed");
          showToast("Digest generated: " + esc(data.headline), "ok");
          setLastBar("<strong>Morning Digest:</strong> " + esc(data.digest_id), data.webhook_dispatched ? "webhook sent" : "stored");
          await loadVault(false);
          setTab("digests");
        } catch (err) {
          showToast(esc(err.message || "Digest error."), "err");
        } finally {
          if (btnEl) { btnEl.disabled = false; btnEl.textContent = prev; }
        }
      }

      async function confirmReset() {
        const btn = $("confirm-reset-btn");
        btn.disabled = true;
        btn.textContent = "Clearing...";
        try {
          const res = await fetch("/demo/reset", { method: "POST" });
          const data = await readJson(res);
          if (!res.ok) throw new Error(data.detail || "Reset failed");
          state.selected = null;
          closeResetModal();
          showToast("Demo vault cleared (" + fmtNum(data.deleted_items) + " records removed).", "info");
          setLastBar("Demo vault reset completed.", "0 objects");
          await loadVault(false);
        } catch (err) {
          showToast(esc(err.message || "Reset failed."), "err");
        } finally {
          btn.disabled = false;
          btn.textContent = "Clear Vault";
        }
      }

      function exportCsv() {
        const files = state.vault.files || [];
        if (!files.length) { showToast("No backup files to export.", "warn"); return; }
        const q = (v) => '"' + String(v == null ? "" : v).replace(/"/g, '""') + '"';
        const lines = ["file_id,container,file_name,storage_tier,age_days,status,version_count,active_cloud_version_id,active_sha256,updated_at"];
        files.forEach((f) => lines.push([
          q(f.file_id), q(f.container), q(f.file_name), q(f.storage_tier), f.age_days || 0,
          q(f.status), f.version_count || 0, q(f.active_cloud_version_id), q(f.active_sha256), q(f.updated_at)
        ].join(",")));
        const blob = new Blob([lines.join(String.fromCharCode(10))], { type: "text/csv;charset=utf-8;" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url; a.download = "aegisvault-backup-inventory.csv";
        document.body.appendChild(a); a.click(); a.remove(); URL.revokeObjectURL(url);
      }

      /* Modals & Presets */
      function updateLiveTier() {
        const tier = classifyTier($("m-age").value);
        const el = $("m-tier-live");
        el.textContent = tier + " tier";
        el.className = "pill " + (tier === "Archive" ? "pill-archive" : tier === "Cool" ? "pill-cool" : "pill-hot");
      }

      function applyPreset(name) {
        $("m-err").classList.add("hidden");
        if (name === "cool") {
          $("m-container").value = "documents";
          $("m-name").value = "audit-q1-report.pdf";
          $("m-age").value = "45";
          $("m-content").value = "-- Quarterly compliance audit archive | verified=true";
          $("m-ransom").checked = false;
        } else if (name === "archive") {
          $("m-container").value = "app-assets";
          $("m-name").value = "legacy-release-2024.tar.gz";
          $("m-age").value = "120";
          $("m-content").value = "-- Cold archive release bundle | sha256=verified";
          $("m-ransom").checked = false;
        } else if (name === "ransom") {
          $("m-container").value = "database-dumps";
          $("m-name").value = "customer-ledger-2026-12.sql";
          $("m-age").value = "0";
          $("m-content").value = "ENCRYPTED_BY_RANSOMWARE_LOCKBIT_SIMULATION_0x99FA";
          $("m-ransom").checked = true;
        } else {
          $("m-container").value = "database-dumps";
          $("m-name").value = "customer-ledger-2026-12.sql";
          $("m-age").value = "0";
          $("m-content").value = "-- Verified production ledger snapshot | checksum=OK | rows=48,920";
          $("m-ransom").checked = false;
        }
        updateLiveTier();
      }

      const openBackupModal = () => { $("m-err").classList.add("hidden"); updateLiveTier(); $("backup-modal").classList.remove("hidden"); };
      const closeBackupModal = () => $("backup-modal").classList.add("hidden");
      const openResetModal = () => $("reset-modal").classList.remove("hidden");
      const closeResetModal = () => $("reset-modal").classList.add("hidden");

      /* Wire UI */
      document.querySelectorAll(".tab-btn").forEach((b) => b.addEventListener("click", () => setTab(b.dataset.tab)));
      $("theme-toggle").addEventListener("click", () => applyTheme(document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark"));
      $("toast-close").addEventListener("click", () => $("toast").classList.add("hidden"));
      $("sync-btn").addEventListener("click", async () => {
        $("sync-btn").disabled = true; $("sync-btn").textContent = "Syncing...";
        await loadVault(true);
        $("sync-btn").disabled = false; $("sync-btn").textContent = "Sync";
      });
      $("kpi-alerts-card").addEventListener("click", () => {
        state.statusFilter = countAlerts() > 0 ? "OVERWRITTEN_ALERT" : "all";
        $("v-status-filter").value = state.statusFilter;
        setTab("vault");
        renderVault();
      });

      document.querySelectorAll(".seg-btn").forEach((b) => {
        b.addEventListener("click", () => {
          state.heroMode = b.dataset.mode;
          document.querySelectorAll(".seg-btn").forEach((x) => x.classList.toggle("active", x === b));
          renderHero();
        });
      });

      $("open-backup-btn").addEventListener("click", openBackupModal);
      $("hero-backup-btn").addEventListener("click", openBackupModal);
      $("close-backup-modal").addEventListener("click", closeBackupModal);
      $("cancel-backup-modal").addEventListener("click", closeBackupModal);
      $("backup-modal").addEventListener("click", (e) => { if (e.target === $("backup-modal")) closeBackupModal(); });

      $("q-reset-btn").addEventListener("click", openResetModal);
      $("d-reset-btn").addEventListener("click", openResetModal);
      $("close-reset-modal").addEventListener("click", closeResetModal);
      $("cancel-reset-modal").addEventListener("click", closeResetModal);
      $("reset-modal").addEventListener("click", (e) => { if (e.target === $("reset-modal")) closeResetModal(); });
      $("confirm-reset-btn").addEventListener("click", confirmReset);

      document.querySelectorAll(".preset-chip").forEach((b) => b.addEventListener("click", () => applyPreset(b.dataset.preset)));
      document.querySelectorAll(".age-pick").forEach((b) => b.addEventListener("click", () => { $("m-age").value = b.dataset.age; updateLiveTier(); }));
      $("m-age").addEventListener("input", updateLiveTier);

      $("backup-form").addEventListener("submit", async (e) => {
        e.preventDefault();
        const ageVal = Math.min(3650, Math.max(0, parseInt($("m-age").value, 10) || 0));
        const ok = await uploadBackup({
          container: $("m-container").value,
          file_name: $("m-name").value.trim(),
          content: $("m-content").value,
          age_days: ageVal,
          simulate_ransomware: $("m-ransom").checked
        }, $("m-submit"), $("m-err"));
        if (ok) closeBackupModal();
      });

      const runRansom = (btn) => uploadBackup({
        container: "database-dumps",
        file_name: "customer-ledger-2026-12.sql",
        content: "ENCRYPTED_BY_RANSOMWARE_LOCKBIT_SIMULATION_0x99FA",
        age_days: 0,
        simulate_ransomware: true
      }, btn, null);

      $("hero-ransom-btn").addEventListener("click", (e) => runRansom(e.currentTarget));
      $("q-ransom-btn").addEventListener("click", (e) => runRansom(e.currentTarget));
      $("q-hot-btn").addEventListener("click", (e) => uploadBackup({
        container: "database-dumps",
        file_name: "customer-ledger-2026-12.sql",
        content: "-- Verified production ledger snapshot | checksum=OK | rows=48,920",
        age_days: 0,
        simulate_ransomware: false
      }, e.currentTarget, null));
      $("q-cool-btn").addEventListener("click", (e) => uploadBackup({
        container: "documents",
        file_name: "audit-q1-report.pdf",
        content: "-- Quarterly compliance audit archive | verified=true",
        age_days: 45,
        simulate_ransomware: false
      }, e.currentTarget, null));
      $("q-archive-btn").addEventListener("click", (e) => uploadBackup({
        container: "app-assets",
        file_name: "legacy-release-2024.tar.gz",
        content: "-- Cold archive release bundle | sha256=verified",
        age_days: 120,
        simulate_ransomware: false
      }, e.currentTarget, null));

      $("q-digest-btn").addEventListener("click", (e) => triggerDigest(e.currentTarget));
      $("d-trigger-btn").addEventListener("click", (e) => triggerDigest(e.currentTarget));
      $("d-copy-btn").addEventListener("click", async () => {
        const d = state.vault.latest_digest;
        if (!d) return;
        try {
          await navigator.clipboard.writeText(d.headline);
          showToast("Digest summary copied to clipboard.", "ok");
        } catch {
          showToast("Clipboard unavailable — select text inside the report.", "warn");
        }
      });

      $("v-search").addEventListener("input", (e) => { state.search = e.target.value; renderVault(); });
      $("v-container-filter").addEventListener("change", (e) => { state.containerFilter = e.target.value; renderVault(); });
      $("v-tier-filter").addEventListener("change", (e) => { state.tierFilter = e.target.value; renderVault(); });
      $("v-status-filter").addEventListener("change", (e) => { state.statusFilter = e.target.value; renderVault(); });
      $("export-csv-btn").addEventListener("click", exportCsv);

      document.addEventListener("keydown", (e) => {
        const tag = (document.activeElement && document.activeElement.tagName) || "";
        const typing = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";
        if (e.key === "Escape") { closeBackupModal(); closeResetModal(); return; }
        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
          e.preventDefault(); setTab("vault"); $("v-search").focus(); return;
        }
        if (!typing && state.tab === "vault" && (e.key === "j" || e.key === "k")) {
          const list = filteredFiles();
          if (!list.length) return;
          const idx = Math.max(0, list.findIndex((x) => x.file_id === state.selected));
          const next = e.key === "j" ? Math.min(list.length - 1, idx + 1) : Math.max(0, idx - 1);
          state.selected = list[next].file_id;
          renderVault();
        }
      });

      /* Init */
      try { applyTheme(localStorage.getItem("aegisvault_theme") || "light"); } catch { applyTheme("light"); }
      loadHealth();
      loadVault(true);
    })();
  </script>
</body>
</html>
"""

def get_gcs_client():
    global _gcs_client
    if _gcs_client is None:
        from google.cloud import storage
        _gcs_client = storage.Client(project=GCP_PROJECT_ID)
    return _gcs_client


def get_firestore_client():
    global _firestore_client
    if _firestore_client is None:
        from google.cloud import firestore
        _firestore_client = firestore.Client(project=GCP_PROJECT_ID, database=FIRESTORE_DATABASE)
    return _firestore_client


def get_blob_service_client():
    global _blob_service_client
    if _blob_service_client is None:
        from azure.identity import DefaultAzureCredential
        from azure.storage.blob import BlobServiceClient

        credential = DefaultAzureCredential()
        _blob_service_client = BlobServiceClient(account_url=AZURE_STORAGE_ACCOUNT_URL, credential=credential)
    return _blob_service_client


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


def classify_lifecycle_tier(age_days: int) -> Literal["Hot", "Cool", "Archive"]:
    if age_days >= 90:
        return "Archive"
    if age_days >= 30:
        return "Cool"
    return "Hot"


def _write_object_to_cloud_storage(container: str, file_name: str, content: str) -> str:
    data = content.encode("utf-8")
    if CLOUD_PROVIDER == "gcp" and GCP_BACKUP_BUCKET:
        bucket = get_gcs_client().bucket(GCP_BACKUP_BUCKET)
        blob = bucket.blob(f"{container}/{file_name}")
        blob.upload_from_string(data, content_type="text/plain")
        blob.reload()
        return str(blob.generation or uuid.uuid4().hex[:10])
    if CLOUD_PROVIDER == "azure" and AZURE_STORAGE_ACCOUNT_URL:
        blob_client = get_blob_service_client().get_blob_client(container=container, blob=file_name)
        upload_resp = blob_client.upload_blob(data, overwrite=True)
        return str(upload_resp.get("version_id") or uuid.uuid4().hex[:10])
    return f"local-ver-{uuid.uuid4().hex[:8]}"


def _get_doc(doc_id: str) -> Optional[Dict[str, Any]]:
    try:
        if CLOUD_PROVIDER == "gcp":
            snap = get_firestore_client().collection("backup_vault").document(doc_id).get()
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
        raise HTTPException(status_code=502, detail=f"Vault read error ({CLOUD_PROVIDER}): {exc}")


def _put_doc(doc_id: str, payload: Dict[str, Any]) -> None:
    try:
        if CLOUD_PROVIDER == "gcp":
            get_firestore_client().collection("backup_vault").document(doc_id).set(payload)
            return
        if CLOUD_PROVIDER == "azure":
            cosmos_doc = {**payload, "id": doc_id}
            get_cosmos_container().upsert_item(body=cosmos_doc)
            return
        _memory_store[doc_id] = payload
    except Exception as exc:
        logger.exception("Write error for doc_id=%s", doc_id)
        raise HTTPException(status_code=502, detail=f"Vault write error ({CLOUD_PROVIDER}): {exc}")


def _list_docs(doc_type: str) -> List[Dict[str, Any]]:
    try:
        if CLOUD_PROVIDER == "gcp":
            docs = get_firestore_client().collection("backup_vault").where("doc_type", "==", doc_type).stream()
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
        raise HTTPException(status_code=502, detail=f"Vault list error ({CLOUD_PROVIDER}): {exc}")


def _delete_all_demo_docs() -> int:
    deleted = 0
    try:
        if CLOUD_PROVIDER == "gcp":
            for doc in get_firestore_client().collection("backup_vault").stream():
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
        raise HTTPException(status_code=502, detail=f"Vault reset error ({CLOUD_PROVIDER}): {exc}")


class BackupUploadRequest(BaseModel):
    container: Literal["documents", "database-dumps", "app-assets"] = "documents"
    file_name: str = Field(..., min_length=2, max_length=120)
    content: str = Field(..., min_length=1, max_length=50000)
    age_days: int = Field(default=0, ge=0, le=3650)
    simulate_ransomware: bool = False


def _dispatch_digest_webhook(digest_payload: Dict[str, Any]) -> bool:
    if not DIGEST_WEBHOOK_URL:
        return False
    try:
        with httpx.Client(timeout=5.0) as client:
            resp = client.post(DIGEST_WEBHOOK_URL, json=digest_payload)
            return resp.status_code < 300
    except Exception as exc:
        logger.warning("Outbound Logic App / Workflow digest webhook skipped: %s", exc)
        return False


@app.get("/")
def root(request: Request) -> Dict[str, Any]:
    base = str(request.base_url).rstrip("/")
    return {
        "service": "Automated Multi-Tier Backup & Disaster Recovery System",
        "cloud": CLOUD_PROVIDER,
        "containers": list(VALID_CONTAINERS),
        "lifecycle_policy": {"Hot": "0-29 days", "Cool": "30-89 days", "Archive": "90+ days"},
        "endpoints": {
            "ui": f"{base}/ui",
            "health": f"{base}/health",
            "docs": f"{base}/docs",
            "vault": f"GET {base}/vault",
            "upload": f"POST {base}/backups/upload",
            "restore": f"POST {base}/backups/{{file_id}}/restore",
            "daily_digest": f"POST {base}/reports/daily-digest",
        },
    }


@app.get("/ui", response_class=HTMLResponse)
def minimal_ui() -> HTMLResponse:
    return HTMLResponse(content=MINIMAL_UI_HTML, status_code=200)


@app.get("/health")
def health() -> Dict[str, str]:
    backends = {
        "gcp": ("Cloud Storage Multi-Region + Firestore", "Cloud Workflows", "Multi-Region (US)"),
        "azure": ("Azure Blob Storage (GRS) + Cosmos DB", "Azure Logic Apps", "GRS (Geo-Redundant)"),
        "local": ("In-Memory Multi-Tier Vault", "Local Digest Scheduler", "Simulated GRS"),
    }
    store_name, auto_name, repl = backends.get(CLOUD_PROVIDER, ("Unknown", "Unknown", "Unknown"))
    return {
        "status": "healthy",
        "service": "automated-multitier-backup-dr",
        "cloud": CLOUD_PROVIDER,
        "storage_backend": store_name,
        "automation_backend": auto_name,
        "replication_mode": repl,
    }


@app.post("/backups/upload", status_code=201)
def upload_backup(payload: BackupUploadRequest) -> Dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    safe_name = os.path.basename(payload.file_name.strip())
    file_id = f"bkp-{hashlib.sha1(f'{payload.container}/{safe_name}'.encode()).hexdigest()[:12]}"

    cloud_version_id = _write_object_to_cloud_storage(payload.container, safe_name, payload.content)
    sha256_hash = hashlib.sha256(payload.content.encode("utf-8")).hexdigest()
    tier = classify_lifecycle_tier(payload.age_days)

    existing = _get_doc(file_id)
    versions: List[Dict[str, Any]] = existing.get("versions", []) if existing else []

    # If user triggers ransomware simulation on a brand-new file, seed a clean v1 first so v1->v2 recovery is demonstrable
    if payload.simulate_ransomware and not versions:
        clean_seed = "-- Clean baseline snapshot prior to ransomware simulation"
        seed_ver_id = _write_object_to_cloud_storage(payload.container, safe_name, clean_seed)
        versions.append(
            {
                "version_number": 1,
                "cloud_version_id": seed_ver_id,
                "sha256": hashlib.sha256(clean_seed.encode("utf-8")).hexdigest(),
                "size_bytes": len(clean_seed.encode("utf-8")),
                "content_full": clean_seed,
                "content_preview": clean_seed[:160],
                "is_corrupted": False,
                "created_at": now,
            }
        )
        cloud_version_id = _write_object_to_cloud_storage(payload.container, safe_name, payload.content)

    version_num = len(versions) + 1
    versions.append(
        {
            "version_number": version_num,
            "cloud_version_id": cloud_version_id,
            "sha256": sha256_hash,
            "size_bytes": len(payload.content.encode("utf-8")),
            "content_full": payload.content,
            "content_preview": payload.content[:160],
            "is_corrupted": payload.simulate_ransomware,
            "created_at": now,
        }
    )

    file_doc: Dict[str, Any] = {
        "doc_type": "backup_file",
        "file_id": file_id,
        "cloud": CLOUD_PROVIDER,
        "container": payload.container,
        "file_name": safe_name,
        "age_days": payload.age_days,
        "storage_tier": tier,
        "status": "OVERWRITTEN_ALERT" if payload.simulate_ransomware else "PROTECTED",
        "version_count": version_num,
        "active_cloud_version_id": cloud_version_id,
        "active_sha256": sha256_hash,
        "active_preview": payload.content[:160],
        "versions": versions,
        "updated_at": now,
    }
    _put_doc(file_id, file_doc)
    logger.info(json.dumps({"event": "backup_object_protected", "file_id": file_id, "version": version_num, "tier": tier}))
    return {"file": file_doc}


@app.post("/backups/{file_id}/restore")
def restore_previous_version(file_id: str) -> Dict[str, Any]:
    doc = _get_doc(file_id)
    if not doc or doc.get("doc_type") != "backup_file":
        raise HTTPException(status_code=404, detail=f"Backup file '{file_id}' not found")

    versions: List[Dict[str, Any]] = doc.get("versions", [])
    if len(versions) < 2:
        raise HTTPException(status_code=400, detail="No prior version available to restore")

    clean_candidates = [v for v in versions[:-1] if not v.get("is_corrupted")]
    target_version = clean_candidates[-1] if clean_candidates else versions[-2]
    restored_content = target_version.get("content_full", target_version.get("content_preview", ""))

    now = datetime.now(timezone.utc).isoformat()
    cloud_version_id = _write_object_to_cloud_storage(doc["container"], doc["file_name"], restored_content)
    sha256_hash = hashlib.sha256(restored_content.encode("utf-8")).hexdigest()
    new_ver_num = len(versions) + 1

    versions.append(
        {
            "version_number": new_ver_num,
            "cloud_version_id": cloud_version_id,
            "sha256": sha256_hash,
            "size_bytes": len(restored_content.encode("utf-8")),
            "content_full": restored_content,
            "content_preview": restored_content[:160],
            "is_corrupted": False,
            "restored_from_version": target_version["version_number"],
            "created_at": now,
        }
    )

    doc["status"] = "RESTORED_CLEAN"
    doc["version_count"] = new_ver_num
    doc["active_cloud_version_id"] = cloud_version_id
    doc["active_sha256"] = sha256_hash
    doc["active_preview"] = restored_content[:160]
    doc["versions"] = versions
    doc["updated_at"] = now

    _put_doc(file_id, doc)
    return {"restored_from_version": target_version["version_number"], "file": doc}


@app.post("/reports/daily-digest")
def generate_daily_morning_digest() -> Dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    files = _list_docs("backup_file")
    total_files = len(files)
    total_versions = sum(int(f.get("version_count", 1)) for f in files)

    by_container = {c: 0 for c in VALID_CONTAINERS}
    by_tier = {"Hot": 0, "Cool": 0, "Archive": 0}
    for f in files:
        c = f.get("container", "documents")
        by_container[c] = by_container.get(c, 0) + 1
        t = f.get("storage_tier", "Hot")
        by_tier[t] = by_tier.get(t, 0) + 1

    headline = (
        f"Morning Backup Confirmation: {total_files} files protected ({total_versions} versioned snapshots) "
        f"across geo-redundant storage — Hot: {by_tier['Hot']}, Cool (30d+): {by_tier['Cool']}, Archive (90d+): {by_tier['Archive']}."
    )
    html_email_body = (
        f"<h3>Daily Multi-Tier Backup &amp; Disaster Recovery Verification</h3>"
        f"<p><strong>{headline}</strong></p>"
        f"<ul>"
        f"<li>Documents container: {by_container['documents']} files</li>"
        f"<li>Database Dumps container: {by_container['database-dumps']} files</li>"
        f"<li>Application Assets container: {by_container['app-assets']} files</li>"
        f"</ul>"
    )

    digest_doc: Dict[str, Any] = {
        "doc_type": "daily_digest",
        "digest_id": f"digest-{uuid.uuid4().hex[:8]}",
        "cloud": CLOUD_PROVIDER,
        "generated_at": now,
        "total_files_protected": total_files,
        "total_version_snapshots": total_versions,
        "by_container": by_container,
        "by_tier": by_tier,
        "headline": headline,
        "html_email_body": html_email_body,
    }
    digest_doc["webhook_dispatched"] = _dispatch_digest_webhook(digest_doc)
    _put_doc("latest_daily_digest", digest_doc)
    return digest_doc


@app.get("/vault")
def get_vault_summary() -> Dict[str, Any]:
    files = _list_docs("backup_file")
    digests = _list_docs("daily_digest")

    by_container = {c: 0 for c in VALID_CONTAINERS}
    by_tier = {"Hot": 0, "Cool": 0, "Archive": 0}
    for f in files:
        c = f.get("container", "documents")
        by_container[c] = by_container.get(c, 0) + 1
        t = f.get("storage_tier", "Hot")
        by_tier[t] = by_tier.get(t, 0) + 1

    return {
        "cloud": CLOUD_PROVIDER,
        "total_files": len(files),
        "total_versions": sum(int(f.get("version_count", 1)) for f in files),
        "by_container": by_container,
        "by_tier": by_tier,
        "files": files,
        "latest_digest": digests[0] if digests else None,
    }


@app.post("/demo/reset")
def reset_demo_vault() -> Dict[str, Any]:
    count = _delete_all_demo_docs()
    return {"status": "reset_complete", "deleted_items": count}
