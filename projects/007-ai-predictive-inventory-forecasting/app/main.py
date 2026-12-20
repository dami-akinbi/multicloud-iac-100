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

MINIMAL_UI_HTML = r"""
<!DOCTYPE html>
<html lang="en" data-theme="light">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>AI-Powered Predictive Inventory &amp; Forecasting</title>
  <style>
    :root {
      --bg: #f3f6f6;
      --surface: #ffffff;
      --surface-2: #eff3f3;
      --surface-hover: #f7fafa;
      --sidebar-bg: #ffffff;
      --border: #dfe7e6;
      --border-strong: #c5d2d0;
      --text: #0f172a;
      --text-2: #334155;
      --muted: #64748b;
      --track: #e4eceb;
      --primary: #0f766e;
      --primary-hover: #0d625b;
      --primary-soft: rgba(15, 118, 110, 0.10);
      --hero-1: #0d9488;
      --hero-2: #0f766e;
      --hero-3: #134e4a;
      --success: #059669;
      --success-soft: rgba(16, 185, 129, 0.12);
      --warn: #d97706;
      --warn-soft: rgba(245, 158, 11, 0.14);
      --danger: #dc2626;
      --danger-soft: rgba(239, 68, 68, 0.12);
      --violet: #7c3aed;
      --violet-soft: rgba(124, 58, 237, 0.11);
      --info: #0284c7;
      --info-soft: rgba(2, 132, 199, 0.11);
      --shadow-sm: 0 1px 2px rgba(15, 23, 42, 0.04);
      --shadow-md: 0 8px 24px rgba(15, 23, 42, 0.07);
      --shadow-lg: 0 24px 56px rgba(15, 23, 42, 0.20);
      --code-bg: #0b1315;
      --code-text: #d7e3e2;
      --brief-bg: #f4fbfa;
      --brief-border: #b9e4df;
      --radius: 16px;
      --radius-sm: 10px;
      --sidebar-w: 228px;
      --font: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    }

    html[data-theme="dark"] {
      --bg: #091114;
      --surface: #0f191d;
      --surface-2: #17252a;
      --surface-hover: #132025;
      --sidebar-bg: #0c1518;
      --border: #1e3036;
      --border-strong: #2d464e;
      --text: #f1f5f9;
      --text-2: #cbd5e1;
      --muted: #8fa3aa;
      --track: #1a2a30;
      --primary: #14b8a6;
      --primary-hover: #2dd4bf;
      --primary-soft: rgba(20, 184, 166, 0.16);
      --hero-1: #0f4c4c;
      --hero-2: #0f3e41;
      --hero-3: #0a2a2e;
      --success: #34d399;
      --success-soft: rgba(16, 185, 129, 0.16);
      --warn: #fbbf24;
      --warn-soft: rgba(245, 158, 11, 0.17);
      --danger: #f87171;
      --danger-soft: rgba(239, 68, 68, 0.18);
      --violet: #a78bfa;
      --violet-soft: rgba(167, 139, 250, 0.17);
      --info: #38bdf8;
      --info-soft: rgba(56, 189, 248, 0.16);
      --shadow-sm: 0 1px 2px rgba(0, 0, 0, 0.30);
      --shadow-md: 0 8px 24px rgba(0, 0, 0, 0.36);
      --shadow-lg: 0 24px 60px rgba(0, 0, 0, 0.58);
      --code-bg: #04090b;
      --code-text: #cbd5e1;
      --brief-bg: #0b1f21;
      --brief-border: #174b4d;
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

    /* App Shell */
    .shell { display: flex; min-height: 100vh; }

    /* Left Sidebar (Desktop) */
    .sidebar {
      width: var(--sidebar-w);
      flex-shrink: 0;
      background: var(--sidebar-bg);
      border-right: 1px solid var(--border);
      padding: 18px 14px;
      display: flex;
      flex-direction: column;
      position: sticky;
      top: 0;
      height: 100vh;
      overflow-y: auto;
    }
    .brand {
      display: flex;
      align-items: center;
      gap: 10px;
      padding: 4px 8px 18px;
    }
    .brand-icon {
      width: 33px;
      height: 33px;
      border-radius: 10px;
      background: linear-gradient(135deg, #14b8a6, #0f766e);
      display: flex;
      align-items: center;
      justify-content: center;
      color: #ffffff;
      flex-shrink: 0;
      box-shadow: 0 4px 12px rgba(15, 118, 110, 0.28);
    }
    .brand-name { font-size: 14.5px; font-weight: 750; letter-spacing: -0.015em; line-height: 1.2; }
    .brand-tag { font-size: 11px; color: var(--muted); }

    .side-nav { display: flex; flex-direction: column; gap: 4px; }
    .side-link {
      display: flex;
      align-items: center;
      gap: 10px;
      width: 100%;
      padding: 9px 11px;
      border: none;
      border-radius: 10px;
      background: transparent;
      color: var(--text-2);
      font-family: var(--font);
      font-size: 13px;
      font-weight: 600;
      cursor: pointer;
      text-align: left;
      transition: background 0.15s ease, color 0.15s ease;
    }
    .side-link:hover { background: var(--surface-2); color: var(--text); }
    .side-link.active { background: var(--primary-soft); color: var(--primary); }
    .side-badge {
      margin-left: auto;
      font-size: 11px;
      font-weight: 700;
      padding: 1px 7px;
      border-radius: 999px;
      background: var(--surface-2);
      color: var(--text-2);
    }
    .side-link.active .side-badge { background: rgba(15, 118, 110, 0.16); color: var(--primary); }
    .side-badge.risk { background: var(--danger-soft); color: var(--danger); }

    .side-divider { height: 1px; background: var(--border); margin: 14px 6px; }
    .side-meta-links { display: flex; flex-direction: column; gap: 2px; padding: 0 4px; }
    .side-ext {
      display: flex;
      align-items: center;
      gap: 8px;
      padding: 6px 8px;
      border-radius: 8px;
      color: var(--muted);
      text-decoration: none;
      font-size: 12px;
      font-weight: 500;
    }
    .side-ext:hover { background: var(--surface-2); color: var(--text); }

    .side-promo {
      margin-top: auto;
      border-radius: 14px;
      padding: 14px;
      background: linear-gradient(155deg, var(--hero-1) 0%, var(--hero-2) 55%, var(--hero-3) 100%);
      color: #ffffff;
      box-shadow: 0 8px 20px rgba(15, 118, 110, 0.24);
    }
    .side-promo-icon {
      width: 34px;
      height: 34px;
      border-radius: 10px;
      background: rgba(255, 255, 255, 0.18);
      display: flex;
      align-items: center;
      justify-content: center;
      margin-bottom: 10px;
    }
    .side-promo h4 { margin: 0 0 4px; font-size: 13px; font-weight: 700; }
    .side-promo p { margin: 0 0 11px; font-size: 11.5px; opacity: 0.92; line-height: 1.38; }
    .side-promo-btn {
      width: 100%;
      height: 32px;
      border-radius: 9px;
      border: none;
      background: #ffffff;
      color: #0f766e;
      font-family: var(--font);
      font-size: 12px;
      font-weight: 700;
      cursor: pointer;
    }
    .side-promo-btn:hover { background: #f0fdfa; }

    /* Content */
    .content { flex: 1; min-width: 0; display: flex; flex-direction: column; }

    .topbar {
      background: var(--surface);
      border-bottom: 1px solid var(--border);
      position: sticky;
      top: 0;
      z-index: 40;
    }
    .topbar-inner {
      padding: 12px 24px;
      display: flex;
      align-items: center;
      gap: 14px;
      flex-wrap: wrap;
    }
    .mobile-brand { display: none; align-items: center; gap: 8px; }
    .page-head { min-width: 0; flex: 1; }
    .page-title { margin: 0; font-size: 18px; font-weight: 750; letter-spacing: -0.02em; line-height: 1.2; }
    .page-sub {
      font-size: 12px;
      color: var(--muted);
      margin-top: 2px;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }
    .top-actions { display: flex; align-items: center; gap: 8px; margin-left: auto; flex-wrap: wrap; }
    .cloud-pill {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      height: 32px;
      padding: 0 11px;
      border-radius: 999px;
      border: 1px solid var(--border);
      background: var(--surface-2);
      font-size: 11.5px;
      font-weight: 700;
      color: var(--text-2);
      white-space: nowrap;
    }
    .dot { width: 7px; height: 7px; border-radius: 50%; display: inline-block; flex-shrink: 0; }

    .mobile-tabs { display: none; gap: 4px; padding: 0 16px 10px; overflow-x: auto; }
    .m-tab {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      border: none;
      background: transparent;
      color: var(--text-2);
      font-family: var(--font);
      font-size: 12.5px;
      font-weight: 600;
      padding: 6px 11px;
      border-radius: 8px;
      cursor: pointer;
      white-space: nowrap;
    }
    .m-tab.active { background: var(--primary-soft); color: var(--primary); }

    /* Buttons */
    button, .btn-link {
      font-family: var(--font);
      cursor: pointer;
      transition: background 0.15s ease, border-color 0.15s ease, color 0.15s ease, opacity 0.15s ease;
    }
    .btn {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 6px;
      height: 34px;
      padding: 0 13px;
      border-radius: 10px;
      font-size: 12.5px;
      font-weight: 600;
      border: 1px solid transparent;
      white-space: nowrap;
      text-decoration: none;
    }
    .btn:disabled { opacity: 0.55; cursor: not-allowed; }
    .btn-sm { height: 30px; padding: 0 10px; font-size: 12px; border-radius: 8px; }
    .btn-xs { height: 26px; padding: 0 9px; font-size: 11.5px; border-radius: 7px; }
    .btn-icon { width: 34px; padding: 0; }
    .btn-primary { background: var(--primary); color: #ffffff; }
    .btn-primary:hover:not(:disabled) { background: var(--primary-hover); }
    html[data-theme="dark"] .btn-primary { color: #042f2e; font-weight: 700; }
    .btn-outline { background: var(--surface); border-color: var(--border); color: var(--text); }
    .btn-outline:hover:not(:disabled) { background: var(--surface-2); border-color: var(--border-strong); }
    .btn-approve { background: var(--success-soft); border-color: rgba(16, 185, 129, 0.36); color: var(--success); }
    .btn-approve:hover:not(:disabled) { background: rgba(16, 185, 129, 0.22); }
    .btn-danger-ghost { background: transparent; border-color: var(--border); color: var(--muted); }
    .btn-danger-ghost:hover:not(:disabled) { border-color: rgba(239, 68, 68, 0.42); background: var(--danger-soft); color: var(--danger); }
    .btn-danger { background: var(--danger); color: #ffffff; }
    .btn-danger:hover:not(:disabled) { opacity: 0.9; }

    /* Main Workspace */
    .main { padding: 20px 24px 32px; flex: 1; max-width: 1280px; width: 100%; }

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
      box-shadow: var(--shadow-sm);
      margin-bottom: 16px;
      font-size: 12.5px;
    }
    .toast-info { border-color: rgba(15, 118, 110, 0.35); background: var(--primary-soft); }
    .toast-success { border-color: rgba(16, 185, 129, 0.38); background: var(--success-soft); }
    .toast-warn { border-color: rgba(245, 158, 11, 0.42); background: var(--warn-soft); }
    .toast-error { border-color: rgba(239, 68, 68, 0.45); background: var(--danger-soft); }
    .toast-close { background: transparent; border: none; color: var(--muted); font-size: 16px; padding: 0 4px; line-height: 1; }
    .toast-close:hover { color: var(--text); }

    /* Hero Gradient Card */
    .hero-card {
      border-radius: 18px;
      padding: 18px 20px 14px;
      background: linear-gradient(135deg, var(--hero-1) 0%, var(--hero-2) 52%, var(--hero-3) 100%);
      color: #ffffff;
      box-shadow: 0 10px 28px rgba(15, 118, 110, 0.24);
      margin-bottom: 18px;
      position: relative;
      overflow: hidden;
    }
    .hero-head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      flex-wrap: wrap;
      margin-bottom: 10px;
    }
    .hero-title { margin: 0; font-size: 15px; font-weight: 700; letter-spacing: -0.01em; }
    .hero-sub { font-size: 11.5px; opacity: 0.90; margin-top: 2px; }
    .hero-controls { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
    .hero-select {
      height: 29px;
      padding: 0 9px;
      border-radius: 999px;
      border: 1px solid rgba(255, 255, 255, 0.30);
      background: rgba(255, 255, 255, 0.16);
      color: #ffffff;
      font-family: var(--font);
      font-size: 11.5px;
      font-weight: 600;
      max-width: 210px;
    }
    .hero-select option { background: #0f172a; color: #f8fafc; }
    .seg-toggle {
      display: inline-flex;
      background: rgba(255, 255, 255, 0.17);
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
    .seg-btn.active { background: #ffffff; color: #0f766e; }
    .hero-chart-wrap { position: relative; }
    .chart-svg { width: 100%; height: auto; display: block; }
    .hero-empty {
      position: absolute;
      inset: 0;
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 12px;
    }
    .hero-empty-pill {
      background: rgba(10, 24, 26, 0.42);
      backdrop-filter: blur(6px);
      border: 1px solid rgba(255, 255, 255, 0.28);
      border-radius: 14px;
      padding: 12px 18px;
      text-align: center;
      color: #ffffff;
      max-width: 360px;
    }
    .hero-empty-pill p { margin: 0 0 9px; font-size: 12px; opacity: 0.95; }
    .hero-legend {
      display: flex;
      align-items: center;
      gap: 14px;
      flex-wrap: wrap;
      font-size: 11px;
      opacity: 0.90;
      margin-top: 6px;
      padding-left: 6px;
    }
    .leg-item { display: inline-flex; align-items: center; gap: 5px; }
    .leg-line { width: 16px; height: 2.5px; background: #fff; border-radius: 2px; display: inline-block; }
    .leg-dash { width: 16px; height: 0; border-top: 2.5px dashed #fde68a; display: inline-block; }

    /* Cards & KPI Grid */
    .card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 18px 20px;
      box-shadow: var(--shadow-sm);
    }
    .card-head {
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 10px;
      margin-bottom: 14px;
      flex-wrap: wrap;
    }
    .card-title { margin: 0; font-size: 14px; font-weight: 700; letter-spacing: -0.01em; }
    .card-sub { margin: 2px 0 0; font-size: 12px; color: var(--muted); }

    .kpi-grid {
      display: grid;
      grid-template-columns: repeat(4, minmax(0, 1fr));
      gap: 14px;
      margin-bottom: 18px;
    }
    .kpi-card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 16px;
      box-shadow: var(--shadow-sm);
      display: flex;
      flex-direction: column;
      gap: 9px;
      min-width: 0;
    }
    .kpi-icon {
      width: 38px;
      height: 38px;
      border-radius: 12px;
      display: flex;
      align-items: center;
      justify-content: center;
      flex-shrink: 0;
    }
    .kpi-label { font-size: 12px; font-weight: 600; color: var(--muted); }
    .kpi-bottom { display: flex; align-items: baseline; justify-content: space-between; gap: 6px; flex-wrap: wrap; }
    .kpi-val { font-size: 22px; font-weight: 750; letter-spacing: -0.025em; line-height: 1.1; }
    .kpi-chip { font-size: 11px; font-weight: 700; padding: 2px 8px; border-radius: 999px; white-space: nowrap; }

    .ov-grid { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.08fr); gap: 14px; }

    /* Portfolio Strip */
    .cap-strip {
      display: grid;
      grid-template-columns: repeat(4, minmax(0, 1fr));
      gap: 8px;
      margin-top: 12px;
      padding-top: 12px;
      border-top: 1px solid var(--border);
    }
    .cap-stat { padding: 7px 8px; border-radius: 9px; background: var(--surface-2); text-align: center; }
    .cap-stat-label { font-size: 10.5px; font-weight: 700; color: var(--muted); }
    .cap-stat-val { font-size: 14.5px; font-weight: 750; margin-top: 2px; }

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
      letter-spacing: 0.01em;
    }
    .pill-crit { background: var(--danger-soft); color: var(--danger); }
    .pill-warn { background: var(--warn-soft); color: var(--warn); }
    .pill-over { background: var(--violet-soft); color: var(--violet); }
    .pill-ok { background: var(--success-soft); color: var(--success); }
    .pill-info { background: var(--info-soft); color: var(--info); }
    .pill-neutral { background: var(--surface-2); color: var(--text-2); border: 1px solid var(--border); }

    /* Priority Action List */
    .act-list { display: flex; flex-direction: column; gap: 9px; }
    .act-item {
      border: 1px solid var(--border);
      border-left: 4px solid var(--primary);
      border-radius: 12px;
      padding: 11px 13px;
      background: var(--surface-hover);
      transition: border-color 0.15s ease, background 0.15s ease;
    }
    .act-item.crit { border-left-color: var(--danger); }
    .act-item.warn { border-left-color: var(--warn); }
    .act-item.over { border-left-color: var(--violet); }
    .act-item.ok { border-left-color: var(--success); }
    .act-top { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; margin-bottom: 4px; }
    .act-name { font-size: 12.5px; font-weight: 700; }
    .act-meta { font-size: 11.5px; color: var(--muted); display: flex; gap: 6px; flex-wrap: wrap; align-items: center; margin-bottom: 7px; }
    .runway-track { height: 6px; border-radius: 999px; background: var(--track); position: relative; overflow: visible; margin-bottom: 8px; }
    .runway-fill { height: 100%; border-radius: 999px; }
    .runway-lead-mark { position: absolute; top: -3px; bottom: -3px; width: 2px; background: var(--text); border-radius: 1px; }
    .act-btns { display: flex; gap: 6px; flex-wrap: wrap; }

    /* Empty State */
    .empty-state {
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      text-align: center;
      padding: 28px 16px;
      color: var(--muted);
    }
    .empty-icon {
      width: 44px;
      height: 44px;
      border-radius: 12px;
      background: var(--surface-2);
      color: var(--muted);
      display: flex;
      align-items: center;
      justify-content: center;
      margin-bottom: 10px;
    }
    .empty-state h4 { margin: 0 0 4px; font-size: 13.5px; color: var(--text); }
    .empty-state p { margin: 0 0 12px; font-size: 12px; max-width: 300px; }

    /* Filter Bar */
    .filter-bar { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 14px; }
    .f-input, .f-select {
      height: 33px;
      padding: 0 10px;
      border-radius: 9px;
      border: 1px solid var(--border);
      background: var(--surface);
      color: var(--text);
      font-family: var(--font);
      font-size: 12px;
    }
    .f-input { flex: 1; min-width: 170px; max-width: 280px; }
    .f-input:focus, .f-select:focus { outline: none; border-color: var(--primary); box-shadow: 0 0 0 3px var(--primary-soft); }

    /* Responsive Non-Clipping Reorder Matrix */
    .matrix-card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      overflow: hidden;
      box-shadow: var(--shadow-sm);
      margin-bottom: 14px;
    }
    .matrix-head {
      padding: 11px 16px;
      border-bottom: 1px solid var(--border);
      display: flex;
      align-items: center;
      justify-content: space-between;
      font-size: 12px;
      font-weight: 700;
    }
    .matrix-table { width: 100%; border-collapse: collapse; }
    .matrix-table th {
      text-align: left;
      font-size: 10.5px;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      color: var(--muted);
      padding: 10px 14px;
      border-bottom: 1px solid var(--border);
      background: var(--surface-hover);
      white-space: nowrap;
    }
    .matrix-table td {
      padding: 11px 14px;
      border-bottom: 1px solid var(--border);
      vertical-align: middle;
      font-size: 12.5px;
    }
    .matrix-table tr:last-child td { border-bottom: none; }
    .matrix-table tbody tr { cursor: pointer; transition: background 0.12s ease; }
    .matrix-table tbody tr:hover { background: var(--surface-hover); }
    .matrix-table tbody tr.selected { background: var(--primary-soft); }
    .matrix-table tbody tr.selected td:first-child { box-shadow: inset 3px 0 0 var(--primary); }
    .sku-primary { font-weight: 700; font-size: 12.5px; line-height: 1.3; }
    .sku-secondary { font-size: 11px; color: var(--muted); margin-top: 2px; }
    .cell-actions { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }

    /* Selected SKU Deep-Dive Panel */
    .detail-card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 18px 20px;
      box-shadow: var(--shadow-sm);
    }
    .detail-grid { display: grid; grid-template-columns: minmax(0, 1.15fr) minmax(0, 1fr); gap: 16px; align-items: start; }
    .detail-title { margin: 0 0 6px; font-size: 16px; font-weight: 750; letter-spacing: -0.015em; }
    .detail-pills { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; margin-bottom: 12px; }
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
    .meta-v { font-size: 12.5px; font-weight: 700; margin-top: 2px; }
    .brief-box {
      border: 1px solid var(--brief-border);
      border-left: 4px solid var(--primary);
      background: var(--brief-bg);
      border-radius: 12px;
      padding: 12px 14px;
      font-size: 12.5px;
      line-height: 1.5;
      white-space: pre-wrap;
      margin-bottom: 12px;
    }
    .spark-panel {
      border: 1px solid var(--border);
      background: var(--surface-hover);
      border-radius: 12px;
      padding: 12px 14px;
    }
    .spark-title { font-size: 11.5px; font-weight: 700; color: var(--text-2); margin: 0 0 8px; display: flex; justify-content: space-between; align-items: center; }

    /* Digest Tab */
    .cat-cards {
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(185px, 1fr));
      gap: 12px;
      margin-bottom: 16px;
    }
    .cat-card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 14px 16px;
      cursor: pointer;
      transition: border-color 0.15s ease;
    }
    .cat-card:hover { border-color: var(--primary); }
    .digest-grid { display: grid; grid-template-columns: minmax(0, 1.05fr) minmax(0, 1fr); gap: 14px; }
    pre {
      background: var(--code-bg);
      color: var(--code-text);
      padding: 12px;
      border-radius: 10px;
      overflow-x: auto;
      font-family: var(--mono);
      font-size: 11.5px;
      line-height: 1.48;
      margin: 8px 0 0;
    }
    details summary { cursor: pointer; font-size: 12px; font-weight: 600; color: var(--primary); margin-top: 8px; }

    /* Footer */
    .footer {
      padding: 14px 24px 24px;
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
      border-radius: 10px;
      padding: 9px 11px;
      font-size: 12px;
      box-shadow: 0 10px 28px rgba(0, 0, 0, 0.35);
      max-width: 265px;
      opacity: 0;
      transform: translateY(4px);
      transition: opacity 0.1s ease, transform 0.1s ease;
    }
    .tooltip.visible { opacity: 1; transform: translateY(0); }
    .tooltip-title { font-weight: 700; margin-bottom: 3px; }
    .tooltip-row { display: flex; justify-content: space-between; gap: 14px; font-size: 11.5px; color: #cbd5e1; }
    .tooltip-row strong { color: #ffffff; }

    /* Modals */
    .modal-backdrop {
      position: fixed;
      inset: 0;
      z-index: 100;
      background: rgba(9, 17, 20, 0.56);
      backdrop-filter: blur(3px);
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 14px;
    }
    .modal {
      width: 100%;
      max-width: 580px;
      max-height: 92vh;
      overflow-y: auto;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 16px;
      box-shadow: var(--shadow-lg);
    }
    .modal-sm { max-width: 400px; }
    .modal-head {
      padding: 15px 20px;
      border-bottom: 1px solid var(--border);
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
    }
    .modal-head h3 { margin: 0; font-size: 15px; }
    .modal-body { padding: 16px 20px; }
    .modal-foot {
      padding: 13px 20px;
      border-top: 1px solid var(--border);
      background: var(--surface-hover);
      display: flex;
      justify-content: flex-end;
      gap: 8px;
    }
    .preset-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 7px; margin-bottom: 14px; }
    .preset-chip {
      text-align: left;
      border: 1px solid var(--border);
      background: var(--surface-hover);
      color: var(--text);
      padding: 8px 10px;
      border-radius: 10px;
      font-size: 11.5px;
      font-weight: 600;
      cursor: pointer;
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
    .field-3 { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 9px; }
    .field-sales { display: grid; grid-template-columns: 1.8fr 1fr; gap: 9px; }
    .field-hint { font-size: 11px; color: var(--muted); margin-top: 4px; }
    .form-error {
      padding: 8px 11px;
      border-radius: 9px;
      background: var(--danger-soft);
      border: 1px solid rgba(239, 68, 68, 0.40);
      color: var(--danger);
      font-size: 12px;
      margin-bottom: 10px;
    }
    .modal-note {
      padding: 9px 12px;
      border-radius: 10px;
      background: var(--surface-2);
      border: 1px solid var(--border);
      font-size: 11.5px;
      color: var(--text-2);
    }

    /* Responsive Breakpoints (tuned for side-by-side ~680px windows) */
    @media (max-width: 980px) {
      .sidebar { display: none; }
      .mobile-brand { display: flex; }
      .mobile-tabs { display: flex; }
      .topbar-inner { padding: 11px 16px 8px; }
      .page-head { order: 3; width: 100%; margin-top: 2px; }
      .page-title { font-size: 16px; }
      .main { padding: 14px 16px 26px; }
      .ov-grid, .detail-grid, .digest-grid { grid-template-columns: 1fr; }
      .footer { padding: 12px 16px 22px; }
    }

    /* Table -> Stacked Labeled Card layout below 860px (zero clipping!) */
    @media (max-width: 860px) {
      .matrix-table thead { display: none; }
      .matrix-table, .matrix-table tbody, .matrix-table tr, .matrix-table td { display: block; width: 100%; }
      .matrix-table tbody tr {
        padding: 12px 14px;
        border-bottom: 1px solid var(--border);
        display: grid;
        grid-template-columns: 1fr 1fr;
        gap: 8px 12px;
      }
      .matrix-table tbody tr:last-child { border-bottom: none; }
      .matrix-table tbody tr.selected td:first-child { box-shadow: none; }
      .matrix-table tbody tr.selected { box-shadow: inset 3px 0 0 var(--primary); }
      .matrix-table td { padding: 0; border: none; font-size: 12px; }
      .matrix-table td[data-span="2"] { grid-column: 1 / -1; }
      .matrix-table td[data-label]::before {
        content: attr(data-label);
        display: block;
        font-size: 10px;
        font-weight: 700;
        text-transform: uppercase;
        letter-spacing: 0.04em;
        color: var(--muted);
        margin-bottom: 2px;
      }
    }

    @media (max-width: 720px) {
      .kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
      .meta-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    }
    @media (max-width: 540px) {
      .field-3, .field-sales, .preset-grid { grid-template-columns: 1fr; }
      .cap-strip { grid-template-columns: repeat(2, minmax(0, 1fr)); }
      .meta-grid { grid-template-columns: 1fr; }
      .cloud-pill { max-width: 92px; overflow: hidden; text-overflow: ellipsis; }
    }
  </style>
</head>
<body>
  <div class="shell">
    <!-- Desktop Left Sidebar -->
    <aside class="sidebar" aria-label="Primary navigation">
      <div class="brand">
        <div class="brand-icon" aria-hidden="true">
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
            <path d="M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z"/>
            <path d="m3.3 7 8.7 5 8.7-5M12 22V12"/>
          </svg>
        </div>
        <div>
          <div class="brand-name">StockPulse AI</div>
          <div class="brand-tag">Project 007</div>
        </div>
      </div>

      <nav class="side-nav">
        <button type="button" class="side-link active" data-tab="overview">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect width="7" height="9" x="3" y="3" rx="1"/><rect width="7" height="5" x="14" y="3" rx="1"/><rect width="7" height="9" x="14" y="12" rx="1"/><rect width="7" height="5" x="3" y="16" rx="1"/></svg>
          Overview
        </button>
        <button type="button" class="side-link" data-tab="matrix">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect width="18" height="18" x="3" y="3" rx="2"/><path d="M3 9h18M3 15h18M9 9v12"/></svg>
          Reorder Matrix
          <span class="side-badge" id="side-total">0</span>
        </button>
        <button type="button" class="side-link" data-tab="digest">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><path d="M8 13h8M8 17h5"/></svg>
          Procurement Digest
          <span class="side-badge risk hidden" id="side-risk">0</span>
        </button>
      </nav>

      <div class="side-divider"></div>

      <div class="side-meta-links">
        <a class="side-ext" href="/docs" target="_blank" rel="noopener">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg>
          Swagger API Docs
        </a>
        <a class="side-ext" href="/health" target="_blank" rel="noopener">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 12h-4l-3 9L9 3l-3 9H2"/></svg>
          Health JSON
        </a>
        <a class="side-ext" href="/inventory" target="_blank" rel="noopener">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="16 18 22 12 16 6"/><polyline points="8 6 2 12 8 18"/></svg>
          Inventory JSON
        </a>
      </div>

      <div class="side-promo">
        <div class="side-promo-icon" aria-hidden="true">
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 3v18h18"/><path d="m19 9-5 5-4-4-3 3"/></svg>
        </div>
        <h4>Quick Scenario Demo</h4>
        <p>Forecast GPU stockouts, cold-chain sensors, overstock docks, or optimal SSD stock in one click.</p>
        <button type="button" class="side-promo-btn" id="side-new-btn">+ Analyze SKU</button>
      </div>
    </aside>

    <!-- Main Column -->
    <div class="content">
      <header class="topbar">
        <div class="topbar-inner">
          <div class="mobile-brand">
            <div class="brand-icon" style="width:28px;height:28px;border-radius:8px;" aria-hidden="true">
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
                <path d="M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z"/>
                <path d="m3.3 7 8.7 5 8.7-5M12 22V12"/>
              </svg>
            </div>
            <span class="brand-name" style="font-size:14px;">StockPulse AI</span>
          </div>

          <div class="page-head">
            <h1 class="page-title" id="page-title">Overview</h1>
            <div class="page-sub" id="backend-desc">AI-Powered Predictive Inventory &amp; Forecasting</div>
          </div>

          <div class="top-actions">
            <span class="cloud-pill" id="cloud-pill" title="Detecting runtime backend">
              <span class="dot" id="cloud-dot" style="background:#10b981;"></span>
              <span id="cloud-label">LOADING</span>
            </span>
            <button type="button" class="btn btn-icon btn-outline" id="theme-toggle" title="Toggle light/dark theme" aria-label="Toggle light/dark theme">
              <svg id="icon-sun" class="hidden" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l1.41 1.41"/></svg>
              <svg id="icon-moon" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/></svg>
            </button>
            <button type="button" class="btn btn-sm btn-danger-ghost" id="open-reset-btn">Reset</button>
            <button type="button" class="btn btn-primary" id="open-new-btn">
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round"><path d="M12 5v14M5 12h14"/></svg>
              Analyze SKU
            </button>
          </div>
        </div>

        <nav class="mobile-tabs" aria-label="Mobile navigation">
          <button type="button" class="m-tab active" data-tab="overview">Overview</button>
          <button type="button" class="m-tab" data-tab="matrix">Matrix (<span id="m-total">0</span>)</button>
          <button type="button" class="m-tab" data-tab="digest">Digest (<span id="m-risk">0</span>)</button>
        </nav>
      </header>

      <main class="main">
        <div id="toast" class="toast toast-info hidden" role="status">
          <span id="toast-text"></span>
          <button type="button" class="toast-close" id="toast-close" aria-label="Dismiss">&times;</button>
        </div>

        <!-- OVERVIEW TAB -->
        <section id="tab-overview">
          <div class="hero-card">
            <div class="hero-head">
              <div>
                <h2 class="hero-title" id="hero-title">Demand Velocity &amp; Forecast Curve</h2>
                <div class="hero-sub" id="hero-sub">Historical daily unit sales vs. seasonality-adjusted forecast</div>
              </div>
              <div class="hero-controls">
                <select class="hero-select hidden" id="hero-sku-select" aria-label="Select SKU to plot"></select>
                <div class="seg-toggle" role="group" aria-label="Hero chart view">
                  <button type="button" class="seg-btn active" data-mode="curve">Demand Curve</button>
                  <button type="button" class="seg-btn" data-mode="runway">Runway vs Lead</button>
                </div>
              </div>
            </div>
            <div class="hero-chart-wrap">
              <svg class="chart-svg" id="hero-svg" viewBox="0 0 760 212" role="img" aria-label="Demand forecast and inventory runway chart"></svg>
              <div class="hero-empty hidden" id="hero-empty">
                <div class="hero-empty-pill">
                  <p>No SKUs analyzed yet. Run a supply-chain forecast to plot demand velocity and stockout runway.</p>
                  <div style="display:flex;gap:8px;justify-content:center;flex-wrap:wrap;">
                    <button type="button" class="btn btn-sm" style="background:#fff;color:#0f766e;" id="hero-new-btn">+ Analyze SKU</button>
                    <button type="button" class="btn btn-sm" style="background:rgba(255,255,255,0.2);color:#fff;border-color:rgba(255,255,255,0.35);" id="hero-sample-btn">Try GPU Stockout</button>
                  </div>
                </div>
              </div>
            </div>
            <div class="hero-legend" id="hero-legend"></div>
          </div>

          <div class="kpi-grid">
            <div class="kpi-card">
              <div class="kpi-icon" style="background:var(--primary-soft);color:var(--primary);">
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z"/><path d="m3.3 7 8.7 5 8.7-5M12 22V12"/></svg>
              </div>
              <div class="kpi-label">Monitored SKUs</div>
              <div class="kpi-bottom">
                <div class="kpi-val tabular" id="kpi-skus">0</div>
                <span class="kpi-chip" style="background:var(--primary-soft);color:var(--primary);" id="kpi-skus-chip">Empty</span>
              </div>
            </div>

            <div class="kpi-card">
              <div class="kpi-icon" style="background:var(--danger-soft);color:var(--danger);">
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"/><path d="M12 9v4M12 17h.01"/></svg>
              </div>
              <div class="kpi-label">Stockout Risk SKUs</div>
              <div class="kpi-bottom">
                <div class="kpi-val tabular" id="kpi-risk">0</div>
                <span class="kpi-chip" style="background:var(--danger-soft);color:var(--danger);" id="kpi-risk-chip">0% at risk</span>
              </div>
            </div>

            <div class="kpi-card">
              <div class="kpi-icon" style="background:var(--warn-soft);color:var(--warn);">
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="8" cy="21" r="1"/><circle cx="19" cy="21" r="1"/><path d="M2.05 2.05h2l2.66 12.42a2 2 0 0 0 2 1.58h9.78a2 2 0 0 0 1.95-1.57l1.65-7.43H5.12"/></svg>
              </div>
              <div class="kpi-label">Recommended Reorder</div>
              <div class="kpi-bottom">
                <div class="kpi-val tabular" id="kpi-units">0 units</div>
                <span class="kpi-chip" style="background:var(--warn-soft);color:var(--warn);" id="kpi-units-chip">0 POs</span>
              </div>
            </div>

            <div class="kpi-card">
              <div class="kpi-icon" style="background:var(--success-soft);color:var(--success);">
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="12" x2="12" y1="2" y2="22"/><path d="M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"/></svg>
              </div>
              <div class="kpi-label">Est. PO Capital</div>
              <div class="kpi-bottom">
                <div class="kpi-val tabular" id="kpi-spend">$0.00</div>
                <span class="kpi-chip" style="background:var(--success-soft);color:var(--success);" id="kpi-cloud-chip">Idle</span>
              </div>
            </div>
          </div>

          <div class="ov-grid">
            <div class="card">
              <div class="card-head">
                <div>
                  <h2 class="card-title">Stockout Risk Breakdown</h2>
                  <p class="card-sub">Click any risk bar to filter the Reorder Matrix</p>
                </div>
              </div>
              <svg class="chart-svg" id="risk-svg" viewBox="0 0 460 198" role="img" aria-label="SKU count by stockout risk status"></svg>
              <div class="cap-strip" id="cap-strip"></div>
            </div>

            <div class="card">
              <div class="card-head">
                <div>
                  <h2 class="card-title">Priority Action Queue</h2>
                  <p class="card-sub">Days of supply vs. supplier lead-time threshold</p>
                </div>
                <button type="button" class="btn btn-sm btn-outline" id="goto-matrix-btn">Open Matrix &rarr;</button>
              </div>
              <div id="priority-container"></div>
            </div>
          </div>
        </section>

        <!-- REORDER MATRIX TAB -->
        <section id="tab-matrix" class="hidden">
          <div class="filter-bar">
            <input type="text" class="f-input" id="f-search" placeholder="Search SKU, product, category... (Ctrl+K)" />
            <select class="f-select" id="f-risk" aria-label="Filter by stockout risk">
              <option value="">All risk statuses</option>
              <option value="CRITICAL_STOCKOUT">CRITICAL_STOCKOUT</option>
              <option value="REORDER_SOON">REORDER_SOON</option>
              <option value="OVERSTOCK_CAPITAL_RISK">OVERSTOCK_CAPITAL_RISK</option>
              <option value="OPTIMAL">OPTIMAL</option>
            </select>
            <select class="f-select" id="f-po" aria-label="Filter by PO status">
              <option value="">All PO statuses</option>
              <option value="REORDER_ALERTED">REORDER_ALERTED</option>
              <option value="NO_PO_NEEDED">NO_PO_NEEDED</option>
              <option value="PO_APPROVED">PO_APPROVED</option>
            </select>
            <select class="f-select" id="f-cat" aria-label="Filter by category">
              <option value="">All categories</option>
            </select>
            <button type="button" class="btn btn-sm btn-outline hidden" id="f-clear">Clear</button>
            <button type="button" class="btn btn-sm btn-outline" id="export-csv-btn">Export CSV</button>
          </div>

          <div class="matrix-card">
            <div class="matrix-head">
              <span id="matrix-count-label">0 SKUs</span>
              <span class="muted" style="font-size:11px;font-weight:500;">Keys: j / k to step</span>
            </div>
            <div id="matrix-wrap"></div>
          </div>

          <div class="detail-card" id="matrix-detail"></div>
        </section>

        <!-- PROCUREMENT DIGEST TAB -->
        <section id="tab-digest" class="hidden">
          <div class="cat-cards" id="digest-cat-cards"></div>

          <div class="digest-grid">
            <div class="card">
              <div class="card-head">
                <div>
                  <h2 class="card-title">Pending Purchase Orders</h2>
                  <p class="card-sub">SKUs requiring replenishment before stockout</p>
                </div>
              </div>
              <div id="pending-pos-feed"></div>
            </div>

            <div class="card">
              <div class="card-head">
                <div>
                  <h2 class="card-title">Procurement &amp; Stockout Digest</h2>
                  <p class="card-sub">Calls <code class="mono">POST /reports/procurement-digest</code></p>
                </div>
                <button type="button" class="btn btn-sm btn-primary" id="digest-btn">Dispatch Digest</button>
              </div>
              <div id="digest-content"></div>
            </div>
          </div>
        </section>
      </main>

      <footer class="footer">
        <span>Project 007 &bull; <code class="mono">multicloud-iac-100</code></span>
        <span><a href="/docs" target="_blank" rel="noopener">Swagger API Docs</a> &bull; <a href="/health" target="_blank" rel="noopener">Health JSON</a> &bull; <a href="/inventory" target="_blank" rel="noopener">Inventory JSON</a></span>
      </footer>
    </div>
  </div>

  <!-- ANALYZE SKU MODAL -->
  <div class="modal-backdrop hidden" id="new-modal" role="dialog" aria-modal="true" aria-labelledby="new-modal-title">
    <div class="modal">
      <div class="modal-head">
        <h3 id="new-modal-title">Run SKU Demand Forecast</h3>
        <button type="button" class="toast-close" id="close-new-btn" aria-label="Close modal">&times;</button>
      </div>
      <form id="sku-form" novalidate>
        <div class="modal-body">
          <div style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:0.04em;color:var(--muted);margin-bottom:6px;">1-Click Supply-Chain Scenarios</div>
          <div class="preset-grid">
            <button type="button" class="preset-chip" data-preset="crit">1. CRITICAL Stockout<span>GPU Server Blade &bull; 18 on hand</span></button>
            <button type="button" class="preset-chip" data-preset="warn">2. REORDER Soon<span>Cold-Chain Sensor &bull; 145 on hand</span></button>
            <button type="button" class="preset-chip" data-preset="over">3. OVERSTOCK Risk<span>Legacy USB-C Dock &bull; 920 on hand</span></button>
            <button type="button" class="preset-chip" data-preset="opt">4. OPTIMAL Stock<span>Enterprise NVMe SSD &bull; 310 on hand</span></button>
          </div>

          <div id="form-error" class="form-error hidden" role="alert"></div>

          <div class="field-3">
            <div class="field">
              <label for="in-sku">SKU Code</label>
              <input id="in-sku" type="text" maxlength="60" value="SKU-GPU-900" />
            </div>
            <div class="field">
              <label for="in-name">Product Name</label>
              <input id="in-name" type="text" maxlength="140" value="AI Inference GPU Server Blade" />
            </div>
            <div class="field">
              <label for="in-cat">Category</label>
              <input id="in-cat" type="text" maxlength="80" value="Compute-Hardware" />
            </div>
          </div>

          <div class="field-3">
            <div class="field">
              <label for="in-stock">On-Hand Stock</label>
              <input id="in-stock" type="number" min="0" step="1" value="18" />
            </div>
            <div class="field">
              <label for="in-lead">Lead Time (Days)</label>
              <input id="in-lead" type="number" min="1" max="90" step="1" value="5" />
            </div>
            <div class="field">
              <label for="in-cost">Unit Cost (USD)</label>
              <input id="in-cost" type="number" min="0.01" step="0.01" value="1250.00" />
            </div>
          </div>

          <div class="field-sales">
            <div class="field">
              <label for="in-sales">Daily Sales History (Comma-Separated)</label>
              <input id="in-sales" type="text" value="6, 7, 8, 9, 11, 13, 15" />
              <div class="field-hint" id="sales-preview">7 days parsed &bull; avg 9.9 units/day</div>
            </div>
            <div class="field">
              <label for="in-season">Seasonality Multiplier</label>
              <input id="in-season" type="number" min="0.15" max="5.0" step="0.05" value="1.15" />
              <div class="field-hint">1.0 = Normal &bull; 1.3 = Peak</div>
            </div>
          </div>

          <div class="modal-note">
            Computes weighted moving-average velocity, 7d/30d demand, days of supply, safety stock, and PO sizing via <code class="mono">POST /forecasts/analyze</code>.
          </div>
        </div>
        <div class="modal-foot">
          <button type="button" class="btn btn-outline" id="cancel-new-btn">Cancel</button>
          <button type="submit" class="btn btn-primary" id="submit-sku-btn">Run Forecast &amp; Reorder Optimizer</button>
        </div>
      </form>
    </div>
  </div>

  <!-- RESET CONFIRM MODAL -->
  <div class="modal-backdrop hidden" id="reset-modal" role="dialog" aria-modal="true" aria-labelledby="reset-modal-title">
    <div class="modal modal-sm">
      <div class="modal-head">
        <h3 id="reset-modal-title">Reset Inventory Ledger?</h3>
        <button type="button" class="toast-close" id="close-reset-btn" aria-label="Close modal">&times;</button>
      </div>
      <div class="modal-body">
        <p style="margin:0;font-size:13px;color:var(--text-2);">This calls <code class="mono">POST /demo/reset</code> and clears all monitored SKU forecasts from the active backend store.</p>
      </div>
      <div class="modal-foot">
        <button type="button" class="btn btn-outline" id="cancel-reset-btn">Cancel</button>
        <button type="button" class="btn btn-danger" id="confirm-reset-btn">Clear Ledger</button>
      </div>
    </div>
  </div>

  <div class="tooltip" id="tooltip"></div>

  <script>
    (function () {
      const RISK_META = [
        { key: "CRITICAL_STOCKOUT", l1: "Critical", l2: "Stockout", short: "CRITICAL", color: "#ef4444", pill: "pill-crit", cls: "crit" },
        { key: "REORDER_SOON", l1: "Reorder", l2: "Soon", short: "REORDER", color: "#f59e0b", pill: "pill-warn", cls: "warn" },
        { key: "OVERSTOCK_CAPITAL_RISK", l1: "Overstock", l2: "Risk", short: "OVERSTOCK", color: "#8b5cf6", pill: "pill-over", cls: "over" },
        { key: "OPTIMAL", l1: "Optimal", l2: "Stock", short: "OPTIMAL", color: "#10b981", pill: "pill-ok", cls: "ok" }
      ];
      const RISK_MAP = {};
      RISK_META.forEach((m) => { RISK_MAP[m.key] = m; });

      const PRESETS = {
        crit: { sku: "SKU-GPU-900", name: "AI Inference GPU Server Blade", cat: "Compute-Hardware", stock: 18, lead: 5, cost: 1250.00, sales: "6, 7, 8, 9, 11, 13, 15", season: 1.15 },
        warn: { sku: "SKU-IOT-410", name: "Smart Cold-Chain Telemetry Sensor", cat: "IoT-Logistics", stock: 145, lead: 7, cost: 45.00, sales: "11, 12, 13, 14, 15, 16, 17", season: 1.20 },
        over: { sku: "SKU-DOCK-102", name: "Legacy USB-C Desk Dock", cat: "Peripherals", stock: 920, lead: 4, cost: 38.00, sales: "14, 12, 11, 9, 8, 7, 6", season: 0.90 },
        opt:  { sku: "SKU-NVME-4TB", name: "Enterprise NVMe SSD 4TB", cat: "Storage-Media", stock: 310, lead: 5, cost: 210.00, sales: "10, 11, 10, 11, 10, 11, 11", season: 1.00 }
      };

      const state = {
        tab: "overview",
        heroMode: "curve",
        heroSku: null,
        selectedSku: null,
        health: null,
        inventory: { total_skus: 0, at_risk_count: 0, recommended_po_units: 0, recommended_po_spend_usd: 0, skus: [] },
        lastDigest: null,
        filters: { search: "", risk: "", po: "", cat: "" }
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

      function rMeta(risk) {
        return RISK_MAP[risk] || RISK_META[3];
      }

      function poPill(status) {
        return status === "PO_APPROVED" ? "pill-ok" : status === "REORDER_ALERTED" ? "pill-info" : "pill-neutral";
      }

      function fmtUsd(v) {
        return "$" + Number(v || 0).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
      }

      function fmtNum(v) {
        return Number(v || 0).toLocaleString("en-US");
      }

      function fmtDateTime(iso) {
        if (!iso) return "-";
        const d = new Date(iso);
        if (isNaN(d.getTime())) return String(iso);
        return d.toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
      }

      /* Clean integer Y-axis ticks */
      function intAxis(maxVal, targetTicks) {
        const m = Math.max(0, Number(maxVal || 0));
        const want = targetTicks || 4;
        if (m <= 4) return { max: 4, ticks: [0, 1, 2, 3, 4] };
        const raw = m / want;
        const mag = Math.pow(10, Math.floor(Math.log10(raw)));
        const norm = raw / mag;
        let step;
        if (norm <= 1) step = 1 * mag;
        else if (norm <= 2) step = 2 * mag;
        else if (norm <= 5) step = 5 * mag;
        else step = 10 * mag;
        step = Math.max(1, Math.round(step));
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
          const dx = (p1.x - p0.x) * 0.40;
          d += " C" + (p0.x + dx).toFixed(1) + "," + p0.y.toFixed(1) + " " + (p1.x - dx).toFixed(1) + "," + p1.y.toFixed(1) + " " + p1.x.toFixed(1) + "," + p1.y.toFixed(1);
        }
        return d;
      }

      /* Theme */
      function applyTheme(t) {
        const next = t === "dark" ? "dark" : "light";
        document.documentElement.setAttribute("data-theme", next);
        try { localStorage.setItem("stockpulse_theme", next); } catch {}
        $("icon-sun").classList.toggle("hidden", next !== "dark");
        $("icon-moon").classList.toggle("hidden", next === "dark");
      }

      /* Toast */
      let toastTimer = null;
      function showToast(msg, kind) {
        const el = $("toast");
        el.className = "toast toast-" + (kind || "info");
        $("toast-text").textContent = msg;
        if (toastTimer) clearTimeout(toastTimer);
        if (kind !== "error") {
          toastTimer = setTimeout(() => el.classList.add("hidden"), 6200);
        }
      }

      /* Tooltip */
      const tip = $("tooltip");
      function showTooltip(evt, html) {
        tip.innerHTML = html;
        tip.classList.add("visible");
        moveTooltip(evt);
      }
      function moveTooltip(evt) {
        const pad = 14;
        const w = tip.offsetWidth || 220;
        const h = tip.offsetHeight || 80;
        let x = evt.clientX + pad;
        let y = evt.clientY - h / 2;
        if (x + w > window.innerWidth - 10) x = evt.clientX - w - pad;
        if (y < 10) y = 10;
        if (y + h > window.innerHeight - 10) y = window.innerHeight - h - 10;
        tip.style.left = x + "px";
        tip.style.top = y + "px";
      }
      function hideTooltip() { tip.classList.remove("visible"); }

      /* Navigation */
      function setTab(tab) {
        state.tab = tab;
        const titles = { overview: "Overview", matrix: "Reorder Matrix", digest: "Procurement Digest" };
        $("page-title").textContent = titles[tab] || "Overview";
        document.querySelectorAll(".side-link, .m-tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
        $("tab-overview").classList.toggle("hidden", tab !== "overview");
        $("tab-matrix").classList.toggle("hidden", tab !== "matrix");
        $("tab-digest").classList.toggle("hidden", tab !== "digest");
      }

      /* Data Helpers */
      function allSkus() { return Array.isArray(state.inventory.skus) ? state.inventory.skus : []; }

      function filteredSkus() {
        const f = state.filters;
        const q = f.search.trim().toLowerCase();
        return allSkus().filter((s) => {
          if (f.risk && s.stockout_risk !== f.risk) return false;
          if (f.po && s.po_status !== f.po) return false;
          if (f.cat && s.category !== f.cat) return false;
          if (q) {
            const hay = [s.sku_code, s.product_name, s.category, s.stockout_risk, s.po_status].join(" ").toLowerCase();
            if (!hay.includes(q)) return false;
          }
          return true;
        });
      }

      function hasFilters() {
        const f = state.filters;
        return Boolean(f.search.trim() || f.risk || f.po || f.cat);
      }

      function syncDropdowns() {
        const skus = allSkus();
        const cats = Array.from(new Set(skus.map((s) => s.category).filter(Boolean))).sort();
        if (state.filters.cat && !cats.includes(state.filters.cat)) state.filters.cat = "";
        $("f-cat").innerHTML = '<option value="">All categories</option>' + cats.map((c) =>
          '<option value="' + esc(c) + '"' + (c === state.filters.cat ? ' selected' : '') + '>' + esc(c) + '</option>'
        ).join("");

        const heroSel = $("hero-sku-select");
        if (skus.length === 0 || state.heroMode !== "curve") {
          heroSel.classList.add("hidden");
        } else {
          heroSel.classList.remove("hidden");
          if (!state.heroSku || !skus.some((s) => s.sku_code === state.heroSku)) {
            state.heroSku = skus[0].sku_code;
          }
          heroSel.innerHTML = skus.map((s) =>
            '<option value="' + esc(s.sku_code) + '"' + (s.sku_code === state.heroSku ? ' selected' : '') + '>' + esc(s.sku_code) + ' — ' + esc(s.product_name.slice(0, 22)) + '</option>'
          ).join("");
        }
      }

      /* KPIs */
      function renderKPIs() {
        const inv = state.inventory;
        const skus = allSkus();
        const total = Number(inv.total_skus || 0);
        const risk = Number(inv.at_risk_count || 0);
        const units = Number(inv.recommended_po_units || 0);
        const spend = Number(inv.recommended_po_spend_usd || 0);
        const poNeedCount = skus.filter((s) => Number(s.recommended_order_qty || 0) > 0 && s.po_status !== "PO_APPROVED").length;

        $("side-total").textContent = String(total);
        $("m-total").textContent = String(total);
        $("m-risk").textContent = String(risk);
        $("side-risk").textContent = String(risk);
        $("side-risk").classList.toggle("hidden", risk === 0);

        $("kpi-skus").textContent = fmtNum(total);
        $("kpi-skus-chip").textContent = total === 0 ? "Empty" : "Monitored";

        $("kpi-risk").textContent = fmtNum(risk);
        const rPct = total > 0 ? Math.round((risk / total) * 100) : 0;
        $("kpi-risk-chip").textContent = rPct + "% at risk";

        $("kpi-units").textContent = fmtNum(units) + " units";
        $("kpi-units-chip").textContent = poNeedCount + (poNeedCount === 1 ? " pending PO" : " pending POs");

        $("kpi-spend").textContent = fmtUsd(spend);
        const cloud = (state.health && state.health.cloud ? state.health.cloud : inv.cloud || "local").toUpperCase();
        $("kpi-cloud-chip").textContent = total > 0 ? cloud + " live" : "Idle";
      }

      /* Hero Chart (Demand Curve vs Runway vs Lead) */
      function renderHeroChart() {
        syncDropdowns();
        const svg = $("hero-svg");
        const legend = $("hero-legend");
        const skus = allSkus();
        const W = 760, H = 212;

        if (skus.length === 0) {
          $("hero-title").textContent = "Demand Velocity & Forecast Curve";
          $("hero-sub").textContent = "Historical daily unit sales vs. seasonality-adjusted forecast";
          const pad = { t: 18, r: 22, b: 30, l: 44 };
          const plotH = H - pad.t - pad.b;
          let out = "";
          [0, 1, 2, 3, 4].forEach((tv) => {
            const y = pad.t + plotH - (tv / 4) * plotH;
            out += '<line x1="' + pad.l + '" y1="' + y.toFixed(1) + '" x2="' + (W - pad.r) + '" y2="' + y.toFixed(1) + '" stroke="rgba(255,255,255,0.20)" stroke-dasharray="3 4"/>';
            out += '<text x="' + (pad.l - 8) + '" y="' + (y + 3.5).toFixed(1) + '" text-anchor="end" fill="rgba(255,255,255,0.82)" font-size="10.5">' + tv + '</text>';
          });
          svg.innerHTML = out;
          legend.innerHTML = "";
          $("hero-empty").classList.remove("hidden");
          return;
        }
        $("hero-empty").classList.add("hidden");

        if (state.heroMode === "runway") {
          $("hero-title").textContent = "Days of Supply vs. Supplier Lead Time";
          $("hero-sub").textContent = "Visualizing runway against replenishment lead-time markers (capped at 90d axis scale)";
          const rows = skus.slice(0, 6);
          const pad = { t: 14, r: 92, b: 26, l: 108 };
          const plotW = W - pad.l - pad.r;
          const plotH = H - pad.t - pad.b;
          const scaleMax = Math.max(20, ...rows.map((s) => Math.max(Number(s.lead_time_days || 0), Math.min(Number(s.days_of_supply || 0), 90))));
          const axis = intAxis(scaleMax, 4);
          const xScale = (v) => pad.l + (Math.min(v, axis.max) / axis.max) * plotW;

          let out = "";
          axis.ticks.forEach((tv) => {
            const x = xScale(tv);
            out += '<line x1="' + x.toFixed(1) + '" y1="' + pad.t + '" x2="' + x.toFixed(1) + '" y2="' + (H - pad.b) + '" stroke="rgba(255,255,255,0.18)" stroke-dasharray="3 4"/>';
            out += '<text x="' + x.toFixed(1) + '" y="' + (H - 9) + '" text-anchor="middle" fill="rgba(255,255,255,0.85)" font-size="10.5">' + tv + 'd</text>';
          });

          const slotH = plotH / rows.length;
          const barH = Math.min(20, Math.max(11, slotH * 0.56));
          rows.forEach((s, i) => {
            const yMid = pad.t + i * slotH + slotH / 2;
            const y = yMid - barH / 2;
            const dos = Number(s.days_of_supply || 0);
            const lead = Number(s.lead_time_days || 1);
            const bw = Math.max(6, xScale(dos) - pad.l);
            const leadX = xScale(lead);
            const fill = s.stockout_risk === "CRITICAL_STOCKOUT" ? "#fca5a5"
              : s.stockout_risk === "REORDER_SOON" ? "#fde68a"
              : s.stockout_risk === "OVERSTOCK_CAPITAL_RISK" ? "#ddd6fe" : "#a7f3d0";
            const label = s.sku_code.length > 13 ? s.sku_code.slice(0, 12) : s.sku_code;

            out += '<text x="' + (pad.l - 10) + '" y="' + (yMid + 3.5).toFixed(1) + '" text-anchor="end" fill="#ffffff" font-size="11" font-weight="600">' + esc(label) + '</text>';
            out += '<rect x="' + pad.l + '" y="' + y.toFixed(1) + '" width="' + plotW + '" height="' + barH.toFixed(1) + '" rx="5" fill="rgba(255,255,255,0.14)"/>';
            out += '<rect class="run-hit" data-sku="' + esc(s.sku_code) + '" x="' + pad.l + '" y="' + y.toFixed(1) + '" width="' + bw.toFixed(1) + '" height="' + barH.toFixed(1) + '" rx="5" fill="' + fill + '" style="cursor:pointer;"/>';
            out += '<line x1="' + leadX.toFixed(1) + '" y1="' + (y - 3).toFixed(1) + '" x2="' + leadX.toFixed(1) + '" y2="' + (y + barH + 3).toFixed(1) + '" stroke="#ffffff" stroke-width="2.4" stroke-linecap="round"/>';
            out += '<text x="' + (W - pad.r + 10) + '" y="' + (yMid + 3.5).toFixed(1) + '" fill="#ffffff" font-size="11" font-weight="600">' + dos.toFixed(1) + 'd / ' + lead + 'd</text>';
          });
          svg.innerHTML = out;
          legend.innerHTML =
            '<span class="leg-item"><span style="width:10px;height:10px;border-radius:3px;background:#fca5a5;display:inline-block;"></span>Critical</span>' +
            '<span class="leg-item"><span style="width:10px;height:10px;border-radius:3px;background:#fde68a;display:inline-block;"></span>Reorder</span>' +
            '<span class="leg-item"><span style="width:10px;height:10px;border-radius:3px;background:#ddd6fe;display:inline-block;"></span>Overstock</span>' +
            '<span class="leg-item"><span style="width:10px;height:10px;border-radius:3px;background:#a7f3d0;display:inline-block;"></span>Optimal</span>' +
            '<span class="leg-item"><span style="width:3px;height:11px;background:#fff;border-radius:1px;display:inline-block;"></span>Lead-time marker</span>';

          svg.querySelectorAll(".run-hit").forEach((el) => {
            const s = skus.find((x) => x.sku_code === el.dataset.sku);
            if (!s) return;
            const html = '<div class="tooltip-title">' + esc(s.product_name) + '</div>' +
              '<div class="tooltip-row"><span>Risk</span><strong>' + esc(s.stockout_risk) + '</strong></div>' +
              '<div class="tooltip-row"><span>Days of Supply</span><strong>' + s.days_of_supply + 'd</strong></div>' +
              '<div class="tooltip-row"><span>Lead Time</span><strong>' + s.lead_time_days + 'd</strong></div>' +
              '<div class="tooltip-row"><span>On-Hand</span><strong>' + fmtNum(s.current_stock) + ' units</strong></div>';
            el.addEventListener("mouseenter", (e) => showTooltip(e, html));
            el.addEventListener("mousemove", moveTooltip);
            el.addEventListener("mouseleave", hideTooltip);
            el.addEventListener("click", () => {
              state.selectedSku = s.sku_code;
              setTab("matrix");
              renderMatrix();
            });
          });
          return;
        }

        /* Mode: Demand Curve */
        const active = skus.find((s) => s.sku_code === state.heroSku) || skus[0];
        const hist = Array.isArray(active.daily_sales_history) ? active.daily_sales_history.map(Number) : [];
        const fDaily = Number(active.forecasted_daily_demand || 0);
        const fSteps = 4;
        $("hero-title").textContent = active.sku_code + " — " + active.product_name;
        $("hero-sub").textContent = fmtNum(active.current_stock) + " on hand • " + active.days_of_supply + "d supply vs " + active.lead_time_days + "d lead • Forecast: " + fDaily + " units/day (x" + active.seasonality_multiplier + ")";

        const pad = { t: 18, r: 26, b: 30, l: 46 };
        const plotW = W - pad.l - pad.r;
        const plotH = H - pad.t - pad.b;
        const totalSlots = hist.length + fSteps;
        const maxVal = Math.max(...hist, fDaily, 1) * 1.12;
        const axis = intAxis(maxVal, 4);
        const yScale = (v) => pad.t + plotH - (v / axis.max) * plotH;
        const xScale = (idx) => totalSlots <= 1 ? pad.l : pad.l + (idx / (totalSlots - 1)) * plotW;

        let out = '<defs><linearGradient id="spHeroArea" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#ffffff" stop-opacity="0.34"/><stop offset="100%" stop-color="#ffffff" stop-opacity="0.02"/></linearGradient></defs>';
        axis.ticks.forEach((tv) => {
          const y = yScale(tv);
          out += '<line x1="' + pad.l + '" y1="' + y.toFixed(1) + '" x2="' + (W - pad.r) + '" y2="' + y.toFixed(1) + '" stroke="rgba(255,255,255,0.20)" stroke-dasharray="3 4"/>';
          out += '<text x="' + (pad.l - 8) + '" y="' + (y + 3.5).toFixed(1) + '" text-anchor="end" fill="rgba(255,255,255,0.85)" font-size="10.5">' + tv + '</text>';
        });

        const hPts = hist.map((v, i) => ({
          x: xScale(i), y: yScale(v), val: v, kind: "Actual",
          label: i === hist.length - 1 ? "Today" : "D-" + (hist.length - 1 - i)
        }));
        const fPts = [hPts[hPts.length - 1]];
        for (let k = 1; k <= fSteps; k++) {
          fPts.push({
            x: xScale(hist.length - 1 + k), y: yScale(fDaily), val: fDaily, kind: "Forecast",
            label: "F+" + k
          });
        }

        if (hPts.length) {
          const lineH = smoothPath(hPts);
          const areaH = lineH + ' L' + hPts[hPts.length - 1].x.toFixed(1) + ',' + yScale(0).toFixed(1) + ' L' + hPts[0].x.toFixed(1) + ',' + yScale(0).toFixed(1) + ' Z';
          out += '<path d="' + areaH + '" fill="url(#spHeroArea)"/>';
          out += '<line x1="' + hPts[hPts.length - 1].x.toFixed(1) + '" y1="' + pad.t + '" x2="' + hPts[hPts.length - 1].x.toFixed(1) + '" y2="' + yScale(0).toFixed(1) + '" stroke="rgba(255,255,255,0.45)" stroke-dasharray="4 4"/>';
          out += '<path d="' + lineH + '" fill="none" stroke="#ffffff" stroke-width="2.7" stroke-linecap="round"/>';
        }

        const lineF = fPts.map((p, i) => (i === 0 ? "M" : "L") + p.x.toFixed(1) + "," + p.y.toFixed(1)).join(" ");
        out += '<path d="' + lineF + '" fill="none" stroke="#fde68a" stroke-width="2.7" stroke-dasharray="6 5" stroke-linecap="round"/>';

        const allPts = hPts.concat(fPts.slice(1));
        const labelStep = Math.max(1, Math.ceil(allPts.length / 8));
        allPts.forEach((p, i) => {
          if (i === 0 || i === hPts.length - 1 || i === allPts.length - 1 || i % labelStep === 0) {
            out += '<text x="' + p.x.toFixed(1) + '" y="' + (H - 10) + '" text-anchor="middle" fill="rgba(255,255,255,0.88)" font-size="10.5">' + esc(p.label) + '</text>';
          }
          const fill = p.kind === "Forecast" ? "#fde68a" : "#0f766e";
          out += '<circle cx="' + p.x.toFixed(1) + '" cy="' + p.y.toFixed(1) + '" r="4.2" fill="' + fill + '" stroke="#ffffff" stroke-width="2"/>';
          out += '<circle class="hc-hit" data-i="' + i + '" cx="' + p.x.toFixed(1) + '" cy="' + p.y.toFixed(1) + '" r="12" fill="transparent" style="cursor:pointer;"/>';
        });

        svg.innerHTML = out;
        legend.innerHTML =
          '<span class="leg-item"><span class="leg-line"></span>Historical daily sales</span>' +
          '<span class="leg-item"><span class="leg-dash"></span>Projected daily velocity (' + fDaily + '/day &bull; 30d: ' + fmtNum(active.projected_30d_demand) + ')</span>';

        svg.querySelectorAll(".hc-hit").forEach((el) => {
          const p = allPts[Number(el.dataset.i)];
          const html = '<div class="tooltip-title">' + esc(active.sku_code) + ' &bull; ' + esc(p.label) + '</div>' +
            '<div class="tooltip-row"><span>Series</span><strong>' + esc(p.kind) + '</strong></div>' +
            '<div class="tooltip-row"><span>Demand</span><strong>' + p.val + ' units/day</strong></div>';
          el.addEventListener("mouseenter", (e) => showTooltip(e, html));
          el.addEventListener("mousemove", moveTooltip);
          el.addEventListener("mouseleave", hideTooltip);
        });
      }

      /* Stockout Risk Bar Chart (two-line wrapped labels, zero ellipsis!) */
      function renderRiskChart() {
        const svg = $("risk-svg");
        const skus = allSkus();
        const counts = { CRITICAL_STOCKOUT: 0, REORDER_SOON: 0, OVERSTOCK_CAPITAL_RISK: 0, OPTIMAL: 0 };
        let sumStock = 0, sum30d = 0, pendingPo = 0, approvedPo = 0;

        skus.forEach((s) => {
          if (counts[s.stockout_risk] != null) counts[s.stockout_risk] += 1;
          sumStock += Number(s.current_stock || 0);
          sum30d += Number(s.projected_30d_demand || 0);
          if (s.po_status === "PO_APPROVED") approvedPo += 1;
          else if (Number(s.recommended_order_qty || 0) > 0) pendingPo += 1;
        });

        $("cap-strip").innerHTML = [
          ["On-Hand", fmtNum(sumStock)],
          ["30d Demand", fmtNum(Math.round(sum30d))],
          ["PO Pending", fmtNum(pendingPo)],
          ["PO Approved", fmtNum(approvedPo)]
        ].map(([k, v]) =>
          '<div class="cap-stat"><div class="cap-stat-label">' + k + '</div><div class="cap-stat-val tabular">' + v + '</div></div>'
        ).join("");

        const W = 460, H = 198;
        const pad = { t: 18, r: 14, b: 44, l: 34 };
        const plotW = W - pad.l - pad.r;
        const plotH = H - pad.t - pad.b;
        const maxC = Math.max(...RISK_META.map((m) => counts[m.key]), 0);
        const axis = intAxis(maxC, 4);
        const yScale = (v) => pad.t + plotH - (v / axis.max) * plotH;

        let out = "";
        axis.ticks.forEach((tv) => {
          const y = yScale(tv);
          out += '<line x1="' + pad.l + '" y1="' + y.toFixed(1) + '" x2="' + (W - pad.r) + '" y2="' + y.toFixed(1) + '" stroke="var(--border)" stroke-width="1"/>';
          out += '<text x="' + (pad.l - 7) + '" y="' + (y + 3.5).toFixed(1) + '" text-anchor="end" fill="var(--muted)" font-size="10.5">' + tv + '</text>';
        });

        const slotW = plotW / RISK_META.length;
        const barW = Math.min(62, Math.max(30, slotW * 0.56));
        RISK_META.forEach((m, idx) => {
          const cnt = counts[m.key];
          const cx = pad.l + idx * slotW + slotW / 2;
          const x = cx - barW / 2;
          const y = yScale(cnt);
          const h = cnt > 0 ? Math.max(5, yScale(0) - y) : 0;

          if (cnt > 0) {
            out += '<rect class="r-bar" data-risk="' + m.key + '" x="' + x.toFixed(1) + '" y="' + y.toFixed(1) + '" width="' + barW.toFixed(1) + '" height="' + h.toFixed(1) + '" rx="6" fill="' + m.color + '" style="cursor:pointer;"/>';
            out += '<text x="' + cx.toFixed(1) + '" y="' + Math.max(12, y - 5).toFixed(1) + '" text-anchor="middle" fill="var(--text-2)" font-size="11.5" font-weight="700">' + cnt + '</text>';
          } else {
            out += '<rect class="r-bar" data-risk="' + m.key + '" x="' + x.toFixed(1) + '" y="' + (yScale(0) - 2).toFixed(1) + '" width="' + barW.toFixed(1) + '" height="2" rx="1" fill="var(--border-strong)" style="cursor:pointer;"/>';
          }
          out += '<text x="' + cx.toFixed(1) + '" y="' + (H - 25) + '" text-anchor="middle" fill="var(--muted)" font-size="10.5" font-weight="600">' +
            '<tspan x="' + cx.toFixed(1) + '" dy="0">' + esc(m.l1) + '</tspan>' +
            '<tspan x="' + cx.toFixed(1) + '" dy="12">' + esc(m.l2) + '</tspan></text>';
        });
        svg.innerHTML = out;

        svg.querySelectorAll(".r-bar").forEach((el) => {
          const m = rMeta(el.dataset.risk);
          const cnt = counts[m.key];
          el.addEventListener("mouseenter", (e) => showTooltip(e, '<div class="tooltip-title">' + esc(m.key) + '</div><div class="tooltip-row"><span>SKUs</span><strong>' + cnt + '</strong></div><div class="tooltip-row"><span>Action</span><span>Click to filter matrix</span></div>'));
          el.addEventListener("mousemove", moveTooltip);
          el.addEventListener("mouseleave", hideTooltip);
          el.addEventListener("click", () => {
            state.filters.risk = m.key;
            $("f-risk").value = m.key;
            setTab("matrix");
            renderAll();
          });
        });
      }

      /* Priority Action Queue */
      function renderPriorityQueue() {
        const container = $("priority-container");
        const skus = allSkus().slice(0, 4);
        if (skus.length === 0) {
          container.innerHTML = '<div class="empty-state">' +
            '<div class="empty-icon"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z"/><path d="m3.3 7 8.7 5 8.7-5M12 22V12"/></svg></div>' +
            '<h4>No SKUs Analyzed Yet</h4>' +
            '<p>Run a forecast scenario to score stockout risk, calculate safety buffers, and size purchase orders.</p>' +
            '<button type="button" class="btn btn-sm btn-primary" id="prio-empty-new">+ Analyze SKU</button>' +
          '</div>';
          $("prio-empty-new").addEventListener("click", () => openAnalyzeModal());
          return;
        }

        container.innerHTML = '<div class="act-list">' + skus.map((s) => {
          const m = rMeta(s.stockout_risk);
          const scale = Math.max(s.lead_time_days * 3, 21);
          const pct = Math.min(100, (Number(s.days_of_supply || 0) / scale) * 100);
          const leadPct = Math.min(97, (Number(s.lead_time_days || 1) / scale) * 100);
          const canPo = Number(s.recommended_order_qty || 0) > 0 && s.po_status !== "PO_APPROVED";
          return '<div class="act-item ' + m.cls + '">' +
            '<div class="act-top">' +
              '<span class="act-name">' + esc(s.product_name) + ' <span class="mono muted" style="font-size:11px;font-weight:500;">' + esc(s.sku_code) + '</span></span>' +
              '<span class="pill ' + m.pill + '">' + esc(m.short) + '</span>' +
            '</div>' +
            '<div class="act-meta">' +
              '<span>' + fmtNum(s.current_stock) + ' on hand</span><span>&bull;</span>' +
              '<span>' + s.forecasted_daily_demand + '/day</span><span>&bull;</span>' +
              '<strong>' + s.days_of_supply + 'd supply vs ' + s.lead_time_days + 'd lead</strong>' +
            '</div>' +
            '<div class="runway-track" title="Bar = days of supply, vertical mark = supplier lead time">' +
              '<div class="runway-fill" style="width:' + Math.max(3, pct).toFixed(1) + '%;background:' + m.color + ';"></div>' +
              '<span class="runway-lead-mark" style="left:' + leadPct.toFixed(1) + '%;"></span>' +
            '</div>' +
            '<div class="act-btns">' +
              (canPo ? '<button type="button" class="btn btn-xs btn-approve pq-po" data-sku="' + esc(s.sku_code) + '">Approve PO (+' + fmtNum(s.recommended_order_qty) + ')</button>' : '') +
              '<button type="button" class="btn btn-xs btn-outline pq-inspect" data-sku="' + esc(s.sku_code) + '">Inspect</button>' +
              '<button type="button" class="btn btn-xs btn-outline pq-plot" data-sku="' + esc(s.sku_code) + '">Plot Curve</button>' +
            '</div>' +
          '</div>';
        }).join("") + '</div>';

        container.querySelectorAll(".pq-po").forEach((b) => b.addEventListener("click", () => approvePo(b.dataset.sku, b)));
        container.querySelectorAll(".pq-inspect").forEach((b) => b.addEventListener("click", () => {
          state.selectedSku = b.dataset.sku;
          setTab("matrix");
          renderMatrix();
        }));
        container.querySelectorAll(".pq-plot").forEach((b) => b.addEventListener("click", () => {
          state.heroMode = "curve";
          state.heroSku = b.dataset.sku;
          document.querySelectorAll(".seg-btn").forEach((x) => x.classList.toggle("active", x.dataset.mode === "curve"));
          renderHeroChart();
          window.scrollTo({ top: 0, behavior: "smooth" });
        }));
      }

      /* Mini sparkline SVG inside detail card */
      function buildSparkSvg(s) {
        const hist = Array.isArray(s.daily_sales_history) ? s.daily_sales_history.map(Number) : [];
        const fDaily = Number(s.forecasted_daily_demand || 0);
        const fSteps = 3;
        const W = 380, H = 132;
        const pad = { t: 14, r: 16, b: 24, l: 34 };
        const plotW = W - pad.l - pad.r;
        const plotH = H - pad.t - pad.b;
        const total = hist.length + fSteps;
        const axis = intAxis(Math.max(...hist, fDaily, 1) * 1.12, 3);
        const yScale = (v) => pad.t + plotH - (v / axis.max) * plotH;
        const xScale = (idx) => total <= 1 ? pad.l : pad.l + (idx / (total - 1)) * plotW;

        let out = "";
        axis.ticks.forEach((tv) => {
          const y = yScale(tv);
          out += '<line x1="' + pad.l + '" y1="' + y.toFixed(1) + '" x2="' + (W - pad.r) + '" y2="' + y.toFixed(1) + '" stroke="var(--border)" stroke-width="1"/>';
          out += '<text x="' + (pad.l - 6) + '" y="' + (y + 3.5).toFixed(1) + '" text-anchor="end" fill="var(--muted)" font-size="9.5">' + tv + '</text>';
        });
        const hPts = hist.map((v, i) => ({ x: xScale(i), y: yScale(v) }));
        if (hPts.length) {
          out += '<path d="' + smoothPath(hPts) + '" fill="none" stroke="var(--primary)" stroke-width="2.2" stroke-linecap="round"/>';
          const last = hPts[hPts.length - 1];
          const fx = xScale(total - 1), fy = yScale(fDaily);
          out += '<line x1="' + last.x.toFixed(1) + '" y1="' + last.y.toFixed(1) + '" x2="' + fx.toFixed(1) + '" y2="' + fy.toFixed(1) + '" stroke="#d97706" stroke-width="2.2" stroke-dasharray="5 4"/>';
          out += '<circle cx="' + last.x.toFixed(1) + '" cy="' + last.y.toFixed(1) + '" r="3.2" fill="var(--primary)"/>';
          out += '<circle cx="' + fx.toFixed(1) + '" cy="' + fy.toFixed(1) + '" r="3.2" fill="#d97706"/>';
          out += '<text x="' + pad.l + '" y="' + (H - 6) + '" fill="var(--muted)" font-size="9.5">D-' + Math.max(0, hist.length - 1) + '</text>';
          out += '<text x="' + last.x.toFixed(1) + '" y="' + (H - 6) + '" text-anchor="middle" fill="var(--muted)" font-size="9.5">Today</text>';
          out += '<text x="' + fx.toFixed(1) + '" y="' + (H - 6) + '" text-anchor="end" fill="#d97706" font-size="9.5" font-weight="700">F+' + fSteps + '</text>';
        }
        return '<svg class="chart-svg" viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="SKU demand trend">' + out + '</svg>';
      }

      /* Reorder Matrix Tab */
      function renderMatrix() {
        syncDropdowns();
        $("f-clear").classList.toggle("hidden", !hasFilters());
        const list = filteredSkus();
        const total = allSkus().length;
        $("matrix-count-label").textContent = hasFilters() ? (list.length + " of " + total + " SKUs") : (total + (total === 1 ? " SKU" : " SKUs"));

        if (list.length > 0 && !list.some((s) => s.sku_code === state.selectedSku)) {
          state.selectedSku = list[0].sku_code;
        } else if (list.length === 0) {
          state.selectedSku = null;
        }

        const wrap = $("matrix-wrap");
        if (list.length === 0) {
          wrap.innerHTML = '<div class="empty-state">' +
            '<h4>' + (total === 0 ? 'Inventory ledger is empty' : 'No SKUs match active filters') + '</h4>' +
            '<p style="margin-bottom:10px;">' + (total === 0 ? 'Run a forecast scenario to populate the reorder matrix.' : 'Adjust or clear your search and dropdown filters.') + '</p>' +
            (total === 0 ? '<button type="button" class="btn btn-sm btn-primary" id="mx-empty-new">+ Analyze SKU</button>' : '') +
          '</div>';
          if ($("mx-empty-new")) $("mx-empty-new").addEventListener("click", () => openAnalyzeModal());
        } else {
          wrap.innerHTML =
            '<table class="matrix-table"><thead><tr>' +
              '<th>SKU / Category</th><th>Risk &amp; PO</th><th>On-Hand</th><th>Demand &amp; Runway</th><th>Recommended PO</th><th>Actions</th>' +
            '</tr></thead><tbody>' +
            list.map((s) => {
              const m = rMeta(s.stockout_risk);
              const sel = s.sku_code === state.selectedSku;
              const canPo = Number(s.recommended_order_qty || 0) > 0 && s.po_status !== "PO_APPROVED";
              return '<tr class="mx-row' + (sel ? ' selected' : '') + '" data-sku="' + esc(s.sku_code) + '">' +
                '<td data-span="2"><div class="sku-primary">' + esc(s.product_name) + '</div><div class="sku-secondary"><span class="mono">' + esc(s.sku_code) + '</span> &bull; ' + esc(s.category) + '</div></td>' +
                '<td data-label="Risk & PO"><div style="display:flex;gap:4px;flex-wrap:wrap;"><span class="pill ' + m.pill + '">' + esc(m.short) + '</span><span class="pill ' + poPill(s.po_status) + '">' + esc(s.po_status.replace(/_/g, " ")) + '</span></div></td>' +
                '<td data-label="On-Hand" class="tabular"><strong>' + fmtNum(s.current_stock) + '</strong> units<div class="sku-secondary">Lead: ' + s.lead_time_days + 'd</div></td>' +
                '<td data-label="Demand & Runway" class="tabular"><strong>' + s.days_of_supply + 'd</strong> supply<div class="sku-secondary">' + s.forecasted_daily_demand + '/day (30d: ' + fmtNum(s.projected_30d_demand) + ')</div></td>' +
                '<td data-label="Recommended PO" class="tabular"><strong>' + fmtNum(s.recommended_order_qty) + ' units</strong><div class="sku-secondary">' + fmtUsd(s.estimated_po_cost_usd) + '</div></td>' +
                '<td data-label="Actions" data-span="2"><div class="cell-actions">' +
                  (canPo ? '<button type="button" class="btn btn-xs btn-approve mx-po" data-sku="' + esc(s.sku_code) + '">Approve PO</button>' : '') +
                  '<button type="button" class="btn btn-xs btn-outline mx-edit" data-sku="' + esc(s.sku_code) + '">Edit</button>' +
                '</div></td>' +
              '</tr>';
            }).join("") +
            '</tbody></table>';

          wrap.querySelectorAll(".mx-row").forEach((tr) => {
            tr.addEventListener("click", (e) => {
              if (e.target.closest("button")) return;
              state.selectedSku = tr.dataset.sku;
              renderMatrix();
            });
          });
          wrap.querySelectorAll(".mx-po").forEach((b) => b.addEventListener("click", () => approvePo(b.dataset.sku, b)));
          wrap.querySelectorAll(".mx-edit").forEach((b) => b.addEventListener("click", () => {
            const sku = allSkus().find((x) => x.sku_code === b.dataset.sku);
            if (sku) openAnalyzeModal(sku);
          }));
        }

        const detail = $("matrix-detail");
        const active = list.find((s) => s.sku_code === state.selectedSku);
        if (!active) {
          detail.innerHTML = '<div class="empty-state" style="padding:26px 12px;"><h4>Select a SKU row above</h4><p style="margin:0;">Inspect its demand trend curve, AI procurement action brief, and replenishment controls.</p></div>';
          return;
        }
        const m = rMeta(active.stockout_risk);
        const canPo = Number(active.recommended_order_qty || 0) > 0 && active.po_status !== "PO_APPROVED";
        detail.innerHTML =
          '<div class="detail-grid">' +
            '<div>' +
              '<h3 class="detail-title">' + esc(active.product_name) + '</h3>' +
              '<div class="detail-pills">' +
                '<span class="mono pill pill-neutral">' + esc(active.sku_code) + '</span>' +
                '<span class="pill ' + m.pill + '">' + esc(active.stockout_risk) + '</span>' +
                '<span class="pill ' + poPill(active.po_status) + '">' + esc(active.po_status) + '</span>' +
                '<span class="pill pill-neutral">' + (active.webhook_dispatched ? 'Webhook dispatched' : 'In-app log only') + '</span>' +
              '</div>' +
              '<div class="meta-grid">' +
                '<div><div class="meta-k">On-Hand</div><div class="meta-v tabular">' + fmtNum(active.current_stock) + ' units</div></div>' +
                '<div><div class="meta-k">Daily Forecast</div><div class="meta-v tabular">' + active.forecasted_daily_demand + ' / day</div></div>' +
                '<div><div class="meta-k">Days of Supply</div><div class="meta-v tabular">' + active.days_of_supply + 'd</div></div>' +
                '<div><div class="meta-k">Lead Time</div><div class="meta-v tabular">' + active.lead_time_days + 'd</div></div>' +
                '<div><div class="meta-k">7d / 30d Demand</div><div class="meta-v tabular">' + fmtNum(active.projected_7d_demand) + ' / ' + fmtNum(active.projected_30d_demand) + '</div></div>' +
                '<div><div class="meta-k">Unit Cost / Season</div><div class="meta-v tabular">' + fmtUsd(active.unit_cost_usd) + ' &bull; x' + active.seasonality_multiplier + '</div></div>' +
              '</div>' +
              '<div class="brief-box"><strong>AI Supply-Chain Action Brief (' + esc(active.inference_source) + '):</strong>\n' + esc(active.ai_recommendation) + '</div>' +
              '<div style="display:flex;gap:8px;flex-wrap:wrap;">' +
                (canPo ? '<button type="button" class="btn btn-sm btn-approve" id="d-po">Approve PO (+' + fmtNum(active.recommended_order_qty) + ' units)</button>' : '') +
                '<button type="button" class="btn btn-sm btn-outline" id="d-edit">Edit &amp; Re-Forecast</button>' +
                '<button type="button" class="btn btn-sm btn-outline" id="d-copy">Copy Action Brief</button>' +
              '</div>' +
            '</div>' +
            '<div class="spark-panel">' +
              '<div class="spark-title"><span>Historical vs. Projected Demand</span><span class="muted tabular" style="font-weight:500;">Updated ' + esc(fmtDateTime(active.updated_at)) + '</span></div>' +
              buildSparkSvg(active) +
              '<div style="font-size:11.5px;color:var(--muted);margin-top:8px;">' +
                'Sales history: <span class="mono">' + esc((active.daily_sales_history || []).join(", ")) + '</span>' +
              '</div>' +
            '</div>' +
          '</div>';

        if ($("d-po")) $("d-po").addEventListener("click", () => approvePo(active.sku_code, $("d-po")));
        $("d-edit").addEventListener("click", () => openAnalyzeModal(active));
        $("d-copy").addEventListener("click", () => {
          if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(active.ai_recommendation || "")
              .then(() => showToast("Action brief copied to clipboard.", "info"))
              .catch(() => showToast("Copy failed; select text manually.", "warn"));
          } else {
            showToast("Clipboard unavailable; select text manually.", "warn");
          }
        });
      }

      /* Procurement Digest Tab */
      function renderDigest() {
        const skus = allSkus();
        const byCat = {};
        skus.forEach((s) => {
          const c = s.category || "General-Inventory";
          if (!byCat[c]) byCat[c] = { count: 0, units: 0, spend: 0 };
          byCat[c].count += 1;
          byCat[c].units += Number(s.recommended_order_qty || 0);
          byCat[c].spend += Number(s.estimated_po_cost_usd || 0);
        });

        const catEntries = Object.entries(byCat).sort((a, b) => b[1].spend - a[1].spend || b[1].count - a[1].count);
        $("digest-cat-cards").innerHTML = catEntries.map(([cName, info]) =>
          '<div class="cat-card" data-cat="' + esc(cName) + '">' +
            '<div style="font-size:12px;font-weight:700;color:var(--text-2);margin-bottom:5px;">' + esc(cName) + '</div>' +
            '<div class="tabular" style="font-size:21px;font-weight:750;margin-bottom:3px;">' + fmtUsd(info.spend) + '</div>' +
            '<div class="muted" style="font-size:11.5px;">' + info.count + ' SKU' + (info.count === 1 ? '' : 's') + ' &bull; ' + fmtNum(info.units) + ' PO units</div>' +
          '</div>'
        ).join("");
        $("digest-cat-cards").querySelectorAll(".cat-card").forEach((c) => {
          c.addEventListener("click", () => {
            state.filters.cat = c.dataset.cat;
            $("f-cat").value = c.dataset.cat;
            setTab("matrix");
            renderAll();
          });
        });

        const pending = skus.filter((s) => Number(s.recommended_order_qty || 0) > 0 && s.po_status !== "PO_APPROVED");
        const feed = $("pending-pos-feed");
        if (pending.length === 0) {
          feed.innerHTML = '<div class="empty-state" style="padding:20px 12px;"><h4>No Pending Purchase Orders</h4><p style="margin:0;">All monitored SKUs are optimal, overstocked, or already approved.</p></div>';
        } else {
          feed.innerHTML = '<div class="act-list">' + pending.map((s) => {
            const m = rMeta(s.stockout_risk);
            return '<div class="act-item ' + m.cls + '">' +
              '<div class="act-top"><strong>' + esc(s.product_name) + '</strong><span class="pill ' + m.pill + '">' + esc(m.short) + '</span></div>' +
              '<div class="act-meta"><span class="mono">' + esc(s.sku_code) + '</span><span>&bull;</span><strong>+' + fmtNum(s.recommended_order_qty) + ' units</strong><span>&bull;</span><strong>' + fmtUsd(s.estimated_po_cost_usd) + '</strong></div>' +
              '<div class="act-btns">' +
                '<button type="button" class="btn btn-xs btn-approve dg-po" data-sku="' + esc(s.sku_code) + '">Approve PO</button>' +
                '<button type="button" class="btn btn-xs btn-outline dg-open" data-sku="' + esc(s.sku_code) + '">Open in Matrix</button>' +
              '</div>' +
            '</div>';
          }).join("") + '</div>';
          feed.querySelectorAll(".dg-po").forEach((b) => b.addEventListener("click", () => approvePo(b.dataset.sku, b)));
          feed.querySelectorAll(".dg-open").forEach((b) => b.addEventListener("click", () => {
            state.selectedSku = b.dataset.sku;
            setTab("matrix");
            renderMatrix();
          }));
        }

        const el = $("digest-content");
        const d = state.lastDigest;
        if (!d) {
          el.innerHTML = '<div class="empty-state" style="padding:20px 12px;"><h4>No Digest Dispatched Yet</h4><p style="margin:0;">Click <strong>Dispatch Digest</strong> above to compile a procurement summary and trigger configured webhooks.</p></div>';
          return;
        }
        const maxSpend = Math.max(...catEntries.map((e) => e[1].spend), 1);
        el.innerHTML =
          '<div style="font-size:12.5px;padding:10px 12px;border-radius:10px;background:var(--surface-2);border:1px solid var(--border);margin-bottom:10px;">' + esc(d.headline) + '</div>' +
          '<div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:12px;">' +
            '<span class="pill pill-neutral">' + (d.webhook_dispatched ? 'Webhook dispatched' : 'In-app log only') + '</span>' +
            '<span class="pill pill-info">SKUs: ' + esc(d.total_skus) + '</span>' +
            '<span class="pill pill-crit">At Risk: ' + esc(d.at_risk_skus) + '</span>' +
            '<span class="pill pill-ok">' + fmtUsd(d.recommended_po_spend_usd) + '</span>' +
          '</div>' +
          catEntries.filter((e) => e[1].spend > 0).map(([cName, info]) =>
            '<div style="margin-bottom:8px;">' +
              '<div style="display:flex;justify-content:space-between;font-size:12px;margin-bottom:3px;"><span>' + esc(cName) + '</span><strong class="tabular">' + fmtUsd(info.spend) + '</strong></div>' +
              '<div style="height:6px;background:var(--track);border-radius:999px;overflow:hidden;"><div style="height:100%;width:' + ((info.spend / maxSpend) * 100).toFixed(1) + '%;background:var(--primary);border-radius:999px;"></div></div>' +
            '</div>'
          ).join("") +
          '<details><summary>Inspect JSON payload</summary><pre>' + esc(JSON.stringify(d, null, 2)) + '</pre></details>';
      }

      function renderAll() {
        renderKPIs();
        renderHeroChart();
        renderRiskChart();
        renderPriorityQueue();
        renderMatrix();
        renderDigest();
      }

      /* Modal Helpers */
      function parseSalesHistory(raw) {
        const parts = String(raw || "").split(",").map((x) => x.trim()).filter((x) => x !== "");
        const nums = [];
        for (let i = 0; i < parts.length; i++) {
          const v = Number(parts[i]);
          if (!Number.isFinite(v) || v < 0) return { error: "Invalid sales value: '" + parts[i] + "'. Use non-negative numbers." };
          nums.push(v);
        }
        if (nums.length < 2) return { error: "Enter at least 2 comma-separated daily sales values." };
        if (nums.length > 60) return { error: "Maximum 60 daily sales entries allowed." };
        return { values: nums };
      }

      function updateSalesPreview() {
        const res = parseSalesHistory($("in-sales").value);
        const el = $("sales-preview");
        if (res.error) {
          el.textContent = res.error;
          el.style.color = "var(--danger)";
        } else {
          const avg = res.values.reduce((a, b) => a + b, 0) / res.values.length;
          el.textContent = res.values.length + " days parsed • avg " + avg.toFixed(1) + " units/day";
          el.style.color = "var(--muted)";
        }
      }

      function openAnalyzeModal(prefillSku) {
        $("form-error").classList.add("hidden");
        if (prefillSku) {
          $("new-modal-title").textContent = "Edit & Re-Forecast " + prefillSku.sku_code;
          $("in-sku").value = prefillSku.sku_code;
          $("in-name").value = prefillSku.product_name;
          $("in-cat").value = prefillSku.category;
          $("in-stock").value = prefillSku.current_stock;
          $("in-lead").value = prefillSku.lead_time_days;
          $("in-cost").value = prefillSku.unit_cost_usd;
          $("in-sales").value = (prefillSku.daily_sales_history || []).join(", ");
          $("in-season").value = prefillSku.seasonality_multiplier;
        } else {
          $("new-modal-title").textContent = "Run SKU Demand Forecast";
        }
        updateSalesPreview();
        $("new-modal").classList.remove("hidden");
        $("in-sku").focus();
      }

      function closeModal(id) { $(id).classList.add("hidden"); }

      function fillPreset(key) {
        const p = PRESETS[key];
        if (!p) return;
        $("in-sku").value = p.sku;
        $("in-name").value = p.name;
        $("in-cat").value = p.cat;
        $("in-stock").value = p.stock;
        $("in-lead").value = p.lead;
        $("in-cost").value = p.cost.toFixed(2);
        $("in-sales").value = p.sales;
        $("in-season").value = p.season.toFixed(2);
        $("form-error").classList.add("hidden");
        updateSalesPreview();
      }

      /* API Calls */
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
          $("cloud-pill").title = data.analytics_backend + " + " + data.ai_backend;
          $("backend-desc").textContent = cloud + ": " + data.analytics_backend + " + " + data.ai_backend;
        } catch {
          $("cloud-label").textContent = "OFFLINE";
          $("cloud-dot").style.background = "#ef4444";
          $("backend-desc").textContent = "AI-Powered Predictive Inventory & Forecasting";
        }
      }

      async function loadInventory() {
        const res = await fetch("/inventory");
        const data = await readJson(res);
        if (!res.ok) throw new Error(data.detail || "Inventory request failed");
        state.inventory = data;
        renderAll();
      }

      async function submitForecast(payload) {
        const res = await fetch("/forecasts/analyze", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload)
        });
        const data = await readJson(res);
        if (!res.ok) throw new Error(data.detail || "Forecast failed");
        const s = data.sku;
        state.selectedSku = s.sku_code;
        state.heroSku = s.sku_code;
        const kind = s.stockout_risk === "CRITICAL_STOCKOUT" ? "error" : s.stockout_risk === "REORDER_SOON" ? "warn" : "success";
        showToast("Forecast complete: " + s.sku_code + " -> " + s.stockout_risk + " (" + s.days_of_supply + "d supply, PO: " + fmtNum(s.recommended_order_qty) + " units).", kind);
        await loadInventory();
      }

      async function approvePo(skuCode, btn) {
        if (btn) btn.disabled = true;
        try {
          const res = await fetch("/skus/" + encodeURIComponent(skuCode) + "/approve-po", { method: "POST" });
          const data = await readJson(res);
          if (!res.ok) throw new Error(data.detail || "PO approval failed");
          showToast("PO approved for " + data.sku.sku_code + ": +" + fmtNum(data.added_units) + " units (On-Hand: " + fmtNum(data.sku.current_stock) + ").", "success");
          await loadInventory();
        } catch (err) {
          showToast(err.message || "PO approval error.", "error");
        } finally {
          if (btn) btn.disabled = false;
        }
      }

      function exportCsv() {
        const rows = filteredSkus();
        if (rows.length === 0) { showToast("No SKUs available to export.", "warn"); return; }
        const q = (v) => '"' + String(v == null ? "" : v).replace(/"/g, '""') + '"';
        const lines = [["sku_code", "product_name", "category", "stockout_risk", "po_status", "current_stock", "forecasted_daily_demand", "projected_7d_demand", "projected_30d_demand", "days_of_supply", "lead_time_days", "unit_cost_usd", "seasonality_multiplier", "recommended_order_qty", "estimated_po_cost_usd", "updated_at"].join(",")];
        rows.forEach((s) => {
          lines.push([q(s.sku_code), q(s.product_name), q(s.category), q(s.stockout_risk), q(s.po_status), s.current_stock, s.forecasted_daily_demand, s.projected_7d_demand, s.projected_30d_demand, s.days_of_supply, s.lead_time_days, s.unit_cost_usd, s.seasonality_multiplier, s.recommended_order_qty, s.estimated_po_cost_usd, q(s.updated_at)].join(","));
        });
        const blob = new Blob([lines.join(String.fromCharCode(10))], { type: "text/csv;charset=utf-8;" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = "inventory-reorder-matrix.csv";
        document.body.appendChild(a);
        a.click();
        a.remove();
        URL.revokeObjectURL(url);
      }

      /* Wire Events */
      document.querySelectorAll(".side-link, .m-tab").forEach((b) => b.addEventListener("click", () => setTab(b.dataset.tab)));
      $("goto-matrix-btn").addEventListener("click", () => setTab("matrix"));

      $("hero-sku-select").addEventListener("change", (e) => {
        state.heroSku = e.target.value;
        renderHeroChart();
      });

      document.querySelectorAll(".seg-btn").forEach((b) => {
        b.addEventListener("click", () => {
          state.heroMode = b.dataset.mode;
          document.querySelectorAll(".seg-btn").forEach((x) => x.classList.toggle("active", x === b));
          renderHeroChart();
        });
      });

      $("theme-toggle").addEventListener("click", () => {
        applyTheme(document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark");
      });
      $("toast-close").addEventListener("click", () => $("toast").classList.add("hidden"));

      ["open-new-btn", "side-new-btn", "hero-new-btn"].forEach((id) => {
        $(id).addEventListener("click", () => openAnalyzeModal());
      });
      ["close-new-btn", "cancel-new-btn"].forEach((id) => $(id).addEventListener("click", () => closeModal("new-modal")));
      $("new-modal").addEventListener("click", (e) => { if (e.target === $("new-modal")) closeModal("new-modal"); });

      $("hero-sample-btn").addEventListener("click", async () => {
        const btn = $("hero-sample-btn");
        btn.disabled = true;
        try {
          const p = PRESETS.crit;
          await submitForecast({
            sku_code: p.sku, product_name: p.name, category: p.cat,
            current_stock: p.stock, daily_sales_history: [6, 7, 8, 9, 11, 13, 15],
            lead_time_days: p.lead, unit_cost_usd: p.cost, seasonality_multiplier: p.season
          });
        } catch (err) {
          showToast(err.message || "Sample forecast failed.", "error");
        } finally {
          btn.disabled = false;
        }
      });

      document.querySelectorAll(".preset-chip").forEach((b) => b.addEventListener("click", () => fillPreset(b.dataset.preset)));
      $("in-sales").addEventListener("input", updateSalesPreview);

      $("sku-form").addEventListener("submit", async (e) => {
        e.preventDefault();
        const errBox = $("form-error");
        const skuCode = $("in-sku").value.trim();
        const prodName = $("in-name").value.trim();
        const cat = $("in-cat").value.trim() || "General-Inventory";
        const stock = parseInt($("in-stock").value, 10);
        const lead = parseInt($("in-lead").value, 10);
        const cost = parseFloat($("in-cost").value);
        const season = parseFloat($("in-season").value);
        const sales = parseSalesHistory($("in-sales").value);

        let errMsg = "";
        if (skuCode.length < 2) errMsg = "SKU Code must be at least 2 characters.";
        else if (prodName.length < 2) errMsg = "Product Name must be at least 2 characters.";
        else if (!Number.isFinite(stock) || stock < 0) errMsg = "On-Hand Stock must be 0 or greater.";
        else if (!Number.isFinite(lead) || lead < 1 || lead > 90) errMsg = "Lead Time must be between 1 and 90 days.";
        else if (!Number.isFinite(cost) || cost <= 0) errMsg = "Unit Cost must be greater than 0.";
        else if (!Number.isFinite(season) || season <= 0.1 || season > 5.0) errMsg = "Seasonality Multiplier must be between 0.11 and 5.0.";
        else if (sales.error) errMsg = sales.error;

        if (errMsg) {
          errBox.textContent = errMsg;
          errBox.classList.remove("hidden");
          return;
        }
        errBox.classList.add("hidden");

        const btn = $("submit-sku-btn");
        btn.disabled = true;
        btn.textContent = "Analyzing...";
        try {
          await submitForecast({
            sku_code: skuCode, product_name: prodName, category: cat,
            current_stock: stock, daily_sales_history: sales.values,
            lead_time_days: lead, unit_cost_usd: cost, seasonality_multiplier: season
          });
          closeModal("new-modal");
        } catch (err) {
          errBox.textContent = err.message || "Forecast request failed.";
          errBox.classList.remove("hidden");
        } finally {
          btn.disabled = false;
          btn.textContent = "Run Forecast & Reorder Optimizer";
        }
      });

      $("open-reset-btn").addEventListener("click", () => $("reset-modal").classList.remove("hidden"));
      ["close-reset-btn", "cancel-reset-btn"].forEach((id) => $(id).addEventListener("click", () => closeModal("reset-modal")));
      $("reset-modal").addEventListener("click", (e) => { if (e.target === $("reset-modal")) closeModal("reset-modal"); });

      $("confirm-reset-btn").addEventListener("click", async () => {
        const btn = $("confirm-reset-btn");
        btn.disabled = true;
        try {
          const res = await fetch("/demo/reset", { method: "POST" });
          const data = await readJson(res);
          if (!res.ok) throw new Error(data.detail || "Reset failed");
          state.selectedSku = null;
          state.heroSku = null;
          state.lastDigest = null;
          state.filters = { search: "", risk: "", po: "", cat: "" };
          $("f-search").value = "";
          $("f-risk").value = "";
          $("f-po").value = "";
          showToast("Inventory ledger reset (" + (data.cleared_skus || 0) + " SKUs cleared).", "info");
          closeModal("reset-modal");
          await loadInventory();
        } catch (err) {
          showToast(err.message || "Reset failed.", "error");
        } finally {
          btn.disabled = false;
        }
      });

      $("digest-btn").addEventListener("click", async () => {
        const btn = $("digest-btn");
        btn.disabled = true;
        try {
          const res = await fetch("/reports/procurement-digest", { method: "POST" });
          const data = await readJson(res);
          if (!res.ok) throw new Error(data.detail || "Digest failed");
          state.lastDigest = data;
          showToast("Procurement Digest dispatched: " + data.headline, "info");
          renderDigest();
        } catch (err) {
          showToast(err.message || "Digest error.", "error");
        } finally {
          btn.disabled = false;
        }
      });

      $("f-search").addEventListener("input", (e) => { state.filters.search = e.target.value; renderMatrix(); });
      $("f-risk").addEventListener("change", (e) => { state.filters.risk = e.target.value; renderMatrix(); });
      $("f-po").addEventListener("change", (e) => { state.filters.po = e.target.value; renderMatrix(); });
      $("f-cat").addEventListener("change", (e) => { state.filters.cat = e.target.value; renderMatrix(); });
      $("f-clear").addEventListener("click", () => {
        state.filters = { search: "", risk: "", po: "", cat: "" };
        $("f-search").value = "";
        $("f-risk").value = "";
        $("f-po").value = "";
        renderMatrix();
      });
      $("export-csv-btn").addEventListener("click", exportCsv);

      document.addEventListener("keydown", (e) => {
        const tag = (document.activeElement && document.activeElement.tagName) || "";
        const typing = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";
        if (e.key === "Escape") {
          closeModal("new-modal");
          closeModal("reset-modal");
          return;
        }
        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
          e.preventDefault();
          setTab("matrix");
          $("f-search").focus();
          return;
        }
        if (!typing && state.tab === "matrix" && (e.key === "j" || e.key === "k")) {
          const list = filteredSkus();
          if (list.length === 0) return;
          const idx = Math.max(0, list.findIndex((s) => s.sku_code === state.selectedSku));
          const next = e.key === "j" ? Math.min(list.length - 1, idx + 1) : Math.max(0, idx - 1);
          state.selectedSku = list[next].sku_code;
          renderMatrix();
        }
      });

      /* Init */
      try { applyTheme(localStorage.getItem("stockpulse_theme") || "light"); } catch { applyTheme("light"); }
      loadHealth();
      loadInventory().catch((err) => showToast(err.message || "Initial load failed.", "error"));
    })();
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
