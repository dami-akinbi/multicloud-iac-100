# Project 009: Cloud Posture & IAM Drift Auditor (PostureWatch)

A least-privilege, read-only multicloud posture scanner, IAM drift detector, and immutable audit evidence platform deployed symmetrically across **Google Cloud Platform** and **Microsoft Azure** via **Terraform** and **keyless OIDC GitHub Actions**.

## Business Problem & Outcome

Cloud environments silently accumulate security drift—public storage exposure, broad primitive IAM bindings, disabled TLS floors, and permissive ingress—while traditional scanners often demand dangerous over-privileged credentials. **PostureWatch** defaults strictly to Project `009` read-only metadata inspection (zero object-content read access), surfaces HTTP 403 denials honestly when testing wider scopes (`enable_wide_scan = false`), locks clean posture baselines for drift detection, and archives immutable JSON scan evidence to private object storage.

## Live Dual-Cloud Preview

Side-by-side live deployments verified prior to FinOps teardown (**GCP** and **Azure** shown across Light and Dark themes):

![Project 009 PostureWatch live dual-cloud parity](docs/screenshots/overview-parity.png)

<details>
<summary>Additional views (Scan Trend, Findings Inspector, Drift Log)</summary>

![Scan Trend view](docs/screenshots/scan-trend.png)
![Findings tab](docs/screenshots/findings-tab.png)

</details>

## Architecture Diagram

```mermaid
flowchart LR
  subgraph GCP["GCP (damis-project-01 / us-central1)"]
    CS[Cloud Scheduler] --> WF[Cloud Workflows] --> CR[Cloud Run v2: PostureWatch]
    CR --> FS[(Firestore Native)]
    CR --> GCS[(GCS Evidence Bucket)]
  end
  subgraph AZ["Azure (eastus)"]
    LA[Logic App Recurrence] --> CA[Container App: PostureWatch]
    CA --> COS[(Cosmos DB Serverless)]
    CA --> BLOB[(Blob Evidence Container)]
  end
```

## GCP & Azure Architectural Parity

| Layer | GCP | Azure |
| :--- | :--- | :--- |
| Serverless Runtime | Cloud Run v2 (`min=0`) | Container Apps (`min=0`) |
| Audit Ledger | Firestore Native | Cosmos DB Serverless |
| Evidence Vault | Private GCS Bucket | Private Blob Container (`TLS 1.2`, no public access) |
| Least-Privilege Scan | Custom metadata-only roles (no object read) | `Reader` scoped to RG (optional `enable_wide_scan`) |
| Daily Scheduler | Cloud Scheduler → Cloud Workflows | Logic App Recurrence → HTTP Action |
| Identity | Service Account + ADC | User-Assigned Managed Identity |

## High-Yield Walkthrough Speech

- **Non-Technical Leads:** PostureWatch audits cloud security continuously without holding keys that can read customer files or modify live systems. It snapshots a known-good baseline, flags risky drift immediately, and stores tamper-evident JSON reports on both GCP and Azure.
- **Technical Leads:** By default (`enable_wide_scan = false`), GCP binds custom metadata-only IAM roles (`storage.buckets.get`, `storage.buckets.getIamPolicy`, `run.services.get`) with randomized `role_id` suffixes to avoid 37-day soft-delete collisions on FinOps redeploys, while Azure scopes `Reader` strictly to `rg-posture-watch-009`. Switching the UI to `wide` scope proves least-privilege enforcement with clean `LEAST_PRIVILEGE_BLOCKED` reporting, while fixture drift modes keep CI and live demos deterministic.

## Live Spin-Up & Interactive Browser Demo Runbook

1. Run `.github/workflows/deploy.yml` with `project_name`: `009-cloud-posture-iam-drift-auditor`, `cloud_target`: `both`, `run_smoke_test`: `true`.
2. Open `/ui` on GCP and Azure (one Light, one Dark).
3. Click **Scan Live (009 Scope)**, then **Lock Baseline**, then **Test Wide Scan** (verifies HTTP 403 block), then run **Multi-Drift** fixture to capture primary and secondary screenshots in `docs/screenshots/`.
4. Run `.github/workflows/teardown.yml` for `009-cloud-posture-iam-drift-auditor` (`cloud_target`: `both`).