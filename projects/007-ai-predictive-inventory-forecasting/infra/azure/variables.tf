variable "location" {
  description = "Azure Region for all Project 007 resources"
  type        = string
  default     = "eastus"
}

variable "resource_group_name" {
  description = "Resource Group name for Project 007"
  type        = string
  default     = "rg-inventory-forecast-007"
}

variable "image_tag" {
  description = "Container image repository and tag built in ACR (e.g., 007-ai-predictive-inventory-forecasting:abc1234)"
  type        = string
  default     = "mcr.microsoft.com/azuredocs/containerapps-helloworld:latest"
}
