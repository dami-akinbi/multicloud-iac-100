# Project 007: AI-Powered Predictive Inventory & Forecasting

A multi-cloud demand velocity forecasting, stockout risk scoring, optimal purchase-order sizing, and automated procurement alerting platform deployed symmetrically across **Google Cloud Platform** and **Microsoft Azure** via **Terraform** and **keyless OIDC GitHub Actions**.

---

## Business Problem & Outcome

Supply-chain and warehouse operations relying on static spreadsheet reorder points suffer from two costly failure modes: **stockouts on fast-accelerating SKUs** (losing immediate revenue and delaying customer fulfillment) and **overstocking on decelerating SKUs** (tying up working capital and warehouse space). This platform ingests daily SKU sales velocity, supplier lead times, unit costs, and seasonality multipliers to project 7-day and 30-day demand, classify stockout vs. overstock risk (`CRITICAL_STOCKOUT`, `REORDER_SOON`, `OVERSTOCK_CAPITAL_RISK`, `OPTIMAL`), size exact replenishment purchase orders, generate AI procurement action briefs via **Vertex AI / Gemini** and **Azure AI Services**, and dispatch automated reorder alerts.

---

## Architecture Diagram

```mermaid
flowchart LR
    Planner["Supply-Chain Planner<br/>(Web UI, ERP & Inventory API)"]

    subgraph GCP["Google Cloud Platform (damis-project-01 / us-central1)"]
        CR["Cloud Run v2<br/>(inventory-forecast-007, 0–3 Instances)"]
        BQ["BigQuery Warehouse<br/>(inventory_forecast_007.sku_events)"]
        VAI["Vertex AI / Gemini<br/>(Procurement Brief + Demand Engine)"]
        WF["Cloud Workflows<br/>(wf-inventory-reorder-007)"]
        CR --> BQ
        CR --> VAI
        WF -->|Procurement Digest| CR
    end

    subgraph Azure["Microsoft Azure (eastus / rg-inventory-forecast-007)"]
        ACA["Azure Container Apps<br/>(ca-inventory007, 0–3 Replicas)"]
        CDB["Azure Cosmos DB Serverless<br/>(inventorydb / sku_forecasts)"]
        AAI["Azure AI Services<br/>(cog-inventory007 + Demand Engine)"]
        LA["Azure Logic Apps<br/>(logic-inventory-reorder-007)"]
        ACA --> CDB
        ACA --> AAI
        ACA -->|Stockout & Reorder Alert| LA
    end

    Planner --> CR
    Planner --> ACA
```

---

## GCP vs. Azure Architectural Parity

| Capability | GCP Implementation | Azure Implementation | FinOps Idle Cost |
| :--- | :--- | :--- | :--- |
| **Forecasting Engine & Planner UI** | Cloud Run v2 (`min_instance_count = 0`) | Container Apps Consumption (`min_replicas = 0`) | `$0.00` |
| **SKU Telemetry & Forecast Ledger** | BigQuery Dataset & Events Table (`US` on-demand) | Azure Cosmos DB (`EnableServerless`) | `$0.00` |
| **AI Procurement Action Briefs** | Vertex AI / Gemini (`roles/aiplatform.user`) | Azure AI Services (`Cognitive Services User`) | `$0.00` |
| **Automated Reorder Alerting** | Cloud Workflows (`wf-inventory-reorder-007`) | Azure Logic Apps (`logic-inventory-reorder-007`) | `$0.00` |
| **Zero-Trust Runtime Identity** | Dedicated Service Account (`sa-inventory-007`) | User-Assigned Managed Identity (`id-inventory007`) | `$0.00` |

---

## High-Yield Walkthrough Speech (Technical & Non-Technical Leads)

> *"This is Project 007 from my `multicloud-iac-100` portfolio — an AI-Powered Predictive Inventory and Forecasting platform deployed symmetrically across Google Cloud Platform and Microsoft Azure.*
>
> *Traditional static reorder thresholds fail when product demand accelerates or slows down seasonally — leaving teams either scrambling through emergency stockouts or holding excess dead inventory. To solve that, I built a serverless forecasting pipeline that analyzes daily unit sales velocity, trend slope, supplier lead time, and seasonality multipliers to project 7-day and 30-day demand, calculate exact days-of-supply, and size optimal purchase orders automatically.*
>
> *Let me show you live on `/ui` across both clouds. Our CI smoke test has already evaluated three warehouse SKUs — automatically approving an expedited purchase order for a high-velocity GPU server blade, flagging a cold-chain IoT sensor under REORDER_SOON, and alerting on excess working capital tied up in legacy USB-C docks. When I click one of the 1-click supply-chain scenarios or approve a recommended purchase order, on-hand inventory updates immediately and high-risk alerts dispatch straight to Azure Logic Apps and Cloud Workflows.*
>
> *Everything scales to zero at $0.00 idle cost, authenticates passwordlessly via OIDC and Managed Identities with zero hardcoded secrets, and provisions or tears down cleanly via Terraform and GitHub Actions."*

---

## Live Spin-Up & Interactive Browser Demo Runbook

### 1. Spin Up Live on GitHub Actions
1. Open **[Actions -> Deploy Project Live (GCP & Azure)](https://github.com/dami-akinbi/multicloud-iac-100/actions/workflows/deploy.yml)**.
2. Click **Run workflow** with `project_name: 007-ai-predictive-inventory-forecasting`, `cloud_target: both`, and `run_smoke_test: true`.
3. Open the completed workflow run **Summary** and click the **Minimalist Web UI (`.../ui`)** links for both GCP Cloud Run and Azure Container Apps.

### 2. Interactive Browser Demo (`<SERVICE_URL>/ui`)
1. **Inspect Pre-Forecasted SKUs:** Review the 3 SKUs seeded by the CI smoke test (`SKU-IOT-410` in `REORDER_SOON`, `SKU-DOCK-102` in `OVERSTOCK_CAPITAL_RISK`, and `SKU-GPU-900` restored to `OPTIMAL` via `PO_APPROVED`).
2. **Test 1-Click Supply-Chain Scenarios:**
   * Click **1. CRITICAL Stockout: GPU Server Blade** -> click **Run Demand Forecast & Reorder Optimizer** to trigger an immediate `CRITICAL_STOCKOUT` alert and expedited PO sizing.
   * Click **Approve PO (+... units)** on any at-risk SKU to replenish on-hand stock and recalculate live working-capital KPIs.
   * Click **Dispatch Procurement Digest** to trigger an outbound summary across all monitored SKUs.

### 3. FinOps Teardown (Zero Lingering Cost)
1. Open **[Actions -> Teardown Project Infrastructure (FinOps)](https://github.com/dami-akinbi/multicloud-iac-100/actions/workflows/teardown.yml)**.
2. Click **Run workflow** with `project_name: 007-ai-predictive-inventory-forecasting`, `cloud_target: both`, and `run_smoke_test: true`.
