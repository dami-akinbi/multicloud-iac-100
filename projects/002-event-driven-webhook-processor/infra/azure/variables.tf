variable "location" {
  description = "Azure Region for all Project 002 resources"
  type        = string
  default     = "eastus"
}

variable "resource_group_name" {
  description = "Resource Group name for Project 002"
  type        = string
  default     = "rg-webhook-processor-002"
}

variable "image_tag" {
  description = "Container image repository and tag built in ACR (e.g., webhook-processor:abc1234)"
  type        = string
  default     = "mcr.microsoft.com/azuredocs/containerapps-helloworld:latest"
}

variable "webhook_secret" {
  description = "HMAC-SHA256 shared secret for authenticating incoming webhook payloads"
  type        = string
  default     = "whsec_multicloud_demo_secret"
  sensitive   = true
}
