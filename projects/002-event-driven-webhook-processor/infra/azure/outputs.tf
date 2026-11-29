output "resource_group_name" {
  description = "Azure Resource Group containing Project 002 infrastructure"
  value       = azurerm_resource_group.rg.name
}

output "acr_name" {
  description = "Azure Container Registry name for remote az acr build"
  value       = azurerm_container_registry.acr.name
}

output "service_url" {
  description = "Public HTTPS URL of the Azure Container App Webhook Processor"
  value       = "https://${azurerm_container_app.app.ingress[0].fqdn}"
}

output "servicebus_namespace" {
  description = "Azure Service Bus Namespace hosting the webhook queue and $DeadLetterQueue"
  value       = azurerm_servicebus_namespace.sb.name
}

output "cosmos_account_name" {
  description = "Azure Cosmos DB Serverless account name"
  value       = azurerm_cosmosdb_account.cosmos.name
}
