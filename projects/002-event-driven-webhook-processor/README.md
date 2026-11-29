# Project 002: Event-Driven Webhook Processor & Dead-Letter Queue (DLQ)

An asynchronous, HMAC-SHA256 authenticated webhook ingestion engine with automatic retry backoff, Dead-Letter Queue (DLQ) fault isolation, and one-click operator replay — written in **Python (FastAPI)** and deployed identically across **Google Cloud Platform** and **Microsoft Azure** via **Terraform** and **keyless OIDC GitHub Actions**.

---

## Architecture Diagram

```mermaid
flowchart LR
    Webhook["External Partner / UI Simulator<br/>(HMAC-SHA256 Signed Payload)"]

    subgraph GCP["Google Cloud Platform (damis-project-01 / us-central1)"]
        CR["Cloud Run v2<br/>(0–3 Instances, Scale-to-Zero)"]
        PS["Cloud Pub/Sub<br/>(topic-webhooks-002)"]
        DLQ_G["Pub/Sub Dead-Letter Topic<br/>(max_delivery_attempts = 5)"]
        FS["Cloud Firestore<br/>(Native Mode: db-webhook-002)"]
        Webhook -->|POST /webhooks/ingest| CR
        CR -->|Publish| PS
        PS -->|OIDC Push /workers/pubsub| CR
        PS -.->|Poison Pill After 5 Retries| DLQ_G
        DLQ_G -->|OIDC Push /workers/dlq-sink| CR
        CR <--> FS
    end

    subgraph Azure["Microsoft Azure (eastus / rg-webhook-processor-002)"]
        ACA["Azure Container Apps<br/>(Consumption: 0–3 Replicas)"]
        SB["Azure Service Bus Queue<br/>(q-webhooks-002, Basic SKU)"]
        DLQ_A["Native Service Bus $DeadLetterQueue<br/>(max_delivery_count = 3)"]
        CDB["Azure Cosmos DB<br/>(Serverless NoSQL: webhookdb)"]
        Webhook -->|POST /webhooks/ingest| ACA
        ACA -->|Managed Identity Send| SB
        SB -->|Worker Drain & Abandon| ACA
        SB -.->|Poison Pill After 3 Retries| DLQ_A
        DLQ_A -->|Quarantine Audit| ACA
        ACA <--> CDB
    end
```

---

## GCP vs. Azure Architectural Parity

| Capability | GCP Implementation | Azure Implementation | FinOps Idle Cost |
| :--- | :--- | :--- | :--- |
| **Serverless Ingress & Workers** | Cloud Run v2 (`min_instance_count = 0`) | Container Apps Consumption (`min_replicas = 0`) | `$0.00` |
| **Asynchronous Message Broker** | Cloud Pub/Sub Topic + Push Subscription | Azure Service Bus Queue (`Basic` SKU) | `$0.00` |
| **Dead-Letter Queue (DLQ)** | Pub/Sub Dead-Letter Topic (`5` delivery attempts) | Native Service Bus `$DeadLetterQueue` (`3` attempts) | `$0.00` |
| **NoSQL Event & Audit Store** | Cloud Firestore Native (`db-webhook-002`) | Azure Cosmos DB (`EnableServerless`) | `$0.00` |
| **Zero-Trust Identity** | Dedicated Service Account + Pub/Sub OIDC Push Auth | User-Assigned Managed Identity (`Service Bus` + `Cosmos` RBAC) | `$0.00` |

---

## High-Yield Walkthrough Speech (Technical & Non-Technical Leads)

> *"This is Project 002 from my `multicloud-iac-100` engineering portfolio — an event-driven webhook ingestion engine with Dead-Letter Queue fault isolation, built in Python (FastAPI) and deployed identically across Google Cloud Platform and Microsoft Azure.*
>
> *In real-world fintech and SaaS systems, payment and partner webhooks arrive in unpredictable bursts, and downstream databases occasionally fail. If you process webhooks synchronously and a database hiccups, you lose customer revenue. Instead, this architecture validates every incoming payload cryptographically using HMAC-SHA256 signatures, immediately decouples the event onto a managed message broker, and returns an HTTP 202 acknowledgement in milliseconds.*
>
> *Let me show you live across both clouds using the built-in simulator at `/ui`. First, when I send a tampered signature, both GCP and Azure immediately block it with HTTP 401. Next, when I send a valid `payment.succeeded` event, GCP routes it through Cloud Pub/Sub into Cloud Firestore, while Azure routes it through Azure Service Bus into Cosmos DB Serverless. Finally, when I simulate a `poison.pill` failure, neither cloud crashes or loses data — after exhausting automated retries, Google Pub/Sub forwards the message to a Dead-Letter Topic and Azure Service Bus moves it into its native `$DeadLetterQueue`, where an engineer can inspect the error and click **Replay from DLQ** once fixed.*
>
> *Just like every project in this portfolio, the entire stack scales to zero at `$0.00` idle cost, authenticates via keyless OpenID Connect and Managed Identities with zero stored passwords, and spins up or tears down on demand via Terraform and GitHub Actions."*

---

## Live Spin-Up & Interactive Browser Demo Runbook

### 1. Spin Up Live on GitHub Actions
1. Open **[Actions -> Deploy Project Live (GCP & Azure)](https://github.com/dami-akinbi/multicloud-iac-100/actions/workflows/deploy.yml)**.
2. Click **Run workflow** with `project_name: 002-event-driven-webhook-processor`, `cloud_target: both`, and `run_smoke_test: true`.
3. Open the completed workflow run **Summary** and click the **Minimalist Web UI (`.../ui`)** links for both GCP Cloud Run and Azure Container Apps.

### 2. Interactive Browser Demo (`<SERVICE_URL>/ui`)
1. **Test Cryptographic Rejection:** Select **Tampered Signature (Test HTTP 401 Rejection)** and click **Dispatch Signed Webhook** -> confirms `HTTP 401` security enforcement.
2. **Test Normal Event Processing:** Switch back to **Valid X-Webhook-Signature**, select `payment.succeeded`, and click **Dispatch Signed Webhook** -> confirms asynchronous broker ingestion and `processed` state in Firestore / Cosmos DB.
3. **Test Dead-Letter Queue & Replay:** Select `poison.pill (Simulate Transient Failure -> DLQ)` and click **Dispatch Signed Webhook**. Wait ~10–15 seconds for retries to exhaust, click **Refresh Live Queue & DLQ Feed** to see `DEAD_LETTERED`, then click **Replay from DLQ** to verify `REPLAYED_AND_PROCESSED`.

### 3. FinOps Teardown (Zero Lingering Cost)
1. Open **[Actions -> Teardown Project Infrastructure (FinOps)](https://github.com/dami-akinbi/multicloud-iac-100/actions/workflows/teardown.yml)**.
2. Click **Run workflow** with `project_name: 002-event-driven-webhook-processor`, `cloud_target: both`, and `run_smoke_test: true`.
