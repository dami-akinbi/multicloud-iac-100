variable "location" {
  description = "Azure Region for all Project 003 resources"
  type        = string
  default     = "eastus"
}

variable "resource_group_name" {
  description = "Resource Group name for Project 003"
  type        = string
  default     = "rg-cost-visibility-003"
}

variable "image_tag" {
  description = "Container image repository and tag built in ACR (e.g., 003-cloud-cost-visibility-alerting:abc1234)"
  type        = string
  default     = "mcr.microsoft.com/azuredocs/containerapps-helloworld:latest"
}
