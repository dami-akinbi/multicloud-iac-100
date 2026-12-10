# Project 006: Intelligent Customer Inquiry & Triage Manager

An AI-powered customer inquiry classification, sentiment and urgency scoring, SLA queue routing, and automated response drafting platform deployed symmetrically across **Google Cloud Platform** and **Microsoft Azure** via **Terraform** and **keyless OIDC GitHub Actions**.

---

## Business Problem & Outcome

High-volume support inboxes treat urgent production outages, security alerts, duplicate billing disputes, and enterprise sales inquiries identically — causing critical P1 issues to sit unacknowledged while support agents spend hours writing repetitive first-response drafts. This platform ingests customer inquiries in real time, classifies intent and sentiment, assigns priority SLAs (`P1 - Critical` through `P4 - Low`), routes tickets to the exact specialist queue (`Tier-2-SRE`, `Trust-and-Safety`, `Finance-Ops`, `Solutions-Advisory`), drafts tailored replies via **Vertex AI / Gemini** and **Azure AI / OpenAI**, and triggers immediate escalation webhooks.

---

## Architecture Diagram

```mermaid
flowchart LR
    Customer["Customer Inquiries<br/>(Web UI, Support Portal & API)"]

    subgraph GCP["Google Cloud Platform (damis-project-01 / us-central1)"]
        CR["Cloud Run v2<br/>(inquiry-triage-006, 0–3 Instances)"]
        VAI["Vertex AI / Gemini<br/>(Response Drafter + Policy Engine)"]
        FS["Cloud Firestore Native<br/>(db-triage-006: Ticket & SLA Ledger)"]
        WF["Cloud Workflows<br/>(wf-triage-escalation-006)"]
        CR --> VAI
        CR --> FS
        WF -->|Escalation Digest| CR
    end

    subgraph Azure["Microsoft Azure (eastus / rg-triage-manager-006)"]
        ACA["Azure Container Apps<br/>(ca-triage006, 0–3 Replicas)"]
        AOAI["Azure AI Services / OpenAI<br/>(cog-triage006 + Policy Engine)"]
        CDB["Azure Cosmos DB Serverless<br/>(triagedb / tickets)"]
        LA["Azure Logic Apps<br/>(logic-triage-escalation-006)"]
        ACA --> AOAI
        ACA --> CDB
        ACA -->|P1/P2 Escalation Webhook| LA
    end

    Customer --> CR
    Customer --> ACA
```

---

## GCP vs. Azure Architectural Parity

| Capability | GCP Implementation | Azure Implementation | FinOps Idle Cost |
| :--- | :--- | :--- | :--- |
| **AI Inquiry Engine & Operator UI** | Cloud Run v2 (`min_instance_count = 0`) | Container Apps Consumption (`min_replicas = 0`) | `$0.00` |
| **Generative AI & Policy Classification** | Vertex AI / Gemini (`roles/aiplatform.user`) | Azure AI Services (`Cognitive Services User`) | `$0.00` |
| **Ticket, Queue & SLA Ledger** | Cloud Firestore Native (`db-triage-006`) | Azure Cosmos DB (`EnableServerless`) | `$0.00` |
| **Escalation & Summary Automation** | Cloud Workflows (`wf-triage-escalation-006`) | Azure Logic Apps (`logic-triage-escalation-006`) | `$0.00` |
| **Zero-Trust Runtime Identity** | Dedicated Service Account (`sa-triage-006`) | User-Assigned Managed Identity (`id-triage006`) | `$0.00` |

---

## High-Yield Walkthrough Speech (Technical & Non-Technical Leads)

> *"This is Project 006 from my `multicloud-iac-100` portfolio — an Intelligent Customer Inquiry and Triage Manager deployed symmetrically across Google Cloud Platform and Microsoft Azure.*
>
> *When customer support teams rely on manual FIFO queues, critical production outages and duplicate billing complaints wait behind routine questions, hurting customer retention and SLA compliance. To solve that, I built a serverless AI triage pipeline that analyzes every incoming message in milliseconds, detects urgency and negative sentiment, assigns a strict SLA target, routes the ticket to the right specialist team, and drafts a context-aware reply ready for one-click agent approval.*
>
> *Let me show you live on `/ui` across both clouds. Our CI smoke test has already triaged three sample inquiries — routing a P1 502 checkout outage to Tier-2-SRE, a duplicate charge to Finance-Ops, and an enterprise expansion request to Solutions-Advisory. Watch what happens when I click one of the preset scenarios or submit a custom ticket: the engine scores priority, generates a tailored response draft, and automatically fires an escalation webhook to Azure Logic Apps and Cloud Workflows for urgent P1/P2 incidents.*
>
> *Everything scales to zero at $0.00 idle cost, uses passwordless OIDC and Managed Identities with zero hardcoded secrets, and provisions or tears down cleanly via Terraform and GitHub Actions."*

---

## Live Spin-Up & Interactive Browser Demo Runbook

### 1. Spin Up Live on GitHub Actions
1. Open **[Actions -> Deploy Project Live (GCP & Azure)](https://github.com/dami-akinbi/multicloud-iac-100/actions/workflows/deploy.yml)**.
2. Click **Run workflow** with `project_name: 006-intelligent-customer-inquiry-triage`, `cloud_target: both`, and `run_smoke_test: true`.
3. Open the completed workflow run **Summary** and click the **Minimalist Web UI (`.../ui`)** links for both GCP Cloud Run and Azure Container Apps.

### 2. Interactive Browser Demo (`<SERVICE_URL>/ui`)
1. **Inspect Pre-Triaged Queue:** Review the 3 tickets seeded by the CI smoke test across `Tier-2-SRE` (`P1 - Critical`), `Finance-Ops` (`P2 - High`), and `Solutions-Advisory` (`P3 - Standard`).
2. **Test 1-Click Customer Scenarios:**
   * Click **1. P1 Production Outage (Angry VIP)** -> click **Analyze, Route & Draft Reply** to watch immediate `P1 - Critical` escalation.
   * Click **3. P2 Suspicious Login Alert** -> routes to `Trust-and-Safety` with a 30-minute SLA and session-revocation draft reply.
   * Click **Approve & Send Draft** or **Escalate to Lead** on any ticket to update live KPI counters.

### 3. FinOps Teardown (Zero Lingering Cost)
1. Open **[Actions -> Teardown Project Infrastructure (FinOps)](https://github.com/dami-akinbi/multicloud-iac-100/actions/workflows/teardown.yml)**.
2. Click **Run workflow** with `project_name: 006-intelligent-customer-inquiry-triage`, `cloud_target: both`, and `run_smoke_test: true`.
