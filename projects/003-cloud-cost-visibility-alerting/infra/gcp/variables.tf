variable "project_id" {
  description = "GCP Project ID"
  type        = string
  default     = "damis-project-01"
}

variable "region" {
  description = "GCP Region for Cloud Run, Firestore, BigQuery, Workflows, and Artifact Registry"
  type        = string
  default     = "us-central1"
}

variable "service_name" {
  description = "Cloud Run v2 service name"
  type        = string
  default     = "cost-visibility-003"
}

variable "image_uri" {
  description = "Container image URI built via Cloud Build into Artifact Registry"
  type        = string
  default     = "us-docker.pkg.dev/cloudrun/container/hello"
}

variable "alert_webhook_url" {
  description = "Optional outbound webhook endpoint for forwarding threshold alert notifications"
  type        = string
  default     = ""
}
