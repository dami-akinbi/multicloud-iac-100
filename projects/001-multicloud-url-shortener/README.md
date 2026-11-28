# Project 001: Multi-Cloud Serverless URL Shortener & Edge Analytics

A scale-to-zero, Bitly-style URL shortener and real-time click telemetry service written in **Python (FastAPI)** and deployed symmetrically across **Google Cloud Platform** and **Microsoft Azure** via **Terraform** and **keyless OIDC GitHub Actions**.

---

## Architecture Diagram

```mermaid
flowchart LR
    Client["Client / Browser / Recruiter"]

    subgraph GCP["Google Cloud Platform (damis-project-01 / us-central1)"]
        CR["Cloud Run v2<br/>(0–3 Instances, Scale-to-Zero)"]
        FS["Cloud Firestore<br/>(Native Mode: db-url-shortener-001)"]
        BQ["BigQuery<br/>(url_analytics_001.click_events)"]
        AR["Artifact Registry<br/>(Built via gcloud builds submit)"]
        CR <--> FS
        CR --> BQ
        AR -.-> CR
    end

    subgraph Azure["Microsoft Azure (eastus / rg-url-shortener-001)"]
        ACA["Azure Container Apps<br/>(Consumption: 0–3 Replicas)"]
        CDB["Azure Cosmos DB<br/>(Serverless NoSQL: shortenerdb)"]
        LAW["Log Analytics Workspace<br/>(Structured JSON Edge Telemetry)"]
        ACR["Azure Container Registry<br/>(Built via az acr build)"]
        ACA <--> CDB
        ACA --> LAW
        ACR -.-> ACA
    end

    Client -->|HTTPS| CR
    Client -->|HTTPS| ACA
```

---

## GCP vs. Azure Architectural Parity

| Capability | GCP Implementation | Azure Implementation | FinOps Idle Cost |
| :--- | :--- | :--- | :--- |
| **Serverless Compute** | Cloud Run v2 (`min_instance_count = 0`) | Container Apps Consumption (`min_replicas = 0`) | `$0.00` |
| **NoSQL Link Store** | Cloud Firestore Native (`db-url-shortener-001`) | Azure Cosmos DB (`EnableServerless`) | `$0.00` |
| **Edge Click Analytics** | BigQuery (`click_events`) + Cloud Logging | Log Analytics Workspace (`PerGB2018`) | `$0.00` |
| **Remote Container Build** | `gcloud builds submit` -> Artifact Registry | `az acr build` -> Azure Container Registry | Pay-per-build second |
| **Zero-Trust Identity** | Dedicated GCP Service Account (`sa-url-shortener-001`) | User-Assigned Managed Identity (`id-urlshortener001`) | `$0.00` |

---

## High-Yield Walkthrough Speech (Technical & Non-Technical Leads)

> *"What you're looking at is Project 001 from my `multicloud-iac-100` engineering portfolio — a production-grade URL shortener and real-time click analytics platform built in Python (FastAPI) and deployed identically across both Google Cloud Platform and Microsoft Azure from a single codebase.*
>
> *From a business and FinOps perspective, this solves two problems: vendor neutrality and zero idle waste. Instead of paying for always-on virtual machines, both clouds run on scale-to-zero serverless compute and pay-per-request NoSQL databases. When nobody is clicking links, my cloud bill drops to literally `$0.00` — yet within milliseconds of a click, the service wakes up, redirects the user globally, and captures device, referrer, IP, and edge-region analytics.*
>
> *Let me show you live across both clouds. Here on GCP Cloud Run, I open `/ui`, shorten my LinkedIn URL into a custom slug, click it to trigger an HTTP 302 redirect, and refresh click stats — you can see the click persisted in Cloud Firestore and verified in BigQuery. Right beside it on Azure Container Apps, the exact same container image writes to Azure Cosmos DB Serverless and streams structured telemetry into Azure Log Analytics.*
>
> *Under the hood, everything is 100% automated via Terraform and GitHub Actions with zero stored passwords or API keys. CI/CD authenticates using keyless OpenID Connect — Workload Identity Federation on GCP and Entra ID Federated Credentials on Azure — builds container images remotely via `gcloud builds submit` and `az acr build` with no local Docker daemon, and includes a one-click FinOps teardown pipeline so every environment is reproducible on demand."*

---

## Live Spin-Up Runbook

### 1. Spin Up Live on GitHub Actions
1. Open **[Actions -> Deploy Project Live (GCP & Azure)](https://github.com/dami-akinbi/multicloud-iac-100/actions/workflows/deploy.yml)**.
2. Click **Run workflow** with `project_name: 001-multicloud-url-shortener`, `cloud_target: both`, and `run_smoke_test: true`.
3. Open the completed workflow run **Summary** and click the **Minimalist Web UI (`.../ui`)** links for both GCP Cloud Run and Azure Container Apps.

### 2. Interactive Browser Demo (`<SERVICE_URL>/ui`)
1. Open `<SERVICE_URL>/ui` on GCP and `<SERVICE_URL>/ui` on Azure side by side.
2. Paste any URL (e.g., `https://www.linkedin.com/in/damilolaakinbi/`), enter a custom alias, and click **Shorten URL**.
3. Click the generated green short link to verify the live `HTTP 302` redirect, then click **Refresh Click Stats** to inspect the persisted click count and JSON telemetry.

### 3. FinOps Teardown (Zero Lingering Cost)
1. Open **[Actions -> Teardown Project Infrastructure (FinOps)](https://github.com/dami-akinbi/multicloud-iac-100/actions/workflows/teardown.yml)**.
2. Click **Run workflow** with `project_name: 001-multicloud-url-shortener`, `cloud_target: both`, and `run_smoke_test: true`.
