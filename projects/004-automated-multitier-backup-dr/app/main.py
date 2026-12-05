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

MINIMAL_UI_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Automated Multi-Tier Backup &amp; Disaster Recovery</title>
  <style>
    :root {
      --bg: #0f172a;
      --card: #1e293b;
      --border: #334155;
      --text: #f8fafc;
      --muted: #94a3b8;
      --accent: #38bdf8;
      --accent-hover: #0ea5e9;
    }
    * { box-sizing: border-box; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
    body { margin: 0; background: var(--bg); color: var(--text); display: flex; justify-content: center; padding: 2rem 1rem; }
    .container { width: 100%; max-width: 920px; }
    .card { background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 1.6rem; box-shadow: 0 12px 30px rgba(0,0,0,0.35); margin-bottom: 1.25rem; }
    .badge { display: inline-block; font-size: 0.78rem; font-weight: 600; padding: 0.3rem 0.7rem; border-radius: 999px; background: rgba(56,189,248,0.15); color: var(--accent); border: 1px solid rgba(56,189,248,0.35); margin-bottom: 0.85rem; }
    h1 { margin: 0 0 0.35rem; font-size: 1.45rem; }
    h2 { margin: 0 0 0.75rem; font-size: 1.05rem; }
    p.sub { margin: 0 0 1.25rem; color: var(--muted); font-size: 0.92rem; line-height: 1.45; }
    .kpi-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 0.85rem; margin-bottom: 1.25rem; }
    @media (max-width: 720px) { .kpi-grid { grid-template-columns: repeat(2, 1fr); } }
    .kpi { background: #0f172a; border: 1px solid var(--border); border-radius: 10px; padding: 0.95rem; }
    .kpi-label { font-size: 0.75rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }
    .kpi-val { font-size: 1.3rem; font-weight: 700; margin-top: 0.25rem; }
    .form-grid { display: grid; grid-template-columns: 1.2fr 1.4fr 1fr; gap: 0.85rem; }
    @media (max-width: 700px) { .form-grid { grid-template-columns: 1fr; } }
    label { display: block; font-size: 0.82rem; font-weight: 600; margin-bottom: 0.3rem; color: #cbd5e1; }
    select, input, textarea { width: 100%; padding: 0.65rem 0.8rem; border-radius: 8px; border: 1px solid var(--border); background: #0f172a; color: var(--text); font-size: 0.9rem; margin-bottom: 0.9rem; }
    textarea { min-height: 68px; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.83rem; }
    .btn-row { display: flex; gap: 0.7rem; flex-wrap: wrap; }
    button { cursor: pointer; border: none; border-radius: 8px; padding: 0.68rem 1rem; font-weight: 600; font-size: 0.86rem; transition: 0.15s ease; }
    .btn-primary { background: var(--accent); color: #0f172a; }
    .btn-primary:hover { background: var(--accent-hover); }
    .btn-warn { background: rgba(239,68,68,0.18); color: #fca5a5; border: 1px solid rgba(239,68,68,0.45); }
    .btn-warn:hover { background: rgba(239,68,68,0.3); }
    .btn-secondary { background: #334155; color: var(--text); }
    .btn-secondary:hover { background: #475569; }
    .btn-restore { background: rgba(34,197,94,0.2); color: #86efac; border: 1px solid rgba(34,197,94,0.45); padding: 0.42rem 0.75rem; font-size: 0.8rem; }
    .btn-restore:hover { background: rgba(34,197,94,0.32); }
    .file-item { background: #0f172a; border: 1px solid var(--border); border-radius: 10px; padding: 0.95rem; margin-bottom: 0.75rem; }
    .file-head { display: flex; justify-content: space-between; align-items: center; gap: 0.5rem; flex-wrap: wrap; margin-bottom: 0.45rem; }
    .pill { font-size: 0.72rem; font-weight: 700; padding: 0.2rem 0.55rem; border-radius: 999px; text-transform: uppercase; margin-left: 0.35rem; }
    .pill-hot { background: rgba(56,189,248,0.18); color: #7dd3fc; }
    .pill-cool { background: rgba(245,158,11,0.18); color: #fcd34d; }
    .pill-archive { background: rgba(168,85,247,0.2); color: #d8b4fe; }
    .pill-ok { background: rgba(34,197,94,0.18); color: #86efac; }
    .pill-corrupt { background: rgba(239,68,68,0.22); color: #fca5a5; }
    .banner { margin-top: 0.9rem; padding: 0.75rem 1rem; border-radius: 8px; background: #0f172a; border: 1px solid var(--border); font-size: 0.86rem; display: none; }
    pre { background: #020617; padding: 0.7rem; border-radius: 8px; overflow-x: auto; font-size: 0.76rem; color: #cbd5e1; margin: 0.5rem 0 0; }
    .footer { display: flex; justify-content: space-between; font-size: 0.8rem; color: var(--muted); flex-wrap: wrap; gap: 0.5rem; margin-top: 1rem; }
    .footer a { color: var(--accent); text-decoration: none; }
  </style>
</head>
<body>
  <div class="container">
    <div class="card">
      <div class="badge" id="cloud-badge">Detecting geo-redundant backup vault...</div>
      <h1>Automated Multi-Tier Backup &amp; Disaster Recovery</h1>
      <p class="sub">Eliminates manual external-drive backups with <strong>geo-redundant storage (GRS / Multi-Region)</strong>, <strong>object versioning</strong> against ransomware overwrites, automated <strong>Hot &rarr; Cool (30d) &rarr; Archive (90d)</strong> lifecycle tiering, and daily morning confirmation reports.</p>

      <div class="kpi-grid">
        <div class="kpi">
          <div class="kpi-label">Protected Files</div>
          <div class="kpi-val" id="kpi-files">0</div>
        </div>
        <div class="kpi">
          <div class="kpi-label">Version Snapshots</div>
          <div class="kpi-val" id="kpi-versions">0</div>
        </div>
        <div class="kpi">
          <div class="kpi-label">Geo-Redundancy</div>
          <div class="kpi-val" style="color:#22c55e" id="kpi-geo">GRS / Multi-Region</div>
        </div>
        <div class="kpi">
          <div class="kpi-label">Lifecycle Tiers</div>
          <div class="kpi-val" id="kpi-tiers">0H / 0C / 0A</div>
        </div>
      </div>

      <div class="form-grid">
        <div>
          <label for="container">Storage Container / Vault</label>
          <select id="container">
            <option value="documents">documents (Contracts &amp; Records)</option>
            <option value="database-dumps">database-dumps (Nightly DB Snapshots)</option>
            <option value="app-assets">app-assets (Configs &amp; Media)</option>
          </select>
        </div>
        <div>
          <label for="file-name">Backup File Name</label>
          <input id="file-name" type="text" value="customer-ledger-2026-12.sql" />
        </div>
        <div>
          <label for="age-days">Retention Age (Lifecycle Policy)</label>
          <select id="age-days">
            <option value="0">0 days &rarr; Hot / Standard Tier</option>
            <option value="45">45 days &rarr; Cool / Nearline (&ge;30d)</option>
            <option value="120">120 days &rarr; Archive Tier (&ge;90d)</option>
          </select>
        </div>
      </div>

      <label for="payload-content">File Content / Snapshot Payload</label>
      <textarea id="payload-content">-- Verified production ledger snapshot | checksum=OK | rows=48,920</textarea>

      <div class="btn-row">
        <button type="button" class="btn-primary" id="upload-btn">Backup File Now</button>
        <button type="button" class="btn-warn" id="ransomware-btn">Simulate Ransomware Overwrite</button>
        <button type="button" class="btn-secondary" id="digest-btn">Trigger Morning Verification Digest</button>
        <button type="button" class="btn-secondary" id="reset-btn">Reset Demo Vault</button>
      </div>

      <div class="banner" id="banner"></div>
    </div>

    <div class="card">
      <h2>Protected Multi-Tier Vault &amp; Object Version History</h2>
      <div id="files-feed"><p class="sub" style="margin:0">Loading protected backup objects...</p></div>
    </div>

    <div class="card">
      <h2>Morning Administrator Execution Confirmation Report</h2>
      <div id="digest-box"><p class="sub" style="margin:0">Click <strong>Trigger Morning Verification Digest</strong> to generate the daily backup confirmation report.</p></div>
      <div class="footer">
        <span>Project 004 &bull; <code>multicloud-iac-100</code></span>
        <span><a href="/docs" target="_blank">Swagger API Docs</a> &bull; <a href="/health" target="_blank">Health JSON</a></span>
      </div>
    </div>
  </div>

  <script>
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

    async function loadHealth() {
      try {
        var res = await fetch("/health");
        var data = await res.json();
        document.getElementById("cloud-badge").textContent =
          data.cloud.toUpperCase() + " \u2022 " + data.storage_backend + " + " + data.automation_backend;
        document.getElementById("kpi-geo").textContent = data.replication_mode;
      } catch (err) {
        document.getElementById("cloud-badge").textContent = "Multi-Tier Backup & DR Engine";
      }
    }

    async function loadVault() {
      try {
        var res = await fetch("/vault");
        if (!res.ok) {
          throw new Error("Vault request failed (" + res.status + ")");
        }
        var data = await res.json();

        document.getElementById("kpi-files").textContent = data.total_files;
        document.getElementById("kpi-versions").textContent = data.total_versions;
        var t = data.by_tier || { Hot: 0, Cool: 0, Archive: 0 };
        document.getElementById("kpi-tiers").textContent = (t.Hot || 0) + "H / " + (t.Cool || 0) + "C / " + (t.Archive || 0) + "A";

        var feed = document.getElementById("files-feed");
        if (!data.files || data.files.length === 0) {
          feed.innerHTML = '<p class="sub" style="margin:0">Vault is empty. Click <strong>Backup File Now</strong> above to protect a file.</p>';
        } else {
          var html = "";
          for (var i = 0; i < data.files.length; i++) {
            var f = data.files[i];
            var tierClass = f.storage_tier === "Archive" ? "pill-archive" : (f.storage_tier === "Cool" ? "pill-cool" : "pill-hot");
            var statusClass = f.status === "OVERWRITTEN_ALERT" ? "pill-corrupt" : "pill-ok";
            var restoreBtn = f.version_count > 1
              ? '<button type="button" class="btn-restore" data-file-id="' + escapeHtml(f.file_id) + '">Restore Previous Version (v' + (f.version_count - 1) + ')</button>'
              : "";
            html += '<div class="file-item">' +
              '<div class="file-head">' +
                '<div>' +
                  '<strong>' + escapeHtml(f.container + "/" + f.file_name) + '</strong>' +
                  '<span class="pill ' + tierClass + '">' + escapeHtml(f.storage_tier + " (" + f.age_days + "d)") + '</span>' +
                  '<span class="pill ' + statusClass + '">' + escapeHtml(f.status) + '</span>' +
                  '<span class="pill pill-hot">Versions: ' + f.version_count + '</span>' +
                '</div>' +
                restoreBtn +
              '</div>' +
              '<div class="sub" style="margin:0; font-size:0.82rem;">' +
                'Active Version: <code>v' + f.version_count + '</code> &bull; Cloud Version ID: <code>' + escapeHtml(f.active_cloud_version_id) + '</code> &bull; SHA-256: <code>' + escapeHtml(String(f.active_sha256).slice(0, 16)) + '...</code>' +
              '</div>' +
              '<pre>' + escapeHtml(f.active_preview) + '</pre>' +
            '</div>';
          }
          feed.innerHTML = html;
          var restoreButtons = feed.querySelectorAll(".btn-restore");
          for (var j = 0; j < restoreButtons.length; j++) {
            restoreButtons[j].addEventListener("click", function () {
              restoreFile(this.getAttribute("data-file-id"));
            });
          }
        }

        if (data.latest_digest) {
          document.getElementById("digest-box").innerHTML =
            '<div style="margin-bottom:0.5rem; color:#86efac; font-weight:600;">' + escapeHtml(data.latest_digest.headline) + '</div>' +
            '<pre>' + escapeHtml(JSON.stringify(data.latest_digest, null, 2)) + '</pre>';
        } else {
          document.getElementById("digest-box").innerHTML =
            '<p class="sub" style="margin:0">Click <strong>Trigger Morning Verification Digest</strong> to generate the daily backup confirmation report.</p>';
        }
      } catch (err) {
        showBanner("Failed to load vault: " + err.message, "#ef4444");
      }
    }

    async function restoreFile(fileId) {
      try {
        showBanner("Restoring clean snapshot from object versioning...", "#38bdf8");
        var res = await fetch("/backups/" + encodeURIComponent(fileId) + "/restore", { method: "POST" });
        var data = await res.json();
        if (!res.ok) {
          throw new Error(data.detail || "Restore failed");
        }
        showBanner("Recovered '" + data.file.container + "/" + data.file.file_name + "' -> Status: " + data.file.status + " (v" + data.file.version_count + ").", "#22c55e");
        await loadVault();
      } catch (err) {
        showBanner("Restore error: " + err.message, "#ef4444");
      }
    }

    document.getElementById("upload-btn").addEventListener("click", async function () {
      try {
        showBanner("Uploading encrypted backup object to geo-redundant storage...", "#38bdf8");
        var res = await fetch("/backups/upload", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            container: document.getElementById("container").value,
            file_name: document.getElementById("file-name").value,
            content: document.getElementById("payload-content").value,
            age_days: parseInt(document.getElementById("age-days").value, 10),
            simulate_ransomware: false
          })
        });
        var data = await res.json();
        if (!res.ok) {
          throw new Error(data.detail || "Backup upload failed");
        }
        showBanner("Protected '" + data.file.container + "/" + data.file.file_name + "' in " + data.file.storage_tier + " tier (v" + data.file.version_count + ").", "#22c55e");
        await loadVault();
      } catch (err) {
        showBanner("Upload error: " + err.message, "#ef4444");
      }
    });

    document.getElementById("ransomware-btn").addEventListener("click", async function () {
      try {
        showBanner("Simulating ransomware overwrite...", "#f59e0b");
        var res = await fetch("/backups/upload", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            container: document.getElementById("container").value,
            file_name: document.getElementById("file-name").value,
            content: "ENCRYPTED_BY_RANSOMWARE_LOCKBIT_SIMULATION_0x99FA",
            age_days: 0,
            simulate_ransomware: true
          })
        });
        var data = await res.json();
        if (!res.ok) {
          throw new Error(data.detail || "Ransomware simulation failed");
        }
        showBanner("RANSOMWARE OVERWRITE DETECTED on '" + data.file.file_name + "' (v" + data.file.version_count + ")! Click Restore Previous Version below.", "#ef4444");
        await loadVault();
      } catch (err) {
        showBanner("Simulation error: " + err.message, "#ef4444");
      }
    });

    document.getElementById("digest-btn").addEventListener("click", async function () {
      try {
        showBanner("Generating morning verification digest...", "#38bdf8");
        var res = await fetch("/reports/daily-digest", { method: "POST" });
        var data = await res.json();
        if (!res.ok) {
          throw new Error(data.detail || "Digest generation failed");
        }
        showBanner("Morning Verification Digest dispatched: " + data.headline, "#38bdf8");
        await loadVault();
      } catch (err) {
        showBanner("Digest error: " + err.message, "#ef4444");
      }
    });

    document.getElementById("reset-btn").addEventListener("click", async function () {
      try {
        showBanner("Clearing demo vault...", "#94a3b8");
        var res = await fetch("/demo/reset", { method: "POST" });
        if (!res.ok) {
          throw new Error("Reset failed");
        }
        showBanner("Demo backup vault cleared.", "#94a3b8");
        await loadVault();
      } catch (err) {
        showBanner("Reset error: " + err.message, "#ef4444");
      }
    });

    loadHealth();
    loadVault();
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
