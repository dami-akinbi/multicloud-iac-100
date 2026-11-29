variable "project_id" {
  description = "GCP Project ID"
  type        = string
  default     = "damis-project-01"
}

variable "region" {
  description = "GCP Region for Cloud Run, Pub/Sub, Firestore, and Artifact Registry"
  type        = string
  default     = "us-central1"
}

variable "service_name" {
  description = "Cloud Run v2 service name"
  type        = string
  default     = "webhook-processor-002"
}

variable "image_uri" {
  description = "Container image URI built via Cloud Build into Artifact Registry"
  type        = string
  default     = "us-docker.pkg.dev/cloudrun/container/hello"
}

variable "webhook_secret" {
  description = "HMAC-SHA256 shared secret for authenticating incoming webhook payloads"
  type        = string
  default     = "whsec_multicloud_demo_secret"
  sensitive   = true
}
