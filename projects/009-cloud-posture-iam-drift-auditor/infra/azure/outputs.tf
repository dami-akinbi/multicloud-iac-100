output "resource_group_name" {
  description = "Azure Resource Group containing Project 009 infrastructure"
  value       = azurerm_resource_group.rg.name
}

output "acr_name" {
  description = "Azure Container Registry name for remote az acr build"
  value       = azurerm_container_registry.acr.name
}

output "service_url" {
  description = "Public HTTPS URL of the Azure Container App PostureWatch service"
  value       = "https://${azurerm_container_app.app.ingress[0].fqdn}"
}

output "storage_account_name" {
  description = "Azure Storage Account storing immutable JSON audit evidence"
  value       = azurerm_storage_account.reports.name
}

output "cosmos_account_name" {
  description = "Azure Cosmos DB Serverless account name"
  value       = azurerm_cosmosdb_account.cosmos.name
}

output "logic_app_name" {
  description = "Azure Logic App daily posture scan scheduler"
  value       = azurerm_logic_app_workflow.scheduled_scan.name
}