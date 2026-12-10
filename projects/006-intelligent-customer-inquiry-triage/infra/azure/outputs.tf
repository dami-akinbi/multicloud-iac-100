output "resource_group_name" {
  description = "Azure Resource Group containing Project 006 infrastructure"
  value       = azurerm_resource_group.rg.name
}

output "acr_name" {
  description = "Azure Container Registry name for remote az acr build"
  value       = azurerm_container_registry.acr.name
}

output "service_url" {
  description = "Public HTTPS URL of the Azure Container App Customer Inquiry & Triage Manager service"
  value       = "https://${azurerm_container_app.app.ingress[0].fqdn}"
}

output "cognitive_account_name" {
  description = "Azure AI Services account name"
  value       = azurerm_cognitive_account.ai.name
}

output "logic_app_name" {
  description = "Azure Logic App workflow dispatching P1/P2 inquiry escalations"
  value       = azurerm_logic_app_workflow.escalation_dispatcher.name
}

output "cosmos_account_name" {
  description = "Azure Cosmos DB Serverless account name"
  value       = azurerm_cosmosdb_account.cosmos.name
}
