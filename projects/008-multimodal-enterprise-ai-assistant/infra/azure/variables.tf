variable "location" {
  description = "Azure Region for all Project 008 resources"
  type        = string
  default     = "eastus"
}

variable "resource_group_name" {
  description = "Resource Group name for Project 008"
  type        = string
  default     = "rg-ai-assistant-008"
}

variable "image_tag" {
  description = "Container image repository and tag built in ACR (e.g., 008-multimodal-enterprise-ai-assistant:abc1234)"
  type        = string
  default     = "mcr.microsoft.com/azuredocs/containerapps-helloworld:latest"
}
