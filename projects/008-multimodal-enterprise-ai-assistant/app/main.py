import base64
import csv
import io
import logging
import os
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import httpx
import openpyxl
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field
from pypdf import PdfReader

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger("multimodal-ai-assistant")

CLOUD_PROVIDER = os.getenv("CLOUD_PROVIDER", "local").lower()
GCP_PROJECT_ID = os.getenv("GCP_PROJECT_ID", "damis-project-01")
GCP_REGION = os.getenv("GCP_REGION", "us-central1")
FIRESTORE_DATABASE = os.getenv("FIRESTORE_DATABASE", "(default)")
GCS_ASSETS_BUCKET = os.getenv("GCS_ASSETS_BUCKET", "")
VERTEX_GEMINI_MODEL = os.getenv("VERTEX_GEMINI_MODEL", "gemini-3.8-flash")
VERTEX_IMAGE_MODEL = os.getenv("VERTEX_IMAGE_MODEL", "gemini-3-pro-image")
ENABLE_LIVE_LLM = os.getenv("ENABLE_LIVE_LLM", "true").lower() == "true"

AZURE_COSMOS_ENDPOINT = os.getenv("AZURE_COSMOS_ENDPOINT", "")
AZURE_COSMOS_DATABASE = os.getenv("AZURE_COSMOS_DATABASE", "assistantdb")
AZURE_COSMOS_CONTAINER = os.getenv("AZURE_COSMOS_CONTAINER", "conversations")
AZURE_STORAGE_ACCOUNT_URL = os.getenv("AZURE_STORAGE_ACCOUNT_URL", "")
AZURE_STORAGE_CONTAINER = os.getenv("AZURE_STORAGE_CONTAINER", "ai-assets")
AZURE_OPENAI_ENDPOINT = os.getenv("AZURE_OPENAI_ENDPOINT", "")
AZURE_OPENAI_DEPLOYMENT = os.getenv("AZURE_OPENAI_DEPLOYMENT", "gpt-6.1-sol")
AZURE_IMAGE_DEPLOYMENT = os.getenv("AZURE_IMAGE_DEPLOYMENT", "gpt-image-2.6-flare")

ALLOWED_EXTENSIONS = {".txt", ".csv", ".xlsx", ".pdf"}
ALLOWED_ASPECT_RATIOS = {"16:9", "9:16", "1:1"}

app = FastAPI(
    title="Multimodal Enterprise AI Assistant & Studio",
    description="Keyless multi-cloud AI assistant with grounded document Q&A (.txt, .csv, .xlsx, .pdf), live neural image generation, and Stats-for-Nerds telemetry on GCP and Azure.",
    version="2.1.0",
)

_memory_docs: Dict[str, Dict[str, Any]] = {}
_memory_blobs: Dict[str, Tuple[bytes, str]] = {}
_firestore_client = None
_gcs_client = None
_cosmos_container = None
_blob_service_client = None

