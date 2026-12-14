# Project 008: Multimodal Enterprise AI Assistant & Studio

A conversational LLM assistant, grounded enterprise document analyst (strictly `.txt`, `.csv`, `.xlsx`, `.pdf`), Nano Banana-style AI image generation studio, and live **Stats for Nerds** telemetry platform deployed symmetrically across **Google Cloud Platform** and **Microsoft Azure** via **Terraform** and **keyless OIDC GitHub Actions**.

---

## Business Problem & Outcome

Enterprise teams adopt generative AI across three primary daily workflows—**conversational technical Q&A**, **ad-hoc analysis of internal spreadsheets and PDF reports**, and **rapid visual asset creation**—yet often lack visibility into token consumption, latency bottlenecks, and per-request FinOps cost. This platform unifies multi-turn LLM reasoning, strict 4-format document ingestion (`.txt`, `.csv`, `.xlsx`, `.pdf`) backed by cloud object storage, studio image generation, and a real-time **Stats for Nerds** telemetry inspector (`prompt_tokens`, `context_tokens`, `completion_tokens`, `ttft_ms`, `total_latency_ms`, `tokens_per_sec`, and `estimated_cost_usd`).

---

## Architecture Diagram

```mermaid
flowchart LR
    User["Enterprise User<br/>(Web Studio UI & Multimodal API)"]

    subgraph GCP["Google Cloud Platform (damis-project-01 / us-central1)"]
        CR["Cloud Run v2<br/>(ai-assistant-008, 0–3 Instances)"]
        VAI["Vertex AI<br/>(Gemini + Imagen 3 / Studio Engine)"]
        FS["Cloud Firestore Native<br/>(db-ai-assistant-008)"]
        GCS["Cloud Storage Vault<br/>(gcs-ai-assets-008, 7d Lifecycle)"]
        CR --> VAI
        CR --> FS
        CR --> GCS
    end

    subgraph Azure["Microsoft Azure (eastus / rg-ai-assistant-008)"]
        ACA["Azure Container Apps<br/>(ca-aiassistant008, 0–3 Replicas)"]
        AAI["Azure AI Services<br/>(OpenAI + Image Studio Engine)"]
        CDB["Azure Cosmos DB Serverless<br/>(assistantdb / conversations)"]
        BLOB["Azure Blob Storage<br/>(staiassets008 / ai-assets)"]
        ACA --> AAI
        ACA --> CDB
        ACA --> BLOB
    end

    User --> CR
    User --> ACA
```

---

## GCP vs. Azure Architectural Parity

| Capability | GCP Implementation | Azure Implementation | FinOps Idle Cost |
| :--- | :--- | :--- | :--- |
| **Multimodal Runtime & Studio UI** | Cloud Run v2 (`min_instance_count = 0`) | Container Apps Consumption (`min_replicas = 0`) | `$0.00` |
| **LLM Reasoning & Image Studio** | Vertex AI (`Gemini` + `Imagen 3` + Grounded RAG) | Azure AI Services (`OpenAI` + Image Studio + Grounded RAG) | `$0.00` |
| **Session & Stats-for-Nerds Store** | Firestore Native (`db-ai-assistant-008`) | Azure Cosmos DB (`EnableServerless`) | `$0.00` |
| **Document & Image Object Vault** | Cloud Storage (`gcs-ai-assets-008`, 7d auto-delete) | Azure Blob Storage (`ai-assets` private container) | `$0.00` |
| **Zero-Trust Runtime Identity** | Dedicated Service Account (`sa-ai-assistant-008`) | User-Assigned Managed Identity (`id-aiassistant008`) | `$0.00` |

---

## High-Yield Walkthrough Speech (Technical & Non-Technical Leads)

> *"This is Project 008 from my `multicloud-iac-100` portfolio — a Multimodal Enterprise AI Assistant and Studio deployed identically across Google Cloud Platform and Microsoft Azure.*
>
> *Modern AI assistants need more than a single text box: enterprise users need to upload spreadsheets and PDFs for grounded answers, generate visual concepts on demand, and inspect exact token and latency telemetry for FinOps governance. I built this assistant with strict file validation for `.txt`, `.csv`, `.xlsx`, and `.pdf` documents persisted to Google Cloud Storage and Azure Blob Storage, multi-turn grounded Q&A, an integrated image generation studio, and a live 'Stats for Nerds' panel tracking input, context, and output tokens, time-to-first-token, throughput, and per-turn inference cost.*
>
> *Let me show you live on `/ui` across both clouds. Our automated CI smoke test has already verified format enforcement, indexed sample `.csv`, `.xlsx`, and `.pdf` files, answered a grounded spreadsheet query, compared multi-cloud OIDC identity patterns, and rendered a studio image—all while updating cumulative token and cost telemetry in Firestore and Cosmos DB.*
>
> *Everything scales to zero at $0.00 idle cost, authenticates passwordlessly via OIDC and Managed Identities with zero hardcoded secrets, and deploys or tears down cleanly via Terraform and GitHub Actions."*

---

## Live Spin-Up & Interactive Browser Demo Runbook

### 1. Spin Up Live on GitHub Actions
1. Open **[Actions -> Deploy Project Live (GCP & Azure)](https://github.com/dami-akinbi/multicloud-iac-100/actions/workflows/deploy.yml)**.
2. Click **Run workflow** with `project_name: 008-multimodal-enterprise-ai-assistant`, `cloud_target: both`, and `run_smoke_test: true`.
3. Open the completed workflow run **Summary** and click the **Minimalist Web UI (`.../ui`)** links for both GCP Cloud Run and Azure Container Apps.

### 2. Interactive Browser Demo (`<SERVICE_URL>/ui`)
1. **Inspect Live Stats for Nerds:** Review cumulative session tokens, TTFT, total latency, tokens/sec, and estimated inference cost in the top telemetry panel.
2. **Test Grounded File Q&A (`.txt`, `.csv`, `.xlsx`, `.pdf`):** Upload your own local file or click **Load Sample .CSV / .XLSX / .PDF**, then ask a question about the document.
3. **Test Image Generation Studio:** Switch to **Image Generation Studio (Nano Banana Mode)**, select a visual style and aspect ratio, and click **Generate Image**.

### 3. FinOps Teardown (Zero Lingering Cost)
1. Open **[Actions -> Teardown Project Infrastructure (FinOps)](https://github.com/dami-akinbi/multicloud-iac-100/actions/workflows/teardown.yml)**.
2. Click **Run workflow** with `project_name: 008-multimodal-enterprise-ai-assistant`, `cloud_target: both`, and `run_smoke_test: true`.
