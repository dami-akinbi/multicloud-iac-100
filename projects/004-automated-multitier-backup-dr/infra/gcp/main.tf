locals {
  required_apis = toset([
    "run.googleapis.com",
    "storage.googleapis.com",
    "firestore.googleapis.com",
    "workflows.googleapis.com",
    "artifactregistry.googleapis.com",
    "cloudbuild.googleapis.com",
    "iam.googleapis.com",
  ])
}

resource "random_string" "suffix" {
  length  = 6
  special = false
  upper   = false
}

resource "google_project_service" "apis" {
  for_each           = local.required_apis
  project            = var.project_id
  service            = each.value
  disable_on_destroy = false
}

resource "google_artifact_registry_repository" "repo" {
  location      = var.region
  repository_id = "repo-backup-dr-004"
  description   = "Docker images for Project 004 Automated Multi-Tier Backup & Disaster Recovery"
  format        = "DOCKER"

  depends_on = [google_project_service.apis]
}

resource "google_service_account" "app_sa" {
  account_id   = "sa-backup-004"
  display_name = "Multi-Tier Backup & DR 004 Runtime Service Account"

  depends_on = [google_project_service.apis]
}

resource "google_storage_bucket" "backup_vault" {
  name                        = "bkt-backup-dr-004-${random_string.suffix.result}"
  location                    = "US"
  storage_class               = "STANDARD"
  uniform_bucket_level_access = true
  force_destroy               = true

  versioning {
    enabled = true
  }

  soft_delete_policy {
    retention_duration_seconds = 604800
  }

  lifecycle_rule {
    condition {
      age = 30
    }
    action {
      type          = "SetStorageClass"
      storage_class = "NEARLINE"
    }
  }

  lifecycle_rule {
    condition {
      age = 90
    }
    action {
      type          = "SetStorageClass"
      storage_class = "ARCHIVE"
    }
  }

  depends_on = [google_project_service.apis]
}

resource "google_storage_bucket_iam_member" "sa_bucket_admin" {
  bucket = google_storage_bucket.backup_vault.name
  role   = "roles/storage.objectAdmin"
  member = "serviceAccount:${google_service_account.app_sa.email}"
}

resource "google_project_iam_member" "sa_firestore_user" {
  project = var.project_id
  role    = "roles/datastore.user"
  member  = "serviceAccount:${google_service_account.app_sa.email}"
}

resource "google_firestore_database" "db" {
  project                 = var.project_id
  name                    = "db-backup-004"
  location_id             = var.region
  type                    = "FIRESTORE_NATIVE"
  delete_protection_state = "DELETE_PROTECTION_DISABLED"
  deletion_policy         = "DELETE"

  depends_on = [google_project_service.apis]
}

resource "google_cloud_run_v2_service" "app" {
  name                = var.service_name
  location            = var.region
  ingress             = "INGRESS_TRAFFIC_ALL"
  deletion_protection = false

  template {
    service_account = google_service_account.app_sa.email

    scaling {
      min_instance_count = 0
      max_instance_count = 3
    }

    containers {
      image = var.image_uri

      resources {
        limits = {
          cpu    = "1"
          memory = "512Mi"
        }
        cpu_idle = true
      }

      env {
        name  = "CLOUD_PROVIDER"
        value = "gcp"
      }

      env {
        name  = "GCP_PROJECT_ID"
        value = var.project_id
      }

      env {
        name  = "GCP_BACKUP_BUCKET"
        value = google_storage_bucket.backup_vault.name
      }

      env {
        name  = "FIRESTORE_DATABASE"
        value = google_firestore_database.db.name
      }

      env {
        name  = "DIGEST_WEBHOOK_URL"
        value = var.digest_webhook_url
      }
    }
  }

  depends_on = [
    google_project_service.apis,
    google_storage_bucket_iam_member.sa_bucket_admin,
    google_project_iam_member.sa_firestore_user,
  ]
}

resource "google_cloud_run_v2_service_iam_member" "public_invoker" {
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_service.app.name
  role     = "roles/run.invoker"
  member   = "allUsers"
}

resource "google_workflows_workflow" "daily_digest_automation" {
  name                = "wf-backup-digest-004"
  region              = var.region
  description         = "Automated morning backup verification and administrator summary workflow"
  service_account     = google_service_account.app_sa.email
  deletion_protection = false

  source_contents = <<-EOF
    main:
      params: [args]
      steps:
        - init:
            assign:
              - service_url: '${google_cloud_run_v2_service.app.uri}'
        - trigger_daily_digest:
            call: http.post
            args:
              url: '$${service_url + "/reports/daily-digest"}'
            result: digest_response
        - log_confirmation:
            call: sys.log
            args:
              text: '$${"Daily Backup Digest: " + digest_response.body.headline}'
              severity: "INFO"
        - finish:
            return: '$${digest_response.body}'
  EOF

  depends_on = [google_project_service.apis]
}
