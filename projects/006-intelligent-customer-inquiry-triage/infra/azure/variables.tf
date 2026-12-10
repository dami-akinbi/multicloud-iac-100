variable "location" {
  description = "Azure Region for all Project 006 resources"
  type        = string
  default     = "eastus"
}

variable "resource_group_name" {
  description = "Resource Group name for Project 006"
  type        = string
  default     = "rg-triage-manager-006"
}

variable "image_tag" {
  description = "Container image repository and tag built in ACR (e.g., 006-intelligent-customer-inquiry-triage:abc1234)"
  type        = string
  default     = "mcr.microsoft.com/azuredocs/containerapps-helloworld:latest"
}
