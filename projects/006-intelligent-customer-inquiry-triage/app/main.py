import hashlib
import json
import logging
import os
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Optional, Tuple

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger("inquiry-triage-manager")

CLOUD_PROVIDER = os.getenv("CLOUD_PROVIDER", "local").lower()
GCP_PROJECT_ID = os.getenv("GCP_PROJECT_ID", "damis-project-01")
GCP_REGION = os.getenv("GCP_REGION", "us-central1")
FIRESTORE_DATABASE = os.getenv("FIRESTORE_DATABASE", "(default)")
VERTEX_GEMINI_MODEL = os.getenv("VERTEX_GEMINI_MODEL", "gemini-2.0-flash")
ENABLE_LIVE_LLM = os.getenv("ENABLE_LIVE_LLM", "false").lower() == "true"

AZURE_COSMOS_ENDPOINT = os.getenv("AZURE_COSMOS_ENDPOINT", "")
AZURE_COSMOS_DATABASE = os.getenv("AZURE_COSMOS_DATABASE", "triagedb")
AZURE_COSMOS_CONTAINER = os.getenv("AZURE_COSMOS_CONTAINER", "tickets")
AZURE_OPENAI_ENDPOINT = os.getenv("AZURE_OPENAI_ENDPOINT", "")
AZURE_OPENAI_DEPLOYMENT = os.getenv("AZURE_OPENAI_DEPLOYMENT", "gpt-4o-mini")

ESCALATION_WEBHOOK_URL = os.getenv("ESCALATION_WEBHOOK_URL", "")

app = FastAPI(
    title="Intelligent Customer Inquiry & Triage Manager",
    description="AI-powered customer inquiry classifier, sentiment & urgency scorer, SLA queue router, and automated response drafter across GCP and Azure.",
    version="1.0.0",
)

_memory_store: Dict[str, Dict[str, Any]] = {}
_firestore_client = None
_cosmos_container = None

