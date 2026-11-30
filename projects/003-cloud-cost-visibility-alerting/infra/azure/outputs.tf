output "resource_group_name" {
  description = "Azure Resource Group containing Project 003 infrastructure"
  value       = azurerm_resource_group.rg.name
}

output "acr_name" {
  description = "Azure Container Registry name for remote az acr build"
  value       = azurerm_container_registry.acr.name
}

output "service_url" {
  description = "Public HTTPS URL of the Azure Container App Cost Visibility service"
  value       = "https://${azurerm_container_app.app.ingress[0].fqdn}"
}

output "logic_app_name" {
  description = "Azure Logic App workflow dispatching budget threshold alerts"
  value       = azurerm_logic_app_workflow.alert_dispatcher.name
}

output "workbook_id" {
  description = "Azure Application Insights Workbook resource ID"
  value       = azurerm_application_insights_workbook.finops_workbook.id
}

output "cosmos_account_name" {
  description = "Azure Cosmos DB Serverless account name"
  value       = azurerm_cosmosdb_account.cosmos.name
}
