## Multi-Cloud Infrastructure-as-Code Portfolio (`multicloud-iac-100`)

A 100-project, flat-monorepo engineering portfolio demonstrating **Google Cloud Platform (GCP)** and **Microsoft Azure** architectural parity using **Terraform**, **Python**, **GitHub Actions CI/CD**, and **keyless OIDC authentication**.

## Engineering Standards

* **Zero Long-Lived Secrets:** All deployments authenticate via Workload Identity Federation (GCP) and Entra ID Federated Credentials (Azure).
* **Isolated Remote State:** Every project maintains dedicated Terraform state paths inside versioned remote backends (`gs://tfstate-shared-dami-akinbi` and `sttfstatedamiakinbi/tfstate`).
* **Scale-to-Zero Economics:** Serverless and consumption SKUs ensure idle cloud spend remains `$0.00`, backed by automated smoke-test and teardown workflows.
* **Remote Container Builds:** Container images build directly in Google Cloud Build (`gcloud builds submit`) and Azure Container Registry (`az acr build`) with zero local Docker daemon dependencies.

---

## Project Catalog

### Tier 1: Simple & Serverless Foundations
| # | Project | GCP Stack | Azure Stack | Status |
| :--- | :--- | :--- | :--- | :--- |
| **001** | [URL Shortener & Edge Analytics](./projects/001-multicloud-url-shortener) | Cloud Run + Firestore + BigQuery | Container Apps + Cosmos DB + Log Analytics | Completed (Verified Live) |
| **002** | [Event-Driven Webhook Processor](./projects/002-event-driven-webhook-processor) | Cloud Run + Pub/Sub + DLQ + Firestore | Container Apps + Service Bus + DLQ + Cosmos DB | Completed (Verified Live) |
| **003** | [Cloud Cost Visibility & Alerting Dashboard](./projects/003-cloud-cost-visibility-alerting) | Cloud Workflows + Monitoring Dashboard + Cloud Run + BigQuery | Logic Apps + Monitor Action Group + Azure Workbook + Container Apps | Completed (Verified Live) |
| **004** | [Automated Multi-Tier Backup & Disaster Recovery](./projects/004-automated-multitier-backup-dr) | Cloud Storage (Multi-Region + Versioning + Lifecycle) + Cloud Workflows + Cloud Run | Blob Storage (GRS + Versioning + Lifecycle) + Logic Apps + Container Apps | Completed (Verified Live) |
| **005** | [Website Uptime & Content Integrity Monitor](./projects/005-website-uptime-content-monitor) | Cloud Run v2 + Cloud Workflows + Firestore + Cloud Monitoring | Container Apps + Logic Apps + Cosmos DB + Azure Monitor | Completed (Verified Live) |
| **006** | [Intelligent Customer Inquiry & Triage Manager](./projects/006-intelligent-customer-inquiry-triage) | Cloud Run v2 + Vertex AI / Gemini + Cloud Workflows + Firestore | Container Apps + Azure OpenAI + Logic Apps + Cosmos DB | Completed (Verified Live) |
| 007 | [AI-Powered Predictive Inventory & Forecasting](./projects/007-ai-predictive-inventory-forecasting) | Cloud Run v2 + BigQuery + Vertex AI / Gemini + Cloud Workflows | Container Apps + Cosmos DB Serverless + Azure AI Services + Logic Apps | Completed (Verified Live) |
| 008 | [Multimodal Enterprise AI Assistant & Studio](./projects/008-multimodal-enterprise-ai-assistant) | Cloud Run v2 + Vertex AI (Gemini + Imagen 3) + Firestore + Cloud Storage | Container Apps + Azure AI Services (OpenAI + Image Gen) + Cosmos DB + Blob Storage | Ready (Live Demo) |
| **004** | Ephemeral PR Preview Environments | Cloud Run Revisions + Artifact Registry + Cloud Build | Container Apps Revisions + ACR (`az acr build`) | Planned |

### Tier 2: Intermediate — Networking, Data & Event Streaming
| # | Project | GCP Stack | Azure Stack | Status |
| :--- | :--- | :--- | :--- | :--- |
| **005+** | *Expanding progressively after live verification of Tier 1* | VPC, Cloud SQL, GKE, Cloud Armor | VNet, Azure SQL, AKS, Front Door WAF | Planned |

### Tier 3: Advanced — Platform Engineering, Zero-Trust & MLOps
| # | Project | GCP Stack | Azure Stack | Status |
| :--- | :--- | :--- | :--- | :--- |
| **051+** | *Expanding progressively across security, FinOps & AI inference* | Vertex AI, VPC Service Controls, Anthos/Fleet | Azure OpenAI, Private Link, Sentinel/Defender | Planned |
