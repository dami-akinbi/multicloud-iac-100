output "resource_group_name" {
  description = "Azure Resource Group containing Project 005 infrastructure"
  value       = azurerm_resource_group.rg.name
}

output "acr_name" {
  description = "Azure Container Registry name for remote az acr build"
  value       = azurerm_container_registry.acr.name
}

output "service_url" {
  description = "Public HTTPS URL of the Azure Container App Website Uptime & Content Monitor service"
  value       = "https://${azurerm_container_app.app.ingress[0].fqdn}"
}

output "logic_app_name" {
  description = "Azure Logic App workflow dispatching uptime and content-integrity incident alerts"
  value       = azurerm_logic_app_workflow.incident_dispatcher.name
}

output "action_group_name" {
  description = "Azure Monitor Action Group wired to Logic Apps webhook receiver"
  value       = azurerm_monitor_action_group.uptime_ag.name
}

output "cosmos_account_name" {
  description = "Azure Cosmos DB Serverless account name"
  value       = azurerm_cosmosdb_account.cosmos.name
}