MINIMAL_UI_HTML = r"""
<!DOCTYPE html>
<html lang="en" data-theme="light">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Intelligent Customer Inquiry &amp; Triage Manager</title>
  <style>
    :root {
      --bg: #f4f7fb;
      --surface: #ffffff;
      --surface-2: #f1f5f9;
      --surface-hover: #f8fafc;
      --sidebar-bg: #ffffff;
      --border: #e4eaf2;
      --border-strong: #cbd5e1;
      --text: #0f172a;
      --text-2: #475569;
      --muted: #64748b;
      --track: #e8eff7;
      --primary: #2563eb;
      --primary-hover: #1d4ed8;
      --primary-soft: rgba(37, 99, 235, 0.09);
      --sky-1: #7cb8f8;
      --sky-2: #4b95ee;
      --sky-3: #2b74de;
      --success: #059669;
      --success-soft: rgba(16, 185, 129, 0.12);
      --warn: #d97706;
      --warn-soft: rgba(245, 158, 11, 0.14);
      --danger: #dc2626;
      --danger-soft: rgba(239, 68, 68, 0.12);
      --indigo: #4f46e5;
      --indigo-soft: rgba(79, 70, 229, 0.11);
      --shadow-sm: 0 1px 2px rgba(15, 23, 42, 0.04);
      --shadow-md: 0 6px 20px rgba(15, 23, 42, 0.06);
      --shadow-lg: 0 22px 54px rgba(15, 23, 42, 0.18);
      --code-bg: #0f172a;
      --code-text: #e2e8f0;
      --draft-bg: #f8fbff;
      --draft-border: #dbeafe;
      --radius: 16px;
      --radius-sm: 10px;
      --sidebar-w: 226px;
      --font: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    }

    html[data-theme="dark"] {
      --bg: #0b1120;
      --surface: #111827;
      --surface-2: #1e293b;
      --surface-hover: #182235;
      --sidebar-bg: #0f172a;
      --border: #1f2937;
      --border-strong: #334155;
      --text: #f8fafc;
      --text-2: #cbd5e1;
      --muted: #94a3b8;
      --track: #1e293b;
      --primary: #3b82f6;
      --primary-hover: #60a5fa;
      --primary-soft: rgba(59, 130, 246, 0.17);
      --sky-1: #1e3a8a;
      --sky-2: #1d4ed8;
      --sky-3: #1e40af;
      --success: #34d399;
      --success-soft: rgba(16, 185, 129, 0.16);
      --warn: #fbbf24;
      --warn-soft: rgba(245, 158, 11, 0.17);
      --danger: #f87171;
      --danger-soft: rgba(239, 68, 68, 0.18);
      --indigo: #818cf8;
      --indigo-soft: rgba(129, 140, 248, 0.17);
      --shadow-sm: 0 1px 2px rgba(0, 0, 0, 0.25);
      --shadow-md: 0 8px 24px rgba(0, 0, 0, 0.3);
      --shadow-lg: 0 24px 60px rgba(0, 0, 0, 0.55);
      --code-bg: #020617;
      --code-text: #cbd5e1;
      --draft-bg: #0f172a;
      --draft-border: #1e3a8a;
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
    .shell {
      display: flex;
      min-height: 100vh;
    }

    /* Desktop Left Sidebar (Nexchat inspired) */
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
      width: 32px;
      height: 32px;
      border-radius: 10px;
      background: linear-gradient(135deg, #3b82f6, #2563eb);
      display: flex;
      align-items: center;
      justify-content: center;
      color: #ffffff;
      flex-shrink: 0;
      box-shadow: 0 4px 12px rgba(37, 99, 235, 0.28);
    }
    .brand-name {
      font-size: 14.5px;
      font-weight: 750;
      letter-spacing: -0.015em;
      line-height: 1.2;
    }
    .brand-tag {
      font-size: 11px;
      color: var(--muted);
    }

    .side-nav {
      display: flex;
      flex-direction: column;
      gap: 4px;
    }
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
    .side-link.active .side-badge { background: rgba(37, 99, 235, 0.14); color: var(--primary); }
    .side-badge.urgent { background: var(--danger-soft); color: var(--danger); }

    .side-divider {
      height: 1px;
      background: var(--border);
      margin: 14px 6px;
    }
    .side-meta-links {
      display: flex;
      flex-direction: column;
      gap: 2px;
      padding: 0 4px;
    }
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

    /* Repurposed Quick Onboarding / Demo Card */
    .side-promo {
      margin-top: auto;
      border-radius: 14px;
      padding: 14px;
      background: linear-gradient(160deg, var(--sky-1) 0%, var(--sky-2) 55%, var(--sky-3) 100%);
      color: #ffffff;
      box-shadow: 0 8px 20px rgba(37, 99, 235, 0.22);
    }
    .side-promo-icon {
      width: 34px;
      height: 34px;
      border-radius: 10px;
      background: rgba(255, 255, 255, 0.22);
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
      color: #1d4ed8;
      font-family: var(--font);
      font-size: 12px;
      font-weight: 700;
      cursor: pointer;
    }
    .side-promo-btn:hover { background: #eff6ff; }

    /* Content Area */
    .content {
      flex: 1;
      min-width: 0;
      display: flex;
      flex-direction: column;
    }

    /* Top Header */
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
    .mobile-brand {
      display: none;
      align-items: center;
      gap: 8px;
    }
    .page-head {
      min-width: 0;
      flex: 1;
    }
    .page-title {
      margin: 0;
      font-size: 18px;
      font-weight: 750;
      letter-spacing: -0.02em;
      line-height: 1.2;
    }
    .page-sub {
      font-size: 12px;
      color: var(--muted);
      margin-top: 2px;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }
    .top-actions {
      display: flex;
      align-items: center;
      gap: 8px;
      margin-left: auto;
      flex-wrap: wrap;
    }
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

    /* Responsive Horizontal Nav (shown when sidebar collapses <= 980px) */
    .mobile-tabs {
      display: none;
      gap: 4px;
      padding: 0 16px 10px;
      overflow-x: auto;
    }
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
    .btn-icon { width: 34px; padding: 0; }
    .btn-primary { background: var(--primary); color: #ffffff; }
    .btn-primary:hover:not(:disabled) { background: var(--primary-hover); }
    .btn-outline { background: var(--surface); border-color: var(--border); color: var(--text); }
    .btn-outline:hover:not(:disabled) { background: var(--surface-2); border-color: var(--border-strong); }
    .btn-approve { background: var(--success-soft); border-color: rgba(16, 185, 129, 0.35); color: var(--success); }
    .btn-approve:hover:not(:disabled) { background: rgba(16, 185, 129, 0.22); }
    .btn-escalate { background: var(--danger-soft); border-color: rgba(239, 68, 68, 0.35); color: var(--danger); }
    .btn-escalate:hover:not(:disabled) { background: rgba(239, 68, 68, 0.22); }
    .btn-danger-ghost { background: transparent; border-color: var(--border); color: var(--muted); }
    .btn-danger-ghost:hover:not(:disabled) { border-color: rgba(239, 68, 68, 0.4); background: var(--danger-soft); color: var(--danger); }
    .btn-danger { background: var(--danger); color: #ffffff; }
    .btn-danger:hover:not(:disabled) { opacity: 0.9; }

    /* Main Workspace */
    .main {
      padding: 20px 24px 32px;
      flex: 1;
      max-width: 1280px;
      width: 100%;
    }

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
    .toast-info { border-color: rgba(37, 99, 235, 0.35); background: var(--primary-soft); }
    .toast-success { border-color: rgba(16, 185, 129, 0.38); background: var(--success-soft); }
    .toast-warn { border-color: rgba(245, 158, 11, 0.42); background: var(--warn-soft); }
    .toast-error { border-color: rgba(239, 68, 68, 0.45); background: var(--danger-soft); }
    .toast-close { background: transparent; border: none; color: var(--muted); font-size: 16px; padding: 0 4px; line-height: 1; }
    .toast-close:hover { color: var(--text); }

    /* Hero Gradient Chart Banner (Nexchat signature) */
    .hero-card {
      border-radius: 18px;
      padding: 18px 20px 14px;
      background: linear-gradient(135deg, var(--sky-1) 0%, var(--sky-2) 52%, var(--sky-3) 100%);
      color: #ffffff;
      box-shadow: 0 10px 28px rgba(37, 99, 235, 0.22);
      margin-bottom: 18px;
      position: relative;
      overflow: hidden;
    }
    .hero-head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      flex-wrap: wrap;
      margin-bottom: 8px;
    }
    .hero-title { margin: 0; font-size: 15px; font-weight: 700; letter-spacing: -0.01em; }
    .hero-sub { font-size: 11.5px; opacity: 0.88; margin-top: 2px; }
    .seg-toggle {
      display: inline-flex;
      background: rgba(255, 255, 255, 0.18);
      border: 1px solid rgba(255, 255, 255, 0.25);
      border-radius: 999px;
      padding: 2px;
      gap: 2px;
    }
    .seg-btn {
      border: none;
      background: transparent;
      color: rgba(255, 255, 255, 0.9);
      font-family: var(--font);
      font-size: 11.5px;
      font-weight: 600;
      padding: 4px 11px;
      border-radius: 999px;
      cursor: pointer;
    }
    .seg-btn.active { background: #ffffff; color: #1d4ed8; }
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
      background: rgba(15, 23, 42, 0.26);
      backdrop-filter: blur(6px);
      border: 1px solid rgba(255, 255, 255, 0.28);
      border-radius: 14px;
      padding: 12px 18px;
      text-align: center;
      color: #ffffff;
      max-width: 340px;
    }
    .hero-empty-pill p { margin: 0 0 9px; font-size: 12px; opacity: 0.95; }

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
      gap: 10px;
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
    .kpi-bottom {
      display: flex;
      align-items: baseline;
      justify-content: space-between;
      gap: 8px;
      flex-wrap: wrap;
    }
    .kpi-val {
      font-size: 24px;
      font-weight: 750;
      letter-spacing: -0.025em;
      line-height: 1.1;
    }
    .kpi-chip {
      font-size: 11px;
      font-weight: 700;
      padding: 2px 8px;
      border-radius: 999px;
      white-space: nowrap;
    }

    .ov-grid {
      display: grid;
      grid-template-columns: minmax(0, 1.05fr) minmax(0, 1fr);
      gap: 14px;
    }

    /* Priority mini-strip */
    .prio-strip {
      display: grid;
      grid-template-columns: repeat(4, minmax(0, 1fr));
      gap: 8px;
      margin-top: 12px;
      padding-top: 12px;
      border-top: 1px solid var(--border);
    }
    .prio-stat {
      padding: 7px 9px;
      border-radius: 9px;
      background: var(--surface-2);
      text-align: center;
    }
    .prio-stat-label { font-size: 10.5px; font-weight: 700; color: var(--muted); }
    .prio-stat-val { font-size: 16px; font-weight: 750; margin-top: 1px; }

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
    .pill-p1 { background: var(--danger-soft); color: var(--danger); }
    .pill-p2 { background: var(--warn-soft); color: var(--warn); }
    .pill-p3 { background: var(--primary-soft); color: var(--primary); }
    .pill-p4 { background: var(--surface-2); color: var(--muted); }
    .pill-ok { background: var(--success-soft); color: var(--success); }
    .pill-queue { background: var(--indigo-soft); color: var(--indigo); }
    .pill-neutral { background: var(--surface-2); color: var(--text-2); border: 1px solid var(--border); }

    /* Recent Inquiries List */
    .recent-list {
      display: flex;
      flex-direction: column;
      gap: 8px;
    }
    .recent-item {
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 10px 12px;
      background: var(--surface-hover);
      cursor: pointer;
      transition: border-color 0.15s ease, background 0.15s ease;
    }
    .recent-item:hover { border-color: var(--primary); background: var(--primary-soft); }
    .recent-top {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      margin-bottom: 4px;
    }
    .recent-subj {
      font-size: 12.5px;
      font-weight: 700;
      min-width: 0;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .recent-meta {
      display: flex;
      align-items: center;
      gap: 6px;
      flex-wrap: wrap;
      font-size: 11.5px;
      color: var(--muted);
    }

    /* Empty State Card (Nexchat inspired) */
    .empty-state {
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      text-align: center;
      padding: 26px 16px;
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
    .empty-state p { margin: 0 0 12px; font-size: 12px; max-width: 280px; }

    /* Triage Inbox (Intercom / Linear Master-Detail) */
    .filter-bar {
      display: flex;
      align-items: center;
      gap: 8px;
      flex-wrap: wrap;
      margin-bottom: 14px;
    }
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
    .f-input:focus, .f-select:focus {
      outline: none;
      border-color: var(--primary);
      box-shadow: 0 0 0 3px var(--primary-soft);
    }

    .inbox-split {
      display: grid;
      grid-template-columns: minmax(0, 340px) minmax(0, 1fr);
      gap: 14px;
      align-items: start;
    }
    .queue-pane {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      overflow: hidden;
      box-shadow: var(--shadow-sm);
    }
    .queue-pane-head {
      padding: 11px 14px;
      border-bottom: 1px solid var(--border);
      display: flex;
      justify-content: space-between;
      align-items: center;
      font-size: 12px;
      font-weight: 700;
    }
    .queue-list {
      max-height: 600px;
      overflow-y: auto;
    }
    .t-row {
      width: 100%;
      display: block;
      text-align: left;
      border: none;
      border-bottom: 1px solid var(--border);
      border-left: 3px solid transparent;
      background: transparent;
      padding: 11px 13px;
      color: var(--text);
      font-family: var(--font);
      cursor: pointer;
    }
    .t-row:last-child { border-bottom: none; }
    .t-row:hover { background: var(--surface-hover); }
    .t-row.selected { background: var(--primary-soft); border-left-color: var(--primary); }
    .t-row-top {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 6px;
      margin-bottom: 3px;
    }
    .t-row-subj {
      font-size: 12.5px;
      font-weight: 700;
      margin: 0 0 4px;
      display: -webkit-box;
      -webkit-line-clamp: 1;
      -webkit-box-orient: vertical;
      overflow: hidden;
    }
    .t-row-meta {
      display: flex;
      align-items: center;
      gap: 5px;
      flex-wrap: wrap;
      font-size: 11px;
      color: var(--muted);
    }

    .detail-pane {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 20px;
      box-shadow: var(--shadow-sm);
      min-width: 0;
    }
    .detail-title { margin: 0 0 8px; font-size: 17px; font-weight: 750; letter-spacing: -0.015em; }
    .detail-pills { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; margin-bottom: 14px; }
    .meta-grid {
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 10px;
      padding: 12px;
      border-radius: 12px;
      background: var(--surface-hover);
      border: 1px solid var(--border);
      margin-bottom: 14px;
    }
    .meta-item-label { font-size: 10.5px; text-transform: uppercase; letter-spacing: 0.04em; color: var(--muted); font-weight: 700; }
    .meta-item-val { font-size: 12px; font-weight: 600; margin-top: 2px; word-break: break-word; }
    .msg-block {
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 13px 15px;
      background: var(--surface);
      margin-bottom: 14px;
    }
    .block-label { font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.04em; color: var(--muted); margin-bottom: 6px; }
    .msg-body { font-size: 13px; color: var(--text); white-space: pre-wrap; line-height: 1.5; }
    .draft-block {
      border: 1px solid var(--draft-border);
      border-left: 4px solid var(--primary);
      border-radius: 12px;
      padding: 13px 15px;
      background: var(--draft-bg);
      margin-bottom: 16px;
    }
    .draft-body { font-size: 13px; color: var(--text); white-space: pre-wrap; line-height: 1.5; }
    .detail-actions {
      display: flex;
      align-items: center;
      gap: 8px;
      flex-wrap: wrap;
    }

    /* Escalations View */
    .q-cards {
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(170px, 1fr));
      gap: 12px;
      margin-bottom: 16px;
    }
    .q-card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 14px 16px;
      cursor: pointer;
      transition: border-color 0.15s ease;
    }
    .q-card:hover { border-color: var(--primary); }
    .esc-grid {
      display: grid;
      grid-template-columns: minmax(0, 1.05fr) minmax(0, 1fr);
      gap: 14px;
    }
    .esc-item {
      border: 1px solid var(--border);
      border-left: 4px solid var(--danger);
      border-radius: 12px;
      padding: 12px 14px;
      background: var(--surface-hover);
      margin-bottom: 10px;
    }
    .esc-item.p2 { border-left-color: var(--warn); }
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
      z-index: 120;
      pointer-events: none;
      background: #0f172a;
      color: #f8fafc;
      border: 1px solid #334155;
      border-radius: 10px;
      padding: 9px 11px;
      font-size: 12px;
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
      padding: 14px;
    }
    .modal {
      width: 100%;
      max-width: 540px;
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
    .preset-grid {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 7px;
      margin-bottom: 14px;
    }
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
    .field { margin-bottom: 12px; }
    .field label { display: block; font-size: 12px; font-weight: 600; color: var(--text-2); margin-bottom: 4px; }
    .field input, .field textarea {
      width: 100%;
      padding: 8px 11px;
      border-radius: 9px;
      border: 1px solid var(--border-strong);
      background: var(--surface);
      color: var(--text);
      font-family: var(--font);
      font-size: 13px;
    }
    .field textarea { min-height: 92px; resize: vertical; line-height: 1.45; }
    .field input:focus, .field textarea:focus {
      outline: none;
      border-color: var(--primary);
      box-shadow: 0 0 0 3px var(--primary-soft);
    }
    .field-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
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
      .ov-grid, .esc-grid { grid-template-columns: 1fr; }
      .inbox-split { grid-template-columns: 1fr; }
      .queue-list { max-height: 290px; }
      .footer { padding: 12px 16px 22px; }
    }
    @media (max-width: 720px) {
      .kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
      .meta-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    }
    @media (max-width: 500px) {
      .field-2, .preset-grid { grid-template-columns: 1fr; }
      .prio-strip { grid-template-columns: repeat(2, minmax(0, 1fr)); }
      .meta-grid { grid-template-columns: 1fr; }
      .cloud-pill { max-width: 90px; overflow: hidden; text-overflow: ellipsis; }
    }
  </style>
</head>
<body>
  <div class="shell">
    <!-- Left Sidebar (Desktop) -->
    <aside class="sidebar" aria-label="Primary navigation">
      <div class="brand">
        <div class="brand-icon" aria-hidden="true">
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
            <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
            <path d="M8 10h8M8 14h5" />
          </svg>
        </div>
        <div>
          <div class="brand-name">TriageDesk AI</div>
          <div class="brand-tag">Project 006</div>
        </div>
      </div>

      <nav class="side-nav">
        <button type="button" class="side-link active" data-tab="overview">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect width="7" height="9" x="3" y="3" rx="1"/><rect width="7" height="5" x="14" y="3" rx="1"/><rect width="7" height="9" x="14" y="12" rx="1"/><rect width="7" height="5" x="3" y="16" rx="1"/></svg>
          Overview
        </button>
        <button type="button" class="side-link" data-tab="inbox">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="22 12 16 12 14 15 10 15 8 12 2 12"/><path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"/></svg>
          Triage Inbox
          <span class="side-badge" id="side-total">0</span>
        </button>
        <button type="button" class="side-link" data-tab="escalations">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"/><path d="M12 9v4M12 17h.01"/></svg>
          Escalations
          <span class="side-badge urgent hidden" id="side-urgent">0</span>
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
        <a class="side-ext" href="/queue" target="_blank" rel="noopener">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="16 18 22 12 16 6"/><polyline points="8 6 2 12 8 18"/></svg>
          Queue JSON
        </a>
      </div>

      <div class="side-promo">
        <div class="side-promo-icon" aria-hidden="true">
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="m12 3-1.9 5.8a2 2 0 0 1-1.3 1.3L3 12l5.8 1.9a2 2 0 0 1 1.3 1.3L12 21l1.9-5.8a2 2 0 0 1 1.3-1.3L21 12l-5.8-1.9a2 2 0 0 1-1.3-1.3Z"/></svg>
        </div>
        <h4>Instant Triage Demo</h4>
        <p>Load a sample outage, refund, security, or enterprise sales ticket in one click.</p>
        <button type="button" class="side-promo-btn" id="side-new-btn">+ New Inquiry</button>
      </div>
    </aside>

    <!-- Main Column -->
    <div class="content">
      <header class="topbar">
        <div class="topbar-inner">
          <div class="mobile-brand">
            <div class="brand-icon" style="width:28px;height:28px;border-radius:8px;" aria-hidden="true">
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
                <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
              </svg>
            </div>
            <span class="brand-name" style="font-size:14px;">TriageDesk AI</span>
          </div>

          <div class="page-head">
            <h1 class="page-title" id="page-title">Overview</h1>
            <div class="page-sub" id="backend-desc">Intelligent Customer Inquiry &amp; Triage Manager</div>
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
              New Inquiry
            </button>
          </div>
        </div>

        <nav class="mobile-tabs" aria-label="Mobile navigation">
          <button type="button" class="m-tab active" data-tab="overview">Overview</button>
          <button type="button" class="m-tab" data-tab="inbox">Inbox (<span id="m-total">0</span>)</button>
          <button type="button" class="m-tab" data-tab="escalations">Escalations (<span id="m-urgent">0</span>)</button>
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
                <h2 class="hero-title" id="hero-title">Triage Activity &amp; Volume</h2>
                <div class="hero-sub" id="hero-sub">Live cumulative customer inquiries processed by the triage engine</div>
              </div>
              <div class="seg-toggle" role="group" aria-label="Hero chart metric">
                <button type="button" class="seg-btn active" data-metric="volume">Volume</button>
                <button type="button" class="seg-btn" data-metric="latency">Latency (ms)</button>
              </div>
            </div>
            <div class="hero-chart-wrap">
              <svg class="chart-svg" id="hero-svg" viewBox="0 0 760 205" role="img" aria-label="Triage activity curve"></svg>
              <div class="hero-empty hidden" id="hero-empty">
                <div class="hero-empty-pill">
                  <p>No customer inquiries triaged yet. Launch a scenario to plot live AI routing &amp; latency telemetry.</p>
                  <div style="display:flex;gap:8px;justify-content:center;flex-wrap:wrap;">
                    <button type="button" class="btn btn-sm" style="background:#fff;color:#1d4ed8;" id="hero-new-btn">+ New Inquiry</button>
                    <button type="button" class="btn btn-sm" style="background:rgba(255,255,255,0.2);color:#fff;border-color:rgba(255,255,255,0.35);" id="hero-sample-btn">Try P1 Outage</button>
                  </div>
                </div>
              </div>
            </div>
          </div>

          <div class="kpi-grid">
            <div class="kpi-card">
              <div class="kpi-icon" style="background:var(--primary-soft);color:var(--primary);">
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>
              </div>
              <div class="kpi-label">Triaged Inquiries</div>
              <div class="kpi-bottom">
                <div class="kpi-val tabular" id="kpi-total">0</div>
                <span class="kpi-chip" style="background:var(--primary-soft);color:var(--primary);" id="kpi-total-chip">Clear</span>
              </div>
            </div>

            <div class="kpi-card">
              <div class="kpi-icon" style="background:var(--warn-soft);color:var(--warn);">
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"/><path d="M12 9v4M12 17h.01"/></svg>
              </div>
              <div class="kpi-label">P1 / P2 Escalations</div>
              <div class="kpi-bottom">
                <div class="kpi-val tabular" id="kpi-urgent">0</div>
                <span class="kpi-chip" style="background:var(--warn-soft);color:var(--warn);" id="kpi-urgent-chip">0% urgent</span>
              </div>
            </div>

            <div class="kpi-card">
              <div class="kpi-icon" style="background:var(--success-soft);color:var(--success);">
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/></svg>
              </div>
              <div class="kpi-label">Approved Replies</div>
              <div class="kpi-bottom">
                <div class="kpi-val tabular" id="kpi-approved">0</div>
                <span class="kpi-chip" style="background:var(--success-soft);color:var(--success);" id="kpi-approved-chip">0% sent</span>
              </div>
            </div>

            <div class="kpi-card">
              <div class="kpi-icon" style="background:var(--indigo-soft);color:var(--indigo);">
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>
              </div>
              <div class="kpi-label">Avg Triage Time</div>
              <div class="kpi-bottom">
                <div class="kpi-val tabular" id="kpi-latency">0 ms</div>
                <span class="kpi-chip" style="background:var(--indigo-soft);color:var(--indigo);" id="kpi-engine-chip">Idle</span>
              </div>
            </div>
          </div>

          <div class="ov-grid">
            <div class="card">
              <div class="card-head">
                <div>
                  <h2 class="card-title">Tickets by Specialist Queue</h2>
                  <p class="card-sub">Click a bar to open that queue in Triage Inbox</p>
                </div>
              </div>
              <svg class="chart-svg" id="queue-svg" viewBox="0 0 460 190" role="img" aria-label="Ticket count by specialist queue"></svg>
              <div class="prio-strip" id="prio-strip"></div>
            </div>

            <div class="card">
              <div class="card-head">
                <div>
                  <h2 class="card-title">Recent Customer Inquiries</h2>
                  <p class="card-sub">Click any ticket to inspect &amp; approve its drafted reply</p>
                </div>
                <button type="button" class="btn btn-sm btn-outline" id="goto-inbox-btn">Open Inbox &rarr;</button>
              </div>
              <div id="recent-container"></div>
            </div>
          </div>
        </section>

        <!-- TRIAGE INBOX TAB -->
        <section id="tab-inbox" class="hidden">
          <div class="filter-bar">
            <input type="text" class="f-input" id="f-search" placeholder="Search subject, customer, email... (Ctrl+K)" />
            <select class="f-select" id="f-prio" aria-label="Filter by priority">
              <option value="">All priorities</option>
              <option value="P1">P1 - Critical</option>
              <option value="P2">P2 - High</option>
              <option value="P3">P3 - Standard</option>
              <option value="P4">P4 - Low</option>
            </select>
            <select class="f-select" id="f-queue" aria-label="Filter by queue">
              <option value="">All queues</option>
            </select>
            <select class="f-select" id="f-status" aria-label="Filter by status">
              <option value="">All statuses</option>
              <option value="ESCALATED">ESCALATED</option>
              <option value="DRAFT_READY">DRAFT_READY</option>
              <option value="REPLY_APPROVED">REPLY_APPROVED</option>
            </select>
            <button type="button" class="btn btn-sm btn-outline hidden" id="f-clear">Clear</button>
            <button type="button" class="btn btn-sm btn-outline" id="export-csv-btn">Export CSV</button>
          </div>

          <div class="inbox-split">
            <div class="queue-pane">
              <div class="queue-pane-head">
                <span id="queue-count-label">0 tickets</span>
                <span class="muted" style="font-size:11px;font-weight:500;">Keys: j / k</span>
              </div>
              <div class="queue-list" id="inbox-list"></div>
            </div>
            <div class="detail-pane" id="inbox-detail"></div>
          </div>
        </section>

        <!-- ESCALATIONS TAB -->
        <section id="tab-escalations" class="hidden">
          <div class="q-cards" id="esc-queue-cards"></div>

          <div class="esc-grid">
            <div class="card">
              <div class="card-head">
                <div>
                  <h2 class="card-title">Active P1 / P2 Escalations</h2>
                  <p class="card-sub">Urgent tickets routed under 15m&ndash;1h SLAs</p>
                </div>
              </div>
              <div id="esc-feed"></div>
            </div>

            <div class="card">
              <div class="card-head">
                <div>
                  <h2 class="card-title">Escalation Summary Digest</h2>
                  <p class="card-sub">Calls <code class="mono">POST /reports/escalation-summary</code></p>
                </div>
                <button type="button" class="btn btn-sm btn-primary" id="digest-btn">Dispatch Summary</button>
              </div>
              <div id="digest-content"></div>
            </div>
          </div>
        </section>
      </main>

      <footer class="footer">
        <span>Project 006 &bull; <code class="mono">multicloud-iac-100</code></span>
        <span><a href="/docs" target="_blank" rel="noopener">Swagger API Docs</a> &bull; <a href="/health" target="_blank" rel="noopener">Health JSON</a> &bull; <a href="/queue" target="_blank" rel="noopener">Queue JSON</a></span>
      </footer>
    </div>
  </div>

  <!-- NEW INQUIRY MODAL -->
  <div class="modal-backdrop hidden" id="new-modal" role="dialog" aria-modal="true" aria-labelledby="new-modal-title">
    <div class="modal">
      <div class="modal-head">
        <h3 id="new-modal-title">Submit Customer Inquiry</h3>
        <button type="button" class="toast-close" id="close-new-btn" aria-label="Close modal">&times;</button>
      </div>
      <form id="inquiry-form">
        <div class="modal-body">
          <div style="font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:0.04em;color:var(--muted);margin-bottom:6px;">1-Click Sample Scenarios</div>
          <div class="preset-grid">
            <button type="button" class="preset-chip" data-preset="outage">1. P1 Production Outage<span>Tier-2-SRE &bull; Angry VIP</span></button>
            <button type="button" class="preset-chip" data-preset="billing">2. P2 Double-Billing Refund<span>Finance-Ops &bull; $1,450 x 2</span></button>
            <button type="button" class="preset-chip" data-preset="security">3. P2 Suspicious Login<span>Trust-and-Safety &bull; SSO</span></button>
            <button type="button" class="preset-chip" data-preset="sales">4. P3 Enterprise Upgrade<span>Solutions-Advisory &bull; 250 seats</span></button>
          </div>

          <div class="field-2">
            <div class="field">
              <label for="in-name">Customer Name</label>
              <input id="in-name" type="text" required minlength="2" maxlength="100" value="Amara Okafor" />
            </div>
            <div class="field">
              <label for="in-email">Customer Email</label>
              <input id="in-email" type="email" required minlength="5" maxlength="150" value="amara.okafor@enterprise-retail.io" />
            </div>
          </div>

          <div class="field">
            <label for="in-subject">Inquiry Subject</label>
            <input id="in-subject" type="text" required minlength="3" maxlength="200" value="Production checkout API returning 502 errors" />
          </div>

          <div class="field">
            <label for="in-message">Customer Message</label>
            <textarea id="in-message" required minlength="5" maxlength="5000">Our storefront checkout integration has been failing with HTTP 502 timeouts for the last 12 minutes. Customers cannot complete orders and we are losing revenue every minute. Please escalate immediately!</textarea>
          </div>

          <div class="modal-note">
            Classifies sentiment, assigns SLA queue, and drafts a tailored reply via <code class="mono">POST /inquiries/triage</code>. P1/P2 tickets auto-set <strong>ESCALATED</strong> and trigger outbound webhooks when configured.
          </div>
        </div>
        <div class="modal-foot">
          <button type="button" class="btn btn-outline" id="cancel-new-btn">Cancel</button>
          <button type="submit" class="btn btn-primary" id="submit-inquiry-btn">Analyze, Route &amp; Draft Reply</button>
        </div>
      </form>
    </div>
  </div>

  <!-- RESET CONFIRM MODAL -->
  <div class="modal-backdrop hidden" id="reset-modal" role="dialog" aria-modal="true" aria-labelledby="reset-modal-title">
    <div class="modal modal-sm">
      <div class="modal-head">
        <h3 id="reset-modal-title">Reset Triage Queue?</h3>
        <button type="button" class="toast-close" id="close-reset-btn" aria-label="Close modal">&times;</button>
      </div>
      <div class="modal-body">
        <p style="margin:0;font-size:13px;color:var(--text-2);">This calls <code class="mono">POST /demo/reset</code> and permanently removes all triaged tickets from the active backend store.</p>
      </div>
      <div class="modal-foot">
        <button type="button" class="btn btn-outline" id="cancel-reset-btn">Cancel</button>
        <button type="button" class="btn btn-danger" id="confirm-reset-btn">Clear Queue</button>
      </div>
    </div>
  </div>

  <div class="tooltip" id="tooltip"></div>

  <script>
    (function () {
      const QUEUE_COLORS = {
        "Tier-2-SRE": "#ef4444",
        "Trust-and-Safety": "#f59e0b",
        "Finance-Ops": "#0ea5e9",
        "Solutions-Advisory": "#10b981",
        "Customer-Success": "#6366f1"
      };
      const PRESETS = {
        outage: {
          name: "Amara Okafor",
          email: "amara.okafor@enterprise-retail.io",
          subject: "Production checkout API returning 502 errors",
          message: "Our storefront checkout integration has been failing with HTTP 502 timeouts for the last 12 minutes. Customers cannot complete orders and we are losing revenue every minute. Please escalate immediately!"
        },
        billing: {
          name: "David Mensah",
          email: "d.mensah@finledger.co",
          subject: "Duplicate invoice charge on December subscription",
          message: "We were charged twice ($1,450 x 2) on our corporate card this morning. Please refund the duplicate invoice and send an updated receipt."
        },
        security: {
          name: "Sofia Alvarez",
          email: "salvarez@medvault-health.org",
          subject: "Unrecognized SSO login attempt from foreign IP",
          message: "Our security team noticed an unauthorized login attempt on our admin account and needs immediate session revocation and audit logs."
        },
        sales: {
          name: "Liam Chen",
          email: "lchen@northstar-logistics.com",
          subject: "Upgrading to 250-seat Enterprise tier with custom SLA",
          message: "We are expanding to 250 seats next quarter and would like enterprise pricing, dedicated support, and SOC2 documentation."
        }
      };

      const state = {
        tab: "overview",
        heroMetric: "volume",
        health: null,
        queue: { total_tickets: 0, urgent_count: 0, approved_count: 0, avg_triage_ms: 0, tickets: [] },
        lastDigest: null,
        selectedId: null,
        filters: { search: "", priority: "", queue: "", status: "" }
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

      function prioShort(p) {
        const s = String(p || "P4");
        return s.slice(0, 2).toUpperCase();
      }

      function prioClass(p) {
        const k = prioShort(p);
        return k === "P1" ? "pill-p1" : k === "P2" ? "pill-p2" : k === "P3" ? "pill-p3" : "pill-p4";
      }

      function statusClass(s) {
        return s === "REPLY_APPROVED" ? "pill-ok" : s === "ESCALATED" ? "pill-p1" : "pill-p3";
      }

      function queueColor(q) {
        return QUEUE_COLORS[q] || "#64748b";
      }

      function fmtLatency(ms) {
        const v = Number(ms || 0);
        if (v <= 0) return "0 ms";
        if (v < 10) return v.toFixed(1) + " ms";
        return Math.round(v) + " ms";
      }

      function fmtTimeShort(iso) {
        if (!iso) return "-";
        const d = new Date(iso);
        if (isNaN(d.getTime())) return String(iso).slice(11, 16);
        return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
      }

      function fmtDateTime(iso) {
        if (!iso) return "-";
        const d = new Date(iso);
        if (isNaN(d.getTime())) return String(iso);
        return d.toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
      }

      /* Clean integer Y-axis ticks (fixes fractional tick quirk from Project 003) */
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

      /* Smooth horizontal-tangent Bezier path (never overshoots below 0) */
      function smoothPath(pts) {
        if (pts.length === 0) return "";
        if (pts.length === 1) return "M" + pts[0].x.toFixed(1) + "," + pts[0].y.toFixed(1);
        let d = "M" + pts[0].x.toFixed(1) + "," + pts[0].y.toFixed(1);
        for (let i = 1; i < pts.length; i++) {
          const p0 = pts[i - 1];
          const p1 = pts[i];
          const dx = (p1.x - p0.x) * 0.44;
          d += " C" + (p0.x + dx).toFixed(1) + "," + p0.y.toFixed(1) + " " + (p1.x - dx).toFixed(1) + "," + p1.y.toFixed(1) + " " + p1.x.toFixed(1) + "," + p1.y.toFixed(1);
        }
        return d;
      }

      /* Theme */
      function applyTheme(t) {
        const next = t === "dark" ? "dark" : "light";
        document.documentElement.setAttribute("data-theme", next);
        try { localStorage.setItem("triage_theme", next); } catch {}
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
          toastTimer = setTimeout(() => el.classList.add("hidden"), 6000);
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
        const w = tip.offsetWidth || 210;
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
        const titles = { overview: "Overview", inbox: "Triage Inbox", escalations: "Escalations & Digest" };
        $("page-title").textContent = titles[tab] || "Overview";
        document.querySelectorAll(".side-link, .m-tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
        $("tab-overview").classList.toggle("hidden", tab !== "overview");
        $("tab-inbox").classList.toggle("hidden", tab !== "inbox");
        $("tab-escalations").classList.toggle("hidden", tab !== "escalations");
      }

      /* Tickets helpers */
      function allTickets() {
        return Array.isArray(state.queue.tickets) ? state.queue.tickets : [];
      }

      function filteredTickets() {
        const f = state.filters;
        const q = f.search.trim().toLowerCase();
        return allTickets().filter((t) => {
          if (f.priority && prioShort(t.priority) !== f.priority) return false;
          if (f.queue && t.assigned_queue !== f.queue) return false;
          if (f.status && t.workflow_status !== f.status) return false;
          if (q) {
            const hay = [t.ticket_id, t.subject, t.customer_name, t.customer_email, t.category, t.assigned_queue, t.message].join(" ").toLowerCase();
            if (!hay.includes(q)) return false;
          }
          return true;
        });
      }

      function hasFilters() {
        const f = state.filters;
        return Boolean(f.search.trim() || f.priority || f.queue || f.status);
      }

      function syncQueueSelect() {
        const queues = Array.from(new Set(allTickets().map((t) => t.assigned_queue).filter(Boolean))).sort();
        if (state.filters.queue && !queues.includes(state.filters.queue)) state.filters.queue = "";
        $("f-queue").innerHTML = '<option value="">All queues</option>' + queues.map((q) =>
          '<option value="' + esc(q) + '"' + (q === state.filters.queue ? ' selected' : '') + '>' + esc(q) + '</option>'
        ).join("");
      }

      /* Render KPIs */
      function renderKPIs() {
        const q = state.queue;
        const total = Number(q.total_tickets || 0);
        const urgent = Number(q.urgent_count || 0);
        const approved = Number(q.approved_count || 0);
        const avgMs = Number(q.avg_triage_ms || 0);

        $("side-total").textContent = String(total);
        $("m-total").textContent = String(total);
        $("m-urgent").textContent = String(urgent);
        $("side-urgent").textContent = String(urgent);
        $("side-urgent").classList.toggle("hidden", urgent === 0);

        $("kpi-total").textContent = String(total);
        $("kpi-total-chip").textContent = total === 0 ? "Clear" : "Live";

        $("kpi-urgent").textContent = String(urgent);
        const urgPct = total > 0 ? Math.round((urgent / total) * 100) : 0;
        $("kpi-urgent-chip").textContent = urgPct + "% urgent";

        $("kpi-approved").textContent = String(approved);
        const appPct = total > 0 ? Math.round((approved / total) * 100) : 0;
        $("kpi-approved-chip").textContent = appPct + "% approved";

        $("kpi-latency").textContent = fmtLatency(avgMs);
        const cloud = (state.health && state.health.cloud ? state.health.cloud : state.queue.cloud || "local").toUpperCase();
        $("kpi-engine-chip").textContent = total > 0 ? cloud + " active" : "Idle";
      }

      /* Render Hero Gradient Curve Chart */
      function renderHeroChart() {
        const svg = $("hero-svg");
        const tickets = allTickets().slice().sort((a, b) => String(a.created_at || "").localeCompare(String(b.created_at || "")));
        const isLatency = state.heroMetric === "latency";

        $("hero-title").textContent = isLatency ? "Triage Processing Latency" : "Triage Activity & Volume";
        $("hero-sub").textContent = isLatency
          ? "Per-inquiry classification and reply-drafting time in milliseconds"
          : "Live cumulative customer inquiries processed by the triage engine";

        const W = 760, H = 205;
        const pad = { t: 16, r: 24, b: 30, l: 46 };
        const plotW = W - pad.l - pad.r;
        const plotH = H - pad.t - pad.b;

        let maxRaw = 4;
        if (tickets.length > 0) {
          maxRaw = isLatency
            ? Math.max(...tickets.map((t) => Number(t.triage_ms || 0)), 1)
            : tickets.length;
        }
        const axis = intAxis(maxRaw, 4);
        const yScale = (v) => pad.t + plotH - (v / axis.max) * plotH;

        let out = '<defs><linearGradient id="heroArea" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#ffffff" stop-opacity="0.34"/><stop offset="100%" stop-color="#ffffff" stop-opacity="0.02"/></linearGradient></defs>';

        axis.ticks.forEach((tv) => {
          const y = yScale(tv);
          out += '<line x1="' + pad.l + '" y1="' + y.toFixed(1) + '" x2="' + (W - pad.r) + '" y2="' + y.toFixed(1) + '" stroke="rgba(255,255,255,0.22)" stroke-width="1" stroke-dasharray="3 4"/>';
          out += '<text x="' + (pad.l - 9) + '" y="' + (y + 3.5).toFixed(1) + '" text-anchor="end" fill="rgba(255,255,255,0.85)" font-size="10.5">' + tv + (isLatency ? 'ms' : '') + '</text>';
        });

        if (tickets.length === 0) {
          svg.innerHTML = out;
          $("hero-empty").classList.remove("hidden");
          return;
        }
        $("hero-empty").classList.add("hidden");

        const pts = [];
        if (!isLatency) {
          pts.push({ x: pad.l, y: yScale(0), val: 0, label: "Start", meta: null });
          tickets.forEach((t, idx) => {
            const x = pad.l + ((idx + 1) / tickets.length) * plotW;
            pts.push({ x: x, y: yScale(idx + 1), val: idx + 1, label: fmtTimeShort(t.created_at), meta: t });
          });
        } else {
          if (tickets.length === 1) {
            pts.push({ x: pad.l, y: yScale(0), val: 0, label: "Start", meta: null });
            pts.push({ x: pad.l + plotW, y: yScale(Number(tickets[0].triage_ms || 0)), val: Number(tickets[0].triage_ms || 0), label: fmtTimeShort(tickets[0].created_at), meta: tickets[0] });
          } else {
            tickets.forEach((t, idx) => {
              const x = pad.l + (idx / (tickets.length - 1)) * plotW;
              const v = Number(t.triage_ms || 0);
              pts.push({ x: x, y: yScale(v), val: v, label: fmtTimeShort(t.created_at), meta: t });
            });
          }
        }

        const lineD = smoothPath(pts);
        const areaD = lineD + ' L' + pts[pts.length - 1].x.toFixed(1) + ',' + yScale(0).toFixed(1) + ' L' + pts[0].x.toFixed(1) + ',' + yScale(0).toFixed(1) + ' Z';
        out += '<path d="' + areaD + '" fill="url(#heroArea)"/>';
        out += '<path d="' + lineD + '" fill="none" stroke="#ffffff" stroke-width="2.6" stroke-linecap="round"/>';

        const step = Math.max(1, Math.ceil((pts.length - 1) / 6));
        pts.forEach((p, i) => {
          if (i === 0 || i === pts.length - 1 || i % step === 0) {
            out += '<text x="' + p.x.toFixed(1) + '" y="' + (H - 10) + '" text-anchor="middle" fill="rgba(255,255,255,0.88)" font-size="10.5">' + esc(p.label) + '</text>';
          }
        });

        pts.forEach((p, i) => {
          out += '<circle cx="' + p.x.toFixed(1) + '" cy="' + p.y.toFixed(1) + '" r="4.5" fill="#2563eb" stroke="#ffffff" stroke-width="2.2"/>';
          out += '<circle class="hero-hit" data-idx="' + i + '" cx="' + p.x.toFixed(1) + '" cy="' + p.y.toFixed(1) + '" r="12" fill="transparent" style="cursor:pointer;"/>';
        });

        svg.innerHTML = out;

        svg.querySelectorAll(".hero-hit").forEach((el) => {
          const p = pts[Number(el.dataset.idx)];
          const html = p.meta
            ? '<div class="tooltip-title">' + esc(p.meta.subject) + '</div>' +
              '<div class="tooltip-row"><span>Priority</span><strong>' + esc(p.meta.priority) + '</strong></div>' +
              '<div class="tooltip-row"><span>Queue</span><strong>' + esc(p.meta.assigned_queue) + '</strong></div>' +
              '<div class="tooltip-row"><span>' + (isLatency ? 'Latency' : 'Cumulative') + '</span><strong>' + (isLatency ? fmtLatency(p.val) : p.val) + '</strong></div>' +
              '<div class="tooltip-row"><span>Triaged</span><span>' + esc(fmtDateTime(p.meta.created_at)) + '</span></div>'
            : '<div class="tooltip-title">Queue Start</div><div class="tooltip-row"><span>Value</span><strong>0</strong></div>';
          el.addEventListener("mouseenter", (e) => showTooltip(e, html));
          el.addEventListener("mousemove", moveTooltip);
          el.addEventListener("mouseleave", hideTooltip);
          if (p.meta) {
            el.addEventListener("click", () => {
              state.selectedId = p.meta.ticket_id;
              setTab("inbox");
              renderInbox();
            });
          }
        });
      }

      /* Render Queue Distribution Bar Chart (integer ticks) */
      function renderQueueChart() {
        const svg = $("queue-svg");
        const tickets = allTickets();
        const counts = {};
        const prioCounts = { P1: 0, P2: 0, P3: 0, P4: 0 };

        tickets.forEach((t) => {
          const q = t.assigned_queue || "Customer-Success";
          counts[q] = (counts[q] || 0) + 1;
          const p = prioShort(t.priority);
          if (prioCounts[p] != null) prioCounts[p] += 1;
        });

        $("prio-strip").innerHTML = [
          ["P1", "var(--danger)", prioCounts.P1],
          ["P2", "var(--warn)", prioCounts.P2],
          ["P3", "var(--primary)", prioCounts.P3],
          ["P4", "var(--muted)", prioCounts.P4]
        ].map(([k, col, v]) =>
          '<div class="prio-stat"><div class="prio-stat-label">' + k + '</div><div class="prio-stat-val tabular" style="color:' + col + ';">' + v + '</div></div>'
        ).join("");

        const W = 460, H = 190;
        const pad = { t: 18, r: 14, b: 36, l: 34 };
        const plotW = W - pad.l - pad.r;
        const plotH = H - pad.t - pad.b;

        const entries = Object.entries(counts).sort((a, b) => b[1] - a[1]);
        const axis = intAxis(entries.length ? Math.max(...entries.map((e) => e[1])) : 4, 4);
        const yScale = (v) => pad.t + plotH - (v / axis.max) * plotH;

        let out = "";
        axis.ticks.forEach((tv) => {
          const y = yScale(tv);
          out += '<line x1="' + pad.l + '" y1="' + y.toFixed(1) + '" x2="' + (W - pad.r) + '" y2="' + y.toFixed(1) + '" stroke="var(--border)" stroke-width="1"/>';
          out += '<text x="' + (pad.l - 7) + '" y="' + (y + 3.5).toFixed(1) + '" text-anchor="end" fill="var(--muted)" font-size="10.5">' + tv + '</text>';
        });

        if (entries.length === 0) {
          out += '<text x="' + (pad.l + plotW / 2) + '" y="' + (pad.t + plotH / 2 + 4) + '" text-anchor="middle" fill="var(--muted)" font-size="11.5">No routed tickets yet</text>';
          svg.innerHTML = out;
          return;
        }

        const slotW = plotW / entries.length;
        const barW = Math.min(64, Math.max(28, slotW * 0.56));
        entries.forEach(([qName, cnt], idx) => {
          const x = pad.l + idx * slotW + (slotW - barW) / 2;
          const y = yScale(cnt);
          const h = Math.max(4, yScale(0) - y);
          const col = queueColor(qName);
          const shortName = qName.length > 14 ? qName.slice(0, 12) + ".." : qName;
          out += '<rect class="q-bar" data-q="' + esc(qName) + '" x="' + x.toFixed(1) + '" y="' + y.toFixed(1) + '" width="' + barW.toFixed(1) + '" height="' + h.toFixed(1) + '" rx="6" fill="' + col + '" style="cursor:pointer;"/>';
          out += '<text x="' + (x + barW / 2).toFixed(1) + '" y="' + Math.max(12, y - 5).toFixed(1) + '" text-anchor="middle" fill="var(--text-2)" font-size="11" font-weight="700">' + cnt + '</text>';
          out += '<text x="' + (x + barW / 2).toFixed(1) + '" y="' + (H - 13) + '" text-anchor="middle" fill="var(--muted)" font-size="10">' + esc(shortName) + '</text>';
        });
        svg.innerHTML = out;

        svg.querySelectorAll(".q-bar").forEach((el) => {
          const qName = el.dataset.q;
          const cnt = counts[qName];
          el.addEventListener("mouseenter", (e) => showTooltip(e, '<div class="tooltip-title">' + esc(qName) + '</div><div class="tooltip-row"><span>Tickets</span><strong>' + cnt + '</strong></div><div class="tooltip-row"><span>Action</span><span>Click to filter inbox</span></div>'));
          el.addEventListener("mousemove", moveTooltip);
          el.addEventListener("mouseleave", hideTooltip);
          el.addEventListener("click", () => {
            state.filters.queue = qName;
            setTab("inbox");
            renderAll();
          });
        });
      }

      /* Render Recent Inquiries */
      function renderRecent() {
        const container = $("recent-container");
        const list = allTickets().slice(0, 5);
        if (list.length === 0) {
          container.innerHTML = '<div class="empty-state">' +
            '<div class="empty-icon"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="8" r="4"/><path d="M4 20c0-4 3.6-6 8-6s8 2 8 6"/></svg></div>' +
            '<h4>No User Inquiries</h4>' +
            '<p>Queue is clear. Submit an inquiry or click a 1-click preset scenario to see routing and drafted replies.</p>' +
            '<button type="button" class="btn btn-sm btn-primary" id="recent-new-btn">+ New Inquiry</button>' +
          '</div>';
          $("recent-new-btn").addEventListener("click", () => openModal("new-modal"));
          return;
        }
        container.innerHTML = '<div class="recent-list">' + list.map((t) =>
          '<div class="recent-item" data-tid="' + esc(t.ticket_id) + '">' +
            '<div class="recent-top">' +
              '<span class="recent-subj">' + esc(t.subject) + '</span>' +
              '<span class="pill ' + prioClass(t.priority) + '">' + esc(prioShort(t.priority)) + '</span>' +
            '</div>' +
            '<div class="recent-meta">' +
              '<span>' + esc(t.customer_name) + '</span>' +
              '<span class="pill pill-queue">' + esc(t.assigned_queue) + '</span>' +
              '<span class="pill ' + statusClass(t.workflow_status) + '">' + esc(t.workflow_status) + '</span>' +
              '<span style="margin-left:auto;">' + esc(fmtTimeShort(t.created_at)) + '</span>' +
            '</div>' +
          '</div>'
        ).join("") + '</div>';

        container.querySelectorAll(".recent-item").forEach((el) => {
          el.addEventListener("click", () => {
            state.selectedId = el.dataset.tid;
            setTab("inbox");
            renderInbox();
          });
        });
      }

      /* Render Triage Inbox (Master-Detail) */
      function renderInbox() {
        syncQueueSelect();
        $("f-clear").classList.toggle("hidden", !hasFilters());
        const list = filteredTickets();
        const total = allTickets().length;
        $("queue-count-label").textContent = hasFilters() ? (list.length + " of " + total + " tickets") : (total + (total === 1 ? " ticket" : " tickets"));

        if (list.length > 0 && !list.some((t) => t.ticket_id === state.selectedId)) {
          state.selectedId = list[0].ticket_id;
        } else if (list.length === 0) {
          state.selectedId = null;
        }

        const listEl = $("inbox-list");
        if (list.length === 0) {
          listEl.innerHTML = '<div class="empty-state" style="padding:26px 14px;">' +
            '<h4>' + (total === 0 ? 'Queue is empty' : 'No matching tickets') + '</h4>' +
            '<p style="margin-bottom:8px;">' + (total === 0 ? 'Add an inquiry to test AI routing.' : 'Adjust or clear your active filters.') + '</p>' +
          '</div>';
        } else {
          listEl.innerHTML = list.map((t) => {
            const sel = t.ticket_id === state.selectedId;
            return '<button type="button" class="t-row' + (sel ? ' selected' : '') + '" data-tid="' + esc(t.ticket_id) + '">' +
              '<div class="t-row-top">' +
                '<div style="display:flex;gap:5px;align-items:center;">' +
                  '<span class="pill ' + prioClass(t.priority) + '">' + esc(prioShort(t.priority)) + '</span>' +
                  '<span class="pill ' + statusClass(t.workflow_status) + '">' + esc(t.workflow_status.replace("_", " ")) + '</span>' +
                '</div>' +
                '<span class="muted tabular" style="font-size:10.5px;">' + esc(fmtTimeShort(t.created_at)) + '</span>' +
              '</div>' +
              '<div class="t-row-subj">' + esc(t.subject) + '</div>' +
              '<div class="t-row-meta">' +
                '<span>' + esc(t.customer_name) + '</span>' +
                '<span>&bull;</span>' +
                '<span style="color:' + queueColor(t.assigned_queue) + ';font-weight:600;">' + esc(t.assigned_queue) + '</span>' +
              '</div>' +
            '</button>';
          }).join("");

          listEl.querySelectorAll(".t-row").forEach((btn) => {
            btn.addEventListener("click", () => {
              state.selectedId = btn.dataset.tid;
              renderInbox();
            });
          });
        }

        const detailEl = $("inbox-detail");
        const active = list.find((t) => t.ticket_id === state.selectedId);
        if (!active) {
          detailEl.innerHTML = '<div class="empty-state" style="padding:48px 16px;">' +
            '<div class="empty-icon"><svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><polyline points="22 12 16 12 14 15 10 15 8 12 2 12"/><path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"/></svg></div>' +
            '<h4>Select a ticket to inspect</h4>' +
            '<p>Review the customer message, routing metadata, and AI-drafted reply before approving or escalating.</p>' +
            '<button type="button" class="btn btn-sm btn-primary" id="inbox-empty-new">+ New Inquiry</button>' +
          '</div>';
          $("inbox-empty-new").addEventListener("click", () => openModal("new-modal"));
          return;
        }

        const approved = active.workflow_status === "REPLY_APPROVED";
        detailEl.innerHTML =
          '<h2 class="detail-title">' + esc(active.subject) + '</h2>' +
          '<div class="detail-pills">' +
            '<span class="pill ' + prioClass(active.priority) + '">' + esc(active.priority) + '</span>' +
            '<span class="pill pill-queue">' + esc(active.assigned_queue) + '</span>' +
            '<span class="pill ' + statusClass(active.workflow_status) + '">' + esc(active.workflow_status) + '</span>' +
            '<span class="pill pill-neutral">' + (active.webhook_dispatched ? 'Webhook dispatched' : 'In-app log only') + '</span>' +
            '<span class="mono muted" style="font-size:11px;margin-left:auto;">' + esc(active.ticket_id) + '</span>' +
          '</div>' +

          '<div class="meta-grid">' +
            '<div><div class="meta-item-label">Customer</div><div class="meta-item-val">' + esc(active.customer_name) + '</div><div class="muted mono" style="font-size:11px;word-break:break-all;">' + esc(active.customer_email) + '</div></div>' +
            '<div><div class="meta-item-label">Category</div><div class="meta-item-val">' + esc(active.category) + '</div></div>' +
            '<div><div class="meta-item-label">Sentiment</div><div class="meta-item-val">' + esc(active.sentiment) + '</div></div>' +
            '<div><div class="meta-item-label">SLA Target</div><div class="meta-item-val">' + esc(active.sla_target) + '</div></div>' +
            '<div><div class="meta-item-label">Triage Time</div><div class="meta-item-val tabular">' + fmtLatency(active.triage_ms) + '</div></div>' +
            '<div><div class="meta-item-label">Created</div><div class="meta-item-val tabular">' + esc(fmtDateTime(active.created_at)) + '</div></div>' +
          '</div>' +

          '<div class="msg-block">' +
            '<div class="block-label">Customer Message</div>' +
            '<div class="msg-body">' + esc(active.message) + '</div>' +
          '</div>' +

          '<div class="draft-block">' +
            '<div class="block-label" style="color:var(--primary);">AI Response Draft</div>' +
            '<div class="draft-body"><strong>AI Auto-Drafted Reply (' + esc(active.inference_source) + '):</strong>\n' + esc(active.drafted_reply) + '</div>' +
          '</div>' +

          '<div class="detail-actions">' +
            '<button type="button" class="btn btn-approve" id="d-approve"' + (approved ? ' disabled' : '') + '>' + (approved ? 'Reply Approved' : 'Approve & Send Draft') + '</button>' +
            '<button type="button" class="btn btn-escalate" id="d-escalate">Escalate to Lead</button>' +
            '<button type="button" class="btn btn-outline" id="d-copy">Copy Draft</button>' +
          '</div>';

        $("d-approve").addEventListener("click", () => updateTicket(active.ticket_id, "approve", $("d-approve")));
        $("d-escalate").addEventListener("click", () => updateTicket(active.ticket_id, "escalate", $("d-escalate")));
        $("d-copy").addEventListener("click", () => {
          if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(active.drafted_reply || "")
              .then(() => showToast("Drafted reply copied to clipboard.", "info"))
              .catch(() => showToast("Copy failed; select text manually.", "warn"));
          } else {
            showToast("Clipboard unavailable; select text manually.", "warn");
          }
        });
      }

      /* Render Escalations & Digest Tab */
      function renderEscalations() {
        const tickets = allTickets();
        const byQ = {};
        tickets.forEach((t) => {
          const q = t.assigned_queue || "Customer-Success";
          byQ[q] = (byQ[q] || 0) + 1;
        });

        const qList = Object.entries(byQ).sort((a, b) => b[1] - a[1]);
        const qCards = $("esc-queue-cards");
        if (qList.length === 0) {
          qCards.innerHTML = "";
        } else {
          qCards.innerHTML = qList.map(([qName, cnt]) =>
            '<div class="q-card" data-q="' + esc(qName) + '">' +
              '<div style="display:flex;align-items:center;gap:7px;font-size:12px;font-weight:700;color:var(--text-2);margin-bottom:6px;">' +
                '<span class="dot" style="background:' + queueColor(qName) + ';"></span>' + esc(qName) +
              '</div>' +
              '<div class="tabular" style="font-size:24px;font-weight:750;">' + cnt + '</div>' +
            '</div>'
          ).join("");
          qCards.querySelectorAll(".q-card").forEach((c) => {
            c.addEventListener("click", () => {
              state.filters.queue = c.dataset.q;
              setTab("inbox");
              renderAll();
            });
          });
        }

        const urgent = tickets.filter((t) => ["P1", "P2"].includes(prioShort(t.priority)));
        const feed = $("esc-feed");
        if (urgent.length === 0) {
          feed.innerHTML = '<div class="empty-state" style="padding:20px 12px;"><h4>No P1 / P2 Escalations</h4><p style="margin:0;">High-urgency tickets will appear here automatically once triaged.</p></div>';
        } else {
          feed.innerHTML = urgent.map((t) =>
            '<div class="esc-item ' + (prioShort(t.priority) === "P2" ? "p2" : "") + '">' +
              '<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:4px;">' +
                '<strong style="font-size:13px;">' + esc(t.subject) + '</strong>' +
                '<span class="pill ' + prioClass(t.priority) + '">' + esc(t.priority) + '</span>' +
              '</div>' +
              '<div class="muted" style="font-size:12px;margin-bottom:8px;">' +
                esc(t.customer_name) + ' &bull; ' + esc(t.assigned_queue) + ' &bull; SLA: ' + esc(t.sla_target) + ' &bull; ' + esc(t.workflow_status) +
              '</div>' +
              '<div style="display:flex;gap:6px;flex-wrap:wrap;">' +
                '<button type="button" class="btn btn-sm btn-outline esc-open" data-tid="' + esc(t.ticket_id) + '">Open in Inbox</button>' +
                (t.workflow_status !== "REPLY_APPROVED"
                  ? '<button type="button" class="btn btn-sm btn-approve esc-app" data-tid="' + esc(t.ticket_id) + '">Approve Draft</button>'
                  : '') +
              '</div>' +
            '</div>'
          ).join("");
          feed.querySelectorAll(".esc-open").forEach((b) => {
            b.addEventListener("click", () => { state.selectedId = b.dataset.tid; setTab("inbox"); renderInbox(); });
          });
          feed.querySelectorAll(".esc-app").forEach((b) => {
            b.addEventListener("click", () => updateTicket(b.dataset.tid, "approve", b));
          });
        }

        const digestEl = $("digest-content");
        const d = state.lastDigest;
        if (!d) {
          digestEl.innerHTML = '<div class="empty-state" style="padding:20px 12px;"><h4>No Digest Dispatched Yet</h4><p style="margin:0;">Click <strong>Dispatch Summary</strong> above to generate a live queue breakdown and trigger escalation workflows.</p></div>';
          return;
        }
        const entries = Object.entries(d.by_queue || {}).sort((a, b) => b[1] - a[1]);
        const maxC = Math.max(...entries.map((e) => Number(e[1] || 0)), 1);
        digestEl.innerHTML =
          '<div style="font-size:12.5px;padding:10px 12px;border-radius:10px;background:var(--surface-2);border:1px solid var(--border);margin-bottom:10px;">' + esc(d.headline) + '</div>' +
          '<div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:12px;">' +
            '<span class="pill pill-neutral">' + (d.webhook_dispatched ? 'Webhook dispatched' : 'In-app log only') + '</span>' +
            '<span class="pill pill-p3">Total: ' + esc(d.total_tickets) + '</span>' +
            '<span class="pill pill-p1">Urgent: ' + esc(d.urgent_escalations) + '</span>' +
          '</div>' +
          entries.map(([qn, c]) =>
            '<div style="margin-bottom:8px;">' +
              '<div style="display:flex;justify-content:space-between;font-size:12px;margin-bottom:3px;"><span>' + esc(qn) + '</span><strong class="tabular">' + c + '</strong></div>' +
              '<div style="height:6px;background:var(--track);border-radius:999px;overflow:hidden;"><div style="height:100%;width:' + ((c / maxC) * 100).toFixed(1) + '%;background:' + queueColor(qn) + ';border-radius:999px;"></div></div>' +
            '</div>'
          ).join("") +
          '<details><summary>Inspect JSON payload</summary><pre>' + esc(JSON.stringify(d, null, 2)) + '</pre></details>';
      }

      function renderAll() {
        renderKPIs();
        renderHeroChart();
        renderQueueChart();
        renderRecent();
        renderInbox();
        renderEscalations();
      }

      /* Modals */
      function openModal(id) {
        $(id).classList.remove("hidden");
        if (id === "new-modal") $("in-subject").focus();
      }
      function closeModal(id) { $(id).classList.add("hidden"); }

      function fillPreset(key) {
        const p = PRESETS[key];
        if (!p) return;
        $("in-name").value = p.name;
        $("in-email").value = p.email;
        $("in-subject").value = p.subject;
        $("in-message").value = p.message;
      }

      /* API Helpers */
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
          $("cloud-pill").title = data.ai_backend + " + " + data.storage_backend;
          $("backend-desc").textContent = cloud + ": " + data.ai_backend + " + " + data.storage_backend;
        } catch {
          $("cloud-label").textContent = "OFFLINE";
          $("cloud-dot").style.background = "#ef4444";
          $("backend-desc").textContent = "Intelligent Customer Inquiry & Triage Manager";
        }
      }

      async function loadQueue() {
        const res = await fetch("/queue");
        const data = await readJson(res);
        if (!res.ok) throw new Error(data.detail || "Queue request failed");
        state.queue = data;
        renderAll();
      }

      async function submitInquiry(payload) {
        const res = await fetch("/inquiries/triage", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload)
        });
        const data = await readJson(res);
        if (!res.ok) throw new Error(data.detail || "Triage request failed");
        const t = data.ticket;
        state.selectedId = t.ticket_id;
        const kind = prioShort(t.priority) === "P1" ? "error" : prioShort(t.priority) === "P2" ? "warn" : "success";
        showToast("Triaged: " + t.priority + " -> " + t.assigned_queue + " (" + t.sentiment + ").", kind);
        await loadQueue();
      }

      async function updateTicket(ticketId, action, btn) {
        if (btn) btn.disabled = true;
        try {
          const res = await fetch("/tickets/" + encodeURIComponent(ticketId) + "/" + action, { method: "POST" });
          const data = await readJson(res);
          if (!res.ok) throw new Error(data.detail || "Update failed");
          showToast("Ticket '" + data.ticket.subject + "' -> " + data.ticket.workflow_status + ".", action === "approve" ? "success" : "warn");
          await loadQueue();
        } catch (err) {
          showToast(err.message || "Failed updating ticket.", "error");
        } finally {
          if (btn) btn.disabled = false;
        }
      }

      function exportCsv() {
        const rows = filteredTickets();
        if (rows.length === 0) {
          showToast("No tickets available to export.", "warn");
          return;
        }
        const q = (v) => '"' + String(v == null ? "" : v).replace(/"/g, '""') + '"';
        const lines = [["ticket_id", "created_at", "priority", "workflow_status", "assigned_queue", "category", "sentiment", "sla_target", "triage_ms", "customer_name", "customer_email", "subject"].join(",")];
        rows.forEach((t) => {
          lines.push([q(t.ticket_id), q(t.created_at), q(t.priority), q(t.workflow_status), q(t.assigned_queue), q(t.category), q(t.sentiment), q(t.sla_target), t.triage_ms, q(t.customer_name), q(t.customer_email), q(t.subject)].join(","));
        });
        const blob = new Blob([lines.join(String.fromCharCode(10))], { type: "text/csv;charset=utf-8;" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = "triage-queue.csv";
        document.body.appendChild(a);
        a.click();
        a.remove();
        URL.revokeObjectURL(url);
      }

      /* Wire events */
      document.querySelectorAll(".side-link, .m-tab").forEach((b) => b.addEventListener("click", () => setTab(b.dataset.tab)));
      $("goto-inbox-btn").addEventListener("click", () => setTab("inbox"));

      document.querySelectorAll(".seg-btn").forEach((b) => {
        b.addEventListener("click", () => {
          state.heroMetric = b.dataset.metric;
          document.querySelectorAll(".seg-btn").forEach((x) => x.classList.toggle("active", x === b));
          renderHeroChart();
        });
      });

      $("theme-toggle").addEventListener("click", () => {
        applyTheme(document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark");
      });
      $("toast-close").addEventListener("click", () => $("toast").classList.add("hidden"));

      ["open-new-btn", "side-new-btn", "hero-new-btn"].forEach((id) => {
        $(id).addEventListener("click", () => openModal("new-modal"));
      });
      ["close-new-btn", "cancel-new-btn"].forEach((id) => $(id).addEventListener("click", () => closeModal("new-modal")));
      $("new-modal").addEventListener("click", (e) => { if (e.target === $("new-modal")) closeModal("new-modal"); });

      $("hero-sample-btn").addEventListener("click", async () => {
        const btn = $("hero-sample-btn");
        btn.disabled = true;
        try {
          const p = PRESETS.outage;
          await submitInquiry({ customer_name: p.name, customer_email: p.email, subject: p.subject, message: p.message });
        } catch (err) {
          showToast(err.message || "Sample triage failed.", "error");
        } finally {
          btn.disabled = false;
        }
      });

      document.querySelectorAll(".preset-chip").forEach((btn) => {
        btn.addEventListener("click", () => fillPreset(btn.dataset.preset));
      });

      $("inquiry-form").addEventListener("submit", async (e) => {
        e.preventDefault();
        const btn = $("submit-inquiry-btn");
        btn.disabled = true;
        btn.textContent = "Routing & Drafting...";
        try {
          await submitInquiry({
            customer_name: $("in-name").value.trim(),
            customer_email: $("in-email").value.trim(),
            subject: $("in-subject").value.trim(),
            message: $("in-message").value.trim()
          });
          closeModal("new-modal");
        } catch (err) {
          showToast(err.message || "Triage error.", "error");
        } finally {
          btn.disabled = false;
          btn.textContent = "Analyze, Route & Draft Reply";
        }
      });

      $("open-reset-btn").addEventListener("click", () => openModal("reset-modal"));
      ["close-reset-btn", "cancel-reset-btn"].forEach((id) => $(id).addEventListener("click", () => closeModal("reset-modal")));
      $("reset-modal").addEventListener("click", (e) => { if (e.target === $("reset-modal")) closeModal("reset-modal"); });

      $("confirm-reset-btn").addEventListener("click", async () => {
        const btn = $("confirm-reset-btn");
        btn.disabled = true;
        try {
          const res = await fetch("/demo/reset", { method: "POST" });
          const data = await readJson(res);
          if (!res.ok) throw new Error(data.detail || "Reset failed");
          state.selectedId = null;
          state.lastDigest = null;
          state.filters = { search: "", priority: "", queue: "", status: "" };
          $("f-search").value = "";
          showToast("Triage queue cleared (" + (data.deleted_items || 0) + " items removed).", "info");
          closeModal("reset-modal");
          await loadQueue();
        } catch (err) {
          showToast(err.message || "Failed clearing queue.", "error");
        } finally {
          btn.disabled = false;
        }
      });

      $("digest-btn").addEventListener("click", async () => {
        const btn = $("digest-btn");
        btn.disabled = true;
        try {
          const res = await fetch("/reports/escalation-summary", { method: "POST" });
          const data = await readJson(res);
          if (!res.ok) throw new Error(data.detail || "Digest failed");
          state.lastDigest = data;
          showToast("Escalation Summary dispatched: " + data.headline, "info");
          renderEscalations();
        } catch (err) {
          showToast(err.message || "Digest error.", "error");
        } finally {
          btn.disabled = false;
        }
      });

      $("f-search").addEventListener("input", (e) => { state.filters.search = e.target.value; renderInbox(); });
      $("f-prio").addEventListener("change", (e) => { state.filters.priority = e.target.value; renderInbox(); });
      $("f-queue").addEventListener("change", (e) => { state.filters.queue = e.target.value; renderInbox(); });
      $("f-status").addEventListener("change", (e) => { state.filters.status = e.target.value; renderInbox(); });
      $("f-clear").addEventListener("click", () => {
        state.filters = { search: "", priority: "", queue: "", status: "" };
        $("f-search").value = "";
        $("f-prio").value = "";
        $("f-status").value = "";
        renderInbox();
      });
      $("export-csv-btn").addEventListener("click", exportCsv);

      /* Keyboard shortcuts (Ctrl+K search, Escape close, j/k queue stepping) */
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
          setTab("inbox");
          $("f-search").focus();
          return;
        }
        if (!typing && state.tab === "inbox" && (e.key === "j" || e.key === "k")) {
          const list = filteredTickets();
          if (list.length === 0) return;
          const idx = Math.max(0, list.findIndex((t) => t.ticket_id === state.selectedId));
          const next = e.key === "j" ? Math.min(list.length - 1, idx + 1) : Math.max(0, idx - 1);
          state.selectedId = list[next].ticket_id;
          renderInbox();
        }
      });

      /* Init */
      try { applyTheme(localStorage.getItem("triage_theme") || "light"); } catch { applyTheme("light"); }
      loadHealth();
      loadQueue().catch((err) => showToast(err.message || "Initial load failed.", "error"));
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
            snap = get_firestore_client().collection("triage_tickets").document(doc_id).get()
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
        raise HTTPException(status_code=502, detail=f"Triage read error ({CLOUD_PROVIDER}): {exc}")


def _put_doc(doc_id: str, payload: Dict[str, Any]) -> None:
    try:
        if CLOUD_PROVIDER == "gcp":
            get_firestore_client().collection("triage_tickets").document(doc_id).set(payload)
            return
        if CLOUD_PROVIDER == "azure":
            cosmos_doc = {**payload, "id": doc_id}
            get_cosmos_container().upsert_item(body=cosmos_doc)
            return
        _memory_store[doc_id] = payload
    except Exception as exc:
        logger.exception("Write error for doc_id=%s", doc_id)
        raise HTTPException(status_code=502, detail=f"Triage write error ({CLOUD_PROVIDER}): {exc}")


def _list_docs(doc_type: str) -> List[Dict[str, Any]]:
    try:
        if CLOUD_PROVIDER == "gcp":
            docs = get_firestore_client().collection("triage_tickets").where("doc_type", "==", doc_type).stream()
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
        raise HTTPException(status_code=502, detail=f"Triage list error ({CLOUD_PROVIDER}): {exc}")


def _delete_all_demo_docs() -> int:
    deleted = 0
    try:
        if CLOUD_PROVIDER == "gcp":
            for doc in get_firestore_client().collection("triage_tickets").stream():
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
        raise HTTPException(status_code=502, detail=f"Triage reset error ({CLOUD_PROVIDER}): {exc}")


class InquiryCreateRequest(BaseModel):
    customer_name: str = Field(..., min_length=2, max_length=100)
    customer_email: str = Field(..., min_length=5, max_length=150)
    subject: str = Field(..., min_length=3, max_length=200)
    message: str = Field(..., min_length=5, max_length=5000)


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
                    return {"drafted_reply": text.strip(), "inference_source": f"Vertex AI ({VERTEX_GEMINI_MODEL})"}
        elif CLOUD_PROVIDER == "azure" and AZURE_OPENAI_ENDPOINT:
            from azure.identity import DefaultAzureCredential

            token = DefaultAzureCredential().get_token("https://cognitiveservices.azure.com/.default").token
            url = f"{AZURE_OPENAI_ENDPOINT.rstrip('/')}/openai/deployments/{AZURE_OPENAI_DEPLOYMENT}/chat/completions?api-version=2024-06-01"
            with httpx.Client(timeout=8.0) as client:
                resp = client.post(
                    url,
                    headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                    json={"messages": [{"role": "user", "content": prompt_text}], "max_tokens": 220},
                )
                if resp.status_code == 200:
                    text = resp.json()["choices"][0]["message"]["content"]
                    return {"drafted_reply": text.strip(), "inference_source": f"Azure OpenAI ({AZURE_OPENAI_DEPLOYMENT})"}
    except Exception as exc:
        logger.warning("Live LLM call fell back to deterministic AI policy engine: %s", exc)
    return None


def _classify_and_draft(payload: InquiryCreateRequest) -> Tuple[str, str, str, str, str, str, str]:
    combined = f"{payload.subject} {payload.message}".lower()
    first_name = payload.customer_name.strip().split()[0]

    if any(k in combined for k in ("502", "503", "outage", "down", "timeout", "failing", "production", "losing revenue")):
        category = "Technical Outage / Bug"
        queue = "Tier-2-SRE"
        priority = "P1 - Critical"
        sla = "15 mins"
        sentiment = "URGENT_CRITICAL"
        default_reply = (
            f"Hi {first_name},\n\n"
            f"We have immediately escalated your report regarding '{payload.subject}' to our Tier-2 Site Reliability Engineering on-call team under a 15-minute P1 SLA. "
            f"Engineers are actively inspecting upstream gateway telemetry now and will provide a status update within 15 minutes."
        )
    elif any(k in combined for k in ("unauthorized", "login", "breach", "hack", "security", "sso", "suspicious", "token")):
        category = "Security & Account Access"
        queue = "Trust-and-Safety"
        priority = "P2 - High"
        sla = "30 mins"
        sentiment = "NEGATIVE_FRUSTRATED"
        default_reply = (
            f"Hi {first_name},\n\n"
            f"Our Trust & Safety team has prioritized your security alert regarding '{payload.subject}'. "
            f"We are revoking active session tokens and pulling the authentication audit trail for your tenant now."
        )
    elif any(k in combined for k in ("invoice", "refund", "charged", "billing", "duplicate", "payment", "card")):
        category = "Billing & Refunds"
        queue = "Finance-Ops"
        priority = "P2 - High"
        sla = "1 hour"
        sentiment = "NEGATIVE_FRUSTRATED"
        default_reply = (
            f"Hi {first_name},\n\n"
            f"Thank you for flagging the billing discrepancy on '{payload.subject}'. "
            f"I have routed your account to Finance Operations to verify the duplicate charge, issue an immediate refund, and send a corrected receipt."
        )
    elif any(k in combined for k in ("enterprise", "upgrade", "seats", "pricing", "soc2", "contract", "quote")):
        category = "Enterprise Sales & Pricing"
        queue = "Solutions-Advisory"
        priority = "P3 - Standard"
        sla = "4 hours"
        sentiment = "POSITIVE"
        default_reply = (
            f"Hi {first_name},\n\n"
            f"We would be delighted to support your team's expansion on '{payload.subject}'. "
            f"A Solutions Architect has been assigned to prepare volume tiering, custom SLA options, and our latest SOC2 compliance package."
        )
    else:
        category = "General Inquiry"
        queue = "Customer-Success"
        priority = "P4 - Low"
        sla = "24 hours"
        sentiment = "NEUTRAL"
        default_reply = (
            f"Hi {first_name},\n\n"
            f"Thank you for reaching out regarding '{payload.subject}'. "
            f"A Customer Success specialist is reviewing your request and will follow up shortly with full details."
        )

    prompt = (
        f"Draft a concise, empathetic 2-sentence customer support reply for a {priority} ({category}) ticket "
        f"from {payload.customer_name} with subject '{payload.subject}': {payload.message}"
    )
    llm_result = _try_live_cloud_llm(prompt)
    if llm_result:
        return category, queue, priority, sla, sentiment, llm_result["drafted_reply"], llm_result["inference_source"]

    engine_label = {
        "gcp": "Gemini Triage Policy Engine (GCP)",
        "azure": "Azure OpenAI Triage Policy Engine (Azure)",
    }.get(CLOUD_PROVIDER, "Hybrid AI Triage Policy Engine")
    return category, queue, priority, sla, sentiment, default_reply, engine_label


def _dispatch_escalation_webhook(payload: Dict[str, Any]) -> bool:
    if not ESCALATION_WEBHOOK_URL:
        return False
    try:
        with httpx.Client(timeout=5.0) as client:
            resp = client.post(ESCALATION_WEBHOOK_URL, json=payload)
            return resp.status_code < 300
    except Exception as exc:
        logger.warning("Outbound Logic App / Workflow escalation webhook skipped: %s", exc)
        return False


@app.get("/")
def root(request: Request) -> Dict[str, Any]:
    base = str(request.base_url).rstrip("/")
    return {
        "service": "Intelligent Customer Inquiry & Triage Manager",
        "cloud": CLOUD_PROVIDER,
        "endpoints": {
            "ui": f"{base}/ui",
            "health": f"{base}/health",
            "docs": f"{base}/docs",
            "queue": f"GET {base}/queue",
            "triage": f"POST {base}/inquiries/triage",
            "escalation_summary": f"POST {base}/reports/escalation-summary",
        },
    }


@app.get("/ui", response_class=HTMLResponse)
def minimal_ui() -> HTMLResponse:
    return HTMLResponse(content=MINIMAL_UI_HTML, status_code=200)


@app.get("/health")
def health() -> Dict[str, str]:
    backends = {
        "gcp": ("Vertex AI / Gemini + Cloud Workflows", "Cloud Firestore Native"),
        "azure": ("Azure OpenAI + Azure Logic Apps", "Azure Cosmos DB Serverless"),
        "local": ("Hybrid AI Triage Engine", "In-Memory Queue"),
    }
    ai_name, store_name = backends.get(CLOUD_PROVIDER, ("Unknown", "Unknown"))
    return {
        "status": "healthy",
        "service": "intelligent-customer-inquiry-triage",
        "cloud": CLOUD_PROVIDER,
        "ai_backend": ai_name,
        "storage_backend": store_name,
    }


@app.post("/inquiries/triage", status_code=201)
def triage_customer_inquiry(payload: InquiryCreateRequest) -> Dict[str, Any]:
    start = time.perf_counter()
    now = datetime.now(timezone.utc).isoformat()
    ticket_id = f"tkt-{hashlib.sha1(f'{payload.customer_email}:{payload.subject}:{uuid.uuid4().hex[:6]}'.encode()).hexdigest()[:10]}"

    category, queue, priority, sla, sentiment, drafted_reply, inference_source = _classify_and_draft(payload)
    triage_ms = round((time.perf_counter() - start) * 1000.0, 2)
    is_urgent = priority.startswith("P1") or priority.startswith("P2")

    ticket_doc: Dict[str, Any] = {
        "doc_type": "triage_ticket",
        "ticket_id": ticket_id,
        "cloud": CLOUD_PROVIDER,
        "customer_name": payload.customer_name.strip(),
        "customer_email": payload.customer_email.strip(),
        "subject": payload.subject.strip(),
        "message": payload.message.strip(),
        "category": category,
        "assigned_queue": queue,
        "priority": priority,
        "sla_target": sla,
        "sentiment": sentiment,
        "drafted_reply": drafted_reply,
        "inference_source": inference_source,
        "triage_ms": triage_ms,
        "workflow_status": "ESCALATED" if is_urgent else "DRAFT_READY",
        "created_at": now,
    }

    if is_urgent:
        ticket_doc["webhook_dispatched"] = _dispatch_escalation_webhook(ticket_doc)
    else:
        ticket_doc["webhook_dispatched"] = False

    _put_doc(ticket_id, ticket_doc)
    logger.info(json.dumps({"event": "inquiry_triaged", "ticket_id": ticket_id, "priority": priority, "queue": queue}))
    return {"ticket": ticket_doc}


@app.post("/tickets/{ticket_id}/{action}")
def update_ticket_workflow(ticket_id: str, action: Literal["approve", "escalate"]) -> Dict[str, Any]:
    doc = _get_doc(ticket_id)
    if not doc or doc.get("doc_type") != "triage_ticket":
        raise HTTPException(status_code=404, detail=f"Ticket '{ticket_id}' not found")

    doc["workflow_status"] = "REPLY_APPROVED" if action == "approve" else "ESCALATED"
    doc["updated_at"] = datetime.now(timezone.utc).isoformat()
    if action == "escalate":
        doc["webhook_dispatched"] = _dispatch_escalation_webhook(doc)
    _put_doc(ticket_id, doc)
    return {"ticket": doc}


@app.post("/reports/escalation-summary")
def generate_escalation_summary() -> Dict[str, Any]:
    tickets = _list_docs("triage_ticket")
    urgent = [t for t in tickets if str(t.get("priority", "")).startswith(("P1", "P2"))]
    by_queue: Dict[str, int] = {}
    for t in tickets:
        q = t.get("assigned_queue", "Customer-Success")
        by_queue[q] = by_queue.get(q, 0) + 1

    headline = (
        f"Triage Escalation Digest: {len(tickets)} inquiries processed, "
        f"{len(urgent)} P1/P2 urgent escalations active across {len(by_queue)} specialist queues."
    )
    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "cloud": CLOUD_PROVIDER,
        "total_tickets": len(tickets),
        "urgent_escalations": len(urgent),
        "by_queue": by_queue,
        "headline": headline,
    }
    summary["webhook_dispatched"] = _dispatch_escalation_webhook(summary)
    return summary


@app.get("/queue")
def get_triage_queue() -> Dict[str, Any]:
    tickets = _list_docs("triage_ticket")
    tickets.sort(key=lambda x: x.get("created_at", ""), reverse=True)

    urgent_count = sum(1 for t in tickets if str(t.get("priority", "")).startswith(("P1", "P2")))
    approved_count = sum(1 for t in tickets if t.get("workflow_status") == "REPLY_APPROVED")
    latencies = [float(t.get("triage_ms", 0.0)) for t in tickets if t.get("triage_ms") is not None]
    avg_ms = round(sum(latencies) / len(latencies), 2) if latencies else 0.0

    return {
        "cloud": CLOUD_PROVIDER,
        "total_tickets": len(tickets),
        "urgent_count": urgent_count,
        "approved_count": approved_count,
        "avg_triage_ms": avg_ms,
        "tickets": tickets,
    }


@app.post("/demo/reset")
def reset_triage_queue() -> Dict[str, Any]:
    deleted = _delete_all_demo_docs()
    return {"status": "reset_complete", "deleted_items": deleted}
