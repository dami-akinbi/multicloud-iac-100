variable "location" {
  description = "Azure Region for all Project 004 resources"
  type        = string
  default     = "eastus"
}

variable "resource_group_name" {
  description = "Resource Group name for Project 004"
  type        = string
  default     = "rg-backup-dr-004"
}

variable "image_tag" {
  description = "Container image repository and tag built in ACR (e.g., 004-automated-multitier-backup-dr:abc1234)"
  type        = string
  default     = "mcr.microsoft.com/azuredocs/containerapps-helloworld:latest"
}
