variable "project_id" {
  description = "GCP Project ID"
  type        = string
  default     = "damis-project-01"
}

variable "region" {
  description = "GCP Region for Cloud Run, Vertex AI, Workflows, and Artifact Registry"
  type        = string
  default     = "us-central1"
}

variable "service_name" {
  description = "Cloud Run v2 service name"
  type        = string
  default     = "inventory-forecast-007"
}

variable "image_uri" {
  description = "Container image URI built via Cloud Build into Artifact Registry"
  type        = string
  default     = "us-docker.pkg.dev/cloudrun/container/hello"
}

variable "bigquery_dataset" {
  description = "BigQuery dataset ID for SKU demand forecast events"
  type        = string
  default     = "inventory_forecast_007"
}

variable "bigquery_table" {
  description = "BigQuery table ID for append-only SKU forecast and PO approval events"
  type        = string
  default     = "sku_events"
}

variable "vertex_gemini_model" {
  description = "Vertex AI Gemini publisher model ID used for procurement action briefs"
  type        = string
  default     = "gemini-2.0-flash"
}

variable "enable_live_llm" {
  description = "Attempt live Vertex AI Gemini inference before deterministic supply-chain policy fallback"
  type        = string
  default     = "true"
}

variable "reorder_webhook_url" {
  description = "Optional outbound webhook URL for stockout and reorder alerts"
  type        = string
  default     = ""
}
