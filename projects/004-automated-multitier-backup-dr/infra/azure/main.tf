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
  name                = "id-backup004"
  location            = azurerm_resource_group.rg.location
  resource_group_name = azurerm_resource_group.rg.name
}

resource "azurerm_container_registry" "acr" {
  name                = "acrbackup004${random_string.suffix.result}"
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

resource "azurerm_storage_account" "backup_vault" {
  name                     = "stbackup004${random_string.suffix.result}"
  resource_group_name      = azurerm_resource_group.rg.name
  location                 = azurerm_resource_group.rg.location
  account_tier             = "Standard"
  account_replication_type = "GRS"

  blob_properties {
    versioning_enabled = true

    delete_retention_policy {
      days = 7
    }

    container_delete_retention_policy {
      days = 7
    }
  }
}

resource "azurerm_storage_container" "vault_containers" {
  for_each           = toset(["documents", "database-dumps", "app-assets"])
  name               = each.value
  storage_account_id = azurerm_storage_account.backup_vault.id
}

resource "azurerm_storage_management_policy" "lifecycle" {
  storage_account_id = azurerm_storage_account.backup_vault.id

  rule {
    name    = "tier-hot-to-cool-to-archive"
    enabled = true

    filters {
      blob_types = ["blockBlob"]
    }

    actions {
      base_blob {
        tier_to_cool_after_days_since_modification_greater_than    = 30
        tier_to_archive_after_days_since_modification_greater_than = 90
      }
    }
  }
}

resource "azurerm_role_assignment" "blob_contributor" {
  scope                = azurerm_storage_account.backup_vault.id
  role_definition_name = "Storage Blob Data Contributor"
  principal_id         = azurerm_user_assigned_identity.app_id.principal_id
}

resource "azurerm_log_analytics_workspace" "law" {
  name                = "law-backup004-${random_string.suffix.result}"
  location            = azurerm_resource_group.rg.location
  resource_group_name = azurerm_resource_group.rg.name
  sku                 = "PerGB2018"
  retention_in_days   = 30
}

resource "azurerm_logic_app_workflow" "daily_digest" {
  name                = "logic-backup-digest-004"
  location            = azurerm_resource_group.rg.location
  resource_group_name = azurerm_resource_group.rg.name
}

resource "azurerm_logic_app_trigger_http_request" "digest_trigger" {
  name         = "When_morning_backup_digest_is_dispatched"
  logic_app_id = azurerm_logic_app_workflow.daily_digest.id

  schema = jsonencode({
    type = "object"
    properties = {
      digest_id               = { type = "string" }
      total_files_protected   = { type = "integer" }
      total_version_snapshots = { type = "integer" }
      headline                = { type = "string" }
      html_email_body         = { type = "string" }
    }
  })
}

resource "azurerm_cosmosdb_account" "cosmos" {
  name                = "cosmos-backup004-${random_string.suffix.result}"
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
  name                = "backupdb"
  resource_group_name = azurerm_resource_group.rg.name
  account_name        = azurerm_cosmosdb_account.cosmos.name
}

resource "azurerm_cosmosdb_sql_container" "items" {
  name                = "backup_items"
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
  name                       = "cae-backup004"
  location                   = azurerm_resource_group.rg.location
  resource_group_name        = azurerm_resource_group.rg.name
  log_analytics_workspace_id = azurerm_log_analytics_workspace.law.id
}

locals {
  is_bootstrap_image = startswith(var.image_tag, "mcr.microsoft.com/")
  resolved_image     = local.is_bootstrap_image ? var.image_tag : "${azurerm_container_registry.acr.login_server}/${var.image_tag}"
}

resource "azurerm_container_app" "app" {
  name                         = "ca-backup004"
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
      name   = "backup-dr"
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
        name  = "AZURE_STORAGE_ACCOUNT_URL"
        value = azurerm_storage_account.backup_vault.primary_blob_endpoint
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
        name  = "DIGEST_WEBHOOK_URL"
        value = azurerm_logic_app_trigger_http_request.digest_trigger.callback_url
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
    azurerm_role_assignment.blob_contributor,
    azurerm_cosmosdb_sql_role_assignment.app_data_contributor,
    azurerm_storage_container.vault_containers,
  ]
}
