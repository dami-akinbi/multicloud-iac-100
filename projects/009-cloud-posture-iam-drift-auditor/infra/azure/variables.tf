variable "location" {
  description = "Azure Region for all Project 009 resources"
  type        = string
  default     = "eastus"
}

variable "resource_group_name" {
  description = "Resource Group name for Project 009"
  type        = string
  default     = "rg-posture-watch-009"
}

variable "image_tag" {
  description = "Container image repository and tag built in ACR"
  type        = string
  default     = "mcr.microsoft.com/azuredocs/containerapps-helloworld:latest"
}

variable "enable_wide_scan" {
  description = "Opt-in flag to attach subscription-level Reader for wide ARM posture scanning"
  type        = bool
  default     = false
}