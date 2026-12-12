locals {
  required_apis = toset([
    "run.googleapis.com",
    "bigquery.googleapis.com",
    "workflows.googleapis.com",
    "aiplatform.googleapis.com",
    "artifactregistry.googleapis.com",
    "cloudbuild.googleapis.com",
    "iam.googleapis.com",
  ])
}

resource "google_project_service" "apis" {
  for_each           = local.required_apis
  project            = var.project_id
  service            = each.value
  disable_on_destroy = false
}

resource "google_artifact_registry_repository" "repo" {
  location      = var.region
  repository_id = "repo-inventory-007"
  description   = "Docker images for Project 007 AI-Powered Predictive Inventory & Forecasting"
  format        = "DOCKER"

  depends_on = [google_project_service.apis]
}

resource "google_service_account" "app_sa" {
  account_id   = "sa-inventory-007"
  display_name = "Predictive Inventory & Forecasting 007 Runtime Service Account"

  depends_on = [google_project_service.apis]
}

resource "google_project_iam_member" "sa_bq_editor" {
  project = var.project_id
  role    = "roles/bigquery.dataEditor"
  member  = "serviceAccount:${google_service_account.app_sa.email}"
}

resource "google_project_iam_member" "sa_bq_job_user" {
  project = var.project_id
  role    = "roles/bigquery.jobUser"
  member  = "serviceAccount:${google_service_account.app_sa.email}"
}

resource "google_project_iam_member" "sa_aiplatform_user" {
  project = var.project_id
  role    = "roles/aiplatform.user"
  member  = "serviceAccount:${google_service_account.app_sa.email}"
}

resource "google_bigquery_dataset" "dataset" {
  project                    = var.project_id
  dataset_id                 = var.bigquery_dataset
  friendly_name              = "Project 007 Predictive Inventory & Forecasting"
  description                = "On-demand SKU demand velocity and reorder telemetry warehouse"
  location                   = "US"
  delete_contents_on_destroy = true

  depends_on = [google_project_service.apis]
}

resource "google_bigquery_table" "events" {
  project             = var.project_id
  dataset_id          = google_bigquery_dataset.dataset.dataset_id
  table_id            = var.bigquery_table
  deletion_protection = false

  schema = jsonencode([
    {
      name = "event_id"
      type = "STRING"
      mode = "REQUIRED"
    },
    {
      name = "sku_code"
      type = "STRING"
      mode = "REQUIRED"
    },
    {
      name = "event_type"
      type = "STRING"
      mode = "REQUIRED"
    },
    {
      name = "payload_json"
      type = "STRING"
      mode = "NULLABLE"
    },
    {
      name = "event_ts"
      type = "TIMESTAMP"
      mode = "REQUIRED"
    }
  ])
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
        name  = "GCP_REGION"
        value = var.region
      }

      env {
        name  = "BIGQUERY_DATASET"
        value = google_bigquery_dataset.dataset.dataset_id
      }

      env {
        name  = "BIGQUERY_TABLE"
        value = google_bigquery_table.events.table_id
      }

      env {
        name  = "VERTEX_GEMINI_MODEL"
        value = var.vertex_gemini_model
      }

      env {
        name  = "ENABLE_LIVE_LLM"
        value = var.enable_live_llm
      }

      env {
        name  = "REORDER_WEBHOOK_URL"
        value = var.reorder_webhook_url
      }
    }
  }

  depends_on = [
    google_project_service.apis,
    google_project_iam_member.sa_bq_editor,
    google_project_iam_member.sa_bq_job_user,
    google_project_iam_member.sa_aiplatform_user,
    google_bigquery_table.events,
  ]
}

resource "google_cloud_run_v2_service_iam_member" "public_invoker" {
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_service.app.name
  role     = "roles/run.invoker"
  member   = "allUsers"
}

resource "google_workflows_workflow" "procurement_digest" {
  name                = "wf-inventory-reorder-007"
  region              = var.region
  description         = "Automated supply-chain stockout risk & procurement digest workflow"
  service_account     = google_service_account.app_sa.email
  deletion_protection = false

  source_contents = <<-EOF
    main:
      params: [args]
      steps:
        - init:
            assign:
              - service_url: '${google_cloud_run_v2_service.app.uri}'
        - dispatch_digest:
            call: http.post
            args:
              url: '$${service_url + "/reports/procurement-digest"}'
            result: digest_response
        - log_summary:
            call: sys.log
            args:
              text: '$${digest_response.body.headline}'
              severity: "INFO"
        - finish:
            return: '$${digest_response.body}'
  EOF

  depends_on = [google_project_service.apis]
}
