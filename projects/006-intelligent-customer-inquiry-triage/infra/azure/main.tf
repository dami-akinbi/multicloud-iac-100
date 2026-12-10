resource "random_string" "suffix" {
  length  = 6
  special = false
  upper   = false
}

resource "azurerm_resource_group" "rg" {
  name     = var.resource_group_name
  location = var.location
}

resource "azurerm_user_assigned_identity" "app_id" {
  name                = "id-triage006"
  location            = azurerm_resource_group.rg.location
  resource_group_name = azurerm_resource_group.rg.name
}

resource "azurerm_container_registry" "acr" {
  name                = "acrtriage006${random_string.suffix.result}"
  resource_group_name = azurerm_resource_group.rg.name
  location            = azurerm_resource_group.rg.location
  sku                 = "Basic"
  admin_enabled       = false
}

resource "azurerm_role_assignment" "acr_pull" {
  scope                = azurerm_container_registry.acr.id
  role_definition_name = "AcrPull"
  principal_id         = azurerm_user_assigned_identity.app_id.principal_id
}

resource "azurerm_cognitive_account" "ai" {
  name                = "cog-triage006-${random_string.suffix.result}"
  location            = azurerm_resource_group.rg.location
  resource_group_name = azurerm_resource_group.rg.name
  kind                = "CognitiveServices"
  sku_name            = "S0"
}

resource "azurerm_role_assignment" "cognitive_user" {
  scope                = azurerm_cognitive_account.ai.id
  role_definition_name = "Cognitive Services User"
  principal_id         = azurerm_user_assigned_identity.app_id.principal_id
}

resource "azurerm_log_analytics_workspace" "law" {
  name                = "law-triage006-${random_string.suffix.result}"
  location            = azurerm_resource_group.rg.location
  resource_group_name = azurerm_resource_group.rg.name
  sku                 = "PerGB2018"
  retention_in_days   = 30
}

resource "azurerm_logic_app_workflow" "escalation_dispatcher" {
  name                = "logic-triage-escalation-006"
  location            = azurerm_resource_group.rg.location
  resource_group_name = azurerm_resource_group.rg.name
}

resource "azurerm_logic_app_trigger_http_request" "escalation_trigger" {
  name         = "When_a_P1_or_P2_inquiry_is_escalated"
  logic_app_id = azurerm_logic_app_workflow.escalation_dispatcher.id

  schema = jsonencode({
    type = "object"
    properties = {
      ticket_id       = { type = "string" }
      customer_name   = { type = "string" }
      customer_email  = { type = "string" }
      subject         = { type = "string" }
      category        = { type = "string" }
      assigned_queue  = { type = "string" }
      priority        = { type = "string" }
      sla_target      = { type = "string" }
      sentiment       = { type = "string" }
      workflow_status = { type = "string" }
    }
  })
}

resource "azurerm_cosmosdb_account" "cosmos" {
  name                = "cosmos-triage006-${random_string.suffix.result}"
  location            = azurerm_resource_group.rg.location
  resource_group_name = azurerm_resource_group.rg.name
  offer_type          = "Standard"
  kind                = "GlobalDocumentDB"

  capabilities {
    name = "EnableServerless"
  }

  consistency_policy {
    consistency_level = "Session"
  }

  geo_location {
    location          = azurerm_resource_group.rg.location
    failover_priority = 0
  }
}

resource "azurerm_cosmosdb_sql_database" "db" {
  name                = "triagedb"
  resource_group_name = azurerm_resource_group.rg.name
  account_name        = azurerm_cosmosdb_account.cosmos.name
}

resource "azurerm_cosmosdb_sql_container" "items" {
  name                = "tickets"
  resource_group_name = azurerm_resource_group.rg.name
  account_name        = azurerm_cosmosdb_account.cosmos.name
  database_name       = azurerm_cosmosdb_sql_database.db.name
  partition_key_paths = ["/id"]
}

resource "azurerm_cosmosdb_sql_role_assignment" "app_data_contributor" {
  resource_group_name = azurerm_resource_group.rg.name
  account_name        = azurerm_cosmosdb_account.cosmos.name
  role_definition_id  = "${azurerm_cosmosdb_account.cosmos.id}/sqlRoleDefinitions/00000000-0000-0000-0000-000000000002"
  principal_id        = azurerm_user_assigned_identity.app_id.principal_id
  scope               = azurerm_cosmosdb_account.cosmos.id
}

resource "azurerm_container_app_environment" "env" {
  name                       = "cae-triage006"
  location                   = azurerm_resource_group.rg.location
  resource_group_name        = azurerm_resource_group.rg.name
  log_analytics_workspace_id = azurerm_log_analytics_workspace.law.id
}

locals {
  is_bootstrap_image = startswith(var.image_tag, "mcr.microsoft.com/")
  resolved_image     = local.is_bootstrap_image ? var.image_tag : "${azurerm_container_registry.acr.login_server}/${var.image_tag}"
}

resource "azurerm_container_app" "app" {
  name                         = "ca-triage006"
  container_app_environment_id = azurerm_container_app_environment.env.id
  resource_group_name          = azurerm_resource_group.rg.name
  revision_mode                = "Single"

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.app_id.id]
  }

  dynamic "registry" {
    for_each = local.is_bootstrap_image ? [] : [1]
    content {
      server   = azurerm_container_registry.acr.login_server
      identity = azurerm_user_assigned_identity.app_id.id
    }
  }

  template {
    min_replicas = 0
    max_replicas = 3

    container {
      name   = "inquiry-triage"
      image  = local.resolved_image
      cpu    = 0.5
      memory = "1Gi"

      env {
        name  = "CLOUD_PROVIDER"
        value = "azure"
      }

      env {
        name  = "AZURE_CLIENT_ID"
        value = azurerm_user_assigned_identity.app_id.client_id
      }

      env {
        name  = "AZURE_COSMOS_ENDPOINT"
        value = azurerm_cosmosdb_account.cosmos.endpoint
      }

      env {
        name  = "AZURE_COSMOS_DATABASE"
        value = azurerm_cosmosdb_sql_database.db.name
      }

      env {
        name  = "AZURE_COSMOS_CONTAINER"
        value = azurerm_cosmosdb_sql_container.items.name
      }

      env {
        name  = "AZURE_OPENAI_ENDPOINT"
        value = azurerm_cognitive_account.ai.endpoint
      }

      env {
        name  = "AZURE_OPENAI_DEPLOYMENT"
        value = "gpt-4o-mini"
      }

      env {
        name  = "ENABLE_LIVE_LLM"
        value = "false"
      }

      env {
        name  = "ESCALATION_WEBHOOK_URL"
        value = azurerm_logic_app_trigger_http_request.escalation_trigger.callback_url
      }
    }
  }

  ingress {
    external_enabled = true
    target_port      = 8080
    transport        = "auto"

    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  depends_on = [
    azurerm_role_assignment.acr_pull,
    azurerm_role_assignment.cognitive_user,
    azurerm_cosmosdb_sql_role_assignment.app_data_contributor,
  ]
}
