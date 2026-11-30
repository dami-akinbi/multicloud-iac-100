# Project 003: Cloud Cost Visibility & Alerting Dashboard

An automated FinOps cost-visibility and budget-alerting platform that translates technical cloud resource metrics into non-technical business categories, enforces **$50 / $100 / $200** spend guardrails with instant alert notifications, and generates weekly comparison delta reports — built in **Python (FastAPI)** and deployed symmetrically across **Google Cloud Platform** and **Microsoft Azure** via **Terraform** and **keyless OIDC GitHub Actions**.

---

## Business Problem & Outcome

Small businesses migrating to the cloud frequently experience unpredictable monthly bills — sometimes jumping from an expected **$5,000 to $30,000** — because technical SKU names (`Virtual Machines`, `Compute Engine`, `Cosmos DB`, `BigQuery`) obscure business ownership and spend velocity. This platform gives non-technical business owners real-time visibility into cloud spend grouped by plain-English business categories (`Servers & Compute`, `Customer Databases & Analytics`, `File Storage & Backups`, `Networking & Security`) and dispatches automated threshold alerts before runaway workloads impact operational budgets.

---

## Architecture Diagram

```mermaid
flowchart LR
    Usage["Cloud Resource Usage & Tags<br/>(cost_center, environment, SKU)"]

    subgraph GCP["Google Cloud Platform (damis-project-01 / us-central1)"]
        CR["Cloud Run v2<br/>(cost-visibility-003, 0–3 Instances)"]
        FS["Cloud Firestore Native<br/>(db-finops-003: Ledger & Alerts)"]
        BQ["BigQuery Warehouse<br/>(finops_analytics_003.cost_records)"]
        WF["Cloud Workflows<br/>(wf-finops-weekly-delta-003)"]
        MON["Cloud Monitoring Dashboard<br/>(Executive Telemetry)"]
        Usage -->|POST /costs/ingest| CR
        CR --> FS
        CR --> BQ
        WF -->|Weekly Delta Trigger| CR
        CR --> MON
    end

    subgraph Azure["Microsoft Azure (eastus / rg-cost-visibility-003)"]
        ACA["Azure Container Apps<br/>(ca-finops003, 0–3 Replicas)"]
        CDB["Azure Cosmos DB Serverless<br/>(costdb / finops_items)"]
        LA["Azure Logic Apps<br/>(logic-finops-alerts-003)"]
        AG["Azure Monitor Action Group<br/>(ag-finops-003)"]
        WB["Azure Workbook<br/>(Executive FinOps Telemetry)"]
        Usage -->|POST /costs/ingest| ACA
        ACA --> CDB
        ACA -->|Threshold Webhook ($50/$100/$200)| LA
        AG --> LA
        ACA --> WB
    end
```

---

## GCP vs. Azure Architectural Parity

| Capability | GCP Implementation | Azure Implementation | FinOps Idle Cost |
| :--- | :--- | :--- | :--- |
| **Serverless FinOps API & Executive UI** | Cloud Run v2 (`min_instance_count = 0`) | Container Apps Consumption (`min_replicas = 0`) | `$0.00` |
| **Operational Spend & Alert Ledger** | Cloud Firestore Native (`db-finops-003`) | Azure Cosmos DB (`EnableServerless`) | `$0.00` |
| **Historical Cost Analytics** | BigQuery (`finops_analytics_003`) | Log Analytics Workspace (`law-finops003`) | `$0.00` |
| **Automated Alerting & Weekly Reports** | Cloud Workflows (`wf-finops-weekly-delta-003`) | Azure Logic Apps + Monitor Action Group | `$0.00` |
| **Executive Telemetry Dashboard** | Google Cloud Monitoring Dashboard | Azure Application Insights Workbook | `$0.00` |
| **Zero-Trust Identity** | Dedicated Service Account (`sa-finops-003`) | User-Assigned Managed Identity (`id-finops003`) | `$0.00` |

---

## High-Yield Walkthrough Speech (Technical & Non-Technical Leads)

> *"This is Project 003 from my `multicloud-iac-100` portfolio — an automated Cloud Cost Visibility and Alerting Dashboard deployed identically across Google Cloud Platform and Microsoft Azure.*
>
> *Small businesses migrating to the cloud often get hit with surprise bills — jumping from an expected $5,000 to $30,000 — because raw billing exports list cryptic technical SKUs instead of plain-English business functions. To solve that, I engineered an automated cost visibility and alerting framework that translates technical compute metrics into non-technical business categories and dispatches threshold alert notifications before cost anomalies impact monthly operational budgets.*
>
> *Let me show you live on `/ui` across both clouds. When resource usage arrives tagged with a cost center — say `Virtual Machines` or `Compute Engine` — the engine automatically maps it into `Servers & Compute`, persists the audit trail in Cloud Firestore and BigQuery on GCP and Cosmos DB Serverless on Azure, and evaluates cumulative spend against $50, $100, and $200 guardrails. The moment a runaway VM spike crosses a threshold, it formats an executive HTML alert and dispatches it via webhook to Azure Logic Apps and Cloud Workflows, alongside a weekly delta report comparing 7-day spend against the prior week's baseline.*
>
> *Everything runs on scale-to-zero serverless infrastructure at $0.00 idle cost, authenticates via keyless OIDC and Managed Identities, and spins up or tears down on demand via Terraform and GitHub Actions."*

---

## Live Spin-Up & Interactive Browser Demo Runbook

### 1. Spin Up Live on GitHub Actions
1. Open **[Actions -> Deploy Project Live (GCP & Azure)](https://github.com/dami-akinbi/multicloud-iac-100/actions/workflows/deploy.yml)**.
2. Click **Run workflow** with `project_name: 003-cloud-cost-visibility-alerting`, `cloud_target: both`, and `run_smoke_test: true`.
3. Open the completed workflow run **Summary** and click the **Minimalist Web UI (`.../ui`)** links for both GCP Cloud Run and Azure Container Apps.

### 2. Interactive Browser Demo (`<SERVICE_URL>/ui`)
1. **Inspect Pre-Loaded `$50` Threshold Alert & Weekly Delta:** Notice the CI smoke test already ingested `$65.00` of `Virtual Machines` (`Servers & Compute`), triggered the `$50` Warning Alert, and generated a Weekly Comparison Delta Report.
2. **Simulate Runaway VM Spike (`+$120`):** Click **Simulate Runaway VM Spike (+$120)** -> cumulative spend jumps to `$185.00`, immediately dispatching the `$100` Breach Alert.
3. **Cross the `$200` Critical Guardrail:** Select `Azure SQL` or `BigQuery` (`Customer Databases & Analytics`), enter `30.00`, and click **Record Resource Usage** -> cumulative spend reaches `$215.00`, triggering the `$200` Critical Alert and updating the proportional category bars.

### 3. FinOps Teardown (Zero Lingering Cost)
1. Open **[Actions -> Teardown Project Infrastructure (FinOps)](https://github.com/dami-akinbi/multicloud-iac-100/actions/workflows/teardown.yml)**.
2. Click **Run workflow** with `project_name: 003-cloud-cost-visibility-alerting`, `cloud_target: both`, and `run_smoke_test: true`.
