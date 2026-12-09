variable "location" {
  description = "Azure Region for all Project 005 resources"
  type        = string
  default     = "eastus"
}

variable "resource_group_name" {
  description = "Resource Group name for Project 005"
  type        = string
  default     = "rg-uptime-monitor-005"
}

variable "image_tag" {
  description = "Container image repository and tag built in ACR (e.g., 005-website-uptime-content-monitor:abc1234)"
  type        = string
  default     = "mcr.microsoft.com/azuredocs/containerapps-helloworld:latest"
}
