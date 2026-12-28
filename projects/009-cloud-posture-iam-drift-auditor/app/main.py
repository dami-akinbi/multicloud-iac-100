import json
import logging
import os
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger("posturewatch")

CLOUD_PROVIDER = os.getenv("CLOUD_PROVIDER", "local").lower()
ENABLE_WIDE_SCAN = os.getenv("ENABLE_WIDE_SCAN", "false").lower() == "true"

GCP_PROJECT_ID = os.getenv("GCP_PROJECT_ID", "damis-project-01")
GCP_REGION = os.getenv("GCP_REGION", "us-central1")
GCP_BUCKET_NAME = os.getenv("GCP_BUCKET_NAME", "")
GCP_SERVICE_NAME = os.getenv("GCP_SERVICE_NAME", "posture-watch-009")
FIRESTORE_DATABASE = os.getenv("FIRESTORE_DATABASE", "(default)")

AZURE_SUBSCRIPTION_ID = os.getenv("AZURE_SUBSCRIPTION_ID", "")
AZURE_RESOURCE_GROUP = os.getenv("AZURE_RESOURCE_GROUP", "")
AZURE_STORAGE_ACCOUNT = os.getenv("AZURE_STORAGE_ACCOUNT", "")
AZURE_STORAGE_CONTAINER = os.getenv("AZURE_STORAGE_CONTAINER", "audit-reports")
AZURE_CONTAINER_APP_NAME = os.getenv("AZURE_CONTAINER_APP_NAME", "ca-posture009")
AZURE_COSMOS_ENDPOINT = os.getenv("AZURE_COSMOS_ENDPOINT", "")
AZURE_COSMOS_DATABASE = os.getenv("AZURE_COSMOS_DATABASE", "posturedb")
AZURE_COSMOS_CONTAINER = os.getenv("AZURE_COSMOS_CONTAINER", "audit_records")

app = FastAPI(
    title="PostureWatch — Cloud Posture & IAM Drift Auditor",
    description="Least-privilege read-only multicloud posture scanner, IAM drift detector, and evidence vault across GCP and Azure.",
    version="1.0.0",
)

_memory_docs: Dict[str, Dict[str, Any]] = {}
_memory_blobs: Dict[str, str] = {}
_firestore_client = None
_storage_client = None
_cosmos_container = None
_blob_container_client = None

DriftMode = Literal["clean", "public_storage", "iam_privilege_escalation", "open_firewall", "multi_drift"]
ScanScope = Literal["project_009", "wide", "fixture"]
_demo_drift_mode: DriftMode = "clean"

PRIVILEGED_ROLES = (
    "roles/owner",
    "roles/editor",
    "roles/iam.securityadmin",
    "owner",
    "contributor",
    "user access administrator",
)

