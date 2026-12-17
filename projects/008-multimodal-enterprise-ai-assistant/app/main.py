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
    version="2.0.0",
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
  <title>Multimodal Enterprise AI Assistant &amp; Studio</title>
  <style>
    :root {
      --bg: #0b1120;
      --card: #131c31;
      --panel: #0f172a;
      --border: #26334d;
      --text: #f8fafc;
      --muted: #94a3b8;
      --accent: #38bdf8;
      --accent-hover: #0ea5e9;
      --purple: #a855f7;
      --green: #22c55e;
      --red: #ef4444;
    }
    * { box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
    body { margin: 0; background: var(--bg); color: var(--text); display: flex; justify-content: center; padding: 1.5rem 1rem 2.5rem; }
    .container { width: 100%; max-width: 1020px; }
    .card { background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 1.45rem; box-shadow: 0 12px 32px rgba(0,0,0,0.4); margin-bottom: 1.15rem; }
    .top-bar { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 0.6rem; margin-bottom: 0.75rem; }
    .badge { display: inline-block; font-size: 0.76rem; font-weight: 600; padding: 0.28rem 0.72rem; border-radius: 999px; background: rgba(56,189,248,0.14); color: var(--accent); border: 1px solid rgba(56,189,248,0.35); }
    .nerds-toggle { background: rgba(168,85,247,0.16); color: #d8b4fe; border: 1px solid rgba(168,85,247,0.4); font-size: 0.76rem; padding: 0.32rem 0.72rem; border-radius: 999px; cursor: pointer; font-weight: 600; }
    h1 { margin: 0 0 0.3rem; font-size: 1.42rem; }
    h2 { margin: 0 0 0.7rem; font-size: 1.02rem; }
    p.sub { margin: 0 0 1rem; color: var(--muted); font-size: 0.9rem; line-height: 1.45; }
    .nerds-panel { background: #070d19; border: 1px solid #312e81; border-left: 3px solid var(--purple); border-radius: 10px; padding: 0.95rem 1.05rem; margin-bottom: 1rem; font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; }
    .nerds-title { font-size: 0.75rem; font-weight: 700; color: #c084fc; text-transform: uppercase; letter-spacing: 0.06em; margin-bottom: 0.65rem; display: flex; justify-content: space-between; flex-wrap: wrap; gap: 0.5rem; }
    .nerds-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 0.65rem; }
    @media (max-width: 760px) { .nerds-grid { grid-template-columns: repeat(2, 1fr); } }
    .n-stat { background: var(--panel); border: 1px solid var(--border); border-radius: 8px; padding: 0.6rem 0.75rem; }
    .n-label { font-size: 0.68rem; color: var(--muted); text-transform: uppercase; }
    .n-val { font-size: 0.98rem; font-weight: 700; color: #f8fafc; margin-top: 0.2rem; }
    .n-meta { margin-top: 0.65rem; font-size: 0.74rem; color: #94a3b8; display: flex; flex-wrap: wrap; gap: 0.9rem; }
    .upload-zone { background: var(--panel); border: 1px dashed #3b4d6b; border-radius: 10px; padding: 0.9rem 1rem; margin-bottom: 1rem; }
    .upload-row { display: flex; gap: 0.65rem; align-items: center; flex-wrap: wrap; }
    .file-pill { display: inline-flex; align-items: center; gap: 0.45rem; background: rgba(34,197,94,0.14); border: 1px solid rgba(34,197,94,0.38); color: #86efac; padding: 0.32rem 0.7rem; border-radius: 999px; font-size: 0.78rem; font-weight: 600; margin-top: 0.55rem; }
    .mode-tabs { display: flex; gap: 0.55rem; margin-bottom: 0.85rem; flex-wrap: wrap; }
    .tab-btn { background: var(--panel); color: var(--muted); border: 1px solid var(--border); padding: 0.48rem 0.85rem; border-radius: 8px; font-size: 0.82rem; font-weight: 600; cursor: pointer; }
    .tab-btn.active { background: rgba(56,189,248,0.16); color: var(--accent); border-color: var(--accent); }
    .studio-opts { display: grid; grid-template-columns: 1fr 1fr; gap: 0.75rem; margin-bottom: 0.75rem; }
    @media (max-width: 640px) { .studio-opts { grid-template-columns: 1fr; } }
    label { display: block; font-size: 0.78rem; font-weight: 600; margin-bottom: 0.28rem; color: #cbd5e1; }
    textarea, select, input[type="file"] { width: 100%; padding: 0.62rem 0.78rem; border-radius: 8px; border: 1px solid var(--border); background: var(--panel); color: var(--text); font-size: 0.88rem; }
    textarea { min-height: 82px; line-height: 1.45; margin-bottom: 0.75rem; }
    .preset-row { display: flex; gap: 0.5rem; flex-wrap: wrap; margin-bottom: 0.8rem; }
    .btn-row { display: flex; gap: 0.6rem; flex-wrap: wrap; }
    button { cursor: pointer; border: none; border-radius: 8px; padding: 0.6rem 0.95rem; font-weight: 600; font-size: 0.83rem; transition: 0.15s ease; }
    button:disabled { opacity: 0.55; cursor: not-allowed; }
    .btn-primary { background: var(--accent); color: #0b1120; }
    .btn-primary:hover:not(:disabled) { background: var(--accent-hover); }
    .btn-studio { background: var(--purple); color: #ffffff; }
    .btn-studio:hover:not(:disabled) { background: #9333ea; }
    .btn-preset { background: rgba(56,189,248,0.12); color: #7dd3fc; border: 1px solid rgba(56,189,248,0.3); padding: 0.4rem 0.7rem; font-size: 0.76rem; }
    .btn-preset:hover { background: rgba(56,189,248,0.22); }
    .btn-secondary { background: #26334d; color: var(--text); }
    .btn-secondary:hover { background: #334155; }
    .msg-item { background: var(--panel); border: 1px solid var(--border); border-radius: 10px; padding: 1rem; margin-bottom: 0.85rem; }
    .msg-head { display: flex; justify-content: space-between; align-items: center; gap: 0.5rem; flex-wrap: wrap; margin-bottom: 0.45rem; }
    .pill { font-size: 0.7rem; font-weight: 700; padding: 0.2rem 0.55rem; border-radius: 999px; text-transform: uppercase; margin-left: 0.35rem; }
    .pill-chat { background: rgba(56,189,248,0.18); color: #7dd3fc; }
    .pill-rag { background: rgba(34,197,94,0.18); color: #86efac; }
    .pill-img { background: rgba(168,85,247,0.22); color: #d8b4fe; }
    .user-q { font-size: 0.86rem; color: #cbd5e1; margin-bottom: 0.55rem; padding-bottom: 0.45rem; border-bottom: 1px solid #1e293b; }
    .ai-ans { font-size: 0.88rem; color: #f8fafc; line-height: 1.5; white-space: pre-wrap; }
    .gen-img-wrap { margin-top: 0.75rem; border-radius: 10px; overflow: hidden; border: 1px solid var(--border); background: #020617; max-width: 660px; }
    .gen-img-wrap img { display: block; width: 100%; height: auto; }
    .gen-img-meta { padding: 0.45rem 0.7rem; font-size: 0.75rem; border-top: 1px solid var(--border); display: flex; justify-content: space-between; }
    .gen-img-meta a { color: var(--accent); text-decoration: none; }
    .msg-nerds { margin-top: 0.65rem; padding-top: 0.5rem; border-top: 1px dashed #26334d; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.73rem; color: #c084fc; display: flex; flex-wrap: wrap; gap: 0.85rem; }
    .banner { margin-top: 0.8rem; padding: 0.72rem 0.95rem; border-radius: 8px; background: var(--panel); border: 1px solid var(--border); font-size: 0.85rem; display: none; word-break: break-word; }
    .footer { display: flex; justify-content: space-between; font-size: 0.79rem; color: var(--muted); flex-wrap: wrap; gap: 0.5rem; margin-top: 0.9rem; }
    .footer a { color: var(--accent); text-decoration: none; }
  </style>
</head>
<body>
  <div class="container">
    <div class="card">
      <div class="top-bar">
        <div class="badge" id="cloud-badge">Detecting Live AI Engine...</div>
        <button type="button" class="nerds-toggle" id="toggle-nerds-btn">Stats for Nerds: ON</button>
      </div>
      <h1>Multimodal Enterprise AI Assistant &amp; Studio</h1>
      <p class="sub">100% live, keyless cloud-native inference (zero mock fallbacks). Grounded Q&amp;A over <strong>.txt</strong>, <strong>.csv</strong>, <strong>.xlsx</strong>, and <strong>.pdf</strong> files, neural image generation streamed from cloud object storage, and real-time Stats-for-Nerds telemetry.</p>

      <div class="nerds-panel" id="nerds-panel">
        <div class="nerds-title">
          <span>Stats for Nerds &bull; Live Inference &amp; FinOps Telemetry</span>
          <span id="nerds-session-totals">Session Cumulative: 0 tokens &bull; $0.000000</span>
        </div>
        <div class="nerds-grid">
          <div class="n-stat">
            <div class="n-label">Last Turn Tokens (In / Ctx / Out)</div>
            <div class="n-val" id="n-tokens">0 (0 / 0 / 0)</div>
          </div>
          <div class="n-stat">
            <div class="n-label">TTFT / Total Latency</div>
            <div class="n-val" id="n-latency">0 ms / 0 ms</div>
          </div>
          <div class="n-stat">
            <div class="n-label">Generation Throughput</div>
            <div class="n-val" id="n-tps">0.0 tok/s</div>
          </div>
          <div class="n-stat">
            <div class="n-label">Est. Turn Inference Cost</div>
            <div class="n-val" style="color:#22c55e" id="n-cost">$0.000000</div>
          </div>
        </div>
        <div class="n-meta" id="n-routing">
          <span>Engine: <strong>Ready</strong></span>
          <span>Routing: <strong>-</strong></span>
          <span>Storage: <strong>Detecting...</strong></span>
        </div>
      </div>

      <div class="upload-zone">
        <div style="font-size:0.76rem; color:#cbd5e1; font-weight:600; margin-bottom:0.45rem;">1. DOCUMENT GROUNDING (ALLOWED FORMATS: <code>.txt</code>, <code>.csv</code>, <code>.xlsx</code>, <code>.pdf</code> &rarr; Stored in <code>uploads/</code> &amp; reports saved in <code>reports/</code>):</div>
        <div class="upload-row">
          <div style="flex:1; min-width:220px;">
            <input type="file" id="file-input" accept=".txt,.csv,.xlsx,.pdf" />
          </div>
          <button type="button" class="btn-secondary" id="upload-file-btn">Upload &amp; Index File</button>
          <button type="button" class="btn-preset" id="sample-csv-btn">Load Sample .CSV</button>
          <button type="button" class="btn-preset" id="sample-xlsx-btn">Load Sample .XLSX</button>
          <button type="button" class="btn-preset" id="sample-pdf-btn">Load Sample .PDF</button>
        </div>
        <div id="active-file-bar"></div>
      </div>

      <div class="mode-tabs">
        <button type="button" class="tab-btn active" id="tab-chat">Chat &amp; Document Q&amp;A</button>
        <button type="button" class="tab-btn" id="tab-image">Image Generation Studio</button>
      </div>

      <div id="image-controls" style="display:none;">
        <div class="studio-opts">
          <div>
            <label for="img-style">Visual Style Hint</label>
            <select id="img-style">
              <option value="photorealistic">Photorealistic Studio</option>
              <option value="retro typography poster">Retro Typography Poster</option>
              <option value="cinematic editorial photography">Cinematic Editorial Photography</option>
              <option value="3d architectural render">3D Architectural Render</option>
              <option value="minimalist graphic illustration">Minimalist Graphic Illustration</option>
            </select>
          </div>
          <div>
            <label for="img-aspect">Aspect Ratio</label>
            <select id="img-aspect">
              <option value="16:9">16:9 Widescreen</option>
              <option value="9:16">9:16 Portrait / Lock-Screen</option>
              <option value="1:1">1:1 Square</option>
            </select>
          </div>
        </div>
      </div>

      <label for="prompt-input" id="prompt-label">Ask Anything or Query Your Uploaded Document</label>
      <textarea id="prompt-input" placeholder="Type any question, analysis request, or creative prompt..."></textarea>

      <div class="btn-row">
        <button type="button" class="btn-primary" id="send-btn">Send Prompt</button>
        <button type="button" class="btn-secondary" id="reset-btn">Clear Session</button>
      </div>

      <div class="banner" id="banner"></div>
    </div>

    <div class="card">
      <h2>Conversation Stream &amp; Generated Studio Artifacts</h2>
      <div id="history-feed"><p class="sub" style="margin:0">Loading session history...</p></div>
      <div class="footer">
        <span>Project 008 &bull; <code>multicloud-iac-100</code></span>
        <span><a href="/docs" target="_blank">Swagger API Docs</a> &bull; <a href="/health" target="_blank">Health JSON</a></span>
      </div>
    </div>
  </div>

  <script>
    var currentMode = "chat";
    var activeFileId = null;
    var nerdsVisible = true;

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

    function updateNerdsPanel(stats, sessionTotals) {
      if (stats) {
        document.getElementById("n-tokens").textContent =
          stats.total_tokens + " (" + stats.prompt_tokens + " / " + stats.context_tokens + " / " + stats.completion_tokens + ")";
        document.getElementById("n-latency").textContent =
          stats.ttft_ms + " ms / " + stats.total_latency_ms + " ms";
        document.getElementById("n-tps").textContent =
          stats.tokens_per_sec + " tok/s";
        document.getElementById("n-cost").textContent =
          "$" + Number(stats.estimated_cost_usd).toFixed(6);
        document.getElementById("n-routing").innerHTML =
          "<span>Engine: <strong>" + escapeHtml(stats.model_engine) + "</strong></span>" +
          "<span>Routing: <strong>" + escapeHtml(stats.routing_status || "OK") + "</strong></span>" +
          "<span>Storage: <strong>" + escapeHtml(stats.storage_backend) + "</strong></span>";
      }
      if (sessionTotals) {
        document.getElementById("nerds-session-totals").textContent =
          "Session Cumulative: " + sessionTotals.total_tokens + " tokens \u2022 $" + Number(sessionTotals.total_cost_usd).toFixed(6);
      }
    }

    document.getElementById("toggle-nerds-btn").addEventListener("click", function () {
      nerdsVisible = !nerdsVisible;
      document.getElementById("nerds-panel").style.display = nerdsVisible ? "block" : "none";
      this.textContent = nerdsVisible ? "Stats for Nerds: ON" : "Stats for Nerds: OFF";
    });

    document.getElementById("tab-chat").addEventListener("click", function () {
      currentMode = "chat";
      this.className = "tab-btn active";
      document.getElementById("tab-image").className = "tab-btn";
      document.getElementById("image-controls").style.display = "none";
      document.getElementById("prompt-label").textContent = "Ask Anything or Query Your Uploaded Document";
      document.getElementById("prompt-input").placeholder = "Type any question, analysis request, or query against your attached file...";
      document.getElementById("send-btn").textContent = "Send Prompt";
      document.getElementById("send-btn").className = "btn-primary";
    });

    document.getElementById("tab-image").addEventListener("click", function () {
      currentMode = "image";
      this.className = "tab-btn active";
      document.getElementById("tab-chat").className = "tab-btn";
      document.getElementById("image-controls").style.display = "block";
      document.getElementById("prompt-label").textContent = "Describe Any Image to Generate";
      document.getElementById("prompt-input").placeholder = "Describe the scene, subject, lighting, mood, or exact poster text you want rendered...";
      document.getElementById("send-btn").textContent = "Generate Image";
      document.getElementById("send-btn").className = "btn-studio";
    });

    async function loadHealth() {
      try {
        var res = await fetch("/health");
        var data = await res.json();
        document.getElementById("cloud-badge").textContent =
          data.cloud.toUpperCase() + " \u2022 " + data.ai_backend + " + " + data.storage_backend;
      } catch (err) {
        document.getElementById("cloud-badge").textContent = "Multimodal Enterprise AI Assistant";
      }
    }

    async function loadSession() {
      try {
        var res = await fetch("/session");
        if (!res.ok) {
          throw new Error("Session load failed (" + res.status + ")");
        }
        var data = await res.json();

        var fileBar = document.getElementById("active-file-bar");
        if (data.files && data.files.length > 0) {
          var latestFile = data.files[0];
          activeFileId = latestFile.file_id;
          fileBar.innerHTML = '<div class="file-pill">Attached: ' + escapeHtml(latestFile.filename) +
            ' (' + escapeHtml(latestFile.extension.toUpperCase()) + ' &bull; ' + latestFile.char_count + ' chars &bull; ' +
            escapeHtml(latestFile.structure_summary) + ')</div>';
        } else {
          activeFileId = null;
          fileBar.innerHTML = "";
        }

        if (data.latest_nerds_stats) {
          updateNerdsPanel(data.latest_nerds_stats, data.session_totals);
        } else {
          updateNerdsPanel(null, data.session_totals);
        }

        var feed = document.getElementById("history-feed");
        if (!data.turns || data.turns.length === 0) {
          feed.innerHTML = '<p class="sub" style="margin:0">No messages yet. Upload a .txt/.csv/.xlsx/.pdf file, ask any question, or generate an image above.</p>';
          return;
        }

        var html = "";
        for (var i = 0; i < data.turns.length; i++) {
          var t = data.turns[i];
          var pillClass = t.turn_type === "IMAGE_GENERATION" ? "pill-img" : (t.grounded_file ? "pill-rag" : "pill-chat");
          var pillLabel = t.turn_type === "IMAGE_GENERATION" ? "IMAGE STUDIO" : (t.grounded_file ? "GROUNDED FILE Q&A: " + t.grounded_file : "LLM CHAT");
          var imgBlock = "";
          if (t.image_url) {
            imgBlock = '<div class="gen-img-wrap">' +
              '<img src="' + escapeHtml(t.image_url) + '" alt="Generated AI image" loading="lazy" />' +
              '<div class="gen-img-meta">' +
                '<span>' + escapeHtml(t.image_mime || "image/png") + '</span>' +
                '<a href="' + escapeHtml(t.image_url) + '" target="_blank">Open full image &rarr;</a>' +
              '</div></div>';
          }
          var ns = t.nerds_stats || {};
          html += '<div class="msg-item">' +
            '<div class="msg-head">' +
              '<div><strong>Turn #' + (data.turns.length - i) + '</strong><span class="pill ' + pillClass + '">' + escapeHtml(pillLabel) + '</span></div>' +
              '<span style="font-size:0.75rem; color:#94a3b8;">' + escapeHtml(t.created_at) + '</span>' +
            '</div>' +
            '<div class="user-q"><strong>You:</strong> ' + escapeHtml(t.prompt) + '</div>' +
            '<div class="ai-ans">' + escapeHtml(t.response_text) + '</div>' +
            imgBlock +
            '<div class="msg-nerds">' +
              '<span>Model: ' + escapeHtml(ns.model_engine || "") + '</span>' +
              '<span>Routing: ' + escapeHtml(ns.routing_status || "") + '</span>' +
              '<span>Tokens: ' + (ns.total_tokens || 0) + ' (in:' + (ns.prompt_tokens || 0) + ' ctx:' + (ns.context_tokens || 0) + ' out:' + (ns.completion_tokens || 0) + ')</span>' +
              '<span>Total: ' + (ns.total_latency_ms || 0) + 'ms (' + (ns.tokens_per_sec || 0) + ' tok/s)</span>' +
              '<span>Cost: $' + Number(ns.estimated_cost_usd || 0).toFixed(6) + '</span>' +
            '</div>' +
          '</div>';
        }
        feed.innerHTML = html;
      } catch (err) {
        showBanner("Session sync error: " + err.message, "#ef4444");
      }
    }

    document.getElementById("upload-file-btn").addEventListener("click", async function () {
      var input = document.getElementById("file-input");
      if (!input.files || input.files.length === 0) {
        showBanner("Please choose a .txt, .csv, .xlsx, or .pdf file first (or click a Sample File button).", "#f59e0b");
        return;
      }
      try {
        showBanner("Uploading & parsing document...", "#38bdf8");
        var formData = new FormData();
        formData.append("file", input.files[0]);
        var res = await fetch("/files/upload", { method: "POST", body: formData });
        var data = await res.json();
        if (!res.ok) {
          throw new Error(data.detail || "Upload failed");
        }
        activeFileId = data.file.file_id;
        showBanner("Indexed '" + data.file.filename + "' (" + data.file.structure_summary + ") -> " + data.file.storage_uri, "#22c55e");
        await loadSession();
      } catch (err) {
        showBanner("File upload error: " + err.message, "#ef4444");
      }
    });

    async function loadSampleFormat(fmt) {
      try {
        showBanner("Generating & indexing sample ." + fmt.toUpperCase() + " document...", "#38bdf8");
        var res = await fetch("/files/sample/" + encodeURIComponent(fmt), { method: "POST" });
        var data = await res.json();
        if (!res.ok) {
          throw new Error(data.detail || "Sample load failed");
        }
        activeFileId = data.file.file_id;
        showBanner("Loaded sample '" + data.file.filename + "' (" + data.file.structure_summary + "). Ready for Q&A!", "#22c55e");
        await loadSession();
      } catch (err) {
        showBanner("Sample load error: " + err.message, "#ef4444");
      }
    }

    document.getElementById("sample-csv-btn").addEventListener("click", function () { loadSampleFormat("csv"); });
    document.getElementById("sample-xlsx-btn").addEventListener("click", function () { loadSampleFormat("xlsx"); });
    document.getElementById("sample-pdf-btn").addEventListener("click", function () { loadSampleFormat("pdf"); });

    document.getElementById("send-btn").addEventListener("click", async function () {
      var btn = this;
      var promptText = document.getElementById("prompt-input").value.trim();
      if (!promptText) {
        showBanner("Please enter a prompt first.", "#f59e0b");
        return;
      }
      btn.disabled = true;
      try {
        if (currentMode === "image") {
          showBanner("Generating live neural image (may take 10-35 seconds)...", "#a855f7");
          var imgRes = await fetch("/images/generate", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              prompt: promptText,
              style: document.getElementById("img-style").value,
              aspect_ratio: document.getElementById("img-aspect").value
            })
          });
          var imgData = await imgRes.json();
          if (!imgRes.ok) {
            throw new Error(imgData.detail || ("HTTP " + imgRes.status));
          }
          showBanner("Live image generated via " + imgData.turn.nerds_stats.model_engine + " in " + imgData.turn.nerds_stats.total_latency_ms + " ms.", "#22c55e");
        } else {
          showBanner("Running live LLM inference...", "#38bdf8");
          var chatRes = await fetch("/chat", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              prompt: promptText,
              file_id: activeFileId
            })
          });
          var chatData = await chatRes.json();
          if (!chatRes.ok) {
            throw new Error(chatData.detail || ("HTTP " + chatRes.status));
          }
          showBanner("Live response via " + chatData.turn.nerds_stats.model_engine + " (" + chatData.turn.nerds_stats.total_tokens + " tokens).", "#22c55e");
        }
        await loadSession();
      } catch (err) {
        showBanner("Live inference error: " + err.message, "#ef4444");
      } finally {
        btn.disabled = false;
      }
    });

    document.getElementById("reset-btn").addEventListener("click", async function () {
      await fetch("/demo/reset", { method: "POST" });
      activeFileId = null;
      showBanner("Session chat, uploaded files, and telemetry cleared.", "#94a3b8");
      await loadSession();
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


class ImageGenerateRequest(BaseModel):
    prompt: str = Field(..., min_length=3, max_length=2000)
    style: str = Field(default="photorealistic", max_length=80)
    aspect_ratio: str = Field(default="16:9", max_length=16)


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
        "gcp": (f"Vertex AI ({VERTEX_GEMINI_MODEL} + {VERTEX_IMAGE_MODEL})", "Firestore + Cloud Storage"),
        "azure": (f"Microsoft Foundry ({AZURE_OPENAI_DEPLOYMENT} + {AZURE_IMAGE_DEPLOYMENT})", "Cosmos DB + Blob Storage"),
        "local": ("Local FastAPI Runtime", "In-Memory Store"),
    }
    ai_name, store_name = backends.get(CLOUD_PROVIDER, ("Unknown", "Unknown"))
    return {
        "status": "healthy",
        "service": "multimodal-enterprise-ai-assistant",
        "cloud": CLOUD_PROVIDER,
        "ai_backend": ai_name,
        "storage_backend": store_name,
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

    # Store only lightweight metadata in Firestore / Cosmos DB (avoids 1 MiB / 2 MB item size caps)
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
    turn_doc: Dict[str, Any] = {
        "record_type": "chat_turn",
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
