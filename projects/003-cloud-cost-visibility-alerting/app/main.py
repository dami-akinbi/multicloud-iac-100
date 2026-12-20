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

MINIMAL_UI_HTML = r"""
<!DOCTYPE html>
<html lang="en" data-theme="light">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Cloud Cost Visibility &amp; Alerting Dashboard</title>
  <style>
    :root {
      --bg: #f6f8fb;
      --surface: #ffffff;
      --surface-2: #f1f5f9;
      --surface-hover: #f8fafc;
      --border: #e2e8f0;
      --border-strong: #cbd5e1;
      --text: #0f172a;
      --text-2: #475569;
      --muted: #64748b;
      --track: #e9eef5;
      --primary: #2563eb;
      --primary-hover: #1d4ed8;
      --primary-soft: rgba(37, 99, 235, 0.09);
      --success: #059669;
      --success-soft: rgba(16, 185, 129, 0.12);
      --warn: #d97706;
      --warn-soft: rgba(245, 158, 11, 0.13);
      --orange: #ea580c;
      --orange-soft: rgba(249, 115, 22, 0.13);
      --danger: #dc2626;
      --danger-soft: rgba(239, 68, 68, 0.12);
      --shadow-sm: 0 1px 2px rgba(15, 23, 42, 0.04);
      --shadow-md: 0 4px 16px rgba(15, 23, 42, 0.05);
      --shadow-lg: 0 20px 50px rgba(15, 23, 42, 0.16);
      --code-bg: #0f172a;
      --code-text: #e2e8f0;
      --radius: 14px;
      --radius-sm: 10px;
      --font: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    }

    html[data-theme="dark"] {
      --bg: #0b1120;
      --surface: #111827;
      --surface-2: #1e293b;
      --surface-hover: #182235;
      --border: #1f2937;
      --border-strong: #334155;
      --text: #f8fafc;
      --text-2: #cbd5e1;
      --muted: #94a3b8;
      --track: #1e293b;
      --primary: #3b82f6;
      --primary-hover: #60a5fa;
      --primary-soft: rgba(59, 130, 246, 0.16);
      --success: #34d399;
      --success-soft: rgba(16, 185, 129, 0.16);
      --warn: #fbbf24;
      --warn-soft: rgba(245, 158, 11, 0.16);
      --orange: #fb923c;
      --orange-soft: rgba(249, 115, 22, 0.16);
      --danger: #f87171;
      --danger-soft: rgba(239, 68, 68, 0.18);
      --shadow-sm: 0 1px 2px rgba(0, 0, 0, 0.25);
      --shadow-md: 0 6px 20px rgba(0, 0, 0, 0.28);
      --shadow-lg: 0 24px 60px rgba(0, 0, 0, 0.55);
      --code-bg: #020617;
      --code-text: #cbd5e1;
    }

    * { box-sizing: border-box; }
    html, body { margin: 0; padding: 0; }
    body {
      font-family: var(--font);
      background: var(--bg);
      color: var(--text);
      font-size: 14px;
      line-height: 1.45;
      -webkit-font-smoothing: antialiased;
    }

    .tabular { font-variant-numeric: tabular-nums; }
    .mono { font-family: var(--mono); }
    .muted { color: var(--muted); }
    .hidden { display: none !important; }

    /* Top Header */
    .topbar {
      position: sticky;
      top: 0;
      z-index: 40;
      background: var(--surface);
      border-bottom: 1px solid var(--border);
    }
    .topbar-inner {
      max-width: 1280px;
      margin: 0 auto;
      padding: 0 20px;
      min-height: 60px;
      display: flex;
      align-items: center;
      gap: 16px;
      flex-wrap: wrap;
    }
    .brand {
      display: flex;
      align-items: center;
      gap: 10px;
      margin-right: 8px;
      min-width: 0;
    }
    .brand-icon {
      width: 30px;
      height: 30px;
      border-radius: 9px;
      background: linear-gradient(135deg, #2563eb, #4f46e5);
      display: flex;
      align-items: center;
      justify-content: center;
      color: #ffffff;
      flex-shrink: 0;
    }
    .brand-title {
      font-size: 14px;
      font-weight: 700;
      letter-spacing: -0.01em;
      white-space: nowrap;
      margin: 0;
    }
    .brand-sub {
      font-size: 11px;
      color: var(--muted);
      white-space: nowrap;
    }

    .nav-tabs {
      display: flex;
      align-items: center;
      gap: 4px;
      flex: 1;
      min-width: 0;
    }
    .nav-tab {
      background: transparent;
      border: none;
      color: var(--text-2);
      font-family: var(--font);
      font-size: 13px;
      font-weight: 600;
      padding: 7px 12px;
      border-radius: 8px;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      gap: 6px;
      white-space: nowrap;
      transition: background 0.15s ease, color 0.15s ease;
    }
    .nav-tab:hover { background: var(--surface-2); color: var(--text); }
    .nav-tab.active { background: var(--primary-soft); color: var(--primary); }
    .nav-count {
      font-size: 11px;
      font-weight: 700;
      padding: 1px 6px;
      border-radius: 999px;
      background: var(--danger-soft);
      color: var(--danger);
    }

    .top-actions {
      display: flex;
      align-items: center;
      gap: 8px;
      margin-left: auto;
    }
    .cloud-pill {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 5px 10px;
      border-radius: 999px;
      border: 1px solid var(--border);
      background: var(--surface-2);
      font-size: 12px;
      font-weight: 600;
      color: var(--text-2);
      white-space: nowrap;
    }
    .cloud-dot {
      width: 7px;
      height: 7px;
      border-radius: 50%;
      background: #10b981;
      flex-shrink: 0;
    }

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
      border-radius: 9px;
      font-size: 13px;
      font-weight: 600;
      border: 1px solid transparent;
      white-space: nowrap;
      text-decoration: none;
    }
    .btn:disabled { opacity: 0.55; cursor: not-allowed; }
    .btn-sm { height: 30px; padding: 0 10px; font-size: 12px; border-radius: 8px; }
    .btn-icon { width: 34px; padding: 0; }
    .btn-primary { background: var(--primary); color: #ffffff; }
    .btn-primary:hover:not(:disabled) { background: var(--primary-hover); }
    .btn-outline {
      background: var(--surface);
      border-color: var(--border);
      color: var(--text);
    }
    .btn-outline:hover:not(:disabled) { background: var(--surface-2); border-color: var(--border-strong); }
    .btn-warn {
      background: var(--warn-soft);
      border-color: rgba(245, 158, 11, 0.35);
      color: var(--warn);
    }
    .btn-warn:hover:not(:disabled) { background: rgba(245, 158, 11, 0.22); }
    .btn-danger-ghost {
      background: transparent;
      border-color: var(--border);
      color: var(--muted);
    }
    .btn-danger-ghost:hover:not(:disabled) {
      border-color: rgba(239, 68, 68, 0.4);
      background: var(--danger-soft);
      color: var(--danger);
    }
    .btn-danger {
      background: var(--danger);
      color: #ffffff;
    }
    .btn-danger:hover:not(:disabled) { opacity: 0.9; }

    /* Main Layout */
    .main {
      max-width: 1280px;
      margin: 0 auto;
      padding: 20px 20px 36px;
    }

    /* Action Header Bar */
    .subbar {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      flex-wrap: wrap;
      margin-bottom: 16px;
    }
    .backend-meta {
      display: flex;
      align-items: center;
      gap: 10px;
      flex-wrap: wrap;
      font-size: 12px;
      color: var(--muted);
    }
    .guardrail-chip {
      display: inline-flex;
      align-items: center;
      gap: 5px;
      padding: 3px 9px;
      border-radius: 999px;
      border: 1px solid var(--border);
      background: var(--surface);
      font-size: 11px;
      font-weight: 600;
      color: var(--text-2);
    }
    .dot { width: 7px; height: 7px; border-radius: 50%; display: inline-block; }
    .quick-actions {
      display: flex;
      align-items: center;
      gap: 8px;
      flex-wrap: wrap;
    }

    /* Toast Banner */
    .toast {
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 12px;
      padding: 11px 14px;
      border-radius: var(--radius-sm);
      border: 1px solid var(--border);
      background: var(--surface);
      box-shadow: var(--shadow-sm);
      margin-bottom: 16px;
      font-size: 13px;
    }
    .toast-info { border-color: rgba(37, 99, 235, 0.35); background: var(--primary-soft); color: var(--text); }
    .toast-success { border-color: rgba(16, 185, 129, 0.35); background: var(--success-soft); color: var(--text); }
    .toast-warn { border-color: rgba(245, 158, 11, 0.4); background: var(--warn-soft); color: var(--text); }
    .toast-error { border-color: rgba(239, 68, 68, 0.45); background: var(--danger-soft); color: var(--text); }
    .toast-close {
      background: transparent;
      border: none;
      color: var(--muted);
      font-size: 16px;
      line-height: 1;
      padding: 0 4px;
    }
    .toast-close:hover { color: var(--text); }

    /* Cards & Grids */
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
      gap: 12px;
      margin-bottom: 14px;
      flex-wrap: wrap;
    }
    .card-title {
      font-size: 14px;
      font-weight: 700;
      margin: 0;
      letter-spacing: -0.01em;
    }
    .card-sub {
      font-size: 12px;
      color: var(--muted);
      margin: 2px 0 0;
    }

    .kpi-grid {
      display: grid;
      grid-template-columns: repeat(4, minmax(0, 1fr));
      gap: 14px;
      margin-bottom: 16px;
    }
    .kpi-card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 16px 18px;
      box-shadow: var(--shadow-sm);
      display: flex;
      flex-direction: column;
      gap: 6px;
      min-width: 0;
    }
    .kpi-label {
      font-size: 11px;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      color: var(--muted);
    }
    .kpi-val {
      font-size: 26px;
      font-weight: 750;
      letter-spacing: -0.025em;
      line-height: 1.15;
    }
    .kpi-foot {
      font-size: 12px;
      color: var(--muted);
    }

    .status-pill {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 4px 10px;
      border-radius: 999px;
      font-size: 13px;
      font-weight: 700;
      width: fit-content;
    }
    .status-healthy { background: var(--success-soft); color: var(--success); }
    .status-warning { background: var(--warn-soft); color: var(--warn); }
    .status-high { background: var(--orange-soft); color: var(--orange); }
    .status-critical { background: var(--danger-soft); color: var(--danger); }

    /* Threshold Progress Bar */
    .guard-bar {
      position: relative;
      height: 7px;
      border-radius: 999px;
      background: var(--track);
      overflow: hidden;
      margin-top: 4px;
    }
    .guard-fill {
      height: 100%;
      width: 0%;
      border-radius: 999px;
      background: var(--success);
      transition: width 0.35s ease, background 0.25s ease;
    }
    .guard-ticks {
      display: flex;
      justify-content: space-between;
      font-size: 10px;
      color: var(--muted);
      margin-top: 3px;
    }

    /* Chart Layout */
    .charts-primary {
      display: grid;
      grid-template-columns: minmax(0, 1.65fr) minmax(0, 1fr);
      gap: 14px;
      margin-bottom: 14px;
    }
    .charts-secondary {
      display: grid;
      grid-template-columns: minmax(0, 1.15fr) minmax(0, 1fr);
      gap: 14px;
      margin-bottom: 14px;
    }
    .chart-wrap {
      position: relative;
      width: 100%;
    }
    .chart-svg {
      width: 100%;
      height: auto;
      display: block;
    }
    .chart-empty {
      position: absolute;
      inset: 0;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      text-align: center;
      padding: 16px;
      pointer-events: auto;
      background: transparent;
    }
    .chart-empty-card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 14px 18px;
      box-shadow: var(--shadow-md);
      max-width: 310px;
    }
    .chart-empty-card h4 { margin: 0 0 4px; font-size: 13px; }
    .chart-empty-card p { margin: 0 0 10px; font-size: 12px; color: var(--muted); }

    .donut-layout {
      display: flex;
      align-items: center;
      gap: 18px;
      flex-wrap: wrap;
      justify-content: center;
    }
    .donut-wrap {
      width: 184px;
      flex-shrink: 0;
    }
    .donut-legend {
      flex: 1;
      min-width: 180px;
      display: flex;
      flex-direction: column;
      gap: 8px;
    }
    .legend-row {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      padding: 6px 8px;
      border-radius: 8px;
      cursor: pointer;
      transition: background 0.15s ease;
    }
    .legend-row:hover, .legend-row.active { background: var(--surface-2); }
    .legend-left {
      display: flex;
      align-items: center;
      gap: 8px;
      min-width: 0;
      font-size: 12px;
      font-weight: 600;
    }
    .legend-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .legend-right {
      text-align: right;
      white-space: nowrap;
      font-size: 12px;
      font-weight: 700;
    }
    .legend-pct { font-size: 11px; color: var(--muted); font-weight: 500; margin-left: 5px; }

    /* Filters */
    .filter-row {
      display: flex;
      align-items: center;
      gap: 8px;
      flex-wrap: wrap;
      margin-bottom: 12px;
    }
    .filter-select, .filter-input {
      height: 32px;
      padding: 0 10px;
      border-radius: 8px;
      border: 1px solid var(--border);
      background: var(--surface);
      color: var(--text);
      font-family: var(--font);
      font-size: 12px;
    }
    .filter-input { min-width: 170px; flex: 1; max-width: 260px; }
    .filter-select:focus, .filter-input:focus {
      outline: none;
      border-color: var(--primary);
      box-shadow: 0 0 0 3px var(--primary-soft);
    }

    /* Tables */
    .table-wrap { width: 100%; overflow-x: auto; }
    table {
      width: 100%;
      border-collapse: collapse;
      font-size: 12.5px;
    }
    th {
      text-align: left;
      padding: 9px 10px;
      font-size: 11px;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      color: var(--muted);
      border-bottom: 1px solid var(--border);
      white-space: nowrap;
    }
    td {
      padding: 10px 10px;
      border-bottom: 1px solid var(--border);
      vertical-align: middle;
    }
    tr:last-child td { border-bottom: none; }
    tbody tr:hover { background: var(--surface-hover); }
    .num { text-align: right; white-space: nowrap; }
    .cat-tag {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 2px 8px;
      border-radius: 999px;
      font-size: 11.5px;
      font-weight: 600;
      background: var(--surface-2);
      color: var(--text-2);
      white-space: nowrap;
    }
    .empty-state {
      text-align: center;
      padding: 28px 16px;
      color: var(--muted);
      font-size: 13px;
    }

    /* Guardrail Status Cards */
    .guard-grid {
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 14px;
      margin-bottom: 16px;
    }
    .guard-card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 16px 18px;
      box-shadow: var(--shadow-sm);
    }
    .guard-card.triggered-warn { border-left: 4px solid #f59e0b; }
    .guard-card.triggered-high { border-left: 4px solid #f97316; }
    .guard-card.triggered-crit { border-left: 4px solid #ef4444; }
    .guard-card-top {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 8px;
      margin-bottom: 6px;
    }
    .alert-card {
      border: 1px solid var(--border);
      border-left: 4px solid var(--danger);
      border-radius: 10px;
      padding: 12px 14px;
      background: var(--surface-hover);
      margin-bottom: 10px;
    }
    .alert-card.sev-WARNING { border-left-color: #f59e0b; }
    .alert-card.sev-HIGH { border-left-color: #f97316; }
    .alert-card.sev-CRITICAL { border-left-color: #ef4444; }
    .alert-head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      flex-wrap: wrap;
      margin-bottom: 4px;
    }
    details summary {
      cursor: pointer;
      font-size: 12px;
      font-weight: 600;
      color: var(--primary);
      margin-top: 8px;
      user-select: none;
    }
    .email-preview {
      margin-top: 8px;
      padding: 10px 12px;
      border-radius: 8px;
      border: 1px solid var(--border);
      background: var(--surface);
      font-size: 12px;
    }
    pre {
      background: var(--code-bg);
      color: var(--code-text);
      padding: 12px;
      border-radius: 10px;
      overflow-x: auto;
      font-family: var(--mono);
      font-size: 11.5px;
      line-height: 1.5;
      margin: 8px 0 0;
    }

    /* Weekly Report Grid */
    .report-grid {
      display: grid;
      grid-template-columns: repeat(4, minmax(0, 1fr));
      gap: 10px;
      margin: 12px 0;
    }
    .mini-stat {
      padding: 11px 12px;
      border-radius: 10px;
      border: 1px solid var(--border);
      background: var(--surface-hover);
    }
    .mini-stat-label { font-size: 11px; color: var(--muted); font-weight: 600; }
    .mini-stat-val { font-size: 17px; font-weight: 750; margin-top: 2px; }

    /* Tooltip */
    .tooltip {
      position: fixed;
      z-index: 120;
      pointer-events: none;
      background: #0f172a;
      color: #f8fafc;
      border: 1px solid #334155;
      border-radius: 10px;
      padding: 9px 11px;
      font-size: 12px;
      line-height: 1.4;
      box-shadow: 0 10px 28px rgba(0, 0, 0, 0.35);
      max-width: 260px;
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
      background: rgba(15, 23, 42, 0.52);
      backdrop-filter: blur(3px);
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 16px;
    }
    .modal {
      width: 100%;
      max-width: 480px;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 16px;
      box-shadow: var(--shadow-lg);
      overflow: hidden;
    }
    .modal-sm { max-width: 390px; }
    .modal-head {
      padding: 16px 20px;
      border-bottom: 1px solid var(--border);
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
    }
    .modal-head h3 { margin: 0; font-size: 15px; }
    .modal-body { padding: 18px 20px; }
    .modal-foot {
      padding: 13px 20px;
      border-top: 1px solid var(--border);
      background: var(--surface-hover);
      display: flex;
      justify-content: flex-end;
      gap: 8px;
    }
    .field { margin-bottom: 13px; }
    .field label {
      display: flex;
      justify-content: space-between;
      align-items: center;
      font-size: 12px;
      font-weight: 600;
      color: var(--text-2);
      margin-bottom: 5px;
    }
    .field select, .field input {
      width: 100%;
      height: 38px;
      padding: 0 11px;
      border-radius: 9px;
      border: 1px solid var(--border-strong);
      background: var(--surface);
      color: var(--text);
      font-family: var(--font);
      font-size: 13px;
    }
    .field select:focus, .field input:focus {
      outline: none;
      border-color: var(--primary);
      box-shadow: 0 0 0 3px var(--primary-soft);
    }
    .field-grid-2 {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 12px;
    }
    .preset-row {
      display: flex;
      gap: 6px;
      flex-wrap: wrap;
      margin-top: 6px;
    }
    .preset-chip {
      border: 1px solid var(--border);
      background: var(--surface-2);
      color: var(--text-2);
      font-size: 11.5px;
      font-weight: 600;
      padding: 3px 9px;
      border-radius: 999px;
    }
    .preset-chip:hover { border-color: var(--primary); color: var(--primary); background: var(--primary-soft); }
    .preview-box {
      padding: 10px 12px;
      border-radius: 10px;
      background: var(--surface-2);
      border: 1px solid var(--border);
      font-size: 12px;
      color: var(--text-2);
    }
    .preview-box strong { color: var(--text); }

    /* Footer */
    .footer {
      max-width: 1280px;
      margin: 0 auto;
      padding: 14px 20px 28px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 8px;
      font-size: 12px;
      color: var(--muted);
      border-top: 1px solid var(--border);
    }
    .footer a { color: var(--primary); text-decoration: none; font-weight: 500; }
    .footer a:hover { text-decoration: underline; }

    /* Responsive (tuned for both desktop & side-by-side split windows) */
    @media (max-width: 980px) {
      .charts-primary, .charts-secondary { grid-template-columns: 1fr; }
      .report-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    }
    @media (max-width: 760px) {
      .kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
      .guard-grid { grid-template-columns: 1fr; }
      .topbar-inner { padding: 10px 14px; gap: 10px; }
      .brand-sub { display: none; }
      .nav-tabs { order: 3; width: 100%; overflow-x: auto; padding-bottom: 2px; }
      .main { padding: 14px 14px 28px; }
    }
    @media (max-width: 500px) {
      .kpi-grid, .field-grid-2, .report-grid { grid-template-columns: 1fr; }
      .cloud-pill-text { max-width: 76px; overflow: hidden; text-overflow: ellipsis; }
    }
  </style>
</head>
<body>
  <header class="topbar">
    <div class="topbar-inner">
      <div class="brand">
        <div class="brand-icon" aria-hidden="true">
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
            <path d="M3 3v18h18" />
            <path d="M7 16v-4" />
            <path d="M12 16V8" />
            <path d="M17 16v-6" />
          </svg>
        </div>
        <div>
          <h1 class="brand-title">Cloud Cost Visibility</h1>
          <div class="brand-sub">FinOps Guardrails &amp; Alerting</div>
        </div>
      </div>

      <nav class="nav-tabs" aria-label="Dashboard views">
        <button type="button" class="nav-tab active" data-tab="overview">Overview</button>
        <button type="button" class="nav-tab" data-tab="ledger">Cost Ledger</button>
        <button type="button" class="nav-tab" data-tab="alerts">
          Alerts &amp; Reports
          <span class="nav-count hidden" id="nav-alert-count">0</span>
        </button>
      </nav>

      <div class="top-actions">
        <span class="cloud-pill" id="cloud-pill" title="Detecting runtime backend">
          <span class="cloud-dot" id="cloud-dot"></span>
          <span class="cloud-pill-text" id="cloud-label">LOADING</span>
        </span>
        <button type="button" class="btn btn-icon btn-outline" id="theme-toggle" title="Toggle light/dark theme" aria-label="Toggle light/dark theme">
          <svg id="theme-icon-sun" class="hidden" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
            <circle cx="12" cy="12" r="4" /><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41" />
          </svg>
          <svg id="theme-icon-moon" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
            <path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z" />
          </svg>
        </button>
        <button type="button" class="btn btn-primary" id="open-record-btn">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round"><path d="M12 5v14M5 12h14"/></svg>
          Record Usage
        </button>
      </div>
    </div>
  </header>

  <main class="main">
    <div class="subbar">
      <div class="backend-meta">
        <span id="backend-desc">Connecting to FinOps storage &amp; alerting backend...</span>
        <span class="guardrail-chip"><span class="dot" style="background:#f59e0b"></span>$50</span>
        <span class="guardrail-chip"><span class="dot" style="background:#f97316"></span>$100</span>
        <span class="guardrail-chip"><span class="dot" style="background:#ef4444"></span>$200</span>
      </div>
      <div class="quick-actions">
        <button type="button" class="btn btn-sm btn-warn" id="spike-btn">Simulate Spike (+$120)</button>
        <button type="button" class="btn btn-sm btn-outline" id="weekly-quick-btn">Weekly Report</button>
        <button type="button" class="btn btn-sm btn-danger-ghost" id="open-reset-btn">Reset</button>
      </div>
    </div>

    <div id="toast" class="toast toast-info hidden" role="status">
      <span id="toast-text"></span>
      <button type="button" class="toast-close" id="toast-close" aria-label="Dismiss">&times;</button>
    </div>

    <!-- OVERVIEW TAB -->
    <section id="tab-overview">
      <div class="kpi-grid">
        <div class="kpi-card">
          <div class="kpi-label">Current Period Spend</div>
          <div class="kpi-val tabular" id="kpi-spend">$0.00</div>
          <div class="guard-bar" aria-label="Budget guardrail progress">
            <div class="guard-fill" id="kpi-guard-fill"></div>
          </div>
          <div class="guard-ticks tabular"><span>$0</span><span>$50</span><span>$100</span><span>$200+</span></div>
        </div>

        <div class="kpi-card">
          <div class="kpi-label">Threshold Status</div>
          <div style="margin-top:2px;"><span class="status-pill status-healthy" id="kpi-status">Healthy (&lt; $50)</span></div>
          <div class="kpi-foot tabular" id="kpi-status-sub">$50.00 headroom to warning</div>
        </div>

        <div class="kpi-card">
          <div class="kpi-label">Alerts Dispatched</div>
          <div class="kpi-val tabular" id="kpi-alerts">0</div>
          <div class="kpi-foot" id="kpi-alerts-sub">0 of 3 guardrails fired</div>
        </div>

        <div class="kpi-card">
          <div class="kpi-label">Weekly Trend Delta</div>
          <div class="kpi-val tabular" id="kpi-delta">+0.0%</div>
          <div class="kpi-foot tabular" id="kpi-delta-sub">Run weekly report to compare</div>
        </div>
      </div>

      <div class="charts-primary">
        <div class="card">
          <div class="card-head">
            <div>
              <h2 class="card-title">Cumulative Spend vs. Budget Guardrails</h2>
              <p class="card-sub" id="cum-sub">Real recorded usage events plotted against $50, $100, and $200 thresholds</p>
            </div>
            <span class="guardrail-chip tabular" id="cum-badge">0 events</span>
          </div>
          <div class="chart-wrap" id="cum-chart-wrap">
            <svg class="chart-svg" id="cum-svg" viewBox="0 0 680 250" role="img" aria-label="Cumulative spend line chart"></svg>
            <div class="chart-empty hidden" id="cum-empty">
              <div class="chart-empty-card">
                <h4>No cloud usage recorded yet</h4>
                <p>Record a resource cost or trigger a runaway VM spike to plot live guardrail tracking.</p>
                <div style="display:flex;gap:8px;justify-content:center;flex-wrap:wrap;">
                  <button type="button" class="btn btn-sm btn-primary" id="empty-record-btn">+ Record Usage</button>
                  <button type="button" class="btn btn-sm btn-warn" id="empty-spike-btn">Spike +$120</button>
                </div>
              </div>
            </div>
          </div>
        </div>

        <div class="card">
          <div class="card-head">
            <div>
              <h2 class="card-title">Spend by Business Category</h2>
              <p class="card-sub">Auto-mapped from raw cloud SKUs</p>
            </div>
          </div>
          <div class="donut-layout" id="donut-wrap"></div>
        </div>
      </div>

      <div class="charts-secondary">
        <div class="card">
          <div class="card-head">
            <div>
              <h2 class="card-title">Allocation by cost_center</h2>
              <p class="card-sub" id="cc-sub">Click a bar segment to cross-filter the ledger below</p>
            </div>
            <button type="button" class="btn btn-sm btn-outline hidden" id="cc-clear-btn">Clear filter</button>
          </div>
          <div class="chart-wrap">
            <svg class="chart-svg" id="cc-svg" viewBox="0 0 540 230" role="img" aria-label="Stacked bar chart by cost center"></svg>
            <div class="chart-empty hidden" id="cc-empty">
              <div class="empty-state">No cost center allocations yet.</div>
            </div>
          </div>
        </div>

        <div class="card">
          <div class="card-head">
            <div>
              <h2 class="card-title">Recent Usage Preview</h2>
              <p class="card-sub" id="recent-sub">Latest recorded events</p>
            </div>
            <button type="button" class="btn btn-sm btn-outline" id="goto-ledger-btn">Full ledger &rarr;</button>
          </div>
          <div id="overview-alert-strip" class="hidden" style="margin-bottom:10px;"></div>
          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Service &amp; Resource</th>
                  <th>Cost Center</th>
                  <th class="num">Amount</th>
                </tr>
              </thead>
              <tbody id="overview-tbody"></tbody>
            </table>
          </div>
        </div>
      </div>
    </section>

    <!-- COST LEDGER TAB -->
    <section id="tab-ledger" class="hidden">
      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">Cost Ledger</h2>
            <p class="card-sub" id="ledger-sub">Inspect, filter, and export recorded usage events</p>
          </div>
          <button type="button" class="btn btn-sm btn-outline" id="export-csv-btn">Export CSV</button>
        </div>

        <div class="filter-row">
          <input type="text" class="filter-input" id="f-search" placeholder="Search service, resource, or ID..." />
          <select class="filter-select" id="f-cc" aria-label="Filter by cost center"><option value="">All cost centers</option></select>
          <select class="filter-select" id="f-cat" aria-label="Filter by category"><option value="">All categories</option></select>
          <select class="filter-select" id="f-svc" aria-label="Filter by service"><option value="">All services</option></select>
          <button type="button" class="btn btn-sm btn-outline hidden" id="f-clear">Clear filters</button>
          <span class="muted tabular" id="f-summary" style="font-size:12px;margin-left:auto;"></span>
        </div>

        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Timestamp</th>
                <th>Resource</th>
                <th>Raw Service</th>
                <th>Business Category</th>
                <th>Cost Center</th>
                <th>Env</th>
                <th>Record ID</th>
                <th class="num">Amount (USD)</th>
              </tr>
            </thead>
            <tbody id="ledger-tbody"></tbody>
          </table>
        </div>
      </div>
    </section>

    <!-- ALERTS & REPORTS TAB -->
    <section id="tab-alerts" class="hidden">
      <div class="guard-grid" id="guard-grid"></div>

      <div class="charts-secondary" style="grid-template-columns: minmax(0, 1.05fr) minmax(0, 1fr);">
        <div class="card">
          <div class="card-head">
            <div>
              <h2 class="card-title">Dispatched Budget Alerts</h2>
              <p class="card-sub">Guardrail breach log ($50 / $100 / $200)</p>
            </div>
          </div>
          <div id="alerts-feed"></div>
        </div>

        <div class="card">
          <div class="card-head">
            <div>
              <h2 class="card-title">Weekly Comparison Delta Report</h2>
              <p class="card-sub">Compare current spend against a prior-week baseline</p>
            </div>
          </div>
          <div style="display:flex;gap:8px;align-items:flex-end;flex-wrap:wrap;margin-bottom:14px;">
            <div style="flex:1;min-width:160px;">
              <label for="baseline-usd" style="display:block;font-size:11.5px;font-weight:600;color:var(--text-2);margin-bottom:4px;">Prior Week Baseline (USD)</label>
              <input id="baseline-usd" type="number" min="0.01" step="0.01" value="42.00" class="filter-input" style="max-width:none;width:100%;height:34px;" />
            </div>
            <button type="button" class="btn btn-primary" id="weekly-run-btn">Generate Report</button>
          </div>
          <div id="weekly-content"></div>
        </div>
      </div>
    </section>
  </main>

  <footer class="footer">
    <span>Project 003 &bull; <code class="mono">multicloud-iac-100</code></span>
    <span><a href="/docs" target="_blank" rel="noopener">Swagger API Docs</a> &bull; <a href="/health" target="_blank" rel="noopener">Health JSON</a> &bull; <a href="/dashboard" target="_blank" rel="noopener">Dashboard JSON</a></span>
  </footer>

  <!-- RECORD USAGE MODAL -->
  <div class="modal-backdrop hidden" id="record-modal" role="dialog" aria-modal="true" aria-labelledby="record-modal-title">
    <div class="modal">
      <div class="modal-head">
        <h3 id="record-modal-title">Record Cloud Resource Usage</h3>
        <button type="button" class="toast-close" id="close-record-btn" aria-label="Close modal">&times;</button>
      </div>
      <form id="record-form">
        <div class="modal-body">
          <div class="field">
            <label for="m-service">
              <span>Technical Cloud Service</span>
              <span class="cat-tag" id="m-mapped-pill">Servers &amp; Compute</span>
            </label>
            <select id="m-service" required>
              <optgroup label="Servers &amp; Compute">
                <option value="Virtual Machines">Virtual Machines</option>
                <option value="Compute Engine">Compute Engine</option>
                <option value="Container Apps">Container Apps</option>
                <option value="Cloud Run">Cloud Run</option>
                <option value="App Service">App Service</option>
              </optgroup>
              <optgroup label="Customer Databases &amp; Analytics">
                <option value="Azure SQL">Azure SQL</option>
                <option value="Cosmos DB">Cosmos DB</option>
                <option value="Cloud Firestore">Cloud Firestore</option>
                <option value="Cloud SQL">Cloud SQL</option>
                <option value="BigQuery">BigQuery</option>
              </optgroup>
              <optgroup label="File Storage &amp; Backups">
                <option value="Blob Storage">Blob Storage</option>
                <option value="Cloud Storage">Cloud Storage</option>
                <option value="Azure Backup">Azure Backup</option>
              </optgroup>
              <optgroup label="Networking &amp; Security">
                <option value="Virtual Network">Virtual Network</option>
                <option value="Load Balancer">Load Balancer</option>
                <option value="Cloud NAT">Cloud NAT</option>
              </optgroup>
            </select>
          </div>

          <div class="field">
            <label for="m-amount">Spend Amount (USD)</label>
            <input id="m-amount" type="number" step="0.01" min="0.01" value="35.00" required />
            <div class="preset-row">
              <button type="button" class="preset-chip" data-preset="15">$15</button>
              <button type="button" class="preset-chip" data-preset="35">$35</button>
              <button type="button" class="preset-chip" data-preset="75">$75</button>
              <button type="button" class="preset-chip" data-preset="120">$120</button>
              <button type="button" class="preset-chip" data-preset="210">$210</button>
            </div>
          </div>

          <div class="field">
            <label for="m-resource">Resource Name</label>
            <input id="m-resource" type="text" maxlength="80" value="prod-workload-01" required />
          </div>

          <div class="field-grid-2">
            <div class="field" style="margin-bottom:0;">
              <label for="m-cc">Cost Center</label>
              <select id="m-cc">
                <option value="Core-Operations">Core-Operations</option>
                <option value="Customer-Portal">Customer-Portal</option>
                <option value="Analytics-BI">Analytics-BI</option>
              </select>
            </div>
            <div class="field" style="margin-bottom:0;">
              <label for="m-env">Environment</label>
              <select id="m-env">
                <option value="production">production</option>
                <option value="staging">staging</option>
                <option value="development">development</option>
              </select>
            </div>
          </div>

          <div class="preview-box tabular" id="m-preview" style="margin-top:14px;"></div>
        </div>
        <div class="modal-foot">
          <button type="button" class="btn btn-outline" id="cancel-record-btn">Cancel</button>
          <button type="submit" class="btn btn-primary" id="submit-record-btn">Record Usage</button>
        </div>
      </form>
    </div>
  </div>

  <!-- RESET CONFIRM MODAL -->
  <div class="modal-backdrop hidden" id="reset-modal" role="dialog" aria-modal="true" aria-labelledby="reset-modal-title">
    <div class="modal modal-sm">
      <div class="modal-head">
        <h3 id="reset-modal-title">Reset Demo Ledger?</h3>
        <button type="button" class="toast-close" id="close-reset-btn" aria-label="Close modal">&times;</button>
      </div>
      <div class="modal-body">
        <p style="margin:0;color:var(--text-2);font-size:13px;">
          This calls <code class="mono">POST /demo/reset</code> to remove all recorded cost items, alerts, and weekly delta reports from the active backend, resetting spend to <strong>$0.00</strong>.
        </p>
      </div>
      <div class="modal-foot">
        <button type="button" class="btn btn-outline" id="cancel-reset-btn">Cancel</button>
        <button type="button" class="btn btn-danger" id="confirm-reset-btn">Reset to $0.00</button>
      </div>
    </div>
  </div>

  <div class="tooltip" id="tooltip"></div>

  <script>
    (function () {
      const CATEGORY_COLORS = {
        "Servers & Compute": "#4f46e5",
        "Customer Databases & Analytics": "#0ea5e9",
        "File Storage & Backups": "#10b981",
        "Networking & Security": "#f59e0b",
        "Shared Platform & Other": "#8b5cf6"
      };
      const FALLBACK_COLORS = ["#ec4899", "#14b8a6", "#f97316", "#64748b"];

      const SERVICE_MAP = {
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
        "cloud nat": "Networking & Security"
      };

      const state = {
        activeTab: "overview",
        health: null,
        dashboard: {
          cloud: "local",
          total_spend_usd: 0,
          thresholds_usd: [50, 100, 200],
          by_business_category: {},
          alerts: [],
          latest_weekly_report: null,
          recent_records: []
        },
        filters: { search: "", costCenter: "", category: "", service: "" },
        hoverCategory: null
      };

      const $ = (id) => document.getElementById(id);

      function esc(val) {
        return String(val == null ? "" : val)
          .replace(/&/g, "&amp;")
          .replace(/</g, "&lt;")
          .replace(/>/g, "&gt;")
          .replace(/"/g, "&quot;")
          .replace(/'/g, "&#39;");
      }

      function round2(n) {
        return Math.round((Number(n || 0) + Number.EPSILON) * 100) / 100;
      }

      function fmtMoney(n) {
        return new Intl.NumberFormat("en-US", {
          style: "currency",
          currency: "USD",
          minimumFractionDigits: 2,
          maximumFractionDigits: 2
        }).format(Number(n || 0));
      }

      function catColor(cat) {
        if (CATEGORY_COLORS[cat]) return CATEGORY_COLORS[cat];
        let hash = 0;
        for (let i = 0; i < String(cat).length; i++) {
          hash = (hash * 31 + String(cat).charCodeAt(i)) >>> 0;
        }
        return FALLBACK_COLORS[hash % FALLBACK_COLORS.length];
      }

      function mapService(raw) {
        const key = String(raw || "").trim().toLowerCase();
        for (const [k, v] of Object.entries(SERVICE_MAP)) {
          if (key.includes(k)) return v;
        }
        return "Shared Platform & Other";
      }

      function fmtTimeShort(iso) {
        if (!iso) return "-";
        const d = new Date(iso);
        if (isNaN(d.getTime())) return String(iso).slice(0, 16);
        return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
      }

      function fmtDateTime(iso) {
        if (!iso) return "-";
        const d = new Date(iso);
        if (isNaN(d.getTime())) return String(iso);
        return d.toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
      }

      function sortedRecords() {
        const recs = Array.isArray(state.dashboard.recent_records) ? state.dashboard.recent_records.slice() : [];
        recs.sort((a, b) => String(a.recorded_at || "").localeCompare(String(b.recorded_at || "")));
        return recs;
      }

      function niceMax(val) {
        if (val <= 0) return 100;
        const step = val <= 100 ? 25 : val <= 300 ? 50 : val <= 1000 ? 100 : 250;
        return Math.ceil((val * 1.15) / step) * step;
      }

      /* Theme */
      function applyTheme(theme) {
        const next = theme === "dark" ? "dark" : "light";
        document.documentElement.setAttribute("data-theme", next);
        try { localStorage.setItem("ccv_theme", next); } catch {}
        $("theme-icon-sun").classList.toggle("hidden", next !== "dark");
        $("theme-icon-moon").classList.toggle("hidden", next === "dark");
      }

      /* Toast */
      let toastTimer = null;
      function showToast(msg, kind) {
        const el = $("toast");
        el.className = "toast toast-" + (kind || "info");
        $("toast-text").textContent = msg;
        if (toastTimer) clearTimeout(toastTimer);
        if (kind !== "error") {
          toastTimer = setTimeout(() => el.classList.add("hidden"), 6500);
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
        const w = tip.offsetWidth || 200;
        const h = tip.offsetHeight || 80;
        let x = evt.clientX + pad;
        let y = evt.clientY - h / 2;
        if (x + w > window.innerWidth - 10) x = evt.clientX - w - pad;
        if (y < 10) y = 10;
        if (y + h > window.innerHeight - 10) y = window.innerHeight - h - 10;
        tip.style.left = x + "px";
        tip.style.top = y + "px";
      }
      function hideTooltip() {
        tip.classList.remove("visible");
      }

      /* Tabs */
      function setTab(tab) {
        state.activeTab = tab;
        document.querySelectorAll(".nav-tab").forEach((btn) => {
          btn.classList.toggle("active", btn.dataset.tab === tab);
        });
        $("tab-overview").classList.toggle("hidden", tab !== "overview");
        $("tab-ledger").classList.toggle("hidden", tab !== "ledger");
        $("tab-alerts").classList.toggle("hidden", tab !== "alerts");
      }

      /* Filtering */
      function filteredRecords() {
        const f = state.filters;
        const q = f.search.trim().toLowerCase();
        return sortedRecords().reverse().filter((r) => {
          const cc = (r.tags && r.tags.cost_center) || "untagged";
          const cat = r.business_category || "Shared Platform & Other";
          const svc = r.raw_service || "";
          if (f.costCenter && cc !== f.costCenter) return false;
          if (f.category && cat !== f.category) return false;
          if (f.service && svc !== f.service) return false;
          if (q) {
            const hay = [r.record_id, r.resource_name, svc, cat, cc].join(" ").toLowerCase();
            if (!hay.includes(q)) return false;
          }
          return true;
        });
      }

      function hasActiveFilters() {
        const f = state.filters;
        return Boolean(f.search.trim() || f.costCenter || f.category || f.service);
      }

      function clearFilters() {
        state.filters = { search: "", costCenter: "", category: "", service: "" };
        $("f-search").value = "";
        renderAll();
      }

      function syncFilterOptions() {
        const recs = sortedRecords();
        const ccs = Array.from(new Set(recs.map((r) => (r.tags && r.tags.cost_center) || "untagged"))).sort();
        const cats = Array.from(new Set(recs.map((r) => r.business_category || "Shared Platform & Other"))).sort();
        const svcs = Array.from(new Set(recs.map((r) => r.raw_service || ""))).filter(Boolean).sort();

        if (state.filters.costCenter && !ccs.includes(state.filters.costCenter)) state.filters.costCenter = "";
        if (state.filters.category && !cats.includes(state.filters.category)) state.filters.category = "";
        if (state.filters.service && !svcs.includes(state.filters.service)) state.filters.service = "";

        const fill = (id, label, items, active) => {
          const el = $(id);
          el.innerHTML = `<option value="">${esc(label)}</option>` + items.map((v) =>
            `<option value="${esc(v)}"${v === active ? " selected" : ""}>${esc(v)}</option>`
          ).join("");
        };
        fill("f-cc", "All cost centers", ccs, state.filters.costCenter);
        fill("f-cat", "All categories", cats, state.filters.category);
        fill("f-svc", "All services", svcs, state.filters.service);
      }

      /* Render KPIs */
      function renderKPIs() {
        const d = state.dashboard;
        const total = Number(d.total_spend_usd || 0);
        const alerts = Array.isArray(d.alerts) ? d.alerts : [];
        const thresholds = Array.isArray(d.thresholds_usd) && d.thresholds_usd.length
          ? d.thresholds_usd.map(Number).sort((a, b) => a - b)
          : [50, 100, 200];

        $("kpi-spend").textContent = fmtMoney(total);

        const barPct = Math.min(100, (total / 200) * 100);
        const fill = $("kpi-guard-fill");
        fill.style.width = barPct.toFixed(1) + "%";
        fill.style.background = total >= 200 ? "#ef4444" : total >= 100 ? "#f97316" : total >= 50 ? "#f59e0b" : "#10b981";

        const st = $("kpi-status");
        const stSub = $("kpi-status-sub");
        if (total >= 200) {
          st.className = "status-pill status-critical";
          st.textContent = "Critical (>= $200)";
          stSub.textContent = fmtMoney(total - 200) + " above critical guardrail";
        } else if (total >= 100) {
          st.className = "status-pill status-high";
          st.textContent = "High (>= $100)";
          stSub.textContent = fmtMoney(200 - total) + " remaining to $200";
        } else if (total >= 50) {
          st.className = "status-pill status-warning";
          st.textContent = "Warning (>= $50)";
          stSub.textContent = fmtMoney(100 - total) + " remaining to $100";
        } else {
          st.className = "status-pill status-healthy";
          st.textContent = "Healthy (< $50)";
          stSub.textContent = fmtMoney(50 - total) + " headroom to warning";
        }

        $("kpi-alerts").textContent = String(alerts.length);
        const navBadge = $("nav-alert-count");
        navBadge.textContent = String(alerts.length);
        navBadge.classList.toggle("hidden", alerts.length === 0);

        if (alerts.length > 0) {
          const hit = alerts.map((a) => "$" + Number(a.threshold_usd || 0).toFixed(0)).join(", ");
          $("kpi-alerts-sub").textContent = "Crossed: " + hit;
        } else {
          $("kpi-alerts-sub").textContent = "0 of " + thresholds.length + " guardrails fired";
        }

        const rep = d.latest_weekly_report;
        if (rep) {
          const pct = Number(rep.total_delta_pct || 0);
          $("kpi-delta").textContent = (pct >= 0 ? "+" : "") + pct.toFixed(1) + "%";
          $("kpi-delta").style.color = pct > 20 ? "var(--danger)" : pct > 0 ? "var(--warn)" : "var(--success)";
          $("kpi-delta-sub").textContent = "Projected " + fmtMoney(rep.projected_monthly_usd) + "/mo";
        } else {
          $("kpi-delta").textContent = "+0.0%";
          $("kpi-delta").style.color = "var(--text)";
          $("kpi-delta-sub").textContent = "Run weekly report to compare";
        }
      }

      /* Render Cumulative Area/Line SVG Chart */
      function renderCumulativeChart() {
        const svg = $("cum-svg");
        const recs = sortedRecords();
        const total = Number(state.dashboard.total_spend_usd || 0);
        const thresholds = Array.isArray(state.dashboard.thresholds_usd) && state.dashboard.thresholds_usd.length
          ? state.dashboard.thresholds_usd.map(Number).sort((a, b) => a - b)
          : [50, 100, 200];

        const recentSum = round2(recs.reduce((s, r) => s + Number(r.amount_usd || 0), 0));
        const priorOffset = Math.max(0, round2(total - recentSum));

        $("cum-badge").textContent = recs.length + (recs.length === 1 ? " event" : " events");
        $("cum-sub").textContent = priorOffset > 0.005
          ? "Latest 10 records plotted from prior balance of " + fmtMoney(priorOffset)
          : "Real recorded usage events plotted against $50, $100, and $200 thresholds";

        const W = 680, H = 250;
        const pad = { t: 18, r: 52, b: 34, l: 54 };
        const plotW = W - pad.l - pad.r;
        const plotH = H - pad.t - pad.b;

        const maxVal = Math.max(total, ...thresholds, 200);
        const yMax = niceMax(maxVal);
        const yScale = (v) => pad.t + plotH - (v / yMax) * plotH;

        let out = `
          <defs>
            <linearGradient id="cumAreaGrad" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stop-color="#2563eb" stop-opacity="0.26" />
              <stop offset="100%" stop-color="#2563eb" stop-opacity="0.01" />
            </linearGradient>
          </defs>
        `;

        // Horizontal Y grid
        const ticks = 4;
        for (let i = 0; i <= ticks; i++) {
          const val = (yMax / ticks) * i;
          const y = yScale(val);
          out += `<line x1="${pad.l}" y1="${y}" x2="${W - pad.r}" y2="${y}" stroke="var(--border)" stroke-width="1" />`;
          out += `<text x="${pad.l - 8}" y="${y + 4}" text-anchor="end" fill="var(--muted)" font-size="10.5">$${Math.round(val)}</text>`;
        }

        // Threshold dashed guardrails
        const tMeta = {
          50: "#f59e0b",
          100: "#f97316",
          200: "#ef4444"
        };
        thresholds.forEach((th) => {
          const y = yScale(th);
          const color = tMeta[th] || "#64748b";
          out += `<line x1="${pad.l}" y1="${y}" x2="${W - pad.r}" y2="${y}" stroke="${color}" stroke-width="1.4" stroke-dasharray="5 4" opacity="0.9" />`;
          out += `<rect x="${W - pad.r + 5}" y="${y - 9}" width="40" height="17" rx="5" fill="${color}" opacity="0.16" />`;
          out += `<text x="${W - pad.r + 25}" y="${y + 3.5}" text-anchor="middle" fill="${color}" font-size="10" font-weight="700">$${th.toFixed(0)}</text>`;
        });

        if (recs.length === 0) {
          svg.innerHTML = out;
          $("cum-empty").classList.remove("hidden");
          return;
        }
        $("cum-empty").classList.add("hidden");

        let running = priorOffset;
        const pts = [{
          label: priorOffset > 0.005 ? "Prior" : "Start",
          cum: priorOffset,
          amount: 0,
          meta: null
        }];
        recs.forEach((r) => {
          const amt = Number(r.amount_usd || 0);
          running = round2(running + amt);
          pts.push({
            label: fmtTimeShort(r.recorded_at),
            cum: running,
            amount: amt,
            meta: r
          });
        });

        const xScale = (i) => pad.l + (i / (pts.length - 1)) * plotW;
        const linePath = pts.map((p, i) => `${i === 0 ? "M" : "L"}${xScale(i).toFixed(1)},${yScale(p.cum).toFixed(1)}`).join(" ");
        const areaPath = `${linePath} L${xScale(pts.length - 1).toFixed(1)},${yScale(0).toFixed(1)} L${xScale(0).toFixed(1)},${yScale(0).toFixed(1)} Z`;

        out += `<path d="${areaPath}" fill="url(#cumAreaGrad)" />`;
        out += `<path d="${linePath}" fill="none" stroke="#2563eb" stroke-width="2.4" stroke-linejoin="round" stroke-linecap="round" />`;

        // X labels (show up to 6 evenly spaced)
        const step = Math.max(1, Math.ceil((pts.length - 1) / 5));
        pts.forEach((p, i) => {
          if (i === 0 || i === pts.length - 1 || i % step === 0) {
            out += `<text x="${xScale(i).toFixed(1)}" y="${H - 12}" text-anchor="middle" fill="var(--muted)" font-size="10">${esc(p.label)}</text>`;
          }
        });

        // Points
        pts.forEach((p, i) => {
          const cx = xScale(i).toFixed(1);
          const cy = yScale(p.cum).toFixed(1);
          const ptColor = p.cum >= 200 ? "#ef4444" : p.cum >= 100 ? "#f97316" : p.cum >= 50 ? "#f59e0b" : "#2563eb";
          out += `<circle cx="${cx}" cy="${cy}" r="4" fill="var(--surface)" stroke="${ptColor}" stroke-width="2.2" />`;
          out += `<circle class="cum-hit" data-idx="${i}" cx="${cx}" cy="${cy}" r="12" fill="transparent" style="cursor:pointer;" />`;
        });

        svg.innerHTML = out;

        svg.querySelectorAll(".cum-hit").forEach((el) => {
          const p = pts[Number(el.dataset.idx)];
          const html = p.meta
            ? `<div class="tooltip-title">${esc(p.meta.raw_service)}</div>
               <div class="tooltip-row"><span>Category</span><strong>${esc(p.meta.business_category)}</strong></div>
               <div class="tooltip-row"><span>Cost center</span><strong>${esc((p.meta.tags && p.meta.tags.cost_center) || "untagged")}</strong></div>
               <div class="tooltip-row"><span>Added</span><strong>+${fmtMoney(p.amount)}</strong></div>
               <div class="tooltip-row"><span>Cumulative</span><strong>${fmtMoney(p.cum)}</strong></div>
               <div class="tooltip-row"><span>Recorded</span><span>${esc(fmtDateTime(p.meta.recorded_at))}</span></div>`
            : `<div class="tooltip-title">${esc(p.label)}</div>
               <div class="tooltip-row"><span>Cumulative</span><strong>${fmtMoney(p.cum)}</strong></div>`;
          el.addEventListener("mouseenter", (e) => showTooltip(e, html));
          el.addEventListener("mousemove", moveTooltip);
          el.addEventListener("mouseleave", hideTooltip);
        });
      }

      /* Render Category Donut Chart */
      function renderDonut() {
        const wrap = $("donut-wrap");
        const raw = state.dashboard.by_business_category || {};
        const entries = Object.entries(raw)
          .map(([cat, amt]) => [cat, Number(amt || 0)])
          .filter(([, amt]) => amt > 0)
          .sort((a, b) => b[1] - a[1]);

        const total = entries.reduce((s, [, v]) => s + v, 0);
        const r = 66, cx = 90, cy = 90, sw = 24;
        const circ = 2 * Math.PI * r;

        if (entries.length === 0 || total <= 0) {
          wrap.innerHTML = `
            <div class="donut-wrap">
              <svg viewBox="0 0 180 180" class="chart-svg" role="img" aria-label="Empty category donut">
                <circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="var(--track)" stroke-width="${sw}" />
                <text x="${cx}" y="${cy - 2}" text-anchor="middle" fill="var(--text)" font-size="18" font-weight="750">$0.00</text>
                <text x="${cx}" y="${cy + 16}" text-anchor="middle" fill="var(--muted)" font-size="11">Awaiting usage</text>
              </svg>
            </div>
            <div class="donut-legend">
              <div class="muted" style="font-size:12.5px;">Category breakdown appears automatically once cloud spend is recorded.</div>
            </div>
          `;
          return;
        }

        let offset = 0;
        let slices = "";
        entries.forEach(([cat, amt]) => {
          const frac = amt / total;
          const gap = entries.length > 1 ? 2 : 0;
          const seg = Math.max(0, frac * circ - gap);
          const color = catColor(cat);
          const active = state.hoverCategory === cat || state.filters.category === cat;
          const opacity = (state.hoverCategory && state.hoverCategory !== cat) ? "0.42" : "1";
          slices += `<circle class="donut-seg" data-cat="${esc(cat)}" cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="${color}" stroke-width="${active ? sw + 3 : sw}" stroke-dasharray="${seg.toFixed(2)} ${circ.toFixed(2)}" stroke-dashoffset="${(-offset).toFixed(2)}" transform="rotate(-90 ${cx} ${cy})" opacity="${opacity}" style="cursor:pointer;transition:opacity 0.15s ease,stroke-width 0.15s ease;" />`;
          offset += frac * circ;
        });

        const focusEntry = state.hoverCategory
          ? entries.find(([c]) => c === state.hoverCategory)
          : null;
        const centerTop = focusEntry ? fmtMoney(focusEntry[1]) : fmtMoney(total);
        const centerSub = focusEntry
          ? Math.round((focusEntry[1] / total) * 100) + "% share"
          : entries.length + (entries.length === 1 ? " category" : " categories");

        const legendHtml = entries.map(([cat, amt]) => {
          const pct = Math.round((amt / total) * 100);
          const active = state.filters.category === cat;
          return `
            <div class="legend-row${active ? " active" : ""}" data-cat="${esc(cat)}" title="Click to filter by ${esc(cat)}">
              <div class="legend-left">
                <span class="dot" style="background:${catColor(cat)};flex-shrink:0;"></span>
                <span class="legend-name">${esc(cat)}</span>
              </div>
              <div class="legend-right tabular">${fmtMoney(amt)}<span class="legend-pct">${pct}%</span></div>
            </div>
          `;
        }).join("");

        wrap.innerHTML = `
          <div class="donut-wrap">
            <svg viewBox="0 0 180 180" class="chart-svg" role="img" aria-label="Spend by business category donut">
              <circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="var(--track)" stroke-width="${sw}" />
              ${slices}
              <text id="donut-center-val" x="${cx}" y="${cy - 2}" text-anchor="middle" fill="var(--text)" font-size="16.5" font-weight="750">${esc(centerTop)}</text>
              <text id="donut-center-sub" x="${cx}" y="${cy + 15}" text-anchor="middle" fill="var(--muted)" font-size="10.5">${esc(centerSub)}</text>
            </svg>
          </div>
          <div class="donut-legend">${legendHtml}</div>
        `;

        wrap.querySelectorAll("[data-cat]").forEach((el) => {
          const cat = el.dataset.cat;
          const pair = entries.find(([c]) => c === cat);
          if (!pair) return;
          el.addEventListener("mouseenter", (e) => {
            state.hoverCategory = cat;
            $("donut-center-val").textContent = fmtMoney(pair[1]);
            $("donut-center-sub").textContent = Math.round((pair[1] / total) * 100) + "% share";
            showTooltip(e, `<div class="tooltip-title">${esc(cat)}</div>
              <div class="tooltip-row"><span>Spend</span><strong>${fmtMoney(pair[1])}</strong></div>
              <div class="tooltip-row"><span>Share</span><strong>${Math.round((pair[1] / total) * 100)}%</strong></div>`);
          });
          el.addEventListener("mousemove", moveTooltip);
          el.addEventListener("mouseleave", () => {
            state.hoverCategory = null;
            $("donut-center-val").textContent = fmtMoney(total);
            $("donut-center-sub").textContent = entries.length + (entries.length === 1 ? " category" : " categories");
            hideTooltip();
          });
          el.addEventListener("click", () => {
            state.filters.category = state.filters.category === cat ? "" : cat;
            renderAll();
          });
        });
      }

      /* Render Stacked Bar Chart by cost_center */
      function renderCostCenterChart() {
        const svg = $("cc-svg");
        const recs = sortedRecords();
        const total = Number(state.dashboard.total_spend_usd || 0);
        const recentSum = round2(recs.reduce((s, r) => s + Number(r.amount_usd || 0), 0));

        $("cc-clear-btn").classList.toggle("hidden", !state.filters.costCenter && !state.filters.category);
        $("cc-sub").textContent = total > recentSum + 0.005
          ? "Reflects latest 10 ledger records; click a bar to filter"
          : "Click a bar segment to cross-filter the ledger below";

        if (recs.length === 0) {
          svg.innerHTML = "";
          $("cc-empty").classList.remove("hidden");
          return;
        }
        $("cc-empty").classList.add("hidden");

        const map = {};
        recs.forEach((r) => {
          const cc = (r.tags && r.tags.cost_center) || "untagged";
          const cat = r.business_category || "Shared Platform & Other";
          if (!map[cc]) map[cc] = { total: 0, byCat: {} };
          const amt = Number(r.amount_usd || 0);
          map[cc].total = round2(map[cc].total + amt);
          map[cc].byCat[cat] = round2((map[cc].byCat[cat] || 0) + amt);
        });

        const groups = Object.entries(map).sort((a, b) => b[1].total - a[1].total);
        const W = 540, H = 230;
        const pad = { t: 18, r: 18, b: 40, l: 50 };
        const plotW = W - pad.l - pad.r;
        const plotH = H - pad.t - pad.b;

        const maxCc = Math.max(...groups.map(([, g]) => g.total), 10);
        const yMax = niceMax(maxCc);
        const yScale = (v) => pad.t + plotH - (v / yMax) * plotH;

        let out = "";
        for (let i = 0; i <= 4; i++) {
          const val = (yMax / 4) * i;
          const y = yScale(val);
          out += `<line x1="${pad.l}" y1="${y}" x2="${W - pad.r}" y2="${y}" stroke="var(--border)" stroke-width="1" />`;
          out += `<text x="${pad.l - 8}" y="${y + 4}" text-anchor="end" fill="var(--muted)" font-size="10.5">$${Math.round(val)}</text>`;
        }

        const slotW = plotW / groups.length;
        const barW = Math.min(82, Math.max(32, slotW * 0.56));
        const segments = [];

        groups.forEach(([cc, g], gi) => {
          const x = pad.l + gi * slotW + (slotW - barW) / 2;
          const barActive = !state.filters.costCenter || state.filters.costCenter === cc;
          let yBase = yScale(0);

          const cats = Object.entries(g.byCat).sort((a, b) => b[1] - a[1]);
          cats.forEach(([cat, amt]) => {
            const h = Math.max(2, (amt / yMax) * plotH);
            const yTop = yBase - h;
            const catActive = !state.filters.category || state.filters.category === cat;
            const opacity = (barActive && catActive) ? "1" : "0.28";
            const idx = segments.length;
            segments.push({ cc, cat, amt, total: g.total });
            out += `<rect class="cc-seg" data-idx="${idx}" x="${x.toFixed(1)}" y="${yTop.toFixed(1)}" width="${barW.toFixed(1)}" height="${h.toFixed(1)}" fill="${catColor(cat)}" stroke="var(--surface)" stroke-width="1.2" opacity="${opacity}" style="cursor:pointer;transition:opacity 0.15s ease;" />`;
            yBase = yTop;
          });

          out += `<text x="${(x + barW / 2).toFixed(1)}" y="${Math.max(12, yBase - 6).toFixed(1)}" text-anchor="middle" fill="var(--text-2)" font-size="10.5" font-weight="700">${esc(fmtMoney(g.total))}</text>`;
          const label = cc.length > 16 ? cc.slice(0, 14) + ".." : cc;
          out += `<text x="${(x + barW / 2).toFixed(1)}" y="${H - 16}" text-anchor="middle" fill="${barActive ? "var(--text)" : "var(--muted)"}" font-size="11" font-weight="${barActive ? "700" : "500"}">${esc(label)}</text>`;
        });

        svg.innerHTML = out;

        svg.querySelectorAll(".cc-seg").forEach((el) => {
          const s = segments[Number(el.dataset.idx)];
          const pct = Math.round((s.amt / Math.max(s.total, 0.01)) * 100);
          const html = `<div class="tooltip-title">${esc(s.cc)}</div>
            <div class="tooltip-row"><span>Category</span><strong>${esc(s.cat)}</strong></div>
            <div class="tooltip-row"><span>Segment</span><strong>${fmtMoney(s.amt)} (${pct}%)</strong></div>
            <div class="tooltip-row"><span>Group total</span><strong>${fmtMoney(s.total)}</strong></div>`;
          el.addEventListener("mouseenter", (e) => showTooltip(e, html));
          el.addEventListener("mousemove", moveTooltip);
          el.addEventListener("mouseleave", hideTooltip);
          el.addEventListener("click", () => {
            state.filters.costCenter = state.filters.costCenter === s.cc ? "" : s.cc;
            renderAll();
          });
        });
      }

      /* Render Overview Preview Table */
      function renderOverviewPreview() {
        const recs = filteredRecords();
        const show = recs.slice(0, 5);
        const totalAll = sortedRecords().length;

        $("recent-sub").textContent = hasActiveFilters()
          ? `Filtered: ${recs.length} of ${totalAll} records`
          : `Showing ${show.length} of ${totalAll} recent ledger records`;

        const alerts = Array.isArray(state.dashboard.alerts) ? state.dashboard.alerts : [];
        const strip = $("overview-alert-strip");
        if (alerts.length > 0) {
          const top = alerts[alerts.length - 1];
          strip.classList.remove("hidden");
          strip.innerHTML = `<div class="alert-card sev-${esc(top.severity)}" style="margin:0;">
            <div class="alert-head">
              <strong style="font-size:12px;">[${esc(top.severity)}] $${Number(top.threshold_usd || 0).toFixed(0)} Guardrail Crossed</strong>
              <span class="muted tabular" style="font-size:11px;">${esc(fmtDateTime(top.triggered_at))}</span>
            </div>
            <div style="font-size:12px;color:var(--text-2);">${esc(top.executive_summary)}</div>
          </div>`;
        } else {
          strip.classList.add("hidden");
          strip.innerHTML = "";
        }

        const tbody = $("overview-tbody");
        if (show.length === 0) {
          tbody.innerHTML = `<tr><td colspan="3" class="empty-state">${totalAll === 0 ? "No records yet." : "No records match the current filters."}</td></tr>`;
          return;
        }
        tbody.innerHTML = show.map((r) => {
          const cat = r.business_category || "Shared Platform & Other";
          const cc = (r.tags && r.tags.cost_center) || "untagged";
          return `
            <tr>
              <td>
                <div style="font-weight:600;display:flex;align-items:center;gap:6px;">
                  <span class="dot" style="background:${catColor(cat)};"></span>
                  <span>${esc(r.raw_service)}</span>
                </div>
                <div class="muted mono" style="font-size:11px;margin-left:13px;">${esc(r.resource_name || "prod-workload-01")}</div>
              </td>
              <td><span class="cat-tag">${esc(cc)}</span></td>
              <td class="num tabular" style="font-weight:700;">${fmtMoney(r.amount_usd)}</td>
            </tr>
          `;
        }).join("");
      }

      /* Render Full Ledger */
      function renderLedger() {
        const recs = filteredRecords();
        const totalAll = sortedRecords().length;
        const sumFiltered = round2(recs.reduce((s, r) => s + Number(r.amount_usd || 0), 0));

        $("f-clear").classList.toggle("hidden", !hasActiveFilters());
        $("f-summary").textContent = `${recs.length} of ${totalAll} shown | Subtotal: ${fmtMoney(sumFiltered)}`;
        $("ledger-sub").textContent = Number(state.dashboard.total_spend_usd || 0) > round2(sortedRecords().reduce((s, r) => s + Number(r.amount_usd || 0), 0)) + 0.005
          ? "Showing the latest 10 records returned by /dashboard (total spend includes earlier entries)."
          : "Inspect, filter, and export recorded usage events.";

        const tbody = $("ledger-tbody");
        if (recs.length === 0) {
          tbody.innerHTML = `<tr><td colspan="8" class="empty-state">${totalAll === 0 ? "No cost records yet. Click + Record Usage to ingest your first resource cost." : "No records match your active filters."}</td></tr>`;
          return;
        }
        tbody.innerHTML = recs.map((r) => {
          const cat = r.business_category || "Shared Platform & Other";
          const cc = (r.tags && r.tags.cost_center) || "untagged";
          const env = (r.tags && r.tags.environment) || "production";
          return `
            <tr>
              <td class="muted tabular" style="white-space:nowrap;">${esc(fmtDateTime(r.recorded_at))}</td>
              <td class="mono" style="font-size:11.5px;">${esc(r.resource_name || "prod-workload-01")}</td>
              <td style="font-weight:600;">${esc(r.raw_service)}</td>
              <td><span class="cat-tag"><span class="dot" style="background:${catColor(cat)};"></span>${esc(cat)}</span></td>
              <td>${esc(cc)}</td>
              <td class="muted">${esc(env)}</td>
              <td class="mono muted" style="font-size:11px;">${esc(r.record_id || "-")}</td>
              <td class="num tabular" style="font-weight:700;">${fmtMoney(r.amount_usd)}</td>
            </tr>
          `;
        }).join("");
      }

      /* Render Alerts & Reports Tab */
      function renderAlertsTab() {
        const d = state.dashboard;
        const alerts = Array.isArray(d.alerts) ? d.alerts : [];
        const thresholds = Array.isArray(d.thresholds_usd) && d.thresholds_usd.length
          ? d.thresholds_usd.map(Number).sort((a, b) => a - b)
          : [50, 100, 200];

        const labelFor = (th) => th >= 200 ? ["CRITICAL", "triggered-crit", "status-critical"]
          : th >= 100 ? ["HIGH", "triggered-high", "status-high"]
          : ["WARNING", "triggered-warn", "status-warning"];

        $("guard-grid").innerHTML = thresholds.map((th) => {
          const hit = alerts.find((a) => Number(a.threshold_usd) === th);
          const [sev, cls, pill] = labelFor(th);
          return `
            <div class="guard-card ${hit ? cls : ""}">
              <div class="guard-card-top">
                <strong class="tabular" style="font-size:16px;">$${th.toFixed(0)} Guardrail</strong>
                <span class="status-pill ${hit ? pill : "status-healthy"}" style="font-size:11px;padding:2px 8px;">
                  ${hit ? sev + " FIRED" : "ARMED"}
                </span>
              </div>
              <div class="muted tabular" style="font-size:12px;">
                ${hit
                  ? `Breached at ${fmtMoney(hit.cumulative_spend_usd)} on ${esc(fmtDateTime(hit.triggered_at))}`
                  : `Triggers automatically once cumulative spend reaches $${th.toFixed(0)}.`}
              </div>
            </div>
          `;
        }).join("");

        const feed = $("alerts-feed");
        if (alerts.length === 0) {
          feed.innerHTML = `<div class="empty-state">No budget threshold alerts triggered yet ($50 / $100 / $200).</div>`;
        } else {
          feed.innerHTML = alerts.slice().reverse().map((a) => `
            <div class="alert-card sev-${esc(a.severity)}">
              <div class="alert-head">
                <strong style="font-size:13px;">[${esc(a.severity)}] $${Number(a.threshold_usd || 0).toFixed(0)} Threshold Crossed</strong>
                <span class="guardrail-chip">${a.webhook_dispatched ? "Webhook dispatched" : "In-app log only"}</span>
              </div>
              <div style="font-size:12.5px;color:var(--text-2);margin-bottom:4px;">${esc(a.executive_summary)}</div>
              <div class="muted tabular" style="font-size:11.5px;">
                Driver: ${esc(a.trigger_category || "-")} &bull; Total: ${fmtMoney(a.cumulative_spend_usd)} &bull; ${esc(fmtDateTime(a.triggered_at))}
              </div>
              <details>
                <summary>View alert notification payload</summary>
                <div class="email-preview">
                  <div><strong>Subject:</strong> [${esc(a.severity)}] Cloud Budget Alert ($${Number(a.threshold_usd || 0).toFixed(0)} Threshold)</div>
                  <div style="margin-top:4px;color:var(--text-2);">${esc(a.executive_summary)}</div>
                  <div style="margin-top:4px;" class="muted">Alert ID: <code class="mono">${esc(a.alert_id)}</code></div>
                </div>
              </details>
            </div>
          `).join("");
        }

        const weeklyEl = $("weekly-content");
        const rep = d.latest_weekly_report;
        if (!rep) {
          weeklyEl.innerHTML = `<div class="empty-state" style="padding:18px 8px;">No weekly comparison report generated yet. Adjust the baseline above and click <strong>Generate Report</strong>.</div>`;
          return;
        }
        const pct = Number(rep.total_delta_pct || 0);
        const deltaUsd = Number(rep.total_delta_usd || 0);
        const catEntries = Object.entries(rep.by_business_category || {}).sort((a, b) => Number(b[1]) - Number(a[1]));
        const maxCat = Math.max(...catEntries.map(([, v]) => Number(v || 0)), 1);

        weeklyEl.innerHTML = `
          <div style="font-size:12.5px;color:var(--text-2);padding:10px 12px;background:var(--surface-2);border-radius:10px;border:1px solid var(--border);">
            ${esc(rep.headline)}
          </div>
          <div class="report-grid tabular">
            <div class="mini-stat">
              <div class="mini-stat-label">Current 7-Day</div>
              <div class="mini-stat-val">${fmtMoney(rep.current_week_usd)}</div>
            </div>
            <div class="mini-stat">
              <div class="mini-stat-label">Prior Baseline</div>
              <div class="mini-stat-val">${fmtMoney(rep.prior_week_usd)}</div>
            </div>
            <div class="mini-stat">
              <div class="mini-stat-label">Delta</div>
              <div class="mini-stat-val" style="color:${deltaUsd > 0 ? "var(--danger)" : "var(--success)"};">${deltaUsd >= 0 ? "+" : ""}${fmtMoney(deltaUsd)} (${pct >= 0 ? "+" : ""}${pct.toFixed(1)}%)</div>
            </div>
            <div class="mini-stat">
              <div class="mini-stat-label">Projected Monthly</div>
              <div class="mini-stat-val">${fmtMoney(rep.projected_monthly_usd)}</div>
            </div>
          </div>
          <div style="font-size:12px;margin-bottom:8px;"><strong>Top Driver:</strong> ${esc(rep.top_business_driver)}</div>
          ${catEntries.map(([cat, amt]) => `
            <div style="margin-bottom:7px;">
              <div style="display:flex;justify-content:space-between;font-size:12px;margin-bottom:3px;">
                <span>${esc(cat)}</span><strong class="tabular">${fmtMoney(amt)}</strong>
              </div>
              <div style="height:6px;background:var(--track);border-radius:999px;overflow:hidden;">
                <div style="height:100%;width:${Math.min(100, (Number(amt) / maxCat) * 100).toFixed(1)}%;background:${catColor(cat)};border-radius:999px;"></div>
              </div>
            </div>
          `).join("")}
          <details>
            <summary>Inspect raw JSON report</summary>
            <pre>${esc(JSON.stringify(rep, null, 2))}</pre>
          </details>
        `;
      }

      /* Render Everything */
      function renderAll() {
        syncFilterOptions();
        renderKPIs();
        renderCumulativeChart();
        renderDonut();
        renderCostCenterChart();
        renderOverviewPreview();
        renderLedger();
        renderAlertsTab();
        updateModalPreview();
      }

      /* Modal Helpers */
      function updateModalPreview() {
        const svc = $("m-service").value;
        const mapped = mapService(svc);
        $("m-mapped-pill").innerHTML = `<span class="dot" style="background:${catColor(mapped)};"></span>${esc(mapped)}`;

        const amt = parseFloat($("m-amount").value);
        const total = Number(state.dashboard.total_spend_usd || 0);
        const alerts = Array.isArray(state.dashboard.alerts) ? state.dashboard.alerts : [];
        const fired = new Set(alerts.map((a) => Number(a.threshold_usd)));
        const thresholds = Array.isArray(state.dashboard.thresholds_usd) && state.dashboard.thresholds_usd.length
          ? state.dashboard.thresholds_usd.map(Number).sort((a, b) => a - b)
          : [50, 100, 200];

        if (!isFinite(amt) || amt <= 0) {
          $("m-preview").textContent = "Enter a spend amount greater than $0.00.";
          return;
        }
        const nextTotal = round2(total + amt);
        const willTrigger = thresholds.filter((th) => nextTotal >= th && !fired.has(th));
        if (willTrigger.length > 0) {
          const labels = willTrigger.map((t) => "$" + t.toFixed(0)).join(", ");
          $("m-preview").innerHTML = `Projected total: <strong>${fmtMoney(nextTotal)}</strong> (will trigger <strong>${esc(labels)}</strong> alert${willTrigger.length > 1 ? "s" : ""}).`;
        } else {
          $("m-preview").innerHTML = `Projected total: <strong>${fmtMoney(nextTotal)}</strong> (no new guardrail breach).`;
        }
      }

      function openModal(id) {
        $(id).classList.remove("hidden");
        if (id === "record-modal") {
          updateModalPreview();
          $("m-service").focus();
        }
      }
      function closeModal(id) {
        $(id).classList.add("hidden");
      }

      /* API Calls */
      async function readJsonSafe(res) {
        const txt = await res.text();
        try { return JSON.parse(txt); } catch { return { detail: txt || res.statusText }; }
      }

      async function loadHealth() {
        try {
          const res = await fetch("/health");
          if (!res.ok) throw new Error("Health check failed (" + res.status + ")");
          const data = await res.json();
          state.health = data;
          const cloud = String(data.cloud || "local").toUpperCase();
          $("cloud-label").textContent = cloud;
          $("cloud-pill").title = `${data.store_backend} + ${data.automation_backend}`;
          $("backend-desc").textContent = `${cloud}: ${data.store_backend} + ${data.automation_backend}`;
        } catch (err) {
          $("cloud-label").textContent = "OFFLINE";
          $("cloud-dot").style.background = "#ef4444";
          $("backend-desc").textContent = "Unable to load /health metadata.";
        }
      }

      async function loadDashboard() {
        const res = await fetch("/dashboard");
        const data = await readJsonSafe(res);
        if (!res.ok) throw new Error(data.detail || "Failed loading dashboard");
        state.dashboard = data;
        renderAll();
      }

      async function ingestUsage(payload) {
        const res = await fetch("/costs/ingest", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload)
        });
        const data = await readJsonSafe(res);
        if (!res.ok) throw new Error(data.detail || "Cost ingestion failed");

        if (Array.isArray(data.newly_triggered_alerts) && data.newly_triggered_alerts.length > 0) {
          const list = data.newly_triggered_alerts.map((a) => "$" + Number(a.threshold_usd).toFixed(0)).join(", ");
          showToast(`ALERT DISPATCHED: Crossed ${list} threshold! Mapped '${payload.raw_service}' to '${data.record.business_category}'.`, "warn");
        } else {
          showToast(`Recorded ${fmtMoney(payload.amount_usd)} under '${data.record.business_category}' (${payload.raw_service}).`, "success");
        }
        await loadDashboard();
      }

      async function runWeeklyReport() {
        const raw = parseFloat($("baseline-usd").value || "42");
        const baseline = isFinite(raw) && raw > 0 ? raw : 42.0;
        const res = await fetch("/reports/weekly-delta", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ prior_week_baseline_usd: baseline })
        });
        const data = await readJsonSafe(res);
        if (!res.ok) throw new Error(data.detail || "Weekly report failed");
        showToast("Weekly Delta Report generated: " + data.headline, "info");
        await loadDashboard();
      }

      async function resetLedger() {
        const res = await fetch("/demo/reset", { method: "POST" });
        const data = await readJsonSafe(res);
        if (!res.ok) throw new Error(data.detail || "Reset failed");
        state.filters = { search: "", costCenter: "", category: "", service: "" };
        $("f-search").value = "";
        showToast(`Demo ledger reset (${data.deleted_items || 0} items cleared).`, "info");
        await loadDashboard();
      }

      function exportCsv() {
        const recs = filteredRecords();
        if (recs.length === 0) {
          showToast("No ledger rows to export.", "warn");
          return;
        }
        const q = (v) => '"' + String(v == null ? "" : v).replace(/"/g, '""') + '"';
        const lines = [
          ["record_id", "recorded_at", "cloud", "resource_name", "raw_service", "business_category", "cost_center", "environment", "amount_usd"].join(",")
        ];
        recs.forEach((r) => {
          lines.push([
            q(r.record_id),
            q(r.recorded_at),
            q(r.cloud),
            q(r.resource_name),
            q(r.raw_service),
            q(r.business_category),
            q((r.tags && r.tags.cost_center) || "untagged"),
            q((r.tags && r.tags.environment) || "production"),
            Number(r.amount_usd || 0).toFixed(2)
          ].join(","));
        });
        const blob = new Blob([lines.join(String.fromCharCode(10))], { type: "text/csv;charset=utf-8;" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = "cloud-cost-ledger.csv";
        document.body.appendChild(a);
        a.click();
        a.remove();
        URL.revokeObjectURL(url);
      }

      /* Wire Events */
      document.querySelectorAll(".nav-tab").forEach((btn) => {
        btn.addEventListener("click", () => setTab(btn.dataset.tab));
      });
      $("goto-ledger-btn").addEventListener("click", () => setTab("ledger"));

      $("theme-toggle").addEventListener("click", () => {
        const cur = document.documentElement.getAttribute("data-theme");
        applyTheme(cur === "dark" ? "light" : "dark");
      });

      $("toast-close").addEventListener("click", () => $("toast").classList.add("hidden"));

      $("open-record-btn").addEventListener("click", () => openModal("record-modal"));
      $("empty-record-btn").addEventListener("click", () => openModal("record-modal"));
      $("close-record-btn").addEventListener("click", () => closeModal("record-modal"));
      $("cancel-record-btn").addEventListener("click", () => closeModal("record-modal"));
      $("record-modal").addEventListener("click", (e) => {
        if (e.target === $("record-modal")) closeModal("record-modal");
      });

      $("open-reset-btn").addEventListener("click", () => openModal("reset-modal"));
      $("close-reset-btn").addEventListener("click", () => closeModal("reset-modal"));
      $("cancel-reset-btn").addEventListener("click", () => closeModal("reset-modal"));
      $("reset-modal").addEventListener("click", (e) => {
        if (e.target === $("reset-modal")) closeModal("reset-modal");
      });

      document.addEventListener("keydown", (e) => {
        if (e.key === "Escape") {
          closeModal("record-modal");
          closeModal("reset-modal");
        }
      });

      $("m-service").addEventListener("change", updateModalPreview);
      $("m-amount").addEventListener("input", updateModalPreview);
      document.querySelectorAll(".preset-chip").forEach((btn) => {
        btn.addEventListener("click", () => {
          $("m-amount").value = Number(btn.dataset.preset).toFixed(2);
          updateModalPreview();
        });
      });

      $("record-form").addEventListener("submit", async (e) => {
        e.preventDefault();
        const btn = $("submit-record-btn");
        btn.disabled = true;
        btn.textContent = "Recording...";
        try {
          await ingestUsage({
            raw_service: $("m-service").value,
            amount_usd: parseFloat($("m-amount").value),
            resource_name: $("m-resource").value.trim() || "prod-workload-01",
            tags: {
              cost_center: $("m-cc").value,
              environment: $("m-env").value
            }
          });
          closeModal("record-modal");
        } catch (err) {
          showToast(err.message || "Error recording cost usage.", "error");
        } finally {
          btn.disabled = false;
          btn.textContent = "Record Usage";
        }
      });

      const runSpike = async (btn) => {
        btn.disabled = true;
        try {
          await ingestUsage({
            raw_service: "Virtual Machines",
            amount_usd: 120.00,
            resource_name: "runaway-vm-spike-01",
            tags: { cost_center: "Core-Operations", environment: "production" }
          });
        } catch (err) {
          showToast(err.message || "Failed simulating VM spike.", "error");
        } finally {
          btn.disabled = false;
        }
      };
      $("spike-btn").addEventListener("click", () => runSpike($("spike-btn")));
      $("empty-spike-btn").addEventListener("click", () => runSpike($("empty-spike-btn")));

      const triggerWeekly = async (btn) => {
        btn.disabled = true;
        try {
          await runWeeklyReport();
          setTab("alerts");
        } catch (err) {
          showToast(err.message || "Failed generating weekly report.", "error");
        } finally {
          btn.disabled = false;
        }
      };
      $("weekly-quick-btn").addEventListener("click", () => triggerWeekly($("weekly-quick-btn")));
      $("weekly-run-btn").addEventListener("click", () => triggerWeekly($("weekly-run-btn")));

      $("confirm-reset-btn").addEventListener("click", async () => {
        const btn = $("confirm-reset-btn");
        btn.disabled = true;
        try {
          await resetLedger();
          closeModal("reset-modal");
        } catch (err) {
          showToast(err.message || "Failed resetting ledger.", "error");
        } finally {
          btn.disabled = false;
        }
      });

      $("f-search").addEventListener("input", (e) => {
        state.filters.search = e.target.value;
        renderOverviewPreview();
        renderLedger();
      });
      $("f-cc").addEventListener("change", (e) => { state.filters.costCenter = e.target.value; renderAll(); });
      $("f-cat").addEventListener("change", (e) => { state.filters.category = e.target.value; renderAll(); });
      $("f-svc").addEventListener("change", (e) => { state.filters.service = e.target.value; renderAll(); });
      $("f-clear").addEventListener("click", clearFilters);
      $("cc-clear-btn").addEventListener("click", clearFilters);
      $("export-csv-btn").addEventListener("click", exportCsv);

      /* Init */
      try {
        const saved = localStorage.getItem("ccv_theme");
        applyTheme(saved || "light");
      } catch {
        applyTheme("light");
      }
      loadHealth();
      loadDashboard().catch((err) => showToast(err.message || "Initial dashboard load failed.", "error"));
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