POSTUREWATCH_UI_HTML = r"""<!DOCTYPE html>
<html lang="en" data-theme="light">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Cloud Posture &amp; IAM Drift Auditor — PostureWatch</title>
  <style>
    :root {
      --bg: #f3f4f6;
      --surface: #ffffff;
      --surface-2: #e9ecf1;
      --surface-hover: #f8fafc;
      --border: #d7dce5;
      --border-strong: #b6bfce;
      --text: #0f172a;
      --text-2: #334155;
      --muted: #5b6679;
      --track: #e2e8f0;
      --primary: #b91c1c;
      --primary-hover: #991b1b;
      --primary-soft: rgba(185, 28, 28, 0.10);
      --hero-1: #1f2937;
      --hero-2: #111827;
      --hero-3: #450a0a;
      --ok: #047857;
      --ok-soft: rgba(16, 185, 129, 0.13);
      --warn: #b45309;
      --warn-soft: rgba(245, 158, 11, 0.15);
      --high: #c2410c;
      --high-soft: rgba(234, 88, 12, 0.14);
      --crit: #b91c1c;
      --crit-soft: rgba(220, 38, 38, 0.13);
      --info: #1d4ed8;
      --info-soft: rgba(37, 99, 235, 0.12);
      --code-bg: #0f172a;
      --code-text: #e2e8f0;
      --shadow-sm: 0 1px 2px rgba(15, 23, 42, 0.06);
      --shadow-lg: 0 24px 60px rgba(15, 23, 42, 0.28);
      --radius: 14px;
      --font: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    }

    html[data-theme="dark"] {
      --bg: #090b10;
      --surface: #12161f;
      --surface-2: #1c2230;
      --surface-hover: #171c28;
      --border: #262e40;
      --border-strong: #3c4761;
      --text: #f1f5f9;
      --text-2: #cbd5e1;
      --muted: #8b98b0;
      --track: #202738;
      --primary: #f87171;
      --primary-hover: #fca5a5;
      --primary-soft: rgba(248, 113, 113, 0.16);
      --hero-1: #181c26;
      --hero-2: #0f131b;
      --hero-3: #3b0d14;
      --ok: #34d399;
      --ok-soft: rgba(16, 185, 129, 0.17);
      --warn: #fbbf24;
      --warn-soft: rgba(245, 158, 11, 0.18);
      --high: #fb923c;
      --high-soft: rgba(249, 115, 22, 0.19);
      --crit: #f87171;
      --crit-soft: rgba(239, 68, 68, 0.20);
      --info: #60a5fa;
      --info-soft: rgba(59, 130, 246, 0.18);
      --code-bg: #06080c;
      --code-text: #dbe4f2;
      --shadow-sm: 0 1px 2px rgba(0, 0, 0, 0.5);
      --shadow-lg: 0 24px 64px rgba(0, 0, 0, 0.78);
    }

    * { box-sizing: border-box; }
    html, body { margin: 0; padding: 0; }
    body { font-family: var(--font); background: var(--bg); color: var(--text); font-size: 13.5px; line-height: 1.45; }
    .tabular { font-variant-numeric: tabular-nums; }
    .mono { font-family: var(--mono); }
    .muted { color: var(--muted); }
    .hidden { display: none !important; }

    .topbar { background: var(--surface); border-bottom: 1px solid var(--border); position: sticky; top: 0; z-index: 40; }
    .topbar-inner { max-width: 1240px; margin: 0 auto; padding: 11px 20px; display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
    .brand { display: flex; align-items: center; gap: 9px; flex-shrink: 0; }
    .brand-icon { width: 32px; height: 32px; border-radius: 10px; background: linear-gradient(135deg, #dc2626, #7f1d1d); display: flex; align-items: center; justify-content: center; color: #fff; box-shadow: 0 4px 12px rgba(185, 28, 28, 0.30); }
    .brand-name { font-size: 14.5px; font-weight: 750; letter-spacing: -0.015em; line-height: 1.15; }
    .brand-sub { font-size: 10.5px; color: var(--muted); }

    .nav-tabs { display: flex; align-items: center; gap: 4px; margin-left: 8px; }
    .tab-btn { display: inline-flex; align-items: center; gap: 6px; border: none; background: transparent; color: var(--text-2); font-family: var(--font); font-size: 12.5px; font-weight: 600; padding: 7px 11px; border-radius: 9px; cursor: pointer; white-space: nowrap; }
    .tab-btn:hover { background: var(--surface-2); color: var(--text); }
    .tab-btn.active { background: var(--primary-soft); color: var(--primary); }
    .tab-count { font-size: 10.5px; font-weight: 700; padding: 1px 6px; border-radius: 999px; background: var(--surface-2); color: var(--text-2); }
    .tab-count.hot { background: var(--crit-soft); color: var(--crit); }

    .top-actions { display: flex; align-items: center; gap: 6px; margin-left: auto; flex-wrap: wrap; }
    .cloud-pill { display: inline-flex; align-items: center; gap: 6px; height: 31px; padding: 0 10px; border-radius: 999px; border: 1px solid var(--border); background: var(--surface-2); font-size: 11px; font-weight: 700; color: var(--text-2); white-space: nowrap; }
    .dot { width: 7px; height: 7px; border-radius: 50%; flex-shrink: 0; }
    .subbar { max-width: 1240px; margin: 0 auto; padding: 0 20px 9px; display: flex; align-items: center; justify-content: space-between; gap: 10px; font-size: 11.5px; color: var(--muted); flex-wrap: wrap; }
    .subbar a { color: var(--primary); text-decoration: none; font-weight: 600; }

    button { font-family: var(--font); cursor: pointer; transition: 0.14s ease; }
    .btn { display: inline-flex; align-items: center; justify-content: center; gap: 5px; height: 32px; padding: 0 12px; border-radius: 9px; font-size: 12px; font-weight: 600; border: 1px solid transparent; white-space: nowrap; }
    .btn:disabled { opacity: 0.55; cursor: not-allowed; }
    .btn-sm { height: 28px; padding: 0 10px; font-size: 11.5px; border-radius: 8px; }
    .btn-xs { height: 25px; padding: 0 8px; font-size: 11px; border-radius: 7px; }
    .btn-icon { width: 32px; padding: 0; }
    .btn-primary { background: var(--primary); color: #fff; }
    .btn-primary:hover:not(:disabled) { background: var(--primary-hover); }
    html[data-theme="dark"] .btn-primary { color: #2b0909; font-weight: 700; }
    .btn-outline { background: var(--surface); border-color: var(--border); color: var(--text); }
    .btn-outline:hover:not(:disabled) { background: var(--surface-2); border-color: var(--border-strong); }
    .btn-ok { background: var(--ok-soft); border-color: rgba(16, 185, 129, 0.36); color: var(--ok); }
    .btn-warn { background: var(--warn-soft); border-color: rgba(245, 158, 11, 0.38); color: var(--warn); }
    .btn-danger { background: var(--crit-soft); border-color: rgba(220, 38, 38, 0.38); color: var(--crit); }

    .main { max-width: 1240px; margin: 0 auto; padding: 18px 20px 28px; }
    .toast { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 10px 14px; border-radius: 11px; border: 1px solid var(--border); background: var(--surface); margin-bottom: 14px; font-size: 12.5px; }
    .toast-info { border-color: rgba(37, 99, 235, 0.35); background: var(--info-soft); }
    .toast-ok { border-color: rgba(16, 185, 129, 0.38); background: var(--ok-soft); }
    .toast-warn { border-color: rgba(245, 158, 11, 0.42); background: var(--warn-soft); }
    .toast-err { border-color: rgba(220, 38, 38, 0.45); background: var(--crit-soft); }
    .toast-close { background: transparent; border: none; color: var(--muted); font-size: 17px; padding: 0 4px; line-height: 1; }

    .hero { border-radius: 18px; padding: 18px 20px 14px; background: linear-gradient(135deg, var(--hero-1) 0%, var(--hero-2) 52%, var(--hero-3) 100%); color: #fff; box-shadow: 0 12px 28px rgba(15, 23, 42, 0.30); margin-bottom: 16px; }
    .hero-top { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin-bottom: 12px; }
    .hero-title { margin: 0; font-size: 16.5px; font-weight: 750; letter-spacing: -0.02em; }
    .hero-sub { font-size: 11.8px; opacity: 0.88; margin-top: 2px; }
    .hero-controls { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; }
    .seg-toggle { display: inline-flex; background: rgba(255, 255, 255, 0.14); border: 1px solid rgba(255, 255, 255, 0.25); border-radius: 999px; padding: 2px; gap: 2px; }
    .seg-btn { border: none; background: transparent; color: rgba(255, 255, 255, 0.92); font-size: 11px; font-weight: 600; padding: 4px 10px; border-radius: 999px; }
    .seg-btn.active { background: #fff; color: #7f1d1d; }
    .hero-btn { height: 29px; padding: 0 11px; border-radius: 8px; border: 1px solid rgba(255, 255, 255, 0.32); background: rgba(255, 255, 255, 0.12); color: #fff; font-size: 11.5px; font-weight: 600; white-space: nowrap; }
    .hero-btn-solid { background: #dc2626; border-color: #ef4444; color: #fff; font-weight: 700; }
    .chart-svg { width: 100%; height: auto; display: block; }
    .last-bar { margin-top: 10px; padding: 8px 11px; border-radius: 10px; background: rgba(0, 0, 0, 0.28); border: 1px solid rgba(255, 255, 255, 0.16); font-size: 11.5px; display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }

    .kpi-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin-bottom: 16px; }
    .kpi-card { background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); padding: 14px 15px; box-shadow: var(--shadow-sm); display: flex; flex-direction: column; gap: 7px; min-width: 0; }
    .kpi-card.clickable { cursor: pointer; }
    .kpi-card.clickable:hover { border-color: var(--primary); }
    .kpi-label { font-size: 11.5px; font-weight: 600; color: var(--muted); }
    .kpi-bottom { display: flex; align-items: baseline; justify-content: space-between; gap: 6px; flex-wrap: wrap; }
    .kpi-val { font-size: 20px; font-weight: 750; letter-spacing: -0.025em; line-height: 1.1; white-space: nowrap; }
    .kpi-chip { font-size: 10.5px; font-weight: 700; padding: 2px 7px; border-radius: 999px; white-space: nowrap; }

    .grid-2 { display: grid; grid-template-columns: minmax(0, 1.05fr) minmax(0, 1fr); gap: 14px; margin-bottom: 14px; }
    .card { background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); padding: 16px 17px; box-shadow: var(--shadow-sm); min-width: 0; }
    .card-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; margin-bottom: 11px; flex-wrap: wrap; }
    .card-title { margin: 0; font-size: 13.8px; font-weight: 700; }
    .card-sub { margin: 2px 0 0; font-size: 11.5px; color: var(--muted); }

    .bd-row { margin-bottom: 11px; }
    .bd-row:last-child { margin-bottom: 0; }
    .bd-label { display: flex; justify-content: space-between; font-size: 11.8px; margin-bottom: 4px; gap: 8px; }
    .bd-track { height: 8px; border-radius: 999px; background: var(--track); overflow: hidden; }
    .bd-fill { height: 100%; border-radius: 999px; }

    .pill { display: inline-flex; align-items: center; gap: 4px; font-size: 10.2px; font-weight: 700; padding: 2px 7px; border-radius: 999px; white-space: nowrap; text-transform: uppercase; letter-spacing: 0.02em; }
    .pill-ok { background: var(--ok-soft); color: var(--ok); }
    .pill-warn { background: var(--warn-soft); color: var(--warn); }
    .pill-high { background: var(--high-soft); color: var(--high); }
    .pill-crit { background: var(--crit-soft); color: var(--crit); }
    .pill-info { background: var(--info-soft); color: var(--info); }
    .pill-neutral { background: var(--surface-2); color: var(--text-2); border: 1px solid var(--border); text-transform: none; }

    .bar-row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 13px; }
    .f-input, .f-select { height: 32px; padding: 0 10px; border-radius: 9px; border: 1px solid var(--border); background: var(--surface); color: var(--text); font-family: var(--font); font-size: 12px; }
    .f-input { flex: 1; min-width: 150px; max-width: 260px; }

    .table-card { background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); overflow: hidden; box-shadow: var(--shadow-sm); margin-bottom: 14px; }
    .table-head { padding: 10px 15px; border-bottom: 1px solid var(--border); display: flex; align-items: center; justify-content: space-between; font-size: 12px; font-weight: 700; gap: 8px; flex-wrap: wrap; }
    .data-table { width: 100%; border-collapse: collapse; }
    .data-table th { text-align: left; font-size: 10.5px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em; color: var(--muted); padding: 9px 13px; border-bottom: 1px solid var(--border); background: var(--surface-hover); white-space: nowrap; }
    .data-table td { padding: 10px 13px; border-bottom: 1px solid var(--border); font-size: 12px; vertical-align: middle; }
    .data-table tr:last-child td { border-bottom: none; }
    .data-table tbody tr { cursor: pointer; }
    .data-table tbody tr:hover { background: var(--surface-hover); }
    .data-table tbody tr.selected { background: var(--primary-soft); }
    .data-table tbody tr.selected td:first-child { box-shadow: inset 3px 0 0 var(--primary); }

    .meta-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 9px; padding: 11px 12px; border-radius: 12px; background: var(--surface-hover); border: 1px solid var(--border); margin: 12px 0; }
    .meta-k { font-size: 10px; text-transform: uppercase; letter-spacing: 0.04em; color: var(--muted); font-weight: 700; }
    .meta-v { font-size: 12px; font-weight: 700; margin-top: 2px; word-break: break-word; }

    .drift-card { background: var(--surface); border: 1px solid var(--border); border-left: 4px solid var(--crit); border-radius: 12px; padding: 13px 15px; margin-bottom: 10px; box-shadow: var(--shadow-sm); }
    .drift-card.removed { border-left-color: var(--ok); }
    .drift-card.changed { border-left-color: var(--warn); }
    pre { background: var(--code-bg); color: var(--code-text); padding: 10px 11px; border-radius: 9px; overflow-x: auto; font-family: var(--mono); font-size: 11.4px; line-height: 1.45; margin: 6px 0 0; }
    details summary { cursor: pointer; font-size: 12px; font-weight: 600; color: var(--primary); margin-top: 9px; }

    .modal-backdrop { position: fixed; inset: 0; z-index: 100; background: rgba(9, 11, 16, 0.68); backdrop-filter: blur(3px); display: flex; align-items: center; justify-content: center; padding: 14px; }
    .modal { width: 100%; max-width: 540px; max-height: 92vh; overflow-y: auto; background: var(--surface); border: 1px solid var(--border); border-radius: 16px; box-shadow: var(--shadow-lg); }
    .modal-sm { max-width: 420px; }
    .modal-head { padding: 14px 18px; border-bottom: 1px solid var(--border); display: flex; align-items: center; justify-content: space-between; }
    .modal-head h3 { margin: 0; font-size: 15px; }
    .modal-body { padding: 15px 18px; }
    .modal-foot { padding: 12px 18px; border-top: 1px solid var(--border); background: var(--surface-hover); display: flex; justify-content: flex-end; gap: 8px; }
    .preset-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 7px; margin: 8px 0 12px; }
    .preset-chip { text-align: left; border: 1px solid var(--border); background: var(--surface-hover); color: var(--text); padding: 8px 10px; border-radius: 9px; font-size: 11.5px; font-weight: 600; }
    .preset-chip:hover { border-color: var(--primary); background: var(--primary-soft); color: var(--primary); }
    .preset-chip span { display: block; font-size: 10.5px; font-weight: 500; color: var(--muted); margin-top: 1px; }

    .empty-state { display: flex; flex-direction: column; align-items: center; text-align: center; padding: 22px 14px; color: var(--muted); }
    .footer { max-width: 1240px; margin: 0 auto; padding: 14px 20px 26px; border-top: 1px solid var(--border); display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px; font-size: 11.5px; color: var(--muted); }
    .footer a { color: var(--primary); text-decoration: none; font-weight: 500; }

    @media (max-width: 900px) {
      .grid-2 { grid-template-columns: 1fr; }
      .nav-tabs { order: 3; width: 100%; margin-left: 0; overflow-x: auto; padding-top: 2px; }
    }
    @media (max-width: 860px) {
      .data-table thead { display: none; }
      .data-table, .data-table tbody, .data-table tr, .data-table td { display: block; width: 100%; }
      .data-table tbody tr { padding: 12px 14px; border-bottom: 1px solid var(--border); display: grid; grid-template-columns: 1fr 1fr; gap: 8px 12px; }
      .data-table td { padding: 0; border: none; }
      .data-table td[data-span="2"] { grid-column: 1 / -1; }
      .data-table td[data-label]::before { content: attr(data-label); display: block; font-size: 9.5px; font-weight: 700; text-transform: uppercase; color: var(--muted); margin-bottom: 2px; }
    }
    @media (max-width: 680px) {
      .kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
      .meta-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    }
    @media (max-width: 480px) { .preset-grid, .meta-grid { grid-template-columns: 1fr; } }
  </style>
</head>
<body>
  <header class="topbar">
    <div class="topbar-inner">
      <div class="brand">
        <div class="brand-icon" aria-hidden="true">
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="M12 8v4"/><path d="M12 16h.01"/></svg>
        </div>
        <div>
          <div class="brand-name">PostureWatch</div>
          <div class="brand-sub">Project 009</div>
        </div>
      </div>

      <nav class="nav-tabs" aria-label="Primary navigation">
        <button type="button" class="tab-btn active" data-tab="overview">Overview</button>
        <button type="button" class="tab-btn" data-tab="findings">Findings <span class="tab-count" id="nav-find-count">0</span></button>
        <button type="button" class="tab-btn" data-tab="drift">Drift Log <span class="tab-count" id="nav-drift-count">0</span></button>
      </nav>

      <div class="top-actions">
        <span class="cloud-pill" id="cloud-pill"><span class="dot" id="cloud-dot" style="background:#10b981;"></span><span id="cloud-label">LOADING</span></span>
        <button type="button" class="btn btn-icon btn-outline" id="theme-toggle" title="Toggle theme" aria-label="Toggle theme">
          <svg id="icon-sun" class="hidden" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2"/></svg>
          <svg id="icon-moon" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/></svg>
        </button>
        <button type="button" class="btn btn-sm btn-outline" id="open-scan-btn">+ Run Scan</button>
      </div>
    </div>
    <div class="subbar">
      <span id="backend-desc">Cloud Posture &amp; IAM Drift Auditor</span>
      <span><a href="/docs" target="_blank" rel="noopener">Swagger</a> &bull; <a href="/health" target="_blank" rel="noopener">Health JSON</a></span>
    </div>
  </header>

  <main class="main">
    <div id="toast" class="toast toast-info hidden" role="status">
      <span id="toast-text"></span>
      <button type="button" class="toast-close" id="toast-close" aria-label="Dismiss">&times;</button>
    </div>

    <!-- OVERVIEW -->
    <section id="tab-overview">
      <div class="hero">
        <div class="hero-top">
          <div>
            <h1 class="hero-title">Cloud Posture &amp; IAM Drift Auditor</h1>
            <div class="hero-sub">Least-privilege read-only posture scans, baseline IAM diffing, and immutable JSON audit evidence</div>
          </div>
          <div class="hero-controls">
            <div class="seg-toggle" role="group" aria-label="Hero view">
              <button type="button" class="seg-btn active" data-mode="flow">Audit Flow</button>
              <button type="button" class="seg-btn" data-mode="scores">Scan Trend</button>
            </div>
            <button type="button" class="hero-btn" id="hero-baseline-btn">Lock Baseline</button>
            <button type="button" class="hero-btn hero-btn-solid" id="hero-scan-btn">+ Run Scan</button>
          </div>
        </div>
        <svg class="chart-svg" id="hero-svg" viewBox="0 0 760 176" role="img" aria-label="Posture audit pipeline"></svg>
        <div class="last-bar" id="last-bar"><span>Auditor ready &mdash; default scope targets Project 009 resources with zero object-content read access.</span><span class="mono">enable_wide_scan=false</span></div>
      </div>

      <div class="kpi-grid">
        <div class="kpi-card">
          <div class="kpi-label">Compliance Score</div>
          <div class="kpi-bottom">
            <div class="kpi-val tabular" id="kpi-score">100%</div>
            <span class="kpi-chip" style="background:var(--ok-soft);color:var(--ok);" id="kpi-score-chip">No scans</span>
          </div>
        </div>
        <div class="kpi-card clickable" id="kpi-findings-card">
          <div class="kpi-label">Open Findings</div>
          <div class="kpi-bottom">
            <div class="kpi-val tabular" id="kpi-findings">0</div>
            <span class="kpi-chip" style="background:var(--ok-soft);color:var(--ok);" id="kpi-crit-chip">0 critical</span>
          </div>
        </div>
        <div class="kpi-card clickable" id="kpi-drift-card">
          <div class="kpi-label">Drift Events</div>
          <div class="kpi-bottom">
            <div class="kpi-val tabular" id="kpi-drift">0</div>
            <span class="kpi-chip" style="background:var(--info-soft);color:var(--info);" id="kpi-base-chip">No baseline</span>
          </div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Evidence Scans</div>
          <div class="kpi-bottom">
            <div class="kpi-val tabular" id="kpi-scans">0</div>
            <span class="kpi-chip" style="background:var(--primary-soft);color:var(--primary);" id="kpi-lp-chip">0 blocked</span>
          </div>
        </div>
      </div>

      <div class="grid-2">
        <div class="card">
          <div class="card-head">
            <div>
              <h2 class="card-title">Findings by Severity</h2>
              <p class="card-sub">Click a bar to filter active findings</p>
            </div>
            <span class="pill pill-neutral tabular" id="sev-total-pill">0 total</span>
          </div>
          <svg class="chart-svg" id="sev-svg" viewBox="0 0 460 184" role="img" aria-label="Findings by severity chart"></svg>
        </div>

        <div class="card">
          <div class="card-head">
            <div>
              <h2 class="card-title">Scan Scope &amp; Drift Lab</h2>
              <p class="card-sub">Live least-privilege scans + safe deterministic drift fixtures</p>
            </div>
            <span class="pill pill-neutral" id="mode-pill">Fixture: clean</span>
          </div>
          <div style="display:flex;gap:7px;flex-wrap:wrap;margin-bottom:11px;">
            <button type="button" class="btn btn-sm btn-primary" id="q-live-009">Scan Live (009 Scope)</button>
            <button type="button" class="btn btn-sm btn-outline" id="q-live-wide">Test Wide Scan</button>
            <button type="button" class="btn btn-sm btn-outline" id="q-lock-base">Lock Baseline</button>
            <button type="button" class="btn btn-sm btn-outline" id="q-reset-btn">Reset Ledger&hellip;</button>
          </div>
          <div style="font-size:11px;font-weight:700;color:var(--muted);text-transform:uppercase;margin-bottom:6px;">Simulate Posture Drift (Fixture Scope)</div>
          <div style="display:flex;gap:6px;flex-wrap:wrap;">
            <button type="button" class="btn btn-xs btn-ok" data-drift="clean">Clean</button>
            <button type="button" class="btn btn-xs btn-warn" data-drift="public_storage">Public Storage</button>
            <button type="button" class="btn btn-xs btn-danger" data-drift="iam_privilege_escalation">IAM Escalation</button>
            <button type="button" class="btn btn-xs btn-danger" data-drift="open_firewall">Open 0.0.0.0/0</button>
            <button type="button" class="btn btn-xs btn-danger" data-drift="multi_drift">Multi-Drift</button>
          </div>
        </div>
      </div>

      <div class="table-card">
        <div class="table-head">
          <span>Recent Scan History</span>
          <span class="muted" style="font-size:11px;font-weight:500;">Click a scan to inspect JSON evidence</span>
        </div>
        <div id="scans-wrap"></div>
      </div>
    </section>

    <!-- FINDINGS -->
    <section id="tab-findings" class="hidden">
      <div class="bar-row">
        <input type="text" class="f-input" id="f-search" placeholder="Search rule, resource, remediation... (Ctrl+K)" />
        <select class="f-select" id="f-sev-filter" aria-label="Filter by severity">
          <option value="all">All severities</option>
          <option value="CRITICAL">CRITICAL</option>
          <option value="HIGH">HIGH</option>
          <option value="MEDIUM">MEDIUM</option>
        </select>
        <button type="button" class="btn btn-sm btn-outline" id="f-export-btn">Export CSV</button>
      </div>
      <div class="table-card">
        <div class="table-head"><span id="f-count-label">0 findings</span><span class="muted" style="font-size:11px;">Keys: j / k</span></div>
        <div id="f-wrap"></div>
      </div>
      <div class="card" id="f-detail"></div>
    </section>

    <!-- DRIFT LOG -->
    <section id="tab-drift" class="hidden">
      <div class="bar-row">
        <button type="button" class="btn btn-sm btn-primary" id="d-lock-btn">Lock Latest Scan as Baseline</button>
        <button type="button" class="btn btn-sm btn-outline" id="d-export-btn">Export Drift CSV</button>
      </div>
      <div id="d-baseline-info" class="card" style="margin-bottom:12px;"></div>
      <div id="d-wrap"></div>
    </section>
  </main>

  <footer class="footer">
    <span>Project 009 &bull; <code class="mono">009-cloud-posture-iam-drift-auditor</code></span>
    <span><a href="/docs" target="_blank" rel="noopener">Swagger API Docs</a> &bull; <a href="/health" target="_blank" rel="noopener">Health JSON</a></span>
  </footer>

  <!-- SCAN MODAL -->
  <div class="modal-backdrop hidden" id="scan-modal" role="dialog" aria-modal="true" aria-labelledby="scan-modal-title">
    <div class="modal">
      <div class="modal-head">
        <h3 id="scan-modal-title">Execute Posture Scan</h3>
        <button type="button" class="toast-close" id="close-scan-modal">&times;</button>
      </div>
      <div class="modal-body">
        <div style="font-size:11px;font-weight:700;color:var(--muted);text-transform:uppercase;">Choose Scan Scope</div>
        <div class="preset-grid">
          <button type="button" class="preset-chip" data-scope="project_009">Project 009 Live Scope<span>Read-only check on 009 resources</span></button>
          <button type="button" class="preset-chip" data-scope="wide">Full Project / Subscription<span>Tests wide read-only IAM boundary</span></button>
          <button type="button" class="preset-chip" data-scope="fixture">Drift Lab Fixture<span>Runs active simulated drift mode</span></button>
          <button type="button" class="preset-chip" id="modal-lock-base">Lock Current Baseline<span>Snapshot latest clean posture</span></button>
        </div>
        <div style="font-size:11.5px;color:var(--muted);">When <code class="mono">enable_wide_scan=false</code>, selecting <strong>Full Project / Subscription</strong> verifies least-privilege enforcement by reporting any HTTP 403 denied calls cleanly.</div>
      </div>
      <div class="modal-foot">
        <button type="button" class="btn btn-outline" id="cancel-scan-modal">Close</button>
      </div>
    </div>
  </div>

  <!-- EVIDENCE MODAL -->
  <div class="modal-backdrop hidden" id="ev-modal" role="dialog" aria-modal="true">
    <div class="modal" style="max-width:680px;">
      <div class="modal-head">
        <h3 id="ev-title">Scan Evidence JSON</h3>
        <button type="button" class="toast-close" id="close-ev-modal">&times;</button>
      </div>
      <div class="modal-body"><pre id="ev-pre"></pre></div>
      <div class="modal-foot"><button type="button" class="btn btn-outline" id="ev-close-btn">Close</button></div>
    </div>
  </div>

  <!-- RESET MODAL -->
  <div class="modal-backdrop hidden" id="reset-modal" role="dialog" aria-modal="true">
    <div class="modal modal-sm">
      <div class="modal-head">
        <h3>Reset Posture Ledger?</h3>
        <button type="button" class="toast-close" id="close-reset-modal">&times;</button>
      </div>
      <div class="modal-body"><p style="margin:0;color:var(--text-2);">Calls <code class="mono">POST /demo/reset</code> to clear stored scans, baseline state, and drift history, and restores fixture mode to <code class="mono">clean</code>.</p></div>
      <div class="modal-foot">
        <button type="button" class="btn btn-outline" id="cancel-reset-modal">Cancel</button>
        <button type="button" class="btn btn-danger" id="confirm-reset-btn">Clear Ledger</button>
      </div>
    </div>
  </div>

  <script>
    (function () {
      const state = {
        tab: "overview",
        heroMode: "flow",
        posture: { cloud: "local", wide_scan_enabled: false, demo_drift_mode: "clean", total_scans: 0, active_findings: 0, critical_count: 0, high_count: 0, medium_count: 0, drift_count: 0, least_privilege_blocks: 0, compliance_score: 100, active_baseline: null, latest_scan: null, scans: [], findings: [], drift_events: [] },
        selectedFinding: null,
        fSearch: "",
        fSev: "all"
      };
      const $ = (id) => document.getElementById(id);
      const esc = (s) => String(s == null ? "" : s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");
      const fmtDt = (iso) => { if (!iso) return "-"; const d = new Date(iso); return isNaN(d.getTime()) ? String(iso) : d.toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }); };
      const intAxis = (m) => { const mx = Math.max(0, Number(m || 0)); if (mx <= 4) return { max: 4, ticks: [0,1,2,3,4] }; const st = Math.ceil(mx / 4); const top = st * 4; return { max: top, ticks: [0, st, st*2, st*3, top] }; };

      const sevPill = (s) => {
        if (s === "CRITICAL") return '<span class="pill pill-crit">CRITICAL</span>';
        if (s === "HIGH") return '<span class="pill pill-high">HIGH</span>';
        if (s === "MEDIUM") return '<span class="pill pill-warn">MEDIUM</span>';
        return '<span class="pill pill-neutral">' + esc(s || "INFO") + '</span>';
      };
      const accessPill = (a) => {
        if (a === "VERIFIED_READ_ONLY") return '<span class="pill pill-ok">READ-ONLY OK</span>';
        if (a === "LEAST_PRIVILEGE_BLOCKED") return '<span class="pill pill-info">403 BLOCKED</span>';
        if (a === "FIXTURE_SIMULATION") return '<span class="pill pill-neutral">FIXTURE</span>';
        return '<span class="pill pill-warn">' + esc(a || "-") + '</span>';
      };

      function applyTheme(t) {
        const next = t === "dark" ? "dark" : "light";
        document.documentElement.setAttribute("data-theme", next);
        try { localStorage.setItem("posturewatch_theme", next); } catch {}
        $("icon-sun").classList.toggle("hidden", next !== "dark");
        $("icon-moon").classList.toggle("hidden", next === "dark");
      }

      let toastTimer = null;
      function toast(msg, kind) {
        const el = $("toast");
        el.className = "toast toast-" + (kind || "info");
        $("toast-text").textContent = msg;
        if (toastTimer) clearTimeout(toastTimer);
        if (kind !== "err") toastTimer = setTimeout(() => el.classList.add("hidden"), 7000);
      }

      function setTab(t) {
        state.tab = t;
        document.querySelectorAll(".tab-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === t));
        $("tab-overview").classList.toggle("hidden", t !== "overview");
        $("tab-findings").classList.toggle("hidden", t !== "findings");
        $("tab-drift").classList.toggle("hidden", t !== "drift");
      }

      function filteredFindings() {
        const q = state.fSearch.trim().toLowerCase();
        return (state.posture.findings || []).filter((f) => {
          if (state.fSev !== "all" && f.severity !== state.fSev) return false;
          if (!q) return true;
          return [f.rule_id, f.title, f.resource, f.category, f.remediation].join(" ").toLowerCase().indexOf(q) >= 0;
        });
      }

      function renderHero() {
        const svg = $("hero-svg"), W = 760, H = 176, p = state.posture;
        if (state.heroMode === "scores") {
          const scans = (p.scans || []).slice(0, 8).reverse();
          if (!scans.length) {
            svg.innerHTML = '<text x="380" y="92" text-anchor="middle" fill="rgba(255,255,255,0.9)" font-size="12.5" font-weight="600">Run a scan to plot posture compliance score trend</text>';
            return;
          }
          const pad = { t: 24, r: 22, b: 36, l: 42 }, pw = W - pad.l - pad.r, ph = H - pad.t - pad.b;
          const yS = (v) => pad.t + ph - (Math.max(0, Math.min(100, v)) / 100) * ph;
          let out = "";
          [0, 25, 50, 75, 100].forEach((tv) => {
            const y = yS(tv);
            out += '<line x1="' + pad.l + '" y1="' + y + '" x2="' + (W - pad.r) + '" y2="' + y + '" stroke="rgba(255,255,255,0.16)" stroke-dasharray="3 4"/>';
            out += '<text x="' + (pad.l - 7) + '" y="' + (y + 3.5) + '" text-anchor="end" fill="rgba(255,255,255,0.85)" font-size="10">' + tv + '%</text>';
          });
          const pts = scans.map((s, i) => {
            const x = scans.length === 1 ? pad.l + pw / 2 : pad.l + (i / (scans.length - 1)) * pw;
            const y = yS(s.compliance_score);
            return { x, y, s };
          });
          if (pts.length > 1) out += '<polyline fill="none" stroke="#f87171" stroke-width="2.5" points="' + pts.map((z) => z.x.toFixed(1) + "," + z.y.toFixed(1)).join(" ") + '"/>';
          pts.forEach((z) => {
            const lbl = String(z.s.scan_id || "").slice(-4);
            out += '<circle cx="' + z.x.toFixed(1) + '" cy="' + z.y.toFixed(1) + '" r="5" fill="#fff" stroke="#ef4444" stroke-width="2"/>';
            out += '<text x="' + z.x.toFixed(1) + '" y="' + Math.max(13, z.y - 9).toFixed(1) + '" text-anchor="middle" fill="#fff" font-size="10" font-weight="700">' + z.s.compliance_score + '%</text>';
            out += '<text x="' + z.x.toFixed(1) + '" y="' + (H - 12) + '" text-anchor="middle" fill="rgba(255,255,255,0.85)" font-size="9.5">' + esc(lbl) + '</text>';
          });
          svg.innerHTML = out;
          return;
        }

        const nodes = [
          { x: 10, k: "SCOPE", t: "Target API", m: p.wide_scan_enabled ? "Wide R/O" : "009 Only", a: "#93c5fd" },
          { x: 162, k: "IAM CHECK", t: "Role Bindings", m: p.critical_count + " crit", a: p.critical_count > 0 ? "#fca5a5" : "#6ee7b7" },
          { x: 316, k: "BASELINE", t: "Drift Engine", m: p.drift_count + " drifted", a: p.drift_count > 0 ? "#fcd34d" : "#6ee7b7" },
          { x: 470, k: "ENFORCE", t: "Least Priv", m: p.least_privilege_blocks + " blocked", a: "#c4b5fd" },
          { x: 624, k: "EVIDENCE", t: "Audit Vault", m: p.total_scans + " saved", a: "#6ee7b7" }
        ];
        let out = '<defs><marker id="pwArr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M 0 1 L 10 5 L 0 9 z" fill="rgba(255,255,255,0.82)"/></marker></defs>';
        [132, 286, 440, 594].forEach((x) => { out += '<line x1="' + x + '" y1="88" x2="' + (x + 26) + '" y2="88" stroke="rgba(255,255,255,0.75)" stroke-width="2" marker-end="url(#pwArr)"/>'; });
        nodes.forEach((n) => {
          const cx = n.x + 62;
          out += '<rect x="' + n.x + '" y="45" width="124" height="86" rx="13" fill="rgba(0,0,0,0.34)" stroke="' + n.a + '" stroke-width="1.6"/>';
          out += '<text x="' + cx + '" y="68" text-anchor="middle" fill="rgba(255,255,255,0.78)" font-size="8.8" font-weight="700">' + n.k + '</text>';
          out += '<text x="' + cx + '" y="90" text-anchor="middle" fill="#fff" font-size="12" font-weight="700">' + n.t + '</text>';
          out += '<text x="' + cx + '" y="112" text-anchor="middle" fill="' + n.a + '" font-size="12" font-weight="700">' + esc(n.m) + '</text>';
        });
        svg.innerHTML = out;
      }

      function renderSevChart() {
        const p = state.posture;
        $("sev-total-pill").textContent = p.active_findings + " open";
        const bars = [
          { k: "CRITICAL", l: "Critical", v: p.critical_count, c: "#dc2626" },
          { k: "HIGH", l: "High", v: p.high_count, c: "#ea580c" },
          { k: "MEDIUM", l: "Medium", v: p.medium_count, c: "#f59e0b" }
        ];
        const svg = $("sev-svg"), W = 460, H = 184, pad = { t: 18, r: 16, b: 34, l: 36 };
        const pw = W - pad.l - pad.r, ph = H - pad.t - pad.b;
        const axis = intAxis(Math.max(p.critical_count, p.high_count, p.medium_count));
        const yS = (v) => pad.t + ph - (v / axis.max) * ph;
        let out = "";
        axis.ticks.forEach((tv) => {
          const y = yS(tv);
          out += '<line x1="' + pad.l + '" y1="' + y + '" x2="' + (W - pad.r) + '" y2="' + y + '" stroke="var(--border)"/>';
          out += '<text x="' + (pad.l - 8) + '" y="' + (y + 3.5) + '" text-anchor="end" fill="var(--muted)" font-size="10.5">' + tv + '</text>';
        });
        const sw = pw / bars.length, bw = 62;
        bars.forEach((b, i) => {
          const cx = pad.l + i * sw + sw / 2, x = cx - bw / 2, y = yS(b.v);
          const bh = b.v > 0 ? Math.max(6, yS(0) - y) : 2, by = b.v > 0 ? y : yS(0) - 2;
          out += '<rect class="sev-bar" data-sev="' + b.k + '" x="' + x.toFixed(1) + '" y="' + by.toFixed(1) + '" width="' + bw + '" height="' + bh.toFixed(1) + '" rx="6" fill="' + b.c + '" style="cursor:pointer;"/>';
          out += '<text x="' + cx.toFixed(1) + '" y="' + Math.max(12, by - 5).toFixed(1) + '" text-anchor="middle" fill="var(--text-2)" font-size="11.5" font-weight="700">' + b.v + '</text>';
          out += '<text x="' + cx.toFixed(1) + '" y="' + (H - 12) + '" text-anchor="middle" fill="var(--muted)" font-size="11" font-weight="600">' + b.l + '</text>';
        });
        svg.innerHTML = out;
        svg.querySelectorAll(".sev-bar").forEach((el) => el.addEventListener("click", () => {
          state.fSev = el.dataset.sev; $("f-sev-filter").value = el.dataset.sev; setTab("findings"); renderFindings();
        }));
      }

      function renderAll() {
        const p = state.posture;
        $("nav-find-count").textContent = String(p.active_findings);
        $("nav-find-count").classList.toggle("hot", p.active_findings > 0);
        $("nav-drift-count").textContent = String(p.drift_count);
        $("nav-drift-count").classList.toggle("hot", p.drift_count > 0);

        $("kpi-score").textContent = p.compliance_score + "%";
        $("kpi-score").style.color = p.compliance_score >= 90 ? "var(--ok)" : (p.compliance_score >= 70 ? "var(--warn)" : "var(--crit)");
        $("kpi-score-chip").textContent = p.latest_scan ? (p.latest_scan.scope === "wide" ? "Wide scan" : p.latest_scan.scope) : "No scans";
        $("kpi-findings").textContent = String(p.active_findings);
        $("kpi-crit-chip").textContent = p.critical_count + " critical";
        $("kpi-crit-chip").style.background = p.critical_count > 0 ? "var(--crit-soft)" : "var(--ok-soft)";
        $("kpi-crit-chip").style.color = p.critical_count > 0 ? "var(--crit)" : "var(--ok)";
        $("kpi-drift").textContent = String(p.drift_count);
        $("kpi-base-chip").textContent = p.active_baseline ? "Baseline locked" : "No baseline";
        $("kpi-scans").textContent = String(p.total_scans);
        $("kpi-lp-chip").textContent = p.least_privilege_blocks + " blocked";
        $("mode-pill").textContent = "Fixture: " + p.demo_drift_mode;

        $("last-bar").innerHTML = '<span>Latest scan: <strong>' + (p.latest_scan ? esc(p.latest_scan.scan_id + " (" + p.latest_scan.access_status + ")") : "none yet") + '</strong></span><span class="mono">enable_wide_scan=' + (p.wide_scan_enabled ? "true" : "false") + '</span>';

        renderHero();
        renderSevChart();

        const sw = $("scans-wrap");
        if (!p.scans.length) {
          sw.innerHTML = '<div class="empty-state">No scans executed yet. Click <strong>Scan Live (009 Scope)</strong> or simulate drift above.</div>';
        } else {
          sw.innerHTML = '<table class="data-table"><thead><tr><th>Scan ID</th><th>Scope</th><th>Access</th><th>Score</th><th>Findings</th><th>Drift</th><th>Time</th><th></th></tr></thead><tbody>' +
            p.scans.map((s) =>
              '<tr data-sid="' + esc(s.scan_id) + '">' +
                '<td data-label="Scan ID" class="mono">' + esc(s.scan_id) + '</td>' +
                '<td data-label="Scope"><span class="pill pill-neutral">' + esc(s.scope) + '</span></td>' +
                '<td data-label="Access">' + accessPill(s.access_status) + '</td>' +
                '<td data-label="Score" class="tabular"><strong>' + s.compliance_score + '%</strong></td>' +
                '<td data-label="Findings" class="tabular">' + s.finding_count + '</td>' +
                '<td data-label="Drift" class="tabular">' + s.drift_count + '</td>' +
                '<td data-label="Time" class="tabular muted">' + esc(fmtDt(s.created_at)) + '</td>' +
                '<td><button type="button" class="btn btn-xs btn-outline ev-btn" data-sid="' + esc(s.scan_id) + '">Evidence</button></td>' +
              '</tr>'
            ).join("") + '</tbody></table>';
          sw.querySelectorAll(".ev-btn").forEach((b) => b.addEventListener("click", (e) => { e.stopPropagation(); openEvidence(b.dataset.sid); }));
        }
        renderFindings();
        renderDrift();
      }

      function renderFindings() {
        const list = filteredFindings();
        $("f-count-label").textContent = list.length + " finding" + (list.length === 1 ? "" : "s");
        if (list.length && !list.some((x) => x.finding_id === state.selectedFinding)) state.selectedFinding = list[0].finding_id;
        if (!list.length) state.selectedFinding = null;

        const w = $("f-wrap");
        if (!list.length) {
          w.innerHTML = '<div class="empty-state">No active findings match this filter.</div>';
        } else {
          w.innerHTML = '<table class="data-table"><thead><tr><th>Rule</th><th>Severity</th><th>Title</th><th>Resource</th><th>Category</th></tr></thead><tbody>' +
            list.map((f) => '<tr class="f-row' + (f.finding_id === state.selectedFinding ? ' selected' : '') + '" data-fid="' + esc(f.finding_id) + '">' +
              '<td data-label="Rule" class="mono">' + esc(f.rule_id) + '</td>' +
              '<td data-label="Severity">' + sevPill(f.severity) + '</td>' +
              '<td data-label="Title" data-span="2"><strong>' + esc(f.title) + '</strong></td>' +
              '<td data-label="Resource" class="mono" style="font-size:11px;">' + esc(f.resource) + '</td>' +
              '<td data-label="Category">' + esc(f.category) + '</td>' +
            '</tr>').join("") + '</tbody></table>';
          w.querySelectorAll(".f-row").forEach((r) => r.addEventListener("click", () => { state.selectedFinding = r.dataset.fid; renderFindings(); }));
        }

        const rec = (state.posture.findings || []).find((x) => x.finding_id === state.selectedFinding);
        const det = $("f-detail");
        if (!rec) { det.innerHTML = '<div class="empty-state">Select a finding to view remediation steps.</div>'; return; }
        det.innerHTML =
          '<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;"><h3 style="margin:0;font-size:15px;">' + esc(rec.title) + '</h3>' + sevPill(rec.severity) + '<span class="pill pill-neutral mono">' + esc(rec.rule_id) + '</span></div>' +
          '<div class="meta-grid">' +
            '<div><div class="meta-k">Resource</div><div class="meta-v mono">' + esc(rec.resource) + '</div></div>' +
            '<div><div class="meta-k">Category</div><div class="meta-v">' + esc(rec.category) + '</div></div>' +
            '<div><div class="meta-k">Detected Value</div><div class="meta-v mono">' + esc(rec.observed_value || "-") + '</div></div>' +
          '</div>' +
          '<p style="margin:0 0 8px;"><strong>Remediation:</strong> ' + esc(rec.remediation) + '</p>' +
          '<details><summary>Inspect finding JSON</summary><pre>' + esc(JSON.stringify(rec, null, 2)) + '</pre></details>';
      }

      function renderDrift() {
        const b = state.posture.active_baseline;
        $("d-baseline-info").innerHTML = b
          ? '<strong>Active Baseline:</strong> <span class="mono">' + esc(b.baseline_id) + '</span> locked from scan <span class="mono">' + esc(b.scan_id) + '</span> at ' + esc(fmtDt(b.created_at)) + ' (' + (b.rule_ids || []).length + ' findings snapshotted).'
          : 'No baseline locked yet. Run a clean scan and click <strong>Lock Latest Scan as Baseline</strong> to detect IAM and posture drift on subsequent scans.';
        const list = state.posture.drift_events || [];
        $("d-wrap").innerHTML = list.length
          ? list.map((d) => '<div class="drift-card ' + (d.change_type === "RESOLVED" ? "removed" : (d.change_type === "MODIFIED" ? "changed" : "")) + '">' +
              '<div style="display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:4px;">' +
                '<div>' + sevPill(d.severity) + ' <span class="pill pill-neutral">' + esc(d.change_type) + '</span> <strong class="mono">' + esc(d.rule_id) + '</strong></div>' +
                '<span class="muted tabular" style="font-size:11px;">' + esc(fmtDt(d.detected_at)) + '</span>' +
              '</div>' +
              '<div>' + esc(d.summary) + '</div>' +
            '</div>').join("")
          : '<div class="card"><div class="empty-state">No drift events recorded against the active baseline.</div></div>';
      }

      async function api(path, opts) {
        const res = await fetch(path, opts);
        const txt = await res.text();
        let data = {};
        try { data = JSON.parse(txt); } catch { data = { detail: txt || res.statusText }; }
        if (!res.ok) throw new Error(data.detail || ("HTTP " + res.status));
        return data;
      }

      async function loadAll() {
        try {
          const h = await api("/health");
          const c = String(h.cloud || "local").toUpperCase();
          $("cloud-label").textContent = c;
          $("backend-desc").textContent = c + " \u2022 " + h.storage_backend + " + " + h.object_store + " + " + h.automation_backend;
        } catch { $("cloud-label").textContent = "OFFLINE"; $("cloud-dot").style.background = "#ef4444"; }
        try {
          state.posture = await api("/posture");
          renderAll();
        } catch (err) { toast(err.message, "err"); }
      }

      async function runScan(scope) {
        try {
          const res = await api("/scans/live", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ scope }) });
          const s = res.scan;
          toast("Scan " + s.scan_id + " (" + s.scope + "): " + s.access_status + ", score " + s.compliance_score + "%, " + s.finding_count + " findings, " + s.drift_count + " drift.", s.access_status === "LEAST_PRIVILEGE_BLOCKED" ? "info" : (s.finding_count > 0 ? "warn" : "ok"));
          $("scan-modal").classList.add("hidden");
          await loadAll();
        } catch (err) { toast(err.message, "err"); }
      }

      async function setDriftAndScan(mode) {
        try {
          await api("/demo/drift/mode", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ mode }) });
          await runScan("fixture");
        } catch (err) { toast(err.message, "err"); }
      }

      async function lockBaseline() {
        try {
          const res = await api("/baselines", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({}) });
          toast("Baseline locked from scan " + res.baseline.scan_id, "ok");
          $("scan-modal").classList.add("hidden");
          await loadAll();
        } catch (err) { toast(err.message, "err"); }
      }

      async function openEvidence(scanId) {
        try {
          const data = await api("/scans/" + encodeURIComponent(scanId) + "/evidence");
          $("ev-title").textContent = "Evidence: " + scanId;
          $("ev-pre").textContent = JSON.stringify(data, null, 2);
          $("ev-modal").classList.remove("hidden");
        } catch (err) { toast(err.message, "err"); }
      }

      function exportCsv(name, headers, rows) {
        const q = (v) => '"' + String(v == null ? "" : v).replace(/"/g, '""') + '"';
        const lines = [headers.join(",")].concat(rows.map((r) => r.map(q).join(",")));
        const a = document.createElement("a");
        a.href = URL.createObjectURL(new Blob([lines.join(String.fromCharCode(10))], { type: "text/csv;charset=utf-8;" }));
        a.download = name; document.body.appendChild(a); a.click(); a.remove();
      }

      document.querySelectorAll(".tab-btn").forEach((b) => b.addEventListener("click", () => setTab(b.dataset.tab)));
      document.querySelectorAll(".seg-btn").forEach((b) => b.addEventListener("click", () => { state.heroMode = b.dataset.mode; document.querySelectorAll(".seg-btn").forEach((x) => x.classList.toggle("active", x === b)); renderHero(); }));
      document.querySelectorAll("[data-drift]").forEach((b) => b.addEventListener("click", () => setDriftAndScan(b.dataset.drift)));
      document.querySelectorAll("[data-scope]").forEach((b) => b.addEventListener("click", () => runScan(b.dataset.scope)));
      $("theme-toggle").addEventListener("click", () => applyTheme(document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark"));
      $("toast-close").addEventListener("click", () => $("toast").classList.add("hidden"));
      $("kpi-findings-card").addEventListener("click", () => setTab("findings"));
      $("kpi-drift-card").addEventListener("click", () => setTab("drift"));
      $("open-scan-btn").addEventListener("click", () => $("scan-modal").classList.remove("hidden"));
      $("hero-scan-btn").addEventListener("click", () => $("scan-modal").classList.remove("hidden"));
      $("close-scan-modal").addEventListener("click", () => $("scan-modal").classList.add("hidden"));
      $("cancel-scan-modal").addEventListener("click", () => $("scan-modal").classList.add("hidden"));
      $("q-live-009").addEventListener("click", () => runScan("project_009"));
      $("q-live-wide").addEventListener("click", () => runScan("wide"));
      $("q-lock-base").addEventListener("click", lockBaseline);
      $("hero-baseline-btn").addEventListener("click", lockBaseline);
      $("modal-lock-base").addEventListener("click", lockBaseline);
      $("d-lock-btn").addEventListener("click", lockBaseline);
      $("q-reset-btn").addEventListener("click", () => $("reset-modal").classList.remove("hidden"));
      $("close-reset-modal").addEventListener("click", () => $("reset-modal").classList.add("hidden"));
      $("cancel-reset-modal").addEventListener("click", () => $("reset-modal").classList.add("hidden"));
      $("confirm-reset-btn").addEventListener("click", async () => {
        try {
          await api("/demo/reset", { method: "POST" });
          $("reset-modal").classList.add("hidden");
          toast("Posture ledger reset.", "info");
          await loadAll();
        } catch (err) { toast(err.message, "err"); }
      });
      $("close-ev-modal").addEventListener("click", () => $("ev-modal").classList.add("hidden"));
      $("ev-close-btn").addEventListener("click", () => $("ev-modal").classList.add("hidden"));
      $("f-search").addEventListener("input", (e) => { state.fSearch = e.target.value; renderFindings(); });
      $("f-sev-filter").addEventListener("change", (e) => { state.fSev = e.target.value; renderFindings(); });
      $("f-export-btn").addEventListener("click", () => exportCsv("posturewatch-findings.csv", ["rule_id","severity","title","resource","category","observed_value","remediation"], (state.posture.findings || []).map((f) => [f.rule_id,f.severity,f.title,f.resource,f.category,f.observed_value,f.remediation])));
      $("d-export-btn").addEventListener("click", () => exportCsv("posturewatch-drift.csv", ["drift_id","change_type","severity","rule_id","summary","detected_at"], (state.posture.drift_events || []).map((d) => [d.drift_id,d.change_type,d.severity,d.rule_id,d.summary,d.detected_at])));
      document.addEventListener("keydown", (e) => {
        if (e.key === "Escape") { $("scan-modal").classList.add("hidden"); $("ev-modal").classList.add("hidden"); $("reset-modal").classList.add("hidden"); }
        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setTab("findings"); $("f-search").focus(); }
      });
      try { applyTheme(localStorage.getItem("posturewatch_theme") || "light"); } catch { applyTheme("light"); }
      loadAll();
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


def get_storage_client():
    global _storage_client
    if _storage_client is None:
        from google.cloud import storage
        _storage_client = storage.Client(project=GCP_PROJECT_ID)
    return _storage_client


def get_cosmos_container():
    global _cosmos_container
    if _cosmos_container is None:
        from azure.cosmos import CosmosClient
        from azure.identity import DefaultAzureCredential
        cred = DefaultAzureCredential()
        client = CosmosClient(url=AZURE_COSMOS_ENDPOINT, credential=cred)
        _cosmos_container = client.get_database_client(AZURE_COSMOS_DATABASE).get_container_client(AZURE_COSMOS_CONTAINER)
    return _cosmos_container


def get_blob_container():
    global _blob_container_client
    if _blob_container_client is None:
        from azure.identity import DefaultAzureCredential
        from azure.storage.blob import BlobServiceClient
        cred = DefaultAzureCredential()
        svc = BlobServiceClient(account_url=f"https://{AZURE_STORAGE_ACCOUNT}.blob.core.windows.net", credential=cred)
        _blob_container_client = svc.get_container_client(AZURE_STORAGE_CONTAINER)
    return _blob_container_client


def _put_doc(doc_id: str, payload: Dict[str, Any]) -> None:
    try:
        if CLOUD_PROVIDER == "gcp":
            get_firestore_client().collection("posture_watch").document(doc_id).set(payload)
            return
        if CLOUD_PROVIDER == "azure":
            get_cosmos_container().upsert_item(body={**payload, "id": doc_id})
            return
        _memory_docs[doc_id] = payload
    except Exception as exc:
        logger.exception("Write failed for %s", doc_id)
        raise HTTPException(status_code=502, detail=f"Database write error ({CLOUD_PROVIDER}): {exc}")


def _get_doc(doc_id: str) -> Optional[Dict[str, Any]]:
    try:
        if CLOUD_PROVIDER == "gcp":
            snap = get_firestore_client().collection("posture_watch").document(doc_id).get()
            return snap.to_dict() if snap.exists else None
        if CLOUD_PROVIDER == "azure":
            items = list(get_cosmos_container().query_items(
                query="SELECT * FROM c WHERE c.id = @id",
                parameters=[{"name": "@id", "value": doc_id}],
                enable_cross_partition_query=True,
            ))
            if not items:
                return None
            doc = {k: v for k, v in items[0].items() if not k.startswith("_")}
            return doc
        return _memory_docs.get(doc_id)
    except Exception as exc:
        logger.exception("Read failed for %s", doc_id)
        raise HTTPException(status_code=502, detail=f"Database read error ({CLOUD_PROVIDER}): {exc}")


def _list_docs(doc_type: str) -> List[Dict[str, Any]]:
    try:
        if CLOUD_PROVIDER == "gcp":
            return [d.to_dict() for d in get_firestore_client().collection("posture_watch").where("doc_type", "==", doc_type).stream()]
        if CLOUD_PROVIDER == "azure":
            items = list(get_cosmos_container().query_items(
                query="SELECT * FROM c WHERE c.doc_type = @dt",
                parameters=[{"name": "@dt", "value": doc_type}],
                enable_cross_partition_query=True,
            ))
            return [{k: v for k, v in i.items() if not k.startswith("_")} for i in items]
        return [v for v in _memory_docs.values() if v.get("doc_type") == doc_type]
    except Exception as exc:
        logger.exception("List failed for %s", doc_type)
        raise HTTPException(status_code=502, detail=f"Database list error ({CLOUD_PROVIDER}): {exc}")


def _save_evidence(scan_id: str, payload: Dict[str, Any]) -> str:
    body = json.dumps(payload, indent=2)
    blob_name = f"scans/{scan_id}.json"
    try:
        if CLOUD_PROVIDER == "gcp" and GCP_BUCKET_NAME:
            get_storage_client().bucket(GCP_BUCKET_NAME).blob(blob_name).upload_from_string(body, content_type="application/json")
            return f"gs://{GCP_BUCKET_NAME}/{blob_name}"
        if CLOUD_PROVIDER == "azure" and AZURE_STORAGE_ACCOUNT:
            get_blob_container().upload_blob(name=blob_name, data=body.encode("utf-8"), overwrite=True)
            return f"https://{AZURE_STORAGE_ACCOUNT}.blob.core.windows.net/{AZURE_STORAGE_CONTAINER}/{blob_name}"
        _memory_blobs[blob_name] = body
        return f"local://{blob_name}"
    except Exception as exc:
        logger.warning("Evidence upload failed for %s: %s", scan_id, exc)
        _memory_blobs[blob_name] = body
        return f"memory://{blob_name}"


def _read_evidence(scan_id: str) -> Optional[Dict[str, Any]]:
    blob_name = f"scans/{scan_id}.json"
    try:
        if CLOUD_PROVIDER == "gcp" and GCP_BUCKET_NAME:
            b = get_storage_client().bucket(GCP_BUCKET_NAME).blob(blob_name)
            if b.exists():
                return json.loads(b.download_as_text())
        if CLOUD_PROVIDER == "azure" and AZURE_STORAGE_ACCOUNT:
            bc = get_blob_container().get_blob_client(blob_name)
            if bc.exists():
                return json.loads(bc.download_blob().readall().decode("utf-8"))
    except Exception as exc:
        logger.warning("Evidence read fallback for %s: %s", scan_id, exc)
    raw = _memory_blobs.get(blob_name)
    return json.loads(raw) if raw else None


def _delete_all_docs() -> int:
    if CLOUD_PROVIDER == "gcp":
        count = 0
        for doc in get_firestore_client().collection("posture_watch").stream():
            doc.reference.delete()
            count += 1
        return count
    if CLOUD_PROVIDER == "azure":
        items = list(get_cosmos_container().query_items(query="SELECT c.id FROM c", enable_cross_partition_query=True))
        for item in items:
            get_cosmos_container().delete_item(item=item["id"], partition_key=item["id"])
        return len(items)
    n = len(_memory_docs)
    _memory_docs.clear()
    _memory_blobs.clear()
    return n


def _finding(rule_id: str, severity: str, category: str, title: str, resource: str, observed: str, remediation: str) -> Dict[str, Any]:
    return {
        "finding_id": f"{rule_id}-{uuid.uuid4().hex[:6]}",
        "rule_id": rule_id,
        "severity": severity,
        "category": category,
        "title": title,
        "resource": resource,
        "observed_value": observed,
        "remediation": remediation,
    }


def _score(findings: List[Dict[str, Any]]) -> int:
    penalty = 0
    for f in findings:
        penalty += 25 if f["severity"] == "CRITICAL" else (15 if f["severity"] == "HIGH" else 8)
    return max(0, 100 - penalty)


def _scan_fixture() -> Dict[str, Any]:
    findings: List[Dict[str, Any]] = []
    if _demo_drift_mode in ("public_storage", "multi_drift"):
        findings.append(_finding(
            "STR-001", "CRITICAL", "Storage Exposure",
            "Audit bucket allows anonymous public read access",
            "reports-vault-009", "allUsers / anonymousBlob",
            "Enforce public_access_prevention / allow_nested_items_to_be_public = false."
        ))
    if _demo_drift_mode in ("iam_privilege_escalation", "multi_drift"):
        findings.append(_finding(
            "IAM-002", "CRITICAL", "IAM Least Privilege",
            "Overly permissive Owner/Editor binding detected on runtime identity",
            "runtime-identity-009", "roles/owner | Owner",
            "Remove broad primitive role and replace with scoped metadata/storage roles."
        ))
    if _demo_drift_mode in ("open_firewall", "multi_drift"):
        findings.append(_finding(
            "NET-003", "HIGH", "Network Ingress",
            "Ingress rule exposes SSH/RDP directly to 0.0.0.0/0",
            "default-nsg-ssh-rule", "0.0.0.0/0:22",
            "Restrict source CIDR to bastion/VPN or enforce IAP / Azure Bastion."
        ))
    return {"access_status": "FIXTURE_SIMULATION", "checked_resources": 3, "blocked_calls": [], "findings": findings}


def _gcp_bearer_token() -> str:
    import google.auth
    from google.auth.transport.requests import Request as GAuthRequest
    creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    creds.refresh(GAuthRequest())
    return creds.token


def _azure_arm_token() -> str:
    from azure.identity import DefaultAzureCredential
    return DefaultAzureCredential().get_token("https://management.azure.com/.default").token


def _scan_gcp(scope: ScanScope) -> Dict[str, Any]:
    token = _gcp_bearer_token()
    headers = {"Authorization": f"Bearer {token}"}
    findings: List[Dict[str, Any]] = []
    blocked: List[str] = []
    checked = 0

    with httpx.Client(timeout=10.0) as client:
        if scope == "wide":
            r = client.post(
                f"https://cloudresourcemanager.googleapis.com/v1/projects/{GCP_PROJECT_ID}:getIamPolicy",
                headers=headers, json={},
            )
            checked += 1
            if r.status_code == 403:
                blocked.append(f"cloudresourcemanager.projects.getIamPolicy (HTTP 403)")
                return {"access_status": "LEAST_PRIVILEGE_BLOCKED", "checked_resources": checked, "blocked_calls": blocked, "findings": findings}
            if r.status_code < 300:
                for b in r.json().get("bindings", []):
                    role = b.get("role", "").lower()
                    members = b.get("members", [])
                    if role in PRIVILEGED_ROLES and any(m.startswith("serviceAccount:") for m in members):
                        findings.append(_finding("IAM-101", "HIGH", "IAM Least Privilege", "Service account holds broad primitive project role", GCP_PROJECT_ID, f"{b.get('role')} -> {len(members)} member(s)", "Replace primitive role with least-privilege custom/predefined role."))
                return {"access_status": "VERIFIED_READ_ONLY", "checked_resources": checked, "blocked_calls": blocked, "findings": findings}
            blocked.append(f"projects.getIamPolicy (HTTP {r.status_code})")
            return {"access_status": "PARTIAL_SCAN", "checked_resources": checked, "blocked_calls": blocked, "findings": findings}

        # Project 009 scoped live checks
        if GCP_BUCKET_NAME:
            br = client.get(f"https://storage.googleapis.com/storage/v1/b/{GCP_BUCKET_NAME}", headers=headers)
            checked += 1
            if br.status_code < 300:
                iam_cfg = br.json().get("iamConfiguration", {})
                if iam_cfg.get("publicAccessPrevention") != "enforced":
                    findings.append(_finding("STR-101", "HIGH", "Storage Exposure", "Public access prevention is not enforced on report bucket", GCP_BUCKET_NAME, str(iam_cfg.get("publicAccessPrevention")), "Set public_access_prevention = 'enforced'."))
                if not iam_cfg.get("uniformBucketLevelAccess", {}).get("enabled"):
                    findings.append(_finding("STR-102", "MEDIUM", "Storage Exposure", "Uniform bucket-level access disabled", GCP_BUCKET_NAME, "uniform=false", "Enable uniform_bucket_level_access."))
            elif br.status_code == 403:
                blocked.append(f"storage.buckets.get:{GCP_BUCKET_NAME} (HTTP 403)")

            pir = client.get(f"https://storage.googleapis.com/storage/v1/b/{GCP_BUCKET_NAME}/iam", headers=headers)
            checked += 1
            if pir.status_code < 300:
                for b in pir.json().get("bindings", []):
                    if any(m in ("allUsers", "allAuthenticatedUsers") for m in b.get("members", [])):
                        findings.append(_finding("IAM-102", "CRITICAL", "Storage Exposure", "Bucket IAM grants public internet principal access", GCP_BUCKET_NAME, b.get("role", ""), "Remove allUsers/allAuthenticatedUsers from bucket IAM."))
            elif pir.status_code == 403:
                blocked.append(f"storage.buckets.getIamPolicy:{GCP_BUCKET_NAME} (HTTP 403)")

        sr = client.get(f"https://run.googleapis.com/v2/projects/{GCP_PROJECT_ID}/locations/{GCP_REGION}/services/{GCP_SERVICE_NAME}", headers=headers)
        checked += 1
        if sr.status_code == 403:
            blocked.append(f"run.services.get:{GCP_SERVICE_NAME} (HTTP 403)")
        elif sr.status_code < 300:
            ingress = sr.json().get("ingress", "")
            if ingress == "INGRESS_TRAFFIC_ALL":
                findings.append(_finding("NET-101", "MEDIUM", "Service Exposure", "Cloud Run service accepts direct public ingress (expected for demo UI)", GCP_SERVICE_NAME, ingress, "Restrict ingress behind Load Balancer + Cloud Armor for production."))

    status = "LEAST_PRIVILEGE_BLOCKED" if (blocked and len(blocked) == checked) else "VERIFIED_READ_ONLY"
    return {"access_status": status, "checked_resources": checked, "blocked_calls": blocked, "findings": findings}


def _scan_azure(scope: ScanScope) -> Dict[str, Any]:
    token = _azure_arm_token()
    headers = {"Authorization": f"Bearer {token}"}
    findings: List[Dict[str, Any]] = []
    blocked: List[str] = []
    checked = 0

    with httpx.Client(timeout=10.0) as client:
        if scope == "wide":
            url = f"https://management.azure.com/subscriptions/{AZURE_SUBSCRIPTION_ID}/providers/Microsoft.Authorization/roleAssignments?api-version=2022-04-01"
            r = client.get(url, headers=headers)
            checked += 1
            if r.status_code == 403:
                blocked.append("Microsoft.Authorization/roleAssignments/read (subscription HTTP 403)")
                return {"access_status": "LEAST_PRIVILEGE_BLOCKED", "checked_resources": checked, "blocked_calls": blocked, "findings": findings}
            if r.status_code < 300:
                return {"access_status": "VERIFIED_READ_ONLY", "checked_resources": checked, "blocked_calls": [], "findings": findings}
            blocked.append(f"subscription.roleAssignments (HTTP {r.status_code})")
            return {"access_status": "PARTIAL_SCAN", "checked_resources": checked, "blocked_calls": blocked, "findings": findings}

        if AZURE_SUBSCRIPTION_ID and AZURE_RESOURCE_GROUP and AZURE_STORAGE_ACCOUNT:
            st_url = f"https://management.azure.com/subscriptions/{AZURE_SUBSCRIPTION_ID}/resourceGroups/{AZURE_RESOURCE_GROUP}/providers/Microsoft.Storage/storageAccounts/{AZURE_STORAGE_ACCOUNT}?api-version=2023-05-01"
            sr = client.get(st_url, headers=headers)
            checked += 1
            if sr.status_code == 403:
                blocked.append(f"storageAccounts.read:{AZURE_STORAGE_ACCOUNT} (HTTP 403)")
            elif sr.status_code < 300:
                props = sr.json().get("properties", {})
                if props.get("minimumTlsVersion") != "TLS1_2":
                    findings.append(_finding("STR-201", "HIGH", "Transport Security", "Storage account TLS floor is below TLS 1.2", AZURE_STORAGE_ACCOUNT, str(props.get("minimumTlsVersion")), "Set min_tls_version = 'TLS1_2'."))
                if props.get("allowBlobPublicAccess") is True:
                    findings.append(_finding("STR-202", "CRITICAL", "Storage Exposure", "Anonymous blob public access is enabled", AZURE_STORAGE_ACCOUNT, "allowBlobPublicAccess=true", "Set allow_nested_items_to_be_public = false."))
                if props.get("supportsHttpsTrafficOnly") is False:
                    findings.append(_finding("STR-203", "HIGH", "Transport Security", "HTTPS-only traffic is disabled", AZURE_STORAGE_ACCOUNT, "supportsHttpsTrafficOnly=false", "Set https_traffic_only_enabled = true."))

            ca_url = f"https://management.azure.com/subscriptions/{AZURE_SUBSCRIPTION_ID}/resourceGroups/{AZURE_RESOURCE_GROUP}/providers/Microsoft.App/containerApps/{AZURE_CONTAINER_APP_NAME}?api-version=2024-03-01"
            cr = client.get(ca_url, headers=headers)
            checked += 1
            if cr.status_code == 403:
                blocked.append(f"containerApps.read:{AZURE_CONTAINER_APP_NAME} (HTTP 403)")
            elif cr.status_code < 300:
                ext = cr.json().get("properties", {}).get("configuration", {}).get("ingress", {}).get("external", False)
                if ext:
                    findings.append(_finding("NET-201", "MEDIUM", "Service Exposure", "Container App exposes external HTTPS ingress (expected for demo UI)", AZURE_CONTAINER_APP_NAME, "external=true", "Use internal ingress behind Front Door/App Gateway + WAF in production."))

    status = "LEAST_PRIVILEGE_BLOCKED" if (blocked and len(blocked) == checked) else "VERIFIED_READ_ONLY"
    return {"access_status": status, "checked_resources": checked, "blocked_calls": blocked, "findings": findings}


def _compute_drift(baseline: Optional[Dict[str, Any]], scan_id: str, findings: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not baseline:
        return []
    now = datetime.now(timezone.utc).isoformat()
    base_rules = set(baseline.get("rule_ids", []))
    curr_map = {f["rule_id"]: f for f in findings}
    events: List[Dict[str, Any]] = []
    for rid in sorted(set(curr_map.keys()) - base_rules):
        f = curr_map[rid]
        events.append({"doc_type": "drift_event", "drift_id": f"dft-{uuid.uuid4().hex[:8]}", "scan_id": scan_id, "rule_id": rid, "severity": f["severity"], "change_type": "NEW_DRIFT", "summary": f"New violation vs baseline: {f['title']} ({f['resource']})", "detected_at": now})
    for rid in sorted(base_rules - set(curr_map.keys())):
        events.append({"doc_type": "drift_event", "drift_id": f"dft-{uuid.uuid4().hex[:8]}", "scan_id": scan_id, "rule_id": rid, "severity": "MEDIUM", "change_type": "RESOLVED", "summary": f"Baseline finding resolved: {rid}", "detected_at": now})
    for ev in events:
        _put_doc(ev["drift_id"], ev)
    return events


class ScanRequest(BaseModel):
    scope: ScanScope = Field(default="project_009")


class BaselineRequest(BaseModel):
    scan_id: Optional[str] = None


class DriftModeRequest(BaseModel):
    mode: DriftMode


@app.get("/")
def root(request: Request) -> Dict[str, Any]:
    base = str(request.base_url).rstrip("/")
    return {"service": "PostureWatch — Cloud Posture & IAM Drift Auditor", "cloud": CLOUD_PROVIDER, "endpoints": {"ui": f"{base}/ui", "health": f"{base}/health", "docs": f"{base}/docs", "posture": f"GET {base}/posture", "scan": f"POST {base}/scans/live", "baseline": f"POST {base}/baselines"}}


@app.get("/ui", response_class=HTMLResponse)
def ui() -> HTMLResponse:
    return HTMLResponse(content=POSTUREWATCH_UI_HTML, status_code=200)


@app.get("/health")
def health() -> Dict[str, Any]:
    backends = {
        "gcp": ("Cloud Firestore Native", "Cloud Storage", "Cloud Scheduler + Workflows"),
        "azure": ("Azure Cosmos DB Serverless", "Azure Blob Storage", "Azure Logic Apps"),
        "local": ("In-Memory Ledger", "In-Memory Vault", "Local Scheduler"),
    }
    db_b, obj_b, auto_b = backends.get(CLOUD_PROVIDER, ("Unknown", "Unknown", "Unknown"))
    return {"status": "healthy", "service": "cloud-posture-iam-drift-auditor", "cloud": CLOUD_PROVIDER, "storage_backend": db_b, "object_store": obj_b, "automation_backend": auto_b, "wide_scan_enabled": ENABLE_WIDE_SCAN}


@app.post("/demo/drift/mode")
def set_drift_mode(payload: DriftModeRequest) -> Dict[str, str]:
    global _demo_drift_mode
    _demo_drift_mode = payload.mode
    return {"mode": _demo_drift_mode}


@app.post("/scans/live", status_code=201)
def run_scan(payload: ScanRequest) -> Dict[str, Any]:
    if payload.scope == "fixture":
        outcome = _scan_fixture()
    elif payload.scope == "wide" and CLOUD_PROVIDER == "local":
        outcome = {"access_status": "LEAST_PRIVILEGE_BLOCKED", "checked_resources": 1, "blocked_calls": ["local-wide-iam-simulation (HTTP 403 — enable_wide_scan=false)"], "findings": []}
    elif CLOUD_PROVIDER == "gcp":
        try:
            outcome = _scan_gcp(payload.scope)
        except Exception as exc:
            outcome = {"access_status": "LEAST_PRIVILEGE_BLOCKED", "checked_resources": 1, "blocked_calls": [str(exc)], "findings": []}
    elif CLOUD_PROVIDER == "azure":
        try:
            outcome = _scan_azure(payload.scope)
        except Exception as exc:
            outcome = {"access_status": "LEAST_PRIVILEGE_BLOCKED", "checked_resources": 1, "blocked_calls": [str(exc)], "findings": []}
    else:
        outcome = {"access_status": "VERIFIED_READ_ONLY", "checked_resources": 2, "blocked_calls": [], "findings": []}

    findings = outcome["findings"]
    scan_id = f"scn-{uuid.uuid4().hex[:8]}"
    baseline = _get_doc("active_baseline")
    drift_events = _compute_drift(baseline, scan_id, findings) if payload.scope != "wide" or outcome["access_status"] != "LEAST_PRIVILEGE_BLOCKED" else []

    now = datetime.now(timezone.utc).isoformat()
    score = _score(findings)
    evidence_uri = _save_evidence(scan_id, {"scan_id": scan_id, "cloud": CLOUD_PROVIDER, "scope": payload.scope, "created_at": now, **outcome, "compliance_score": score, "drift_events": drift_events})
    scan_doc = {
        "doc_type": "scan_record",
        "scan_id": scan_id,
        "cloud": CLOUD_PROVIDER,
        "scope": payload.scope,
        "access_status": outcome["access_status"],
        "checked_resources": outcome["checked_resources"],
        "blocked_calls": outcome["blocked_calls"],
        "compliance_score": score,
        "finding_count": len(findings),
        "drift_count": len(drift_events),
        "findings": findings,
        "evidence_uri": evidence_uri,
        "created_at": now,
    }
    _put_doc(scan_id, scan_doc)
    logger.info(json.dumps({"event": "posture_scan_completed", "scan_id": scan_id, "scope": payload.scope, "score": score}))
    return {"scan": scan_doc, "drift_events": drift_events}


@app.post("/baselines", status_code=201)
def lock_baseline(payload: BaselineRequest) -> Dict[str, Any]:
    target = _get_doc(payload.scan_id) if payload.scan_id else None
    if not target:
        scans = _list_docs("scan_record")
        scans.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        target = scans[0] if scans else None
    if not target:
        raise HTTPException(status_code=404, detail="No scan found to lock as baseline.")
    baseline = {
        "doc_type": "baseline_state",
        "baseline_id": f"bsl-{uuid.uuid4().hex[:8]}",
        "scan_id": target["scan_id"],
        "scope": target["scope"],
        "rule_ids": sorted({f["rule_id"] for f in target.get("findings", [])}),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    _put_doc("active_baseline", baseline)
    return {"baseline": baseline}


@app.get("/scans/{scan_id}/evidence")
def get_scan_evidence(scan_id: str) -> JSONResponse:
    ev = _read_evidence(scan_id)
    if ev is not None:
        return JSONResponse(content=ev)
    doc = _get_doc(scan_id)
    if not doc:
        raise HTTPException(status_code=404, detail=f"Scan '{scan_id}' not found")
    return JSONResponse(content=doc)


@app.get("/posture")
def get_posture() -> Dict[str, Any]:
    scans = _list_docs("scan_record")
    scans.sort(key=lambda x: x.get("created_at", ""), reverse=True)
    drifts = _list_docs("drift_event")
    drifts.sort(key=lambda x: x.get("detected_at", ""), reverse=True)
    latest = scans[0] if scans else None
    findings = latest.get("findings", []) if latest else []
    crit = sum(1 for f in findings if f.get("severity") == "CRITICAL")
    high = sum(1 for f in findings if f.get("severity") == "HIGH")
    med = sum(1 for f in findings if f.get("severity") == "MEDIUM")
    lp_blocks = sum(1 for s in scans if s.get("access_status") == "LEAST_PRIVILEGE_BLOCKED")
    return {
        "cloud": CLOUD_PROVIDER,
        "wide_scan_enabled": ENABLE_WIDE_SCAN,
        "demo_drift_mode": _demo_drift_mode,
        "total_scans": len(scans),
        "active_findings": len(findings),
        "critical_count": crit,
        "high_count": high,
        "medium_count": med,
        "drift_count": len(drifts),
        "least_privilege_blocks": lp_blocks,
        "compliance_score": latest.get("compliance_score", 100) if latest else 100,
        "active_baseline": _get_doc("active_baseline"),
        "latest_scan": latest,
        "scans": scans[:15],
        "findings": findings,
        "drift_events": drifts[:25],
    }


@app.post("/demo/reset")
def reset_ledger() -> Dict[str, Any]:
    global _demo_drift_mode
    _demo_drift_mode = "clean"
    deleted = _delete_all_docs()
    return {"status": "reset_complete", "deleted_items": deleted}