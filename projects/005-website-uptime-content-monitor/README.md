# Project 005: Website Uptime, Latency & Content Integrity Monitor

A synthetic multicloud website availability, response-latency SLA, and content-integrity monitoring platform that detects **HTTP outages (`5xx`)**, **latency SLA breaches**, and **silent website defacement** (missing required keywords or altered SHA-256 content fingerprints even when HTTP returns `200 OK`), dispatching automated incident alerts across **Google Cloud Platform** and **Microsoft Azure** via **Terraform** and **keyless OIDC GitHub Actions**.

---

## Business Problem & Outcome

Customer-facing e-commerce portals and corporate websites often suffer silent partial failures — such as broken deployments, injected defacement banners, or degraded API latency — that simple ping checks miss because the web server still returns `HTTP 200 OK`. By the time customers report the issue, revenue and brand trust have already been lost. This platform runs continuous synthetic HTTP probes verifying status codes, response latency SLAs, and keyword/SHA-256 content integrity, triggering immediate incident alerts before outages impact customers.

---

## Architecture Diagram

```mermaid
flowchart LR
    Target["Monitored Web Endpoints<br/>(/demo/target & External HTTPS URLs)"]

    subgraph GCP["Google Cloud Platform (damis-project-01 / us-central1)"]
        CR["Cloud Run v2<br/>(uptime-monitor-005, 0–3 Instances)"]
        FS["Cloud Firestore Native<br/>(db-uptime-005: SLA & Incident Ledger)"]
        WF["Cloud Workflows<br/>(wf-uptime-sweep-005)"]
        MON["Cloud Monitoring Alert Policy<br/>(5xx Error Guardrail)"]
        CR -->|Synthetic HTTP Probe| Target
        CR --> FS
        WF -->|Scheduled Sweep| CR
        CR --> MON
    end

    subgraph Azure["Microsoft Azure (eastus / rg-uptime-monitor-005)"]
        ACA["Azure Container Apps<br/>(ca-uptime005, 0–3 Replicas)"]
        CDB["Azure Cosmos DB Serverless<br/>(uptimedb / probe_results)"]
        LA["Azure Logic Apps<br/>(logic-uptime-alert-005)"]
        AG["Azure Monitor Action Group<br/>(ag-uptime-005)"]
        ACA -->|Synthetic HTTP Probe| Target
        ACA --> CDB
        ACA -->|Incident Webhook| LA
        AG --> LA
    end
```

---

## GCP vs. Azure Architectural Parity

| Capability | GCP Implementation | Azure Implementation | FinOps Idle Cost |
| :--- | :--- | :--- | :--- |
| **Synthetic Probe Engine & Live Audit UI** | Cloud Run v2 (`min_instance_count = 0`) | Container Apps Consumption (`min_replicas = 0`) | `$0.00` |
| **SLA, Fingerprint & Incident Ledger** | Cloud Firestore Native (`db-uptime-005`) | Azure Cosmos DB (`EnableServerless`) | `$0.00` |
| **Automated Sweep & Alert Dispatch** | Cloud Workflows (`wf-uptime-sweep-005`) | Azure Logic Apps (`logic-uptime-alert-005`) | `$0.00` |
| **Platform Alerting Integration** | Cloud Monitoring Alert Policy (`5xx`) | Azure Monitor Action Group (`ag-uptime-005`) | `$0.00` |
| **Zero-Trust Runtime Identity** | Dedicated Service Account (`sa-uptime-005`) | User-Assigned Managed Identity (`id-uptime005`) | `$0.00` |

---

## High-Yield Walkthrough Speech (Technical & Non-Technical Leads)

> *"This is Project 005 from my `multicloud-iac-100` portfolio — a Website Uptime, Latency, and Content-Integrity Monitor deployed symmetrically across Google Cloud Platform and Microsoft Azure.*
>
> *Traditional uptime pings only check whether a server returns HTTP 200, which misses silent website defacement, broken checkout pages, and slow response times that quietly cost businesses revenue. To solve that, I built a synthetic monitoring engine that inspects three signals on every probe: HTTP status availability, round-trip latency against per-endpoint SLA thresholds, and cryptographic SHA-256 content fingerprints plus required keyword verification.*
>
> *Let me show you live on `/ui` across both clouds. Right now our Storefront Checkout Portal is passing all checks, and our CI smoke test already caught and logged a silent content defacement incident. Watch what happens when I inject a latency spike or a 503 service outage on the live target and run a sweep — the monitor immediately flags the SLA breach, updates the real-time availability percentage, and dispatches an incident alert webhook to Azure Logic Apps and Cloud Workflows.*
>
> *Everything scales to zero at $0.00 idle cost, authenticates passwordlessly via OIDC and Managed Identities, and spins up or tears down on demand via Terraform and GitHub Actions."*

---

## Live Spin-Up & Interactive Browser Demo Runbook

### 1. Spin Up Live on GitHub Actions
1. Open **[Actions -> Deploy Project Live (GCP & Azure)](https://github.com/dami-akinbi/multicloud-iac-100/actions/workflows/deploy.yml)**.
2. Click **Run workflow** with `project_name: 005-website-uptime-content-monitor`, `cloud_target: both`, and `run_smoke_test: true`.
3. Open the completed workflow run **Summary** and click the **Minimalist Web UI (`.../ui`)** links for both GCP Cloud Run and Azure Container Apps.

### 2. Interactive Browser Demo (`<SERVICE_URL>/ui`)
1. **Inspect Pre-Loaded SLA & Defacement Alert:** Notice the CI smoke test already registered `Storefront Checkout Portal`, detected a simulated `DEFACEMENT_DETECTED` incident (where HTTP returned `200 OK` without the expected keyword), and restored the target to `HEALTHY`.
2. **Inject Live Faults on `/demo/target`:**
   * Click **2. Inject Latency Spike (>400ms)** -> triggers a `WARNING` `LATENCY_SLA_BREACH` incident.
   * Click **3. Inject Silent Content Defacement** -> triggers a `CRITICAL` `DEFACEMENT_DETECTED` incident.
   * Click **4. Inject 503 Service Outage** -> triggers a `CRITICAL` `DOWN` incident.
   * Click **1. Restore Healthy Target (200 OK)** -> confirms self-healing recovery on the next sweep.

### 3. FinOps Teardown (Zero Lingering Cost)
1. Open **[Actions -> Teardown Project Infrastructure (FinOps)](https://github.com/dami-akinbi/multicloud-iac-100/actions/workflows/teardown.yml)**.
2. Click **Run workflow** with `project_name: 005-website-uptime-content-monitor`, `cloud_target: both`, and `run_smoke_test: true`.
