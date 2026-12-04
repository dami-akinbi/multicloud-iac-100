output "resource_group_name" {
  description = "Azure Resource Group containing Project 004 infrastructure"
  value       = azurerm_resource_group.rg.name
}

output "acr_name" {
  description = "Azure Container Registry name for remote az acr build"
  value       = azurerm_container_registry.acr.name
}

output "service_url" {
  description = "Public HTTPS URL of the Azure Container App Multi-Tier Backup & DR service"
  value       = "https://${azurerm_container_app.app.ingress[0].fqdn}"
}

output "storage_account_name" {
  description = "Geo-Redundant Storage (GRS) account name with Blob Versioning and 30d/90d lifecycle rules"
  value       = azurerm_storage_account.backup_vault.name
}

output "logic_app_name" {
  description = "Azure Logic App workflow dispatching morning backup verification digests"
  value       = azurerm_logic_app_workflow.daily_digest.name
}

output "cosmos_account_name" {
  description = "Azure Cosmos DB Serverless account name"
  value       = azurerm_cosmosdb_account.cosmos.name
}
