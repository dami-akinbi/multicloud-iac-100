output "resource_group_name" {
  description = "Azure Resource Group containing Project 008 infrastructure"
  value       = azurerm_resource_group.rg.name
}

output "acr_name" {
  description = "Azure Container Registry name for remote az acr build"
  value       = azurerm_container_registry.acr.name
}

output "service_url" {
  description = "Public HTTPS URL of the Azure Container App Multimodal Enterprise AI Assistant service"
  value       = "https://${azurerm_container_app.app.ingress[0].fqdn}"
}

output "cosmos_account_name" {
  description = "Azure Cosmos DB Serverless account name"
  value       = azurerm_cosmosdb_account.cosmos.name
}

output "storage_account_name" {
  description = "Azure Storage Account name storing uploaded documents and generated studio images"
  value       = azurerm_storage_account.assets.name
}

output "cognitive_account_name" {
  description = "Azure AI Services account name"
  value       = azurerm_cognitive_account.ai.name
}
