variable "project_id" {
  description = "GCP Project ID"
  type        = string
  default     = "damis-project-01"
}

variable "region" {
  description = "GCP Region for Cloud Run, Firestore, Vertex AI, and Artifact Registry"
  type        = string
  default     = "us-central1"
}

variable "service_name" {
  description = "Cloud Run v2 service name"
  type        = string
  default     = "ai-assistant-008"
}

variable "image_uri" {
  description = "Container image URI built via Cloud Build into Artifact Registry"
  type        = string
  default     = "us-docker.pkg.dev/cloudrun/container/hello"
}

variable "vertex_gemini_model" {
  description = "Vertex AI Gemini publisher model ID used for chat and grounded document Q&A"
  type        = string
  default     = "gemini-2.0-flash"
}

variable "enable_live_llm" {
  description = "Attempt live Vertex AI Gemini inference before grounded analytical fallback"
  type        = string
  default     = "true"
}
