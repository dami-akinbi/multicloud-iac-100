# Project 004: Automated Multi-Tier Backup & Disaster Recovery System

An automated, geo-replicated data protection and disaster recovery platform featuring multi-container object isolation (`documents`, `database-dumps`, `app-assets`), **object versioning** against accidental deletion or ransomware overwrites, automated **Hot → Cool (30d) → Archive (90d)** lifecycle tiering, and daily morning administrator execution confirmations — built in **Python (FastAPI)** and deployed symmetrically across **Google Cloud Platform** and **Microsoft Azure** via **Terraform** and **keyless OIDC GitHub Actions**.

---

## Business Problem & Outcome

Small and mid-sized businesses frequently rely on manual file copies to external hard drives, leaving critical documents, database dumps, and application assets vulnerable to total data loss during employee absence, hardware failure, or ransomware attacks. This platform eliminates manual backup steps and human error by delivering an automated, geo-redundant backup pipeline with immutable version snapshots, automatic cost-optimizing storage tier transitions, and proactive morning confirmation reports.

---

## Architecture Diagram

```mermaid
flowchart LR
    Workload["Business Workloads & Operator UI<br/>(documents, database-dumps, app-assets)"]

    subgraph GCP["Google Cloud Platform (damis-project-01 / us-central1)"]
        CR["Cloud Run v2<br/>(backup-dr-004, 0–3 Instances)"]
        GCS["Cloud Storage Multi-Region (US)<br/>(Object Versioning + 30d Nearline / 90d Archive)"]
        FS["Cloud Firestore Native<br/>(db-backup-004: Version & Digest Ledger)"]
        WF["Cloud Workflows<br/>(wf-backup-digest-004)"]
        Workload -->|POST /backups/upload| CR
        CR --> GCS
        CR --> FS
        WF -->|Morning Verification Digest| CR
    end

    subgraph Azure["Microsoft Azure (eastus / rg-backup-dr-004)"]
        ACA["Azure Container Apps<br/>(ca-backup004, 0–3 Replicas)"]
        BLOB["Azure Blob Storage (GRS)<br/>(Blob Versioning + 30d Cool / 90d Archive)"]
        CDB["Azure Cosmos DB Serverless<br/>(backupdb / backup_items)"]
        LA["Azure Logic Apps<br/>(logic-backup-digest-004)"]
        Workload -->|POST /backups/upload| ACA
        ACA -->|Managed Identity RBAC| BLOB
        ACA --> CDB
        ACA -->|Morning Digest Webhook| LA
    end
```

---

## GCP vs. Azure Architectural Parity

| Capability | GCP Implementation | Azure Implementation | FinOps Idle Cost |
| :--- | :--- | :--- | :--- |
| **Geo-Redundant Storage** | Cloud Storage (`US` Multi-Region) | Azure Blob Storage (`GRS` Geo-Redundant) | `$0.00` |
| **Ransomware & Overwrite Protection** | Object Versioning + 7-Day Soft Delete | Blob Versioning + 7-Day Soft Delete | `$0.00` |
| **Automated Lifecycle Tiering** | `Standard` → `Nearline` (`30d`) → `Archive` (`90d`) | `Hot` → `Cool` (`30d`) → `Archive` (`90d`) | `$0.00` |
| **Serverless Backup Orchestrator & UI** | Cloud Run v2 (`min_instance_count = 0`) | Container Apps Consumption (`min_replicas = 0`) | `$0.00` |
| **Version & Digest Metadata Store** | Cloud Firestore Native (`db-backup-004`) | Azure Cosmos DB (`EnableServerless`) | `$0.00` |
| **Morning Verification Automation** | Cloud Workflows (`wf-backup-digest-004`) | Azure Logic Apps (`logic-backup-digest-004`) | `$0.00` |
| **Zero-Trust Identity** | Dedicated Service Account (`sa-backup-004`) | User-Assigned Managed Identity (`id-backup004`) | `$0.00` |

---

## High-Yield Walkthrough Speech (Technical & Non-Technical Leads)

> *"This is Project 004 from my `multicloud-iac-100` portfolio — an Automated Multi-Tier Backup and Disaster Recovery System deployed symmetrically across Google Cloud Platform and Microsoft Azure.*
>
> *Many growing businesses still rely on manual file backups to external hard drives, leaving them exposed to total data loss during staff absences, hardware failure, or ransomware encryption. To eliminate that risk, I built an automated, geo-replicated data protection architecture featuring versioning, automated lifecycle tiering (Hot to Cool to Archive), and proactive daily execution reporting.*
>
> *Let me show you live on `/ui` across both clouds. Incoming backups are segregated into dedicated containers for `documents`, `database-dumps`, and `app-assets`, written to Geo-Redundant Storage on Azure and Multi-Region Cloud Storage on GCP using passwordless Managed Identities and Service Accounts. When I trigger a simulated ransomware overwrite, object versioning preserves the clean historical snapshot so an operator can roll back in one click. Meanwhile, lifecycle management policies automatically transition files older than 30 days to Cool/Nearline storage and files older than 90 days to Archive storage, and a morning automation workflow dispatches a daily confirmation digest summarizing protected files across every tier.*
>
> *Like every stack in this repository, it scales to zero at $0.00 idle cost and provisions or tears down cleanly on demand via Terraform and GitHub Actions."*

---

## Live Spin-Up & Interactive Browser Demo Runbook

### 1. Spin Up Live on GitHub Actions
1. Open **[Actions -> Deploy Project Live (GCP & Azure)](https://github.com/dami-akinbi/multicloud-iac-100/actions/workflows/deploy.yml)**.
2. Click **Run workflow** with `project_name: 004-automated-multitier-backup-dr`, `cloud_target: both`, and `run_smoke_test: true`.
3. Open the completed workflow run **Summary** and click the **Minimalist Web UI (`.../ui`)** links for both GCP Cloud Run and Azure Container Apps.

### 2. Interactive Browser Demo (`<SERVICE_URL>/ui`)
1. **Inspect Pre-Loaded Vault & Morning Digest:** Notice the CI smoke test already protected 3 files across all three lifecycle tiers (`Hot`, `Cool` at 45d, and `Archive` at 120d), tested ransomware recovery on `database-dumps/orders-prod.sql`, and generated a Morning Verification Digest.
2. **Test Ransomware Overwrite & One-Click Point-in-Time Restore:** Click **Simulate Ransomware Overwrite** -> status flags `OVERWRITTEN_ALERT` while preserving prior clean versions; then click **Restore Previous Version** -> recovers clean data into a new `RESTORED_CLEAN` version.
3. **Trigger Morning Administrator Verification Digest:** Click **Trigger Morning Verification Digest** -> updates the daily summary report and dispatches the webhook payload to Azure Logic Apps.

### 3. FinOps Teardown (Zero Lingering Cost)
1. Open **[Actions -> Teardown Project Infrastructure (FinOps)](https://github.com/dami-akinbi/multicloud-iac-100/actions/workflows/teardown.yml)**.
2. Click **Run workflow** with `project_name: 004-automated-multitier-backup-dr`, `cloud_target: both`, and `run_smoke_test: true`.