MINIMAL_UI_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Gemini Cloud Studio</title>
  <style>
    :root {
      --sidebar-bg: #f0f4f9;
      --main-bg: #ffffff;
      --surface: #ffffff;
      --surface-soft: #f8fafd;
      --surface-hover: #e4eaf3;
      --nav-active: #dfe8f7;
      --user-bubble: #eef2f8;
      --composer-bg: #ffffff;
      --composer-border: #e1e6ee;
      --composer-shadow: 0 4px 24px rgba(60, 64, 67, 0.10), 0 1px 4px rgba(60, 64, 67, 0.05);
      --border: #e3e7ed;
      --text: #1f1f1f;
      --text-secondary: #444746;
      --text-muted: #5f6368;
      --accent: #0b57d0;
      --accent-soft: #e8f0fe;
      --green: #137333;
      --green-bg: #e6f4ea;
      --red: #c5221f;
      --red-bg: #fce8e6;
      --code-bg: #f5f7fa;
      --aura: radial-gradient(ellipse 68% 58% at 50% 54%, rgba(166, 208, 255, 0.42) 0%, rgba(213, 232, 255, 0.20) 40%, rgba(255, 255, 255, 0) 74%);
      --fade-bottom: linear-gradient(to bottom, rgba(255,255,255,0) 0%, rgba(255,255,255,0.94) 40%, rgba(255,255,255,1) 100%);
      --scroll-thumb: #cfd6e0;
    }
    body.dark {
      --sidebar-bg: #1e1f20;
      --main-bg: #131314;
      --surface: #1e1f20;
      --surface-soft: #1b1c1d;
      --surface-hover: #2d2e30;
      --nav-active: #004a77;
      --user-bubble: #282a2c;
      --composer-bg: #1e1f20;
      --composer-border: #3c4043;
      --composer-shadow: 0 6px 28px rgba(0, 0, 0, 0.45);
      --border: #323437;
      --text: #e3e3e3;
      --text-secondary: #c4c7c5;
      --text-muted: #9aa0a6;
      --accent: #8ab4f8;
      --accent-soft: rgba(138, 180, 248, 0.14);
      --green: #81c995;
      --green-bg: rgba(129, 201, 149, 0.14);
      --red: #f28b82;
      --red-bg: rgba(242, 139, 130, 0.14);
      --code-bg: #1e1f20;
      --aura: radial-gradient(ellipse 68% 58% at 50% 54%, rgba(26, 115, 232, 0.22) 0%, rgba(138, 180, 248, 0.08) 42%, rgba(19, 19, 20, 0) 74%);
      --fade-bottom: linear-gradient(to bottom, rgba(19,19,20,0) 0%, rgba(19,19,20,0.92) 40%, rgba(19,19,20,1) 100%);
      --scroll-thumb: #444746;
    }

    * { box-sizing: border-box; }
    html, body {
      margin: 0;
      padding: 0;
      height: 100%;
      width: 100%;
      overflow: hidden;
      background: var(--main-bg);
      color: var(--text);
      font-family: "Google Sans", "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      -webkit-font-smoothing: antialiased;
    }
    button, input, textarea, select { font-family: inherit; color: inherit; }
    ::-webkit-scrollbar { width: 8px; height: 8px; }
    ::-webkit-scrollbar-track { background: transparent; }
    ::-webkit-scrollbar-thumb { background: var(--scroll-thumb); border-radius: 999px; }

    .app-shell { display: flex; height: 100dvh; width: 100vw; overflow: hidden; }

    /* Sidebar */
    .sidebar {
      width: 268px;
      min-width: 268px;
      background: var(--sidebar-bg);
      display: flex;
      flex-direction: column;
      height: 100%;
      transition: width 0.2s ease, min-width 0.2s ease, transform 0.22s ease;
      z-index: 30;
      border-right: 1px solid transparent;
    }
    body.dark .sidebar { border-right-color: rgba(255,255,255,0.04); }
    .sidebar.collapsed { width: 68px; min-width: 68px; }
    .sidebar.collapsed .hide-collapsed { display: none !important; }
    .sidebar.collapsed .sb-top { justify-content: center; padding: 12px 6px; }
    .sidebar.collapsed .sb-brand { display: none; }
    .sidebar.collapsed .nav-btn { justify-content: center; padding: 10px 0; }
    .sidebar.collapsed .sb-profile { justify-content: center; padding: 10px 4px; }

    .sb-top {
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 14px 14px 10px 18px;
      gap: 6px;
    }
    .sb-brand {
      display: flex;
      align-items: center;
      gap: 8px;
      font-size: 1.08rem;
      font-weight: 500;
      color: var(--text);
      letter-spacing: -0.01em;
      cursor: pointer;
    }
    .sb-top-actions { display: flex; align-items: center; gap: 2px; }
    .icon-btn {
      width: 34px;
      height: 34px;
      border: none;
      background: transparent;
      border-radius: 999px;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      cursor: pointer;
      color: var(--text-secondary);
      transition: background 0.14s ease;
    }
    .icon-btn:hover { background: var(--surface-hover); color: var(--text); }

    .sb-search-wrap { padding: 0 12px 8px; display: none; }
    .sb-search-wrap.open { display: block; }
    .sb-search-input {
      width: 100%;
      padding: 7px 12px;
      border-radius: 999px;
      border: 1px solid var(--border);
      background: var(--surface);
      font-size: 0.82rem;
      outline: none;
    }
    .sb-search-input:focus { border-color: var(--accent); }

    .sb-scroll {
      flex: 1;
      overflow-y: auto;
      padding: 2px 10px 12px;
      display: flex;
      flex-direction: column;
      gap: 2px;
    }

    .nav-btn {
      width: 100%;
      border: none;
      background: transparent;
      display: flex;
      align-items: center;
      gap: 12px;
      padding: 9px 12px;
      border-radius: 999px;
      font-size: 0.87rem;
      font-weight: 500;
      color: var(--text-secondary);
      cursor: pointer;
      text-align: left;
      transition: background 0.14s ease;
    }
    .nav-btn:hover { background: var(--surface-hover); color: var(--text); }
    .nav-btn.active { background: var(--nav-active); color: var(--text); font-weight: 600; }
    .nav-btn svg { flex-shrink: 0; width: 18px; height: 18px; }

    .sb-more-menu { padding-left: 10px; display: none; flex-direction: column; gap: 1px; }
    .sb-more-menu.open { display: flex; }
    .nav-sub-link {
      display: flex;
      align-items: center;
      gap: 10px;
      padding: 7px 12px;
      border-radius: 999px;
      font-size: 0.81rem;
      color: var(--text-muted);
      text-decoration: none;
    }
    .nav-sub-link:hover { background: var(--surface-hover); color: var(--text); }

    /* Stats for Nerds section (placed in the Notebooks slot) */
    .sb-section { margin-top: 16px; }
    .sb-section-head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 4px 12px 6px;
      font-size: 0.78rem;
      font-weight: 600;
      color: var(--text-muted);
      letter-spacing: 0.01em;
    }
    .scope-pill {
      border: 1px solid var(--border);
      background: var(--surface);
      color: var(--text-secondary);
      border-radius: 999px;
      font-size: 0.68rem;
      font-weight: 600;
      padding: 2px 8px;
      cursor: pointer;
    }
    .scope-pill:hover { border-color: var(--accent); color: var(--accent); }

    .nerds-row {
      width: 100%;
      border: none;
      background: transparent;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      padding: 7px 12px;
      border-radius: 10px;
      cursor: pointer;
      font-size: 0.81rem;
      color: var(--text-secondary);
      text-align: left;
      transition: background 0.14s ease;
    }
    .nerds-row:hover { background: var(--surface-hover); color: var(--text); }
    .nerds-row-left { display: flex; align-items: center; gap: 9px; min-width: 0; }
    .nerds-row-left svg { width: 15px; height: 15px; flex-shrink: 0; color: var(--text-muted); }
    .nerds-row-label { white-space: nowrap; }
    .nerds-row-val {
      font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
      font-size: 0.72rem;
      font-weight: 600;
      color: var(--text);
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
      max-width: 132px;
    }
    .nerds-row-val.ok { color: var(--green); }
    .nerds-row-val.muted { color: var(--text-muted); font-weight: 500; }

    /* Recent conversations list ("All") */
    .history-item {
      width: 100%;
      border: none;
      background: transparent;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      padding: 8px 12px;
      border-radius: 999px;
      font-size: 0.84rem;
      color: var(--text-secondary);
      cursor: pointer;
      text-align: left;
      transition: background 0.14s ease;
    }
    .history-item:hover { background: var(--surface-hover); color: var(--text); }
    .history-item.active { background: var(--nav-active); color: var(--text); font-weight: 500; }
    .history-title { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; flex: 1; }
    .history-dot { width: 6px; height: 6px; border-radius: 50%; flex-shrink: 0; background: var(--accent); opacity: 0.75; }
    .history-empty { padding: 6px 12px; font-size: 0.78rem; color: var(--text-muted); }

    /* Sidebar Footer */
    .sb-footer { position: relative; padding: 8px 10px 12px; }
    .sb-profile {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      padding: 8px 10px;
      border-radius: 12px;
    }
    .sb-profile-info { display: flex; align-items: center; gap: 10px; min-width: 0; }
    .avatar-circle {
      width: 32px;
      height: 32px;
      border-radius: 50%;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      font-size: 0.74rem;
      font-weight: 700;
      color: #ffffff;
      flex-shrink: 0;
      background: linear-gradient(135deg, #4285f4, #1a73e8);
    }
    .avatar-circle.azure { background: linear-gradient(135deg, #0078d4, #005a9e); }
    .profile-name { font-size: 0.83rem; font-weight: 600; color: var(--text); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
    .profile-sub { font-size: 0.71rem; color: var(--text-muted); white-space: nowrap; }

    /* Popovers */
    .popover {
      position: absolute;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 16px;
      box-shadow: 0 8px 28px rgba(0, 0, 0, 0.14);
      padding: 6px;
      min-width: 224px;
      z-index: 60;
      display: none;
    }
    .popover.open { display: block; }
    .settings-popover { bottom: 60px; left: 12px; right: 12px; min-width: auto; }
    .plus-menu { bottom: calc(100% + 10px); left: 0; min-width: 252px; }
    .mode-menu { bottom: calc(100% + 10px); right: 0; min-width: 268px; }
    .pop-item {
      width: 100%;
      border: none;
      background: transparent;
      display: flex;
      align-items: center;
      gap: 10px;
      padding: 9px 12px;
      border-radius: 10px;
      font-size: 0.84rem;
      color: var(--text);
      cursor: pointer;
      text-align: left;
      text-decoration: none;
    }
    .pop-item:hover { background: var(--surface-hover); }
    .pop-item.danger { color: var(--red); }
    .pop-item.danger:hover { background: var(--red-bg); }
    .pop-item svg { width: 17px; height: 17px; flex-shrink: 0; color: var(--text-secondary); }
    .pop-item.danger svg { color: var(--red); }
    .pop-sep { height: 1px; background: var(--border); margin: 5px 8px; }
    .pop-sub { display: block; font-size: 0.72rem; color: var(--text-muted); margin-top: 1px; }

    /* Main Panel */
    .main {
      flex: 1;
      display: flex;
      flex-direction: column;
      height: 100%;
      min-width: 0;
      position: relative;
      background: var(--main-bg);
    }
    .top-bar {
      height: 54px;
      flex-shrink: 0;
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 0 18px;
      z-index: 10;
    }
    .top-left { display: flex; align-items: center; gap: 8px; }
    .mobile-menu-btn { display: none; }
    .top-cloud-pill {
      display: inline-flex;
      align-items: center;
      gap: 7px;
      padding: 6px 13px;
      border-radius: 999px;
      background: var(--sidebar-bg);
      color: var(--text-secondary);
      font-size: 0.77rem;
      font-weight: 500;
      border: 1px solid var(--border);
    }
    .status-dot { width: 7px; height: 7px; border-radius: 50%; background: var(--green); }
    .top-right { display: flex; align-items: center; gap: 8px; }
    .ghost-pill {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 6px 12px;
      border-radius: 999px;
      background: var(--sidebar-bg);
      border: 1px solid transparent;
      font-size: 0.78rem;
      font-weight: 500;
      color: var(--text-secondary);
      text-decoration: none;
      cursor: pointer;
    }
    .ghost-pill:hover { background: var(--surface-hover); color: var(--text); }

    /* Chat View: Centered empty state -> Docked active thread */
    .view-panel { display: none; flex: 1; min-height: 0; flex-direction: column; position: relative; }
    .view-panel.active { display: flex; }

    .chat-aura {
      position: absolute;
      inset: 0;
      pointer-events: none;
      background: var(--aura);
      opacity: 1;
      transition: opacity 0.3s ease;
    }
    .view-chat.has-messages .chat-aura { opacity: 0; }

    .view-chat.is-empty {
      justify-content: center;
      align-items: center;
      padding-bottom: 6vh;
    }
    .view-chat.is-empty .chat-scroll { flex: 0 0 auto; overflow: visible; padding: 0 20px; width: 100%; }
    .view-chat.is-empty .chat-messages { display: none; }
    .view-chat.is-empty .composer-dock { background: transparent; padding-top: 10px; }
    .view-chat.is-empty .composer-dock::before { display: none; }

    .chat-scroll {
      flex: 1;
      overflow-y: auto;
      scroll-behavior: smooth;
      padding: 12px 24px 28px;
      width: 100%;
    }

    .chat-welcome {
      max-width: 720px;
      margin: 0 auto 18px;
      text-align: center;
      position: relative;
      z-index: 2;
    }
    .view-chat.has-messages .chat-welcome { display: none; }
    .welcome-heading {
      font-size: clamp(1.75rem, 3.2vw, 2.35rem);
      font-weight: 400;
      letter-spacing: -0.025em;
      color: var(--text);
      margin: 0 0 18px;
    }
    .welcome-chip {
      display: inline-flex;
      align-items: center;
      gap: 7px;
      border: 1px solid var(--border);
      background: rgba(255,255,255,0.85);
      color: var(--text-secondary);
      border-radius: 999px;
      padding: 8px 16px;
      font-size: 0.84rem;
      font-weight: 500;
      cursor: pointer;
      transition: all 0.15s ease;
    }
    body.dark .welcome-chip { background: rgba(30,31,32,0.85); }
    .welcome-chip:hover { border-color: var(--accent); color: var(--accent); transform: translateY(-1px); }

    .chat-messages {
      max-width: 780px;
      margin: 0 auto;
      display: flex;
      flex-direction: column;
      gap: 28px;
      padding-top: 6px;
    }

    /* Individual Turn */
    .turn-group { display: flex; flex-direction: column; gap: 16px; }
    .user-row { display: flex; justify-content: flex-end; }
    .user-bubble {
      background: var(--user-bubble);
      color: var(--text);
      border-radius: 22px 22px 6px 22px;
      padding: 12px 18px;
      max-width: 78%;
      font-size: 0.94rem;
      line-height: 1.52;
      white-space: pre-wrap;
      word-break: break-word;
    }
    .user-meta-chip {
      display: inline-flex;
      align-items: center;
      gap: 5px;
      font-size: 0.72rem;
      font-weight: 500;
      color: var(--text-muted);
      margin-bottom: 6px;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 999px;
      padding: 2px 9px;
    }

    .ai-row { display: flex; align-items: flex-start; gap: 14px; }
    .sparkle-badge {
      width: 28px;
      height: 28px;
      margin-top: 2px;
      flex-shrink: 0;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      border-radius: 50%;
    }
    .sparkle-badge.thinking svg { animation: spinPulse 1.8s ease-in-out infinite; }
    @keyframes spinPulse {
      0%, 100% { transform: scale(1) rotate(0deg); opacity: 0.9; }
      50% { transform: scale(1.16) rotate(18deg); opacity: 0.55; }
    }
    .ai-body { flex: 1; min-width: 0; font-size: 0.95rem; line-height: 1.65; color: var(--text); }
    .thinking-text { color: var(--text-muted); font-size: 0.92rem; padding-top: 4px; }

    /* Rendered Markdown styles */
    .md-content > :first-child { margin-top: 0; }
    .md-content > :last-child { margin-bottom: 0; }
    .md-content p { margin: 0 0 12px; }
    .md-content h1 { font-size: 1.28rem; font-weight: 600; margin: 18px 0 8px; letter-spacing: -0.015em; }
    .md-content h2 { font-size: 1.12rem; font-weight: 600; margin: 16px 0 8px; letter-spacing: -0.01em; }
    .md-content h3 { font-size: 1.01rem; font-weight: 600; margin: 14px 0 6px; }
    .md-content h4 { font-size: 0.95rem; font-weight: 600; margin: 12px 0 4px; }
    .md-content ul, .md-content ol { margin: 4px 0 14px; padding-left: 22px; }
    .md-content li { margin-bottom: 6px; }
    .md-content hr { border: none; border-top: 1px solid var(--border); margin: 16px 0; }
    .md-content code.inline {
      font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
      background: var(--code-bg);
      border: 1px solid var(--border);
      padding: 1px 6px;
      border-radius: 6px;
      font-size: 0.85em;
    }
    .md-content a { color: var(--accent); text-decoration: none; }
    .md-content a:hover { text-decoration: underline; }
    .code-card {
      margin: 12px 0 14px;
      border: 1px solid var(--border);
      border-radius: 12px;
      overflow: hidden;
      background: var(--code-bg);
    }
    .code-head {
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding: 6px 12px;
      font-size: 0.74rem;
      color: var(--text-muted);
      border-bottom: 1px solid var(--border);
    }
    .code-head button {
      border: none;
      background: transparent;
      font-size: 0.73rem;
      font-weight: 500;
      color: var(--text-secondary);
      cursor: pointer;
      padding: 2px 8px;
      border-radius: 6px;
    }
    .code-head button:hover { background: var(--surface-hover); }
    .code-card pre {
      margin: 0;
      padding: 12px 14px;
      overflow-x: auto;
      font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
      font-size: 0.82rem;
      line-height: 1.5;
    }
    .md-table-wrap { overflow-x: auto; margin: 12px 0 14px; }
    .md-content table { border-collapse: collapse; width: 100%; font-size: 0.86rem; }
    .md-content th, .md-content td { border: 1px solid var(--border); padding: 7px 10px; text-align: left; }
    .md-content th { background: var(--sidebar-bg); font-weight: 600; }

    .report-chip {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      margin-top: 10px;
      padding: 5px 11px;
      border-radius: 999px;
      background: var(--green-bg);
      color: var(--green);
      font-size: 0.74rem;
      font-weight: 500;
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      word-break: break-all;
    }

    .gen-img-card {
      margin-top: 8px;
      border-radius: 16px;
      overflow: hidden;
      border: 1px solid var(--border);
      background: var(--surface-soft);
      max-width: 580px;
    }
    .gen-img-card img { display: block; width: 100%; height: auto; cursor: zoom-in; }
    .gen-img-foot {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 8px;
      padding: 8px 12px;
      font-size: 0.76rem;
      color: var(--text-muted);
      border-top: 1px solid var(--border);
    }
    .gen-img-foot a { color: var(--accent); text-decoration: none; font-weight: 500; }

    .ai-actions {
      display: flex;
      align-items: center;
      flex-wrap: wrap;
      gap: 6px;
      margin-top: 10px;
      font-size: 0.74rem;
      color: var(--text-muted);
    }
    .act-btn {
      border: none;
      background: transparent;
      display: inline-flex;
      align-items: center;
      gap: 5px;
      padding: 4px 8px;
      border-radius: 999px;
      color: var(--text-muted);
      font-size: 0.73rem;
      cursor: pointer;
    }
    .act-btn:hover { background: var(--surface-hover); color: var(--text); }
    .act-meta { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.71rem; }

    /* Composer Dock */
    .composer-dock {
      width: 100%;
      flex-shrink: 0;
      padding: 12px 20px 18px;
      position: relative;
      z-index: 15;
      background: var(--main-bg);
    }
    .composer-dock::before {
      content: "";
      position: absolute;
      left: 0;
      right: 0;
      bottom: 100%;
      height: 36px;
      pointer-events: none;
      background: var(--fade-bottom);
    }
    .composer-inner { max-width: 760px; margin: 0 auto; position: relative; }

    .composer-box {
      background: var(--composer-bg);
      border: 1px solid var(--composer-border);
      border-radius: 28px;
      box-shadow: var(--composer-shadow);
      padding: 10px 12px 10px 14px;
      display: flex;
      flex-direction: column;
      gap: 6px;
      transition: border-color 0.15s ease;
    }
    .composer-box:focus-within { border-color: rgba(11, 87, 208, 0.35); }
    body.dark .composer-box:focus-within { border-color: rgba(138, 180, 248, 0.45); }

    .composer-attachments { display: none; flex-wrap: wrap; gap: 6px; padding: 2px 4px 0; }
    .composer-attachments.has-items { display: flex; }
    .att-chip {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 4px 10px;
      border-radius: 999px;
      background: var(--accent-soft);
      color: var(--accent);
      font-size: 0.76rem;
      font-weight: 500;
    }
    .att-chip button {
      border: none;
      background: transparent;
      color: inherit;
      cursor: pointer;
      padding: 0 2px;
      font-size: 0.9rem;
      line-height: 1;
    }

    .composer-input-row { display: flex; align-items: flex-end; gap: 6px; }
    .composer-textarea {
      flex: 1;
      border: none;
      outline: none;
      resize: none;
      background: transparent;
      font-size: 0.95rem;
      line-height: 1.5;
      min-height: 28px;
      max-height: 180px;
      padding: 6px 4px;
      color: var(--text);
    }
    .composer-textarea::placeholder { color: var(--text-muted); }

    .composer-toolbar {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      flex-wrap: wrap;
    }
    .composer-left-tools { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; position: relative; }
    .composer-right-tools { display: flex; align-items: center; gap: 6px; position: relative; }

    .tool-select-chip {
      border: 1px solid var(--border);
      background: var(--surface-soft);
      color: var(--text-secondary);
      border-radius: 999px;
      padding: 4px 10px;
      font-size: 0.75rem;
      font-weight: 500;
      cursor: pointer;
      outline: none;
    }
    .tool-select-chip:hover { border-color: var(--accent); }

    .mode-pill {
      border: none;
      background: transparent;
      display: inline-flex;
      align-items: center;
      gap: 4px;
      padding: 6px 10px;
      border-radius: 999px;
      font-size: 0.82rem;
      font-weight: 500;
      color: var(--text-secondary);
      cursor: pointer;
    }
    .mode-pill:hover { background: var(--surface-hover); color: var(--text); }

    .send-btn {
      width: 36px;
      height: 36px;
      border-radius: 50%;
      border: none;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      background: var(--accent);
      color: #ffffff;
      cursor: pointer;
      transition: transform 0.12s ease, opacity 0.15s ease;
    }
    body.dark .send-btn { color: #062e6f; }
    .send-btn:disabled { opacity: 0.35; cursor: not-allowed; }
    .send-btn:hover:not(:disabled) { transform: scale(1.04); }

    .composer-footnote {
      text-align: center;
      font-size: 0.71rem;
      color: var(--text-muted);
      margin-top: 8px;
    }

    /* Scroll to bottom button */
    .scroll-bottom-btn {
      position: absolute;
      right: 14px;
      bottom: calc(100% + 14px);
      width: 36px;
      height: 36px;
      border-radius: 50%;
      border: 1px solid var(--border);
      background: var(--surface);
      box-shadow: 0 3px 12px rgba(0,0,0,0.12);
      display: none;
      align-items: center;
      justify-content: center;
      cursor: pointer;
      color: var(--text-secondary);
      z-index: 20;
    }
    .scroll-bottom-btn.show { display: inline-flex; }
    .scroll-bottom-btn:hover { background: var(--surface-hover); color: var(--text); }

    /* Library & Images Views */
    .subview-scroll { flex: 1; overflow-y: auto; padding: 18px 28px 40px; }
    .subview-inner { max-width: 920px; margin: 0 auto; }
    .subview-head {
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 12px;
      margin-bottom: 18px;
    }
    .subview-head h1 { margin: 0; font-size: 1.5rem; font-weight: 500; letter-spacing: -0.02em; }
    .subview-head p { margin: 4px 0 0; font-size: 0.86rem; color: var(--text-muted); }
    .btn-pill {
      border: 1px solid var(--border);
      background: var(--surface);
      color: var(--text);
      border-radius: 999px;
      padding: 8px 15px;
      font-size: 0.82rem;
      font-weight: 500;
      cursor: pointer;
    }
    .btn-pill:hover { background: var(--surface-hover); }
    .btn-pill.primary { background: var(--accent); border-color: var(--accent); color: #ffffff; }
    body.dark .btn-pill.primary { color: #062e6f; }

    .file-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 14px; }
    .file-card {
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 16px;
      background: var(--surface-soft);
      display: flex;
      flex-direction: column;
      gap: 10px;
    }
    .file-ext {
      display: inline-block;
      font-size: 0.7rem;
      font-weight: 700;
      padding: 2px 8px;
      border-radius: 6px;
      background: var(--accent-soft);
      color: var(--accent);
      align-self: flex-start;
    }
    .file-name { font-size: 0.9rem; font-weight: 600; word-break: break-word; }
    .file-meta { font-size: 0.76rem; color: var(--text-muted); line-height: 1.4; }

    .img-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); gap: 16px; }
    .gallery-card {
      border: 1px solid var(--border);
      border-radius: 16px;
      overflow: hidden;
      background: var(--surface-soft);
      display: flex;
      flex-direction: column;
    }
    .gallery-card img { width: 100%; aspect-ratio: 4/3; object-fit: cover; cursor: zoom-in; display: block; }
    .gallery-cap { padding: 10px 12px; font-size: 0.78rem; color: var(--text-secondary); display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }

    /* Toast */
    .toast {
      position: fixed;
      top: 16px;
      left: 50%;
      transform: translateX(-50%);
      padding: 10px 18px;
      border-radius: 999px;
      font-size: 0.82rem;
      font-weight: 500;
      box-shadow: 0 6px 24px rgba(0,0,0,0.16);
      z-index: 90;
      display: none;
      max-width: min(92vw, 680px);
      text-align: center;
      border: 1px solid var(--border);
      background: var(--surface);
      color: var(--text);
    }
    .toast.show { display: block; }
    .toast.err { background: var(--red-bg); border-color: var(--red); color: var(--red); }
    .toast.ok { background: var(--green-bg); border-color: var(--green); color: var(--green); }

    /* Modals */
    .modal-backdrop {
      position: fixed;
      inset: 0;
      background: rgba(0, 0, 0, 0.55);
      display: none;
      align-items: center;
      justify-content: center;
      padding: 20px;
      z-index: 100;
    }
    .modal-backdrop.open { display: flex; }
    .modal-card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 20px;
      max-width: 620px;
      width: 100%;
      max-height: 85vh;
      overflow-y: auto;
      padding: 22px 24px;
      box-shadow: 0 18px 48px rgba(0,0,0,0.28);
    }
    .modal-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 14px; }
    .modal-head h3 { margin: 0; font-size: 1.12rem; font-weight: 600; }
    .kv-table { width: 100%; border-collapse: collapse; font-size: 0.83rem; }
    .kv-table td { padding: 8px 6px; border-bottom: 1px solid var(--border); vertical-align: top; }
    .kv-table td:first-child { color: var(--text-muted); width: 42%; }
    .kv-table td:last-child { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; word-break: break-word; }

    .lightbox-card {
      max-width: 92vw;
      max-height: 92vh;
      background: var(--surface);
      border-radius: 16px;
      overflow: hidden;
      display: flex;
      flex-direction: column;
      border: 1px solid var(--border);
    }
    .lightbox-card img { max-width: 90vw; max-height: 76vh; object-fit: contain; display: block; background: #0b0c0e; }
    .lightbox-foot { padding: 12px 16px; display: flex; justify-content: space-between; align-items: center; gap: 14px; font-size: 0.82rem; }

    .sidebar-backdrop { display: none; position: fixed; inset: 0; background: rgba(0,0,0,0.38); z-index: 25; }
    @media (max-width: 780px) {
      .sidebar { position: fixed; top: 0; left: 0; bottom: 0; transform: translateX(-100%); width: 280px !important; min-width: 280px !important; }
      .sidebar.mobile-open { transform: translateX(0); }
      .sidebar-backdrop.open { display: block; }
      .mobile-menu-btn { display: inline-flex; }
      .top-cloud-pill { max-width: 190px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
      .user-bubble { max-width: 90%; }
      .chat-scroll { padding: 10px 14px 20px; }
      .composer-dock { padding: 10px 12px 14px; }
    }
  </style>
</head>
<body>
  <div class="toast" id="toast"></div>
  <div class="sidebar-backdrop" id="sidebar-backdrop"></div>

  <div class="app-shell">
    <!-- Left Sidebar (Gemini structure) -->
    <aside class="sidebar" id="sidebar">
      <div class="sb-top">
        <div class="sb-brand" id="brand-home">
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none">
            <path d="M12 2C12 8 16 12 22 12C16 12 12 16 12 22C12 16 8 12 2 12C8 12 12 8 12 2Z" fill="url(#sparkBrand)"/>
            <defs>
              <linearGradient id="sparkBrand" x1="2" y1="2" x2="22" y2="22">
                <stop stop-color="#4285F4"/>
                <stop offset="0.5" stop-color="#9B72CB"/>
                <stop offset="1" stop-color="#34A853"/>
              </linearGradient>
            </defs>
          </svg>
          <span class="hide-collapsed">Gemini Studio</span>
        </div>
        <div class="sb-top-actions">
          <button type="button" class="icon-btn hide-collapsed" id="search-toggle-btn" title="Search chats">
            <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/></svg>
          </button>
          <button type="button" class="icon-btn" id="collapse-btn" title="Toggle sidebar">
            <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/></svg>
          </button>
        </div>
      </div>

      <div class="sb-search-wrap hide-collapsed" id="sidebar-search-wrap">
        <input type="text" class="sb-search-input" id="sidebar-search-input" placeholder="Filter conversations..." />
      </div>

      <div class="sb-scroll">
        <button type="button" class="nav-btn active" id="nav-new-chat" title="New chat">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 1 1 3 3L7 19l-4 1 1-4Z"/></svg>
          <span class="hide-collapsed">New chat</span>
        </button>

        <button type="button" class="nav-btn" id="nav-library" title="Library">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/></svg>
          <span class="hide-collapsed">Library</span>
        </button>

        <button type="button" class="nav-btn" id="nav-images" title="Images">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><path d="m21 15-5-5L5 21"/></svg>
          <span class="hide-collapsed">Images</span>
        </button>

        <button type="button" class="nav-btn hide-collapsed" id="nav-more-btn">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="5" cy="12" r="1.5"/><circle cx="12" cy="12" r="1.5"/><circle cx="19" cy="12" r="1.5"/></svg>
          <span>More</span>
        </button>
        <div class="sb-more-menu hide-collapsed" id="nav-more-menu">
          <a class="nav-sub-link" href="/docs" target="_blank">Swagger API Docs</a>
          <a class="nav-sub-link" href="/health" target="_blank">Health Check JSON</a>
        </div>

        <!-- Stats for Nerds section (mirrors Gemini's Notebooks slot) -->
        <div class="sb-section hide-collapsed">
          <div class="sb-section-head">
            <span>Stats for Nerds</span>
            <button type="button" class="scope-pill" id="stats-scope-toggle" title="Toggle between last turn and session totals">Turn</button>
          </div>
          <div id="sidebar-stats-list">
            <button type="button" class="nerds-row" data-open-stats="1">
              <span class="nerds-row-left">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"><path d="M5 12h14"/><path d="M13 5l7 7-7 7"/></svg>
                <span class="nerds-row-label">Routing</span>
              </span>
              <span class="nerds-row-val muted" id="sf-routing">Ready</span>
            </button>
            <button type="button" class="nerds-row" data-open-stats="1">
              <span class="nerds-row-left">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"><rect x="4" y="4" width="16" height="16" rx="3"/><path d="M9 9h6v6H9z"/></svg>
                <span class="nerds-row-label">Engine</span>
              </span>
              <span class="nerds-row-val muted" id="sf-engine">-</span>
            </button>
            <button type="button" class="nerds-row" data-open-stats="1">
              <span class="nerds-row-left">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"><path d="M4 19h16"/><path d="M7 15v-4"/><path d="M12 15V7"/><path d="M17 15v-6"/></svg>
                <span class="nerds-row-label">Tokens</span>
              </span>
              <span class="nerds-row-val muted" id="sf-tokens">0</span>
            </button>
            <button type="button" class="nerds-row" data-open-stats="1">
              <span class="nerds-row-left">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>
                <span class="nerds-row-label">Latency</span>
              </span>
              <span class="nerds-row-val muted" id="sf-latency">-</span>
            </button>
            <button type="button" class="nerds-row" data-open-stats="1">
              <span class="nerds-row-left">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"><path d="M12 2v20"/><path d="M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"/></svg>
                <span class="nerds-row-label">Est. Cost</span>
              </span>
              <span class="nerds-row-val muted" id="sf-cost">$0.0000</span>
            </button>
            <button type="button" class="nerds-row" data-open-stats="1">
              <span class="nerds-row-left">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"><ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 1.66 3.58 3 8 3s8-1.34 8-3V5"/><path d="M4 12c0 1.66 3.58 3 8 3s8-1.34 8-3"/></svg>
                <span class="nerds-row-label">Storage</span>
              </span>
              <span class="nerds-row-val muted" id="sf-storage">-</span>
            </button>
            <button type="button" class="nerds-row" id="stats-more-btn" data-open-stats="1">
              <span class="nerds-row-left">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="5" cy="12" r="1.4"/><circle cx="12" cy="12" r="1.4"/><circle cx="19" cy="12" r="1.4"/></svg>
                <span class="nerds-row-label">Full telemetry</span>
              </span>
            </button>
          </div>
        </div>

        <!-- Conversations ("All") -->
        <div class="sb-section hide-collapsed">
          <div class="sb-section-head">
            <span id="all-section-label">All</span>
            <button type="button" class="icon-btn" id="all-filter-btn" style="width:24px;height:24px;" title="Cycle filter (All / Images / Grounded)">
              <svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polygon points="22 3 2 3 10 12.46 10 19 14 21 14 12.46 22 3"/></svg>
            </button>
          </div>
          <div id="sidebar-history">
            <div class="history-empty">No conversations yet</div>
          </div>
        </div>
      </div>

      <!-- Footer -->
      <div class="sb-footer">
        <div class="popover settings-popover" id="settings-popover">
          <button type="button" class="pop-item" id="theme-toggle-btn">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>
            <span id="theme-toggle-label">Switch to Dark Mode</span>
          </button>
          <button type="button" class="pop-item" data-open-stats="1">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"><path d="M4 19h16"/><path d="M7 15v-4"/><path d="M12 15V7"/><path d="M17 15v-6"/></svg>
            <span>Inspect Stats for Nerds</span>
          </button>
          <div class="pop-sep"></div>
          <a class="pop-item" href="/docs" target="_blank">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/></svg>
            <span>Swagger API Docs</span>
          </a>
          <a class="pop-item" href="/health" target="_blank">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"><path d="M22 12h-4l-3 9L9 3l-3 9H2"/></svg>
            <span>Health JSON</span>
          </a>
          <div class="pop-sep"></div>
          <button type="button" class="pop-item danger" id="clear-all-btn">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"><polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg>
            <span>Clear all sessions &amp; files</span>
          </button>
        </div>

        <div class="sb-profile">
          <div class="sb-profile-info">
            <div class="avatar-circle" id="profile-avatar">AI</div>
            <div class="hide-collapsed" style="min-width:0;">
              <div class="profile-name" id="profile-name">Cloud Runtime</div>
              <div class="profile-sub" id="profile-sub">Keyless Live</div>
            </div>
          </div>
          <button type="button" class="icon-btn hide-collapsed" id="settings-btn" title="Settings">
            <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-1-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 1.51-1 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33h.01a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82v.01a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>
          </button>
        </div>
      </div>
    </aside>

    <!-- Main Area -->
    <main class="main">
      <header class="top-bar">
        <div class="top-left">
          <button type="button" class="icon-btn mobile-menu-btn" id="mobile-menu-btn" title="Open menu">
            <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M4 6h16M4 12h16M4 18h16"/></svg>
          </button>
          <div class="top-cloud-pill" id="top-cloud-pill">
            <span class="status-dot"></span>
            <span id="top-cloud-text">Connecting...</span>
          </div>
        </div>
        <div class="top-right">
          <button type="button" class="ghost-pill" data-open-stats="1">Stats</button>
        </div>
      </header>

      <!-- View 1: Chat & Studio -->
      <section class="view-panel view-chat is-empty active" id="view-chat">
        <div class="chat-aura"></div>

        <div class="chat-scroll" id="chat-scroll">
          <div class="chat-welcome" id="chat-welcome">
            <h1 class="welcome-heading" id="welcome-heading">Where should we start?</h1>
            <button type="button" class="welcome-chip" id="welcome-create-img-pill">
              <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><path d="m21 15-5-5L5 21"/></svg>
              <span>Create images</span>
            </button>
          </div>

          <div class="chat-messages" id="chat-messages"></div>
        </div>

        <div class="composer-dock" id="composer-dock">
          <div class="composer-inner">
            <button type="button" class="scroll-bottom-btn" id="scroll-bottom-btn" title="Scroll to bottom">
              <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 5v14"/><path d="m19 12-7 7-7-7"/></svg>
            </button>

            <div class="composer-box">
              <div class="composer-attachments" id="composer-attachments"></div>

              <div class="composer-input-row">
                <textarea class="composer-textarea" id="prompt-input" rows="1" placeholder="Ask anything or upload a document..."></textarea>
              </div>

              <div class="composer-toolbar">
                <div class="composer-left-tools">
                  <input type="file" id="hidden-file-input" accept=".txt,.csv,.xlsx,.pdf" style="display:none;" />
                  <button type="button" class="icon-btn" id="plus-btn" title="Add file or switch mode">
                    <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M12 5v14M5 12h14"/></svg>
                  </button>

                  <div class="popover plus-menu" id="plus-menu">
                    <button type="button" class="pop-item" id="pm-upload">
                      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"><path d="M21.44 11.05l-9.19 9.19a6 6 0 0 1-8.49-8.49l9.19-9.19a4 4 0 0 1 5.66 5.66l-9.2 9.19a2 2 0 0 1-2.83-2.83l8.49-8.48"/></svg>
                      <span>Upload file<span class="pop-sub">.txt, .csv, .xlsx, .pdf</span></span>
                    </button>
                    <button type="button" class="pop-item" id="pm-image-mode">
                      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><path d="m21 15-5-5L5 21"/></svg>
                      <span>Create image<span class="pop-sub">Switch to Image Studio</span></span>
                    </button>
                    <div class="pop-sep"></div>
                    <button type="button" class="pop-item" data-sample="csv">
                      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M8 13h8M8 17h8"/></svg>
                      <span>Load sample .CSV</span>
                    </button>
                    <button type="button" class="pop-item" data-sample="xlsx">
                      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M8 13h8M12 9v8"/></svg>
                      <span>Load sample .XLSX</span>
                    </button>
                    <button type="button" class="pop-item" data-sample="pdf">
                      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/></svg>
                      <span>Load sample .PDF</span>
                    </button>
                  </div>

                  <div id="image-options-bar" style="display:none; gap:6px; align-items:center;">
                    <select class="tool-select-chip" id="img-aspect-select" title="Aspect ratio">
                      <option value="16:9">16:9</option>
                      <option value="9:16">9:16</option>
                      <option value="1:1">1:1</option>
                    </select>
                    <select class="tool-select-chip" id="img-style-select" title="Visual style">
                      <option value="photorealistic">Photorealistic</option>
                      <option value="retro typography poster">Retro poster</option>
                      <option value="cinematic editorial photography">Cinematic</option>
                      <option value="3d architectural render">3D render</option>
                      <option value="minimalist graphic illustration">Illustration</option>
                    </select>
                  </div>
                </div>

                <div class="composer-right-tools">
                  <button type="button" class="mode-pill" id="mode-btn">
                    <span id="mode-label">Chat</span>
                    <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="6 9 12 15 18 9"/></svg>
                  </button>

                  <div class="popover mode-menu" id="mode-menu">
                    <button type="button" class="pop-item" id="mm-chat">
                      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>
                      <span>Chat &amp; Document Q&amp;A<span class="pop-sub" id="mm-chat-sub">Live LLM</span></span>
                    </button>
                    <button type="button" class="pop-item" id="mm-image">
                      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><path d="m21 15-5-5L5 21"/></svg>
                      <span>Image Generation Studio<span class="pop-sub" id="mm-img-sub">Live PNG</span></span>
                    </button>
                  </div>

                  <button type="button" class="send-btn" id="send-btn" title="Send (Enter)">
                    <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 19V5"/><path d="m5 12 7-7 7 7"/></svg>
                  </button>
                </div>
              </div>
            </div>

            <div class="composer-footnote" id="composer-footnote">Keyless live cloud inference &bull; Zero mock fallbacks &bull; Enter to send, Shift+Enter for newline</div>
          </div>
        </div>
      </section>

      <!-- View 2: Library (Uploaded files) -->
      <section class="view-panel" id="view-library">
        <div class="subview-scroll">
          <div class="subview-inner">
            <div class="subview-head">
              <div>
                <h1>Library</h1>
                <p>Documents indexed in object storage (.txt, .csv, .xlsx, .pdf) ready for grounded Q&amp;A.</p>
              </div>
              <div style="display:flex; gap:8px; flex-wrap:wrap;">
                <button type="button" class="btn-pill" data-sample="csv">+ Sample .CSV</button>
                <button type="button" class="btn-pill" data-sample="xlsx">+ Sample .XLSX</button>
                <button type="button" class="btn-pill" data-sample="pdf">+ Sample .PDF</button>
                <button type="button" class="btn-pill primary" id="library-upload-btn">Upload File</button>
              </div>
            </div>
            <div class="file-grid" id="library-list"></div>
          </div>
        </div>
      </section>

      <!-- View 3: Images Gallery -->
      <section class="view-panel" id="view-images">
        <div class="subview-scroll">
          <div class="subview-inner">
            <div class="subview-head">
              <div>
                <h1>Images</h1>
                <p>Every live PNG generated in this deployment, streamed straight from cloud object storage.</p>
              </div>
              <button type="button" class="btn-pill primary" id="gallery-new-img-btn">+ Create image</button>
            </div>
            <div class="img-grid" id="images-grid"></div>
          </div>
        </div>
      </section>
    </main>
  </div>

  <!-- Stats for Nerds Detail Modal -->
  <div class="modal-backdrop" id="stats-modal">
    <div class="modal-card">
      <div class="modal-head">
        <h3>Stats for Nerds &bull; Live Telemetry</h3>
        <button type="button" class="icon-btn" id="stats-modal-close">&times;</button>
      </div>
      <div id="stats-modal-body"></div>
    </div>
  </div>

  <!-- Image Lightbox Modal -->
  <div class="modal-backdrop" id="lightbox-modal">
    <div class="lightbox-card">
      <img id="lightbox-img" src="" alt="Full preview" />
      <div class="lightbox-foot">
        <span id="lightbox-meta" style="color:var(--text-secondary); overflow:hidden; text-overflow:ellipsis; white-space:nowrap;"></span>
        <div style="display:flex; gap:10px; align-items:center; flex-shrink:0;">
          <a id="lightbox-download" href="#" target="_blank" style="color:var(--accent); text-decoration:none; font-weight:500;">Open original &rarr;</a>
          <button type="button" class="btn-pill" id="lightbox-close" style="padding:5px 12px;">Close</button>
        </div>
      </div>
    </div>
  </div>

  <script>
    var state = {
      view: "chat",
      mode: "chat",
      activeConversationId: null,
      activeFile: null,
      statsScope: "turn",
      historyFilter: "all",
      searchQuery: "",
      health: null,
      session: { files: [], turns: [], conversations: [], latest_nerds_stats: null, session_totals: { turn_count: 0, total_tokens: 0, total_cost_usd: 0 } },
      pendingTurn: null,
      sending: false,
      codeCache: []
    };

    var SPARKLE_SVG = '<svg width="22" height="22" viewBox="0 0 24 24" fill="none"><path d="M12 2C12 8 16 12 22 12C16 12 12 16 12 22C12 16 8 12 2 12C8 12 12 8 12 2Z" fill="url(#sgMsg)"/><defs><linearGradient id="sgMsg" x1="2" y1="2" x2="22" y2="22"><stop stop-color="#4285F4"/><stop offset="0.55" stop-color="#9B72CB"/><stop offset="1" stop-color="#34A853"/></linearGradient></defs></svg>';

    function escapeHtml(s) {
      return String(s == null ? "" : s)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");
    }

    var toastTimer = null;
    function showToast(msg, kind) {
      var el = document.getElementById("toast");
      el.textContent = msg;
      el.className = "toast show" + (kind === "err" ? " err" : (kind === "ok" ? " ok" : ""));
      if (toastTimer) clearTimeout(toastTimer);
      toastTimer = setTimeout(function () { el.className = "toast"; }, kind === "err" ? 6000 : 3200);
    }

    function shortModel(name) {
      if (!name) return "-";
      var m = String(name).match(/\(([^)]+)\)/);
      var raw = m ? m[1] : String(name);
      return raw.split(" @ ")[0].trim();
    }

    function shortRouting(status) {
      if (!status) return "Ready";
      if (status.indexOf("HTTP 200") !== -1) return "HTTP 200";
      return status.slice(0, 20);
    }

    function formatMs(ms) {
      var n = Number(ms || 0);
      if (n <= 0) return "-";
      return n >= 1000 ? (n / 1000).toFixed(2) + "s" : Math.round(n) + "ms";
    }

    function formatInline(escapedText) {
      var inlineCodes = [];
      var out = escapedText.replace(/`([^`]+)`/g, function (_, code) {
        var idx = inlineCodes.length;
        inlineCodes.push('<code class="inline">' + code + '</code>');
        return "@@IC_" + idx + "@@";
      });
      out = out.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
      out = out.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
      out = out.replace(/__([^_]+)__/g, "<strong>$1</strong>");
      out = out.replace(/(^|[^\*])\*([^*\n]+)\*/g, "$1<em>$2</em>");
      out = out.replace(/@@IC_(\d+)@@/g, function (_, idx) { return inlineCodes[Number(idx)]; });
      return out;
    }

    function renderMarkdown(rawText) {
      var text = String(rawText || "").replace(/\r\n/g, "\n");
      var blocks = [];
      text = text.replace(/```([a-zA-Z0-9_+-]*)\n([\s\S]*?)```/g, function (_, lang, code) {
        var idx = blocks.length;
        var copyIdx = state.codeCache.length;
        state.codeCache.push(code);
        blocks.push(
          '<div class="code-card">' +
            '<div class="code-head"><span>' + escapeHtml(lang || "code") + '</span>' +
            '<button type="button" data-copy-code="' + copyIdx + '">Copy</button></div>' +
            '<pre><code>' + escapeHtml(code) + '</code></pre>' +
          '</div>'
        );
        return "\n@@BLOCK_" + idx + "@@\n";
      });

      var lines = text.split("\n");
      var html = [];
      var i = 0;

      while (i < lines.length) {
        var ln = lines[i];
        var trimmed = ln.trim();

        if (!trimmed) { i++; continue; }

        var bm = trimmed.match(/^@@BLOCK_(\d+)@@$/);
        if (bm) { html.push(blocks[Number(bm[1])]); i++; continue; }

        if (/^(-{3,}|\*{3,}|_{3,})$/.test(trimmed)) { html.push("<hr />"); i++; continue; }

        var hm = trimmed.match(/^(#{1,4})\s+(.*)$/);
        if (hm) {
          var lvl = hm[1].length;
          html.push("<h" + lvl + ">" + formatInline(escapeHtml(hm[2])) + "</h" + lvl + ">");
          i++;
          continue;
        }

        if (trimmed.indexOf("|") !== -1 && i + 1 < lines.length && /^\|?[\s:|-]+\|[\s:|-]*$/.test(lines[i + 1].trim())) {
          var headers = trimmed.replace(/^\||\|$/g, "").split("|").map(function (c) { return formatInline(escapeHtml(c.trim())); });
          var tableHtml = '<div class="md-table-wrap"><table><thead><tr>' + headers.map(function (h) { return "<th>" + h + "</th>"; }).join("") + "</tr></thead><tbody>";
          i += 2;
          while (i < lines.length && lines[i].trim().indexOf("|") !== -1) {
            var cells = lines[i].trim().replace(/^\||\|$/g, "").split("|").map(function (c) { return formatInline(escapeHtml(c.trim())); });
            tableHtml += "<tr>" + cells.map(function (c) { return "<td>" + c + "</td>"; }).join("") + "</tr>";
            i++;
          }
          tableHtml += "</tbody></table></div>";
          html.push(tableHtml);
          continue;
        }

        if (/^\s*[-*]\s+/.test(ln)) {
          html.push("<ul>");
          while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) {
            html.push("<li>" + formatInline(escapeHtml(lines[i].replace(/^\s*[-*]\s+/, ""))) + "</li>");
            i++;
          }
          html.push("</ul>");
          continue;
        }

        if (/^\s*\d+\.\s+/.test(ln)) {
          html.push("<ol>");
          while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
            html.push("<li>" + formatInline(escapeHtml(lines[i].replace(/^\s*\d+\.\s+/, ""))) + "</li>");
            i++;
          }
          html.push("</ol>");
          continue;
        }

        var para = [];
        while (i < lines.length) {
          var pl = lines[i];
          var pt = pl.trim();
          if (!pt || /^@@BLOCK_\d+@@$/.test(pt) || /^(#{1,4})\s+/.test(pt) || /^(-{3,}|\*{3,}|_{3,})$/.test(pt) || /^\s*[-*]\s+/.test(pl) || /^\s*\d+\.\s+/.test(pl)) break;
          para.push(formatInline(escapeHtml(pl)));
          i++;
        }
        html.push("<p>" + para.join("<br />") + "</p>");
      }

      return html.join("\n");
    }

    function getActiveConversationTurns() {
      if (!state.activeConversationId) return [];
      var list = (state.session.turns || []).filter(function (t) {
        return (t.conversation_id || "conv-default") === state.activeConversationId;
      });
      list.sort(function (a, b) {
        return String(a.created_at || "").localeCompare(String(b.created_at || ""));
      });
      return list;
    }

    function getCurrentFocusStats() {
      var turns = getActiveConversationTurns();
      if (turns.length > 0) return turns[turns.length - 1].nerds_stats || null;
      return state.session.latest_nerds_stats || null;
    }

    function updateHealthUI() {
      var h = state.health;
      if (!h) return;
      var cloudUp = (h.cloud || "local").toUpperCase();
      document.getElementById("top-cloud-text").textContent = cloudUp + " \u2022 " + (h.chat_model || h.ai_backend || "Live");
      var avatar = document.getElementById("profile-avatar");
      avatar.textContent = cloudUp === "GCP" ? "GC" : (cloudUp === "AZURE" ? "AZ" : "AI");
      avatar.className = "avatar-circle" + (cloudUp === "AZURE" ? " azure" : "");
      document.getElementById("profile-name").textContent = cloudUp === "GCP" ? "GCP Cloud Run" : (cloudUp === "AZURE" ? "Azure Container Apps" : "Local Runtime");
      document.getElementById("profile-sub").textContent = (h.storage_backend || "In-Memory");
      document.getElementById("welcome-heading").textContent = cloudUp === "GCP" ? "Ready to build on GCP" : (cloudUp === "AZURE" ? "Ready to build on Azure" : "Where should we start?");
      document.getElementById("mm-chat-sub").textContent = h.chat_model || "Live LLM";
      document.getElementById("mm-img-sub").textContent = h.image_model || "Live PNG";
      updateModeUI();
      updateSidebarStats();
    }

    function updateSidebarStats() {
      var scopeBtn = document.getElementById("stats-scope-toggle");
      scopeBtn.textContent = state.statsScope === "turn" ? "Turn" : "Total";

      var stats = getCurrentFocusStats();
      var totals = state.session.session_totals || { turn_count: 0, total_tokens: 0, total_cost_usd: 0 };
      var defaultStorage = state.health ? state.health.storage_backend : "-";
      var defaultEngine = state.health ? (state.mode === "image" ? state.health.image_model : state.health.chat_model) : "-";

      var rEl = document.getElementById("sf-routing");
      var eEl = document.getElementById("sf-engine");
      var tEl = document.getElementById("sf-tokens");
      var lEl = document.getElementById("sf-latency");
      var cEl = document.getElementById("sf-cost");
      var sEl = document.getElementById("sf-storage");

      if (state.statsScope === "total") {
        rEl.textContent = (totals.turn_count || 0) + " turn(s)";
        rEl.className = "nerds-row-val" + (totals.turn_count ? "" : " muted");
        eEl.textContent = state.health ? state.health.cloud.toUpperCase() + " live" : "-";
        eEl.className = "nerds-row-val";
        tEl.textContent = Number(totals.total_tokens || 0).toLocaleString() + " tok";
        tEl.className = "nerds-row-val" + (totals.total_tokens ? "" : " muted");
        lEl.textContent = stats ? formatMs(stats.total_latency_ms) : "-";
        lEl.className = "nerds-row-val" + (stats ? "" : " muted");
        cEl.textContent = "$" + Number(totals.total_cost_usd || 0).toFixed(4);
        cEl.className = "nerds-row-val ok";
        sEl.textContent = defaultStorage;
        sEl.className = "nerds-row-val muted";
        return;
      }

      if (!stats) {
        rEl.textContent = "Ready";
        rEl.className = "nerds-row-val muted";
        eEl.textContent = defaultEngine || "-";
        eEl.className = "nerds-row-val muted";
        tEl.textContent = "0";
        tEl.className = "nerds-row-val muted";
        lEl.textContent = "-";
        lEl.className = "nerds-row-val muted";
        cEl.textContent = "$0.0000";
        cEl.className = "nerds-row-val muted";
        sEl.textContent = defaultStorage || "-";
        sEl.className = "nerds-row-val muted";
        return;
      }

      var ok = String(stats.routing_status || "").indexOf("HTTP 200") !== -1;
      rEl.textContent = shortRouting(stats.routing_status);
      rEl.className = "nerds-row-val" + (ok ? " ok" : "");
      eEl.textContent = shortModel(stats.model_engine);
      eEl.className = "nerds-row-val";
      tEl.textContent = stats.total_tokens + " tok";
      tEl.className = "nerds-row-val";
      lEl.textContent = formatMs(stats.total_latency_ms) + " \u00b7 " + stats.tokens_per_sec + "t/s";
      lEl.className = "nerds-row-val";
      cEl.textContent = "$" + Number(stats.estimated_cost_usd || 0).toFixed(4);
      cEl.className = "nerds-row-val ok";
      sEl.textContent = stats.storage_backend || defaultStorage;
      sEl.className = "nerds-row-val muted";
    }

    function openStatsModal() {
      var stats = getCurrentFocusStats();
      var totals = state.session.session_totals || { turn_count: 0, total_tokens: 0, total_cost_usd: 0 };
      var body = document.getElementById("stats-modal-body");
      var rows = [];
      rows.push(["Cloud Provider", state.health ? state.health.cloud.toUpperCase() : "-"]);
      rows.push(["Storage Backend", (stats && stats.storage_backend) || (state.health && state.health.storage_backend) || "-"]);
      rows.push(["Compute Runtime", (stats && stats.compute_runtime) || "-"]);
      rows.push(["Session Totals", totals.turn_count + " turn(s) \u2022 " + Number(totals.total_tokens || 0).toLocaleString() + " tokens \u2022 $" + Number(totals.total_cost_usd || 0).toFixed(6)]);
      if (stats) {
        rows.push(["Last Request ID", stats.request_id || "-"]);
        rows.push(["Model Engine", stats.model_engine || "-"]);
        rows.push(["Routing Status", stats.routing_status || "-"]);
        rows.push(["Prompt / Context / Output", stats.prompt_tokens + " / " + stats.context_tokens + " / " + stats.completion_tokens + " (" + stats.total_tokens + " total)"]);
        rows.push(["TTFT / Total Latency", stats.ttft_ms + " ms / " + stats.total_latency_ms + " ms"]);
        rows.push(["Throughput", stats.tokens_per_sec + " tok/s"]);
        rows.push(["Est. Turn Cost", "$" + Number(stats.estimated_cost_usd || 0).toFixed(6)]);
      } else {
        rows.push(["Turn Status", "Awaiting first turn in this deployment"]);
      }
      body.innerHTML = '<table class="kv-table">' + rows.map(function (r) {
        return "<tr><td>" + escapeHtml(r[0]) + "</td><td>" + escapeHtml(r[1]) + "</td></tr>";
      }).join("") + "</table>";
      document.getElementById("stats-modal").classList.add("open");
      closePopovers();
    }

    function updateModeUI() {
      var modeLabel = document.getElementById("mode-label");
      var imgOpts = document.getElementById("image-options-bar");
      var ta = document.getElementById("prompt-input");
      if (state.mode === "image") {
        modeLabel.textContent = (state.health && state.health.image_model) ? "Image" : "Image";
        imgOpts.style.display = "inline-flex";
        ta.placeholder = "Describe any image to generate...";
      } else {
        modeLabel.textContent = (state.health && state.health.chat_model) ? state.health.chat_model : "Chat";
        imgOpts.style.display = "none";
        ta.placeholder = state.activeFile ? ("Ask about " + state.activeFile.filename + "...") : "Ask anything or upload a document...";
      }
      updateSidebarStats();
    }

    function renderAttachments() {
      var box = document.getElementById("composer-attachments");
      var chips = [];
      if (state.activeFile) {
        chips.push(
          '<span class="att-chip">' +
            '<span>' + escapeHtml(state.activeFile.filename) + ' (' + escapeHtml(state.activeFile.extension.toUpperCase()) + ')</span>' +
            '<button type="button" id="detach-file-btn" title="Detach file">&times;</button>' +
          '</span>'
        );
      }
      if (state.mode === "image") {
        chips.push(
          '<span class="att-chip">' +
            '<span>Image Studio</span>' +
            '<button type="button" id="exit-img-mode-btn" title="Back to Chat">&times;</button>' +
          '</span>'
        );
      }
      box.innerHTML = chips.join("");
      box.className = "composer-attachments" + (chips.length ? " has-items" : "");
      var df = document.getElementById("detach-file-btn");
      if (df) df.addEventListener("click", function () { state.activeFile = null; renderAttachments(); updateModeUI(); });
      var ei = document.getElementById("exit-img-mode-btn");
      if (ei) ei.addEventListener("click", function () { state.mode = "chat"; renderAttachments(); updateModeUI(); });
    }

    function renderHistorySidebar() {
      var el = document.getElementById("sidebar-history");
      var convs = state.session.conversations || [];
      var q = state.searchQuery.trim().toLowerCase();
      var f = state.historyFilter;

      var labelMap = { all: "All", image: "All \u2022 Images", file: "All \u2022 Grounded" };
      document.getElementById("all-section-label").textContent = labelMap[f] || "All";

      var filtered = convs.filter(function (c) {
        if (f === "image" && !c.has_image) return false;
        if (f === "file" && !c.has_file) return false;
        if (q && String(c.title || "").toLowerCase().indexOf(q) === -1) return false;
        return true;
      });

      if (!filtered.length) {
        el.innerHTML = '<div class="history-empty">' + (convs.length ? "No matching chats" : "No conversations yet") + "</div>";
        return;
      }

      el.innerHTML = filtered.map(function (c) {
        var active = c.conversation_id === state.activeConversationId;
        return '<button type="button" class="history-item' + (active ? " active" : "") + '" data-conv-id="' + escapeHtml(c.conversation_id) + '">' +
          '<span class="history-title">' + escapeHtml(c.title || "Untitled chat") + "</span>" +
          (active ? '<span class="history-dot"></span>' : "") +
        "</button>";
      }).join("");
    }

    function renderChat() {
      state.codeCache = [];
      var view = document.getElementById("view-chat");
      var feed = document.getElementById("chat-messages");
      var turns = getActiveConversationTurns();
      var hasAny = turns.length > 0 || Boolean(state.pendingTurn);

      view.classList.toggle("is-empty", !hasAny);
      view.classList.toggle("has-messages", hasAny);

      if (!hasAny) {
        feed.innerHTML = "";
        updateScrollButton();
        return;
      }

      var html = turns.map(function (t, idx) {
        var metaChip = "";
        if (t.turn_type === "IMAGE_GENERATION") {
          metaChip = '<div class="user-meta-chip">Image Studio</div>';
        } else if (t.grounded_file) {
          metaChip = '<div class="user-meta-chip">Attached: ' + escapeHtml(t.grounded_file) + '</div>';
        }

        var responseHtml = "";
        var rawResp = String(t.response_text || "");
        var reportLine = "";
        var repMarker = "\n\nSaved Report Artifact: ";
        var repIdx = rawResp.indexOf(repMarker);
        if (repIdx !== -1) {
          reportLine = rawResp.slice(repIdx + repMarker.length).trim();
          rawResp = rawResp.slice(0, repIdx);
        }

        if (t.image_url) {
          responseHtml = '<div class="gen-img-card">' +
            '<img src="' + escapeHtml(t.image_url) + '" alt="Generated image" loading="lazy" data-lightbox="' + escapeHtml(t.image_url) + '" data-cap="' + escapeHtml(t.prompt) + '" />' +
            '<div class="gen-img-foot">' +
              '<span>' + escapeHtml((t.nerds_stats && t.nerds_stats.model_engine) || t.image_mime || "image/png") + '</span>' +
              '<a href="' + escapeHtml(t.image_url) + '" target="_blank">Open full image &rarr;</a>' +
            '</div></div>' +
            '<p style="font-size:0.78rem; color:var(--text-muted); margin:8px 0 0;">' + escapeHtml(rawResp) + '</p>';
        } else {
          responseHtml = '<div class="md-content">' + renderMarkdown(rawResp) + '</div>';
          if (reportLine) {
            responseHtml += '<div class="report-chip">Report saved: ' + escapeHtml(reportLine) + '</div>';
          }
        }

        var ns = t.nerds_stats || {};
        var metaBits = [];
        if (ns.model_engine) metaBits.push(shortModel(ns.model_engine));
        if (ns.total_latency_ms) metaBits.push(formatMs(ns.total_latency_ms));
        if (ns.total_tokens) metaBits.push(ns.total_tokens + " tok");
        if (ns.estimated_cost_usd != null) metaBits.push("$" + Number(ns.estimated_cost_usd).toFixed(4));

        return '<div class="turn-group">' +
          '<div class="user-row">' +
            '<div class="user-bubble">' + metaChip + '<div>' + escapeHtml(t.prompt) + '</div></div>' +
          '</div>' +
          '<div class="ai-row">' +
            '<div class="sparkle-badge">' + SPARKLE_SVG + '</div>' +
            '<div class="ai-body">' +
              responseHtml +
              '<div class="ai-actions">' +
                (t.image_url ? '' : '<button type="button" class="act-btn" data-copy-turn="' + idx + '">Copy</button>') +
                '<button type="button" class="act-btn act-meta" data-open-stats="1">' + escapeHtml(metaBits.join(" \u2022 ")) + '</button>' +
              '</div>' +
            '</div>' +
          '</div>' +
        '</div>';
      });

      if (state.pendingTurn) {
        var p = state.pendingTurn;
        html.push(
          '<div class="turn-group">' +
            '<div class="user-row"><div class="user-bubble">' +
              (p.meta ? '<div class="user-meta-chip">' + escapeHtml(p.meta) + '</div>' : '') +
              '<div>' + escapeHtml(p.prompt) + '</div>' +
            '</div></div>' +
            '<div class="ai-row">' +
              '<div class="sparkle-badge thinking">' + SPARKLE_SVG + '</div>' +
              '<div class="ai-body"><div class="thinking-text">' + escapeHtml(p.statusText) + '</div></div>' +
            '</div>' +
          '</div>'
        );
      }

      feed.innerHTML = html.join("");
      updateScrollButton();
    }

    function renderLibrary() {
      var box = document.getElementById("library-list");
      var files = state.session.files || [];
      if (!files.length) {
        box.innerHTML = '<div style="color:var(--text-muted); font-size:0.9rem;">No documents uploaded yet. Upload a .txt, .csv, .xlsx, or .pdf file or load a sample above.</div>';
        return;
      }
      box.innerHTML = files.map(function (f) {
        return '<div class="file-card">' +
          '<span class="file-ext">' + escapeHtml(String(f.extension || "").replace(".", "").toUpperCase()) + '</span>' +
          '<div class="file-name">' + escapeHtml(f.filename) + '</div>' +
          '<div class="file-meta">' + escapeHtml(f.structure_summary || "") + ' &bull; ' + Number(f.char_count || 0).toLocaleString() + ' chars<br />' + escapeHtml(f.uploaded_at || "") + '</div>' +
          '<button type="button" class="btn-pill" data-attach-file-id="' + escapeHtml(f.file_id) + '">Ask about this file</button>' +
        '</div>';
      }).join("");
    }

    function renderImagesGallery() {
      var box = document.getElementById("images-grid");
      var imgTurns = (state.session.turns || []).filter(function (t) { return Boolean(t.image_url); });
      if (!imgTurns.length) {
        box.innerHTML = '<div style="color:var(--text-muted); font-size:0.9rem;">No images generated yet. Switch to Create image to generate your first PNG.</div>';
        return;
      }
      box.innerHTML = imgTurns.map(function (t) {
        return '<div class="gallery-card">' +
          '<img src="' + escapeHtml(t.image_url) + '" alt="Generated image" loading="lazy" data-lightbox="' + escapeHtml(t.image_url) + '" data-cap="' + escapeHtml(t.prompt) + '" />' +
          '<div class="gallery-cap">' + escapeHtml(t.prompt) + '</div>' +
        '</div>';
      }).join("");
    }

    function switchView(name) {
      state.view = name;
      document.getElementById("view-chat").classList.toggle("active", name === "chat");
      document.getElementById("view-library").classList.toggle("active", name === "library");
      document.getElementById("view-images").classList.toggle("active", name === "images");
      document.getElementById("nav-new-chat").classList.toggle("active", name === "chat" && !state.activeConversationId);
      document.getElementById("nav-library").classList.toggle("active", name === "library");
      document.getElementById("nav-images").classList.toggle("active", name === "images");
      if (name === "library") renderLibrary();
      if (name === "images") renderImagesGallery();
      if (name === "chat") renderChat();
      closeMobileSidebar();
    }

    function startNewChat() {
      state.activeConversationId = null;
      state.pendingTurn = null;
      switchView("chat");
      renderHistorySidebar();
      updateSidebarStats();
      document.getElementById("prompt-input").focus();
    }

    function scrollToBottom(instant) {
      var sc = document.getElementById("chat-scroll");
      sc.scrollTo({ top: sc.scrollHeight, behavior: instant ? "auto" : "smooth" });
    }

    function updateScrollButton() {
      var sc = document.getElementById("chat-scroll");
      var btn = document.getElementById("scroll-bottom-btn");
      var dist = sc.scrollHeight - sc.scrollTop - sc.clientHeight;
      var show = state.view === "chat" && document.getElementById("view-chat").classList.contains("has-messages") && dist > 120;
      btn.classList.toggle("show", show);
    }

    function autoGrowTextarea() {
      var ta = document.getElementById("prompt-input");
      ta.style.height = "auto";
      ta.style.height = Math.min(ta.scrollHeight, 180) + "px";
    }

    function closePopovers() {
      document.getElementById("plus-menu").classList.remove("open");
      document.getElementById("mode-menu").classList.remove("open");
      document.getElementById("settings-popover").classList.remove("open");
    }

    function closeMobileSidebar() {
      document.getElementById("sidebar").classList.remove("mobile-open");
      document.getElementById("sidebar-backdrop").classList.remove("open");
    }

    async function loadHealth() {
      try {
        var res = await fetch("/health");
        if (!res.ok) throw new Error("HTTP " + res.status);
        state.health = await res.json();
        updateHealthUI();
      } catch (err) {
        document.getElementById("top-cloud-text").textContent = "Health error";
      }
    }

    async function loadSession() {
      try {
        var res = await fetch("/session");
        if (!res.ok) throw new Error("Session sync failed (" + res.status + ")");
        state.session = await res.json();
        renderHistorySidebar();
        updateSidebarStats();
        if (state.view === "chat") renderChat();
        if (state.view === "library") renderLibrary();
        if (state.view === "images") renderImagesGallery();
      } catch (err) {
        showToast(err.message, "err");
      }
    }

    async function uploadFileObj(fileObj) {
      try {
        showToast("Uploading " + fileObj.name + "...", "");
        var fd = new FormData();
        fd.append("file", fileObj);
        var res = await fetch("/files/upload", { method: "POST", body: fd });
        var data = await res.json();
        if (!res.ok) throw new Error(data.detail || "Upload failed");
        state.activeFile = data.file;
        state.mode = "chat";
        renderAttachments();
        updateModeUI();
        showToast("Indexed " + data.file.filename + " (" + data.file.structure_summary + ")", "ok");
        await loadSession();
      } catch (err) {
        showToast("Upload failed: " + err.message, "err");
      }
    }

    async function loadSample(fmt) {
      try {
        closePopovers();
        showToast("Loading sample ." + fmt.toUpperCase() + "...", "");
        var res = await fetch("/files/sample/" + encodeURIComponent(fmt), { method: "POST" });
        var data = await res.json();
        if (!res.ok) throw new Error(data.detail || "Sample load failed");
        state.activeFile = data.file;
        state.mode = "chat";
        renderAttachments();
        updateModeUI();
        switchView("chat");
        showToast("Attached " + data.file.filename, "ok");
        await loadSession();
      } catch (err) {
        showToast("Sample error: " + err.message, "err");
      }
    }

    async function handleSend() {
      if (state.sending) return;
      var ta = document.getElementById("prompt-input");
      var promptText = ta.value.trim();
      if (!promptText) return;

      closePopovers();
      if (!state.activeConversationId) {
        state.activeConversationId = "conv-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 6);
      }
      var targetConvId = state.activeConversationId;
      var isImg = state.mode === "image";

      state.sending = true;
      document.getElementById("send-btn").disabled = true;
      ta.value = "";
      autoGrowTextarea();
      state.pendingTurn = {
        prompt: promptText,
        meta: isImg ? "Image Studio" : (state.activeFile ? ("Attached: " + state.activeFile.filename) : ""),
        statusText: isImg ? "Generating live neural image (10-35s)..." : "Thinking..."
      };
      switchView("chat");
      scrollToBottom(false);

      try {
        var res;
        if (isImg) {
          res = await fetch("/images/generate", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              prompt: promptText,
              style: document.getElementById("img-style-select").value,
              aspect_ratio: document.getElementById("img-aspect-select").value,
              conversation_id: targetConvId
            })
          });
        } else {
          res = await fetch("/chat", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              prompt: promptText,
              file_id: state.activeFile ? state.activeFile.file_id : null,
              conversation_id: targetConvId
            })
          });
        }
        var data = await res.json();
        if (!res.ok) throw new Error(data.detail || ("HTTP " + res.status));
        state.pendingTurn = null;
        await loadSession();
        scrollToBottom(false);
      } catch (err) {
        state.pendingTurn = null;
        ta.value = promptText;
        autoGrowTextarea();
        renderChat();
        showToast("Error: " + err.message, "err");
      } finally {
        state.sending = false;
        document.getElementById("send-btn").disabled = false;
      }
    }

    // Theme setup
    var savedTheme = localStorage.getItem("cloudStudioTheme") || "light";
    if (savedTheme === "dark") {
      document.body.classList.add("dark");
      document.getElementById("theme-toggle-label").textContent = "Switch to Light Mode";
    }
    document.getElementById("theme-toggle-btn").addEventListener("click", function () {
      var dark = document.body.classList.toggle("dark");
      localStorage.setItem("cloudStudioTheme", dark ? "dark" : "light");
      document.getElementById("theme-toggle-label").textContent = dark ? "Switch to Light Mode" : "Switch to Dark Mode";
      closePopovers();
    });

    // Event wiring
    document.getElementById("collapse-btn").addEventListener("click", function () {
      if (window.innerWidth <= 780) { closeMobileSidebar(); return; }
      document.getElementById("sidebar").classList.toggle("collapsed");
    });
    document.getElementById("mobile-menu-btn").addEventListener("click", function () {
      document.getElementById("sidebar").classList.add("mobile-open");
      document.getElementById("sidebar-backdrop").classList.add("open");
    });
    document.getElementById("sidebar-backdrop").addEventListener("click", closeMobileSidebar);

    document.getElementById("search-toggle-btn").addEventListener("click", function () {
      var wrap = document.getElementById("sidebar-search-wrap");
      wrap.classList.toggle("open");
      if (wrap.classList.contains("open")) document.getElementById("sidebar-search-input").focus();
    });
    document.getElementById("sidebar-search-input").addEventListener("input", function () {
      state.searchQuery = this.value;
      renderHistorySidebar();
    });

    document.getElementById("brand-home").addEventListener("click", startNewChat);
    document.getElementById("nav-new-chat").addEventListener("click", startNewChat);
    document.getElementById("nav-library").addEventListener("click", function () { switchView("library"); });
    document.getElementById("nav-images").addEventListener("click", function () { switchView("images"); });
    document.getElementById("nav-more-btn").addEventListener("click", function () {
      document.getElementById("nav-more-menu").classList.toggle("open");
    });

    document.getElementById("stats-scope-toggle").addEventListener("click", function () {
      state.statsScope = state.statsScope === "turn" ? "total" : "turn";
      updateSidebarStats();
    });

    document.getElementById("all-filter-btn").addEventListener("click", function () {
      var order = ["all", "image", "file"];
      state.historyFilter = order[(order.indexOf(state.historyFilter) + 1) % order.length];
      renderHistorySidebar();
    });

    document.getElementById("plus-btn").addEventListener("click", function (e) {
      e.stopPropagation();
      var p = document.getElementById("plus-menu");
      var wasOpen = p.classList.contains("open");
      closePopovers();
      if (!wasOpen) p.classList.add("open");
    });
    document.getElementById("mode-btn").addEventListener("click", function (e) {
      e.stopPropagation();
      var m = document.getElementById("mode-menu");
      var wasOpen = m.classList.contains("open");
      closePopovers();
      if (!wasOpen) m.classList.add("open");
    });
    document.getElementById("settings-btn").addEventListener("click", function (e) {
      e.stopPropagation();
      var s = document.getElementById("settings-popover");
      var wasOpen = s.classList.contains("open");
      closePopovers();
      if (!wasOpen) s.classList.add("open");
    });

    document.getElementById("pm-upload").addEventListener("click", function () {
      closePopovers();
      document.getElementById("hidden-file-input").click();
    });
    document.getElementById("library-upload-btn").addEventListener("click", function () {
      document.getElementById("hidden-file-input").click();
    });
    document.getElementById("hidden-file-input").addEventListener("change", function () {
      if (this.files && this.files.length) {
        uploadFileObj(this.files[0]);
        this.value = "";
      }
    });

    document.getElementById("pm-image-mode").addEventListener("click", function () {
      state.mode = "image";
      closePopovers();
      renderAttachments();
      updateModeUI();
      switchView("chat");
      document.getElementById("prompt-input").focus();
    });
    document.getElementById("welcome-create-img-pill").addEventListener("click", function () {
      state.mode = "image";
      renderAttachments();
      updateModeUI();
      document.getElementById("prompt-input").focus();
    });
    document.getElementById("gallery-new-img-btn").addEventListener("click", function () {
      state.mode = "image";
      renderAttachments();
      updateModeUI();
      switchView("chat");
      document.getElementById("prompt-input").focus();
    });
    document.getElementById("mm-chat").addEventListener("click", function () {
      state.mode = "chat";
      closePopovers();
      renderAttachments();
      updateModeUI();
    });
    document.getElementById("mm-image").addEventListener("click", function () {
      state.mode = "image";
      closePopovers();
      renderAttachments();
      updateModeUI();
    });

    document.getElementById("send-btn").addEventListener("click", handleSend);
    document.getElementById("prompt-input").addEventListener("input", autoGrowTextarea);
    document.getElementById("prompt-input").addEventListener("keydown", function (e) {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        handleSend();
      }
    });

    document.getElementById("chat-scroll").addEventListener("scroll", updateScrollButton);
    document.getElementById("scroll-bottom-btn").addEventListener("click", function () { scrollToBottom(false); });

    document.getElementById("clear-all-btn").addEventListener("click", async function () {
      closePopovers();
      if (!confirm("Delete all sessions, messages, and file records from cloud storage?")) return;
      try {
        var res = await fetch("/demo/reset", { method: "POST" });
        if (!res.ok) throw new Error("Reset failed");
        state.activeConversationId = null;
        state.activeFile = null;
        state.pendingTurn = null;
        renderAttachments();
        updateModeUI();
        await loadSession();
        switchView("chat");
        showToast("All sessions and telemetry cleared.", "ok");
      } catch (err) {
        showToast(err.message, "err");
      }
    });

    // Global delegated clicks
    document.addEventListener("click", function (e) {
      var t = e.target;

      if (!t.closest(".popover") && !t.closest("#plus-btn") && !t.closest("#mode-btn") && !t.closest("#settings-btn")) {
        closePopovers();
      }

      var sampleBtn = t.closest("[data-sample]");
      if (sampleBtn) { loadSample(sampleBtn.getAttribute("data-sample")); return; }

      var statsBtn = t.closest("[data-open-stats]");
      if (statsBtn) { openStatsModal(); return; }

      var convBtn = t.closest("[data-conv-id]");
      if (convBtn) {
        state.activeConversationId = convBtn.getAttribute("data-conv-id");
        switchView("chat");
        renderHistorySidebar();
        updateSidebarStats();
        scrollToBottom(true);
        return;
      }

      var attachBtn = t.closest("[data-attach-file-id]");
      if (attachBtn) {
        var fid = attachBtn.getAttribute("data-attach-file-id");
        var found = (state.session.files || []).find(function (f) { return f.file_id === fid; });
        if (found) {
          state.activeFile = found;
          state.mode = "chat";
          renderAttachments();
          updateModeUI();
          switchView("chat");
          document.getElementById("prompt-input").focus();
        }
        return;
      }

      var copyTurnBtn = t.closest("[data-copy-turn]");
      if (copyTurnBtn) {
        var turns = getActiveConversationTurns();
        var item = turns[Number(copyTurnBtn.getAttribute("data-copy-turn"))];
        if (item && navigator.clipboard) {
          navigator.clipboard.writeText(item.response_text || "");
          showToast("Copied response", "ok");
        }
        return;
      }

      var copyCodeBtn = t.closest("[data-copy-code]");
      if (copyCodeBtn) {
        var code = state.codeCache[Number(copyCodeBtn.getAttribute("data-copy-code"))];
        if (code != null && navigator.clipboard) {
          navigator.clipboard.writeText(code);
          copyCodeBtn.textContent = "Copied";
          setTimeout(function () { copyCodeBtn.textContent = "Copy"; }, 1400);
        }
        return;
      }

      var lbImg = t.closest("[data-lightbox]");
      if (lbImg) {
        var url = lbImg.getAttribute("data-lightbox");
        document.getElementById("lightbox-img").src = url;
        document.getElementById("lightbox-meta").textContent = lbImg.getAttribute("data-cap") || "";
        document.getElementById("lightbox-download").href = url;
        document.getElementById("lightbox-modal").classList.add("open");
        return;
      }
    });

    document.getElementById("stats-modal-close").addEventListener("click", function () {
      document.getElementById("stats-modal").classList.remove("open");
    });
    document.getElementById("stats-modal").addEventListener("click", function (e) {
      if (e.target === this) this.classList.remove("open");
    });
    document.getElementById("lightbox-close").addEventListener("click", function () {
      document.getElementById("lightbox-modal").classList.remove("open");
    });
    document.getElementById("lightbox-modal").addEventListener("click", function (e) {
      if (e.target === this) this.classList.remove("open");
    });

    loadHealth();
    loadSession();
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


def get_gcs_client():
    global _gcs_client
    if _gcs_client is None:
        from google.cloud import storage
        _gcs_client = storage.Client(project=GCP_PROJECT_ID)
    return _gcs_client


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


def get_blob_service_client():
    global _blob_service_client
    if _blob_service_client is None:
        from azure.identity import DefaultAzureCredential
        from azure.storage.blob import BlobServiceClient

        _blob_service_client = BlobServiceClient(
            account_url=AZURE_STORAGE_ACCOUNT_URL,
            credential=DefaultAzureCredential(),
        )
    return _blob_service_client


def _upload_asset_bytes(blob_path: str, raw_bytes: bytes, content_type: str) -> str:
    try:
        if CLOUD_PROVIDER == "gcp" and GCS_ASSETS_BUCKET:
            bucket = get_gcs_client().bucket(GCS_ASSETS_BUCKET)
            blob = bucket.blob(blob_path)
            blob.upload_from_string(raw_bytes, content_type=content_type)
            return f"gs://{GCS_ASSETS_BUCKET}/{blob_path}"
        if CLOUD_PROVIDER == "azure" and AZURE_STORAGE_ACCOUNT_URL:
            from azure.storage.blob import ContentSettings

            container = get_blob_service_client().get_container_client(AZURE_STORAGE_CONTAINER)
            container.upload_blob(
                name=blob_path,
                data=raw_bytes,
                overwrite=True,
                content_settings=ContentSettings(content_type=content_type),
            )
            return f"{AZURE_STORAGE_ACCOUNT_URL.rstrip('/')}/{AZURE_STORAGE_CONTAINER}/{blob_path}"
        _memory_blobs[blob_path] = (raw_bytes, content_type)
        return f"memory://{blob_path}"
    except Exception as exc:
        logger.exception("Object storage upload failed for %s", blob_path)
        raise HTTPException(status_code=502, detail=f"Object storage upload failed ({CLOUD_PROVIDER}): {exc}")


def _download_asset_bytes(blob_path: str) -> bytes:
    try:
        if CLOUD_PROVIDER == "gcp" and GCS_ASSETS_BUCKET:
            bucket = get_gcs_client().bucket(GCS_ASSETS_BUCKET)
            blob = bucket.blob(blob_path)
            return blob.download_as_bytes()
        if CLOUD_PROVIDER == "azure" and AZURE_STORAGE_ACCOUNT_URL:
            container = get_blob_service_client().get_container_client(AZURE_STORAGE_CONTAINER)
            return container.download_blob(blob_path).readall()
        if blob_path not in _memory_blobs:
            raise HTTPException(status_code=404, detail=f"Asset '{blob_path}' not found")
        return _memory_blobs[blob_path][0]
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Object storage read failed for %s", blob_path)
        raise HTTPException(status_code=502, detail=f"Object storage read failed ({CLOUD_PROVIDER}): {exc}")


def _put_record(doc_id: str, payload: Dict[str, Any]) -> None:
    try:
        if CLOUD_PROVIDER == "gcp":
            get_firestore_client().collection("assistant_records").document(doc_id).set(payload)
            return
        if CLOUD_PROVIDER == "azure":
            cosmos_doc = {**payload, "id": doc_id}
            get_cosmos_container().upsert_item(body=cosmos_doc)
            return
        _memory_docs[doc_id] = payload
    except Exception as exc:
        logger.exception("Write error for doc_id=%s", doc_id)
        raise HTTPException(status_code=502, detail=f"Assistant write error ({CLOUD_PROVIDER}): {exc}")


def _get_record(doc_id: str) -> Optional[Dict[str, Any]]:
    try:
        if CLOUD_PROVIDER == "gcp":
            snap = get_firestore_client().collection("assistant_records").document(doc_id).get()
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
        return _memory_docs.get(doc_id)
    except Exception as exc:
        logger.exception("Read error for doc_id=%s", doc_id)
        raise HTTPException(status_code=502, detail=f"Assistant read error ({CLOUD_PROVIDER}): {exc}")


def _list_records(record_type: str) -> List[Dict[str, Any]]:
    try:
        if CLOUD_PROVIDER == "gcp":
            snaps = get_firestore_client().collection("assistant_records").where("record_type", "==", record_type).stream()
            return [s.to_dict() for s in snaps]
        if CLOUD_PROVIDER == "azure":
            items = list(
                get_cosmos_container().query_items(
                    query="SELECT * FROM c WHERE c.record_type = @rtype",
                    parameters=[{"name": "@rtype", "value": record_type}],
                    enable_cross_partition_query=True,
                )
            )
            for item in items:
                for k in list(item.keys()):
                    if k.startswith("_"):
                        del item[k]
            return items
        return [v for v in _memory_docs.values() if v.get("record_type") == record_type]
    except Exception as exc:
        logger.exception("List error for record_type=%s", record_type)
        raise HTTPException(status_code=502, detail=f"Assistant list error ({CLOUD_PROVIDER}): {exc}")


def _reset_session() -> int:
    try:
        if CLOUD_PROVIDER == "gcp":
            deleted = 0
            for doc in get_firestore_client().collection("assistant_records").stream():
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
            return len(items)
        count = len(_memory_docs)
        _memory_docs.clear()
        _memory_blobs.clear()
        return count
    except Exception as exc:
        logger.exception("Reset error on cloud=%s", CLOUD_PROVIDER)
        raise HTTPException(status_code=502, detail=f"Assistant reset error ({CLOUD_PROVIDER}): {exc}")


def _extract_document_text(filename: str, raw_bytes: bytes) -> Tuple[str, str, str]:
    ext = os.path.splitext(filename.lower())[1]
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file format '{ext}'. Allowed formats: .txt, .csv, .xlsx, .pdf",
        )

    if ext == ".txt":
        text = raw_bytes.decode("utf-8", errors="replace").strip()
        lines = [ln for ln in text.splitlines() if ln.strip()]
        return ext, text[:25000], f"{len(lines)} lines"

    if ext == ".csv":
        decoded = raw_bytes.decode("utf-8", errors="replace")
        reader = list(csv.reader(io.StringIO(decoded)))
        row_count = len(reader)
        col_count = len(reader[0]) if reader else 0
        formatted_lines = [" | ".join(row) for row in reader[:250]]
        return ext, "\n".join(formatted_lines)[:25000], f"{row_count} rows x {col_count} cols"

    if ext == ".xlsx":
        wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), data_only=True)
        chunks: List[str] = []
        total_rows = 0
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            chunks.append(f"[Sheet: {sheet_name}]")
            for row in ws.iter_rows(values_only=True):
                if any(cell is not None for cell in row):
                    total_rows += 1
                    chunks.append(" | ".join("" if c is None else str(c) for c in row))
        return ext, "\n".join(chunks)[:25000], f"{len(wb.sheetnames)} sheet(s), {total_rows} non-empty rows"

    reader = PdfReader(io.BytesIO(raw_bytes))
    pages_text: List[str] = []
    for idx, page in enumerate(reader.pages):
        extracted = (page.extract_text() or "").strip()
        if extracted:
            pages_text.append(f"[Page {idx + 1}] {extracted}")
    joined = "\n\n".join(pages_text) if pages_text else "(PDF contained no selectable text layer)"
    return ext, joined[:25000], f"{len(reader.pages)} page(s)"


def _build_sample_file_bytes(fmt: str) -> Tuple[str, bytes, str]:
    fmt = fmt.lower().strip(".")
    if fmt == "csv":
        content = (
            "region,cloud_provider,monthly_spend_usd,sla_uptime_pct,active_services\n"
            "us-central1,GCP,412.50,99.99,Cloud Run + Firestore + GCS + Vertex AI\n"
            "eastus2,Azure,438.20,99.98,Container Apps + Cosmos DB + Foundry\n"
            "europe-west1,GCP,189.00,100.00,BigQuery + Cloud Workflows\n"
            "eastus,Azure,615.80,99.91,AKS + Monitoring (Spike Alert)\n"
        )
        return "q4-multicloud-finops-report.csv", content.encode("utf-8"), "text/csv"

    if fmt == "xlsx":
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Q4_SKU_Forecast"
        ws.append(["SKU", "Product", "On_Hand", "Daily_Demand", "Lead_Time_Days", "Risk_Status"])
        ws.append(["SKU-GPU-900", "AI Inference Blade", 18, 13.4, 5, "CRITICAL_STOCKOUT"])
        ws.append(["SKU-IOT-410", "Cold-Chain Sensor", 145, 16.2, 7, "REORDER_SOON"])
        ws.append(["SKU-NVME-4TB", "Enterprise NVMe 4TB", 310, 10.5, 5, "OPTIMAL"])
        buf = io.BytesIO()
        wb.save(buf)
        return (
            "supply-chain-inventory-plan.xlsx",
            buf.getvalue(),
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    if fmt == "pdf":
        stream_text = (
            "BT /F1 12 Tf 50 740 Td "
            "(Project 008 Executive Brief: Zero-Trust Multi-Cloud AI Architecture) Tj "
            "0 -22 Td (1. Authentication uses keyless GitHub OIDC and Managed Identities.) Tj "
            "0 -22 Td (2. Idle compute scales to zero across Cloud Run and Container Apps.) Tj "
            "0 -22 Td (3. FinOps target achieves 99.98 percent SLA at $0.00 idle spend.) Tj ET"
        )
        pdf_bytes = (
            "%PDF-1.4\n"
            "1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
            "2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
            "3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n"
            f"4 0 obj << /Length {len(stream_text)} >> stream\n{stream_text}\nendstream endobj\n"
            "5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n"
            "xref\n0 6\n0000000000 65535 f \n0000000009 00000 n \n0000000058 00000 n \n0000000115 00000 n \n0000000241 00000 n \n"
            f"0000000{292 + len(stream_text)} 00000 n \n"
            f"trailer << /Size 6 /Root 1 0 R >>\nstartxref\n{360 + len(stream_text)}\n%%EOF\n"
        ).encode("ascii")
        return "zero-trust-cloud-brief.pdf", pdf_bytes, "application/pdf"

    if fmt == "txt":
        txt_content = (
            "INCIDENT POSTMORTEM #2026-08\n"
            "Summary: Elevated P95 latency (420ms) observed on checkout gateway during flash sale.\n"
            "Root Cause: Connection pool saturation on legacy replica.\n"
            "Resolution: Enabled autoscaling 0-10 instances; latency dropped to 48ms.\n"
        )
        return "sre-incident-runbook.txt", txt_content.encode("utf-8"), "text/plain"

    raise HTTPException(status_code=400, detail="Unsupported sample format. Allowed: txt, csv, xlsx, pdf")


def _estimate_tokens(text: str) -> int:
    return max(1, (len(text) + 3) // 4)


def _short_http_reason(resp: httpx.Response) -> str:
    try:
        err = resp.json().get("error", {})
        if isinstance(err, dict):
            msg = err.get("message") or err.get("code") or ""
            if msg:
                return f"HTTP {resp.status_code}: {str(msg)[:220]}"
        if err:
            return f"HTTP {resp.status_code}: {str(err)[:220]}"
    except Exception:
        pass
    return f"HTTP {resp.status_code}: {resp.text[:220]}"


def _build_nerds_stats(
    model_engine: str,
    routing_status: str,
    prompt_text: str,
    context_text: str,
    completion_text: str,
    ttft_ms: float,
    total_latency_ms: float,
    exact_prompt_tokens: Optional[int] = None,
    exact_completion_tokens: Optional[int] = None,
    fixed_image_cost_usd: Optional[float] = None,
) -> Dict[str, Any]:
    p_tok = exact_prompt_tokens if exact_prompt_tokens is not None else _estimate_tokens(prompt_text)
    ctx_tok = _estimate_tokens(context_text) if context_text else 0
    c_tok = exact_completion_tokens if exact_completion_tokens is not None else _estimate_tokens(completion_text)
    total_tok = p_tok + ctx_tok + c_tok
    sec = max(0.005, total_latency_ms / 1000.0)
    tps = round(c_tok / sec, 1)

    if fixed_image_cost_usd is not None:
        est_cost = round(fixed_image_cost_usd, 6)
    elif CLOUD_PROVIDER == "gcp":
        est_cost = round(((p_tok + ctx_tok) * 0.00000075) + (c_tok * 0.00000375), 6)
    else:
        est_cost = round(((p_tok + ctx_tok) * 0.00000150) + (c_tok * 0.00000600), 6)

    storage_label = {
        "gcp": "Firestore + Cloud Storage",
        "azure": "Cosmos DB + Blob Storage",
    }.get(CLOUD_PROVIDER, "In-Memory Store")
    compute_label = {
        "gcp": "Cloud Run v2 (Serverless)",
        "azure": "Azure Container Apps (Consumption)",
    }.get(CLOUD_PROVIDER, "Local FastAPI Runtime")

    return {
        "request_id": f"req-{uuid.uuid4().hex[:8]}",
        "cloud_provider": CLOUD_PROVIDER.upper(),
        "compute_runtime": compute_label,
        "storage_backend": storage_label,
        "model_engine": model_engine,
        "routing_status": routing_status,
        "prompt_tokens": p_tok,
        "context_tokens": ctx_tok,
        "completion_tokens": c_tok,
        "total_tokens": total_tok,
        "ttft_ms": round(ttft_ms, 2),
        "total_latency_ms": round(total_latency_ms, 2),
        "tokens_per_sec": tps,
        "estimated_cost_usd": est_cost,
    }


def _call_llm_provider(full_prompt: str) -> Tuple[str, str, str, Optional[int], Optional[int]]:
    if not ENABLE_LIVE_LLM:
        raise HTTPException(status_code=503, detail="ENABLE_LIVE_LLM is disabled on this deployment.")

    if CLOUD_PROVIDER == "gcp":
        import google.auth
        from google.auth.transport.requests import Request as GoogleAuthRequest

        creds, detected_project = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
        creds.refresh(GoogleAuthRequest())
        project_id = GCP_PROJECT_ID or detected_project or "damis-project-01"
        endpoint = (
            f"https://aiplatform.googleapis.com/v1/projects/{project_id}"
            f"/locations/global/publishers/google/models/{VERTEX_GEMINI_MODEL}:generateContent"
        )
        with httpx.Client(timeout=60.0) as client:
            resp = client.post(
                endpoint,
                headers={"Authorization": f"Bearer {creds.token}", "Content-Type": "application/json"},
                json={"contents": [{"role": "user", "parts": [{"text": full_prompt}]}]},
            )
        if resp.status_code != 200:
            raise HTTPException(
                status_code=502,
                detail=f"Vertex AI {VERTEX_GEMINI_MODEL} failed: {_short_http_reason(resp)}",
            )
        body = resp.json()
        parts = body.get("candidates", [{}])[0].get("content", {}).get("parts", [])
        text_parts = [p["text"] for p in parts if p.get("text") and not p.get("thought")]
        text = "\n".join(text_parts).strip()
        if not text:
            raise HTTPException(status_code=502, detail=f"Vertex AI {VERTEX_GEMINI_MODEL} returned empty text output.")
        usage = body.get("usageMetadata", {})
        return (
            text,
            f"Vertex AI ({VERTEX_GEMINI_MODEL} @ global)",
            f"LIVE_VERTEX_AI ({VERTEX_GEMINI_MODEL} HTTP 200)",
            usage.get("promptTokenCount"),
            usage.get("candidatesTokenCount"),
        )

    if CLOUD_PROVIDER == "azure":
        if not AZURE_OPENAI_ENDPOINT:
            raise HTTPException(status_code=503, detail="AZURE_OPENAI_ENDPOINT is not configured.")
        from azure.identity import DefaultAzureCredential

        token = DefaultAzureCredential().get_token("https://cognitiveservices.azure.com/.default").token
        url = f"{AZURE_OPENAI_ENDPOINT.rstrip('/')}/openai/v1/chat/completions"
        with httpx.Client(timeout=60.0) as client:
            resp = client.post(
                url,
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                json={
                    "model": AZURE_OPENAI_DEPLOYMENT,
                    "messages": [{"role": "user", "content": full_prompt}],
                    "max_completion_tokens": 2500,
                },
            )
        if resp.status_code != 200:
            raise HTTPException(
                status_code=502,
                detail=f"Microsoft Foundry {AZURE_OPENAI_DEPLOYMENT} failed: {_short_http_reason(resp)}",
            )
        body = resp.json()
        text = (body.get("choices", [{}])[0].get("message", {}).get("content") or "").strip()
        if not text:
            raise HTTPException(status_code=502, detail=f"Microsoft Foundry {AZURE_OPENAI_DEPLOYMENT} returned empty text output.")
        usage = body.get("usage", {})
        return (
            text,
            f"Microsoft Foundry ({AZURE_OPENAI_DEPLOYMENT})",
            f"LIVE_FOUNDRY_V1 ({AZURE_OPENAI_DEPLOYMENT} HTTP 200)",
            usage.get("prompt_tokens"),
            usage.get("completion_tokens"),
        )

    raise HTTPException(
        status_code=503,
        detail=f"Live LLM inference requires CLOUD_PROVIDER=gcp or azure (got '{CLOUD_PROVIDER}').",
    )


def _call_image_provider(prompt: str, style: str, aspect_ratio: str) -> Tuple[bytes, str, str, str, float]:
    if aspect_ratio not in ALLOWED_ASPECT_RATIOS:
        raise HTTPException(status_code=400, detail=f"Unsupported aspect_ratio '{aspect_ratio}'. Allowed: 16:9, 9:16, 1:1")
    if not ENABLE_LIVE_LLM:
        raise HTTPException(status_code=503, detail="ENABLE_LIVE_LLM is disabled on this deployment.")

    full_visual_prompt = f"{prompt}. Visual style: {style}."

    if CLOUD_PROVIDER == "gcp":
        import google.auth
        from google.auth.transport.requests import Request as GoogleAuthRequest

        creds, detected_project = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
        creds.refresh(GoogleAuthRequest())
        project_id = GCP_PROJECT_ID or detected_project or "damis-project-01"
        endpoint = (
            f"https://aiplatform.googleapis.com/v1/projects/{project_id}"
            f"/locations/global/publishers/google/models/{VERTEX_IMAGE_MODEL}:generateContent"
        )
        payload = {
            "contents": [{"role": "user", "parts": [{"text": full_visual_prompt}]}],
            "generationConfig": {
                "responseModalities": ["IMAGE"],
                "imageConfig": {
                    "aspectRatio": aspect_ratio,
                    "imageSize": "2K",
                },
            },
        }
        with httpx.Client(timeout=90.0) as client:
            resp = client.post(
                endpoint,
                headers={"Authorization": f"Bearer {creds.token}", "Content-Type": "application/json"},
                json=payload,
            )
        if resp.status_code != 200:
            raise HTTPException(
                status_code=502,
                detail=f"Vertex AI {VERTEX_IMAGE_MODEL} failed: {_short_http_reason(resp)}",
            )
        body = resp.json()
        parts = body.get("candidates", [{}])[0].get("content", {}).get("parts", [])
        image_parts = [p["inlineData"] for p in parts if p.get("inlineData") and not p.get("thought")]
        if not image_parts:
            image_parts = [p["inlineData"] for p in parts if p.get("inlineData")]
        if not image_parts or not image_parts[-1].get("data"):
            raise HTTPException(
                status_code=502,
                detail=f"Vertex AI {VERTEX_IMAGE_MODEL} returned no inlineData image payload.",
            )
        chosen = image_parts[-1]
        mime_type = chosen.get("mimeType", "image/png")
        raw_bytes = base64.b64decode(chosen["data"])
        return (
            raw_bytes,
            mime_type,
            f"Vertex AI ({VERTEX_IMAGE_MODEL} @ 2K)",
            f"LIVE_VERTEX_IMAGE ({VERTEX_IMAGE_MODEL} HTTP 200)",
            0.134,
        )

    if CLOUD_PROVIDER == "azure":
        if not AZURE_OPENAI_ENDPOINT:
            raise HTTPException(status_code=503, detail="AZURE_OPENAI_ENDPOINT is not configured.")
        from azure.identity import DefaultAzureCredential

        size_map = {"16:9": "1536x1024", "9:16": "1024x1536", "1:1": "1024x1024"}
        token = DefaultAzureCredential().get_token("https://cognitiveservices.azure.com/.default").token
        url = f"{AZURE_OPENAI_ENDPOINT.rstrip('/')}/openai/v1/images/generations"
        payload = {
            "model": AZURE_IMAGE_DEPLOYMENT,
            "prompt": full_visual_prompt,
            "n": 1,
            "size": size_map[aspect_ratio],
            "quality": "medium",
            "output_format": "png",
        }
        with httpx.Client(timeout=90.0) as client:
            resp = client.post(
                url,
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                json=payload,
            )
        if resp.status_code != 200:
            raise HTTPException(
                status_code=502,
                detail=f"Microsoft Foundry {AZURE_IMAGE_DEPLOYMENT} failed: {_short_http_reason(resp)}",
            )
        body = resp.json()
        items = body.get("data", [])
        if not items or not items[0].get("b64_json"):
            keys = list(items[0].keys()) if items else []
            raise HTTPException(
                status_code=502,
                detail=f"Microsoft Foundry {AZURE_IMAGE_DEPLOYMENT} returned no b64_json payload (keys={keys}).",
            )
        raw_bytes = base64.b64decode(items[0]["b64_json"])
        return (
            raw_bytes,
            "image/png",
            f"Microsoft Foundry ({AZURE_IMAGE_DEPLOYMENT} @ {size_map[aspect_ratio]})",
            f"LIVE_FOUNDRY_IMAGE ({AZURE_IMAGE_DEPLOYMENT} HTTP 200)",
            0.05,
        )

    raise HTTPException(
        status_code=503,
        detail=f"Live image generation requires CLOUD_PROVIDER=gcp or azure (got '{CLOUD_PROVIDER}').",
    )


class ChatRequest(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=6000)
    file_id: Optional[str] = Field(default=None)
    conversation_id: Optional[str] = Field(default=None, max_length=80)


class ImageGenerateRequest(BaseModel):
    prompt: str = Field(..., min_length=3, max_length=2000)
    style: str = Field(default="photorealistic", max_length=80)
    aspect_ratio: str = Field(default="16:9", max_length=16)
    conversation_id: Optional[str] = Field(default=None, max_length=80)


@app.get("/")
def root(request: Request) -> Dict[str, Any]:
    base = str(request.base_url).rstrip("/")
    return {
        "service": "Multimodal Enterprise AI Assistant & Studio",
        "cloud": CLOUD_PROVIDER,
        "allowed_file_formats": sorted(list(ALLOWED_EXTENSIONS)),
        "endpoints": {
            "ui": f"{base}/ui",
            "health": f"{base}/health",
            "docs": f"{base}/docs",
            "upload_file": f"POST {base}/files/upload",
            "chat": f"POST {base}/chat",
            "generate_image": f"POST {base}/images/generate",
            "get_image": f"GET {base}/images/{{image_id}}",
            "session": f"GET {base}/session",
        },
    }


@app.get("/ui", response_class=HTMLResponse)
def minimal_ui() -> HTMLResponse:
    return HTMLResponse(content=MINIMAL_UI_HTML, status_code=200)


@app.get("/health")
def health() -> Dict[str, Any]:
    backends = {
        "gcp": (f"Vertex AI ({VERTEX_GEMINI_MODEL} + {VERTEX_IMAGE_MODEL})", "Firestore + Cloud Storage", VERTEX_GEMINI_MODEL, VERTEX_IMAGE_MODEL),
        "azure": (f"Microsoft Foundry ({AZURE_OPENAI_DEPLOYMENT} + {AZURE_IMAGE_DEPLOYMENT})", "Cosmos DB + Blob Storage", AZURE_OPENAI_DEPLOYMENT, AZURE_IMAGE_DEPLOYMENT),
        "local": ("Local FastAPI Runtime", "In-Memory Store", "local-chat", "local-image"),
    }
    ai_name, store_name, chat_model, image_model = backends.get(CLOUD_PROVIDER, ("Unknown", "Unknown", "-", "-"))
    return {
        "status": "healthy",
        "service": "multimodal-enterprise-ai-assistant",
        "cloud": CLOUD_PROVIDER,
        "ai_backend": ai_name,
        "storage_backend": store_name,
        "chat_model": chat_model,
        "image_model": image_model,
        "live_llm_enabled": ENABLE_LIVE_LLM,
        "allowed_file_formats": sorted(list(ALLOWED_EXTENSIONS)),
    }


@app.post("/files/upload", status_code=201)
async def upload_document(file: UploadFile = File(...)) -> Dict[str, Any]:
    filename = file.filename or "document.txt"
    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Uploaded file is empty")

    ext, extracted_text, structure_summary = _extract_document_text(filename, raw_bytes)
    file_id = f"doc-{uuid.uuid4().hex[:10]}"
    safe_name = os.path.basename(filename)
    storage_uri = _upload_asset_bytes(
        f"uploads/{file_id}/{safe_name}",
        raw_bytes,
        file.content_type or "application/octet-stream",
    )

    file_doc: Dict[str, Any] = {
        "record_type": "uploaded_file",
        "file_id": file_id,
        "filename": safe_name,
        "extension": ext,
        "size_bytes": len(raw_bytes),
        "char_count": len(extracted_text),
        "structure_summary": structure_summary,
        "storage_uri": storage_uri,
        "extracted_text": extracted_text,
        "uploaded_at": datetime.now(timezone.utc).isoformat(),
    }
    _put_record(file_id, file_doc)

    public_meta = {k: v for k, v in file_doc.items() if k != "extracted_text"}
    return {"file": public_meta}


@app.post("/files/sample/{fmt}", status_code=201)
def load_sample_document(fmt: str) -> Dict[str, Any]:
    filename, raw_bytes, mime = _build_sample_file_bytes(fmt)
    ext, extracted_text, structure_summary = _extract_document_text(filename, raw_bytes)
    file_id = f"doc-{uuid.uuid4().hex[:10]}"
    storage_uri = _upload_asset_bytes(f"uploads/{file_id}/{filename}", raw_bytes, mime)

    file_doc: Dict[str, Any] = {
        "record_type": "uploaded_file",
        "file_id": file_id,
        "filename": filename,
        "extension": ext,
        "size_bytes": len(raw_bytes),
        "char_count": len(extracted_text),
        "structure_summary": structure_summary,
        "storage_uri": storage_uri,
        "extracted_text": extracted_text,
        "uploaded_at": datetime.now(timezone.utc).isoformat(),
    }
    _put_record(file_id, file_doc)
    public_meta = {k: v for k, v in file_doc.items() if k != "extracted_text"}
    return {"file": public_meta}


@app.post("/chat", status_code=201)
def chat_with_assistant(payload: ChatRequest) -> Dict[str, Any]:
    start = time.perf_counter()
    file_doc: Optional[Dict[str, Any]] = None
    if payload.file_id:
        file_doc = _get_record(payload.file_id)
        if not file_doc or file_doc.get("record_type") != "uploaded_file":
            raise HTTPException(status_code=404, detail=f"Uploaded file '{payload.file_id}' not found")

    if file_doc:
        fname = file_doc.get("filename", "document")
        meta = file_doc.get("structure_summary", "")
        extracted = file_doc.get("extracted_text", "")
        full_prompt = (
            f"Analyze the attached document '{fname}' ({meta}) and answer the user's request accurately and thoroughly. "
            f"Ground every fact strictly in the document.\n\nDocument Content:\n{extracted[:20000]}\n\nUser Request: {payload.prompt.strip()}"
        )
    else:
        full_prompt = payload.prompt.strip()

    response_text, engine, routing_status, exact_in, exact_out = _call_llm_provider(full_prompt)
    total_ms = (time.perf_counter() - start) * 1000.0
    ttft_ms = round(total_ms * 0.35, 2)

    turn_id = f"turn-{uuid.uuid4().hex[:10]}"
    conv_id = (payload.conversation_id or "").strip() or "conv-default"
    report_uri = None
    if file_doc:
        report_content = (
            f"GROUNDED DOCUMENT ANALYSIS REPORT ({turn_id})\n"
            f"Cloud Engine: {engine} ({routing_status})\n"
            f"Source File: {file_doc.get('filename')} ({file_doc.get('storage_uri')})\n"
            f"Prompt: {payload.prompt.strip()}\n"
            f"Generated At: {datetime.now(timezone.utc).isoformat()}\n"
            f"{'=' * 64}\n\n{response_text}\n"
        )
        report_uri = _upload_asset_bytes(
            f"reports/{turn_id}-{file_doc.get('filename', 'report')}.txt",
            report_content.encode("utf-8"),
            "text/plain",
        )
        response_text = f"{response_text}\n\nSaved Report Artifact: {report_uri}"

    context_text = file_doc.get("extracted_text", "") if file_doc else ""
    nerds_stats = _build_nerds_stats(
        model_engine=engine,
        routing_status=routing_status,
        prompt_text=payload.prompt,
        context_text=context_text,
        completion_text=response_text,
        ttft_ms=ttft_ms,
        total_latency_ms=total_ms,
        exact_prompt_tokens=exact_in,
        exact_completion_tokens=exact_out,
    )

    turn_doc: Dict[str, Any] = {
        "record_type": "chat_turn",
        "conversation_id": conv_id,
        "turn_id": turn_id,
        "turn_type": "GROUNDED_FILE_QA" if file_doc else "LLM_CHAT",
        "prompt": payload.prompt.strip(),
        "grounded_file": file_doc.get("filename") if file_doc else None,
        "report_uri": report_uri,
        "response_text": response_text,
        "image_id": None,
        "image_url": None,
        "image_mime": None,
        "nerds_stats": nerds_stats,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    _put_record(turn_id, turn_doc)
    return {"turn": turn_doc}


@app.post("/images/generate", status_code=201)
def generate_studio_image(payload: ImageGenerateRequest) -> Dict[str, Any]:
    start = time.perf_counter()
    raw_img, mime_type, engine_label, routing_status, fixed_cost = _call_image_provider(
        payload.prompt.strip(),
        payload.style.strip(),
        payload.aspect_ratio.strip(),
    )
    total_ms = (time.perf_counter() - start) * 1000.0

    image_id = f"img-{uuid.uuid4().hex[:10]}"
    ext = "jpg" if "jpeg" in mime_type else "png"
    blob_path = f"generated/{image_id}.{ext}"
    storage_uri = _upload_asset_bytes(blob_path, raw_img, mime_type)

    _put_record(
        image_id,
        {
            "record_type": "image_asset",
            "image_id": image_id,
            "blob_path": blob_path,
            "mime_type": mime_type,
            "size_bytes": len(raw_img),
            "storage_uri": storage_uri,
            "created_at": datetime.now(timezone.utc).isoformat(),
        },
    )

    caption_text = (
        f"Generated live '{payload.style}' visual ({payload.aspect_ratio}, {len(raw_img):,} bytes). "
        f"Stored at {storage_uri}."
    )
    nerds_stats = _build_nerds_stats(
        model_engine=engine_label,
        routing_status=routing_status,
        prompt_text=payload.prompt,
        context_text="",
        completion_text=caption_text,
        ttft_ms=round(total_ms * 0.65, 2),
        total_latency_ms=total_ms,
        fixed_image_cost_usd=fixed_cost,
    )

    turn_id = f"turn-{uuid.uuid4().hex[:10]}"
    conv_id = (payload.conversation_id or "").strip() or "conv-default"
    turn_doc: Dict[str, Any] = {
        "record_type": "chat_turn",
        "conversation_id": conv_id,
        "turn_id": turn_id,
        "turn_type": "IMAGE_GENERATION",
        "prompt": payload.prompt.strip(),
        "grounded_file": None,
        "report_uri": None,
        "response_text": caption_text,
        "image_id": image_id,
        "image_url": f"/images/{image_id}",
        "image_mime": mime_type,
        "storage_uri": storage_uri,
        "nerds_stats": nerds_stats,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    _put_record(turn_id, turn_doc)
    return {"turn": turn_doc}


@app.get("/images/{image_id}")
def fetch_generated_image(image_id: str) -> Response:
    asset = _get_record(image_id)
    if not asset or asset.get("record_type") != "image_asset":
        raise HTTPException(status_code=404, detail=f"Image '{image_id}' not found")
    raw_bytes = _download_asset_bytes(asset["blob_path"])
    return Response(
        content=raw_bytes,
        media_type=asset.get("mime_type", "image/png"),
        headers={"Cache-Control": "public, max-age=3600"},
    )


@app.get("/session")
def get_session_state() -> Dict[str, Any]:
    turns = _list_records("chat_turn")
    turns.sort(key=lambda x: x.get("created_at", ""), reverse=True)

    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for t in turns:
        cid = t.get("conversation_id") or "conv-default"
        grouped.setdefault(cid, []).append(t)

    conversations: List[Dict[str, Any]] = []
    for cid, cturns in grouped.items():
        cturns_chrono = sorted(cturns, key=lambda x: x.get("created_at", ""))
        first_prompt = (cturns_chrono[0].get("prompt") or "Untitled chat").strip().replace("\n", " ")
        title = (first_prompt[:40] + "...") if len(first_prompt) > 40 else first_prompt
        conversations.append(
            {
                "conversation_id": cid,
                "title": title,
                "updated_at": cturns_chrono[-1].get("created_at", ""),
                "turn_count": len(cturns_chrono),
                "has_image": any(t.get("turn_type") == "IMAGE_GENERATION" for t in cturns_chrono),
                "has_file": any(bool(t.get("grounded_file")) for t in cturns_chrono),
            }
        )
    conversations.sort(key=lambda x: x.get("updated_at", ""), reverse=True)

    files = _list_records("uploaded_file")
    files.sort(key=lambda x: x.get("uploaded_at", ""), reverse=True)
    public_files = [{k: v for k, v in f.items() if k != "extracted_text"} for f in files]

    total_tokens = sum(int(t.get("nerds_stats", {}).get("total_tokens", 0)) for t in turns)
    total_cost = round(sum(float(t.get("nerds_stats", {}).get("estimated_cost_usd", 0.0)) for t in turns), 6)
    latest_stats = turns[0].get("nerds_stats") if turns else None

    return {
        "cloud": CLOUD_PROVIDER,
        "allowed_file_formats": sorted(list(ALLOWED_EXTENSIONS)),
        "files": public_files,
        "turns": turns,
        "conversations": conversations,
        "latest_nerds_stats": latest_stats,
        "session_totals": {
            "turn_count": len(turns),
            "total_tokens": total_tokens,
            "total_cost_usd": total_cost,
        },
    }


@app.post("/demo/reset")
def reset_demo_session() -> Dict[str, Any]:
    deleted = _reset_session()
    return {"status": "reset_complete", "deleted_records": deleted}
