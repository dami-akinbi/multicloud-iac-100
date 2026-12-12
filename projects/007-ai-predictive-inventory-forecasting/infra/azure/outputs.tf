output "resource_group_name" {
  description = "Azure Resource Group containing Project 007 infrastructure"
  value       = azurerm_resource_group.rg.name
}

output "acr_name" {
  description = "Azure Container Registry name for remote az acr build"
  value       = azurerm_container_registry.acr.name
}

output "service_url" {
  description = "Public HTTPS URL of the Azure Container App Predictive Inventory & Forecasting service"
  value       = "https://${azurerm_container_app.app.ingress[0].fqdn}"
}

output "cognitive_account_name" {
  description = "Azure AI Services account name"
  value       = azurerm_cognitive_account.ai.name
}

output "logic_app_name" {
  description = "Azure Logic App workflow dispatching stockout and reorder alerts"
  value       = azurerm_logic_app_workflow.reorder_dispatcher.name
}

output "cosmos_account_name" {
  description = "Azure Cosmos DB Serverless account name"
  value       = azurerm_cosmosdb_account.cosmos.name
}
