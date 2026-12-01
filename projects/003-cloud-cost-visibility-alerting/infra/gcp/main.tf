locals {
  required_apis = toset([
    "run.googleapis.com",
    "firestore.googleapis.com",
    "bigquery.googleapis.com",
    "workflows.googleapis.com",
    "monitoring.googleapis.com",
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
  repository_id = "repo-finops-003"
  description   = "Docker images for Project 003 Cloud Cost Visibility & Alerting Dashboard"
  format        = "DOCKER"

  depends_on = [google_project_service.apis]
}

resource "google_service_account" "app_sa" {
  account_id   = "sa-finops-003"
  display_name = "Cloud Cost Visibility 003 Runtime Service Account"

  depends_on = [google_project_service.apis]
}

resource "google_project_iam_member" "sa_firestore_user" {
  project = var.project_id
  role    = "roles/datastore.user"
  member  = "serviceAccount:${google_service_account.app_sa.email}"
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

resource "google_firestore_database" "db" {
  project                 = var.project_id
  name                    = "db-finops-003"
  location_id             = var.region
  type                    = "FIRESTORE_NATIVE"
  delete_protection_state = "DELETE_PROTECTION_DISABLED"
  deletion_policy         = "DELETE"

  depends_on = [google_project_service.apis]
}

resource "google_bigquery_dataset" "finops" {
  dataset_id                 = "finops_analytics_003"
  friendly_name              = "Project 003 FinOps Cost Analytics"
  description                = "Categorized cloud spend records for Project 003"
  location                   = "US"
  delete_contents_on_destroy = true

  depends_on = [google_project_service.apis]
}

resource "google_bigquery_table" "cost_records" {
  dataset_id          = google_bigquery_dataset.finops.dataset_id
  table_id            = "cost_records"
  deletion_protection = false

  schema = jsonencode([
    {
      name = "record_id"
      type = "STRING"
      mode = "REQUIRED"
    },
    {
      name = "raw_service"
      type = "STRING"
      mode = "REQUIRED"
    },
    {
      name = "business_category"
      type = "STRING"
      mode = "REQUIRED"
    },
    {
      name = "amount_usd"
      type = "FLOAT"
      mode = "REQUIRED"
    },
    {
      name = "cost_center"
      type = "STRING"
      mode = "NULLABLE"
    },
    {
      name = "recorded_at"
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
    service_account     = google_service_account.app_sa.email
    deletion_protection = false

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
        name  = "FIRESTORE_DATABASE"
        value = google_firestore_database.db.name
      }

      env {
        name  = "BIGQUERY_DATASET"
        value = google_bigquery_dataset.finops.dataset_id
      }

      env {
        name  = "BIGQUERY_TABLE"
        value = google_bigquery_table.cost_records.table_id
      }

      env {
        name  = "ALERT_WEBHOOK_URL"
        value = var.alert_webhook_url
      }
    }
  }

  depends_on = [
    google_project_service.apis,
    google_project_iam_member.sa_firestore_user,
    google_project_iam_member.sa_bq_editor,
    google_project_iam_member.sa_bq_job_user,
  ]
}

resource "google_cloud_run_v2_service_iam_member" "public_invoker" {
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_service.app.name
  role     = "roles/run.invoker"
  member   = "allUsers"
}

resource "google_workflows_workflow" "weekly_finops_automation" {
  name                = "wf-finops-weekly-delta-003"
  region              = var.region
  description         = "Automated weekly FinOps cost delta and threshold reporting workflow"
  service_account     = google_service_account.app_sa.email
  deletion_protection = false

  source_contents = <<-EOF
    main:
      params: [args]
      steps:
        - init:
            assign:
              - service_url: "${google_cloud_run_v2_service.app.uri}"
              - baseline_usd: '$${default(map.get(args, "prior_week_baseline_usd"), 42.0)}'
        - trigger_weekly_delta:
            call: http.post
            args:
              url: '$${service_url + "/reports/weekly-delta"}'
              body:
                prior_week_baseline_usd: '$${baseline_usd}'
            result: delta_response
        - log_executive_summary:
            call: sys.log
            args:
              text: '$${"Weekly FinOps Delta Report: " + delta_response.body.headline}'
              severity: "INFO"
        - finish:
            return: '$${delta_response.body}'
  EOF

  depends_on = [google_project_service.apis]
}

resource "google_monitoring_dashboard" "finops_dashboard" {
  dashboard_json = jsonencode({
    displayName = "Project 003 - Cloud Cost Visibility & FinOps Telemetry"
    gridLayout = {
      columns = "2"
      widgets = [
        {
          title = "FinOps API Request Volume"
          xyChart = {
            dataSets = [
              {
                timeSeriesQuery = {
                  timeSeriesFilter = {
                    filter = "metric.type=\"run.googleapis.com/request_count\" resource.type=\"cloud_run_revision\" resource.label.\"service_name\"=\"${var.service_name}\""
                    aggregation = {
                      alignmentPeriod  = "60s"
                      perSeriesAligner = "ALIGN_RATE"
                    }
                  }
                }
                plotType = "LINE"
              }
            ]
          }
        },
        {
          title = "FinOps API 95th Percentile Latency"
          xyChart = {
            dataSets = [
              {
                timeSeriesQuery = {
                  timeSeriesFilter = {
                    filter = "metric.type=\"run.googleapis.com/request_latencies\" resource.type=\"cloud_run_revision\" resource.label.\"service_name\"=\"${var.service_name}\""
                    aggregation = {
                      alignmentPeriod  = "60s"
                      perSeriesAligner = "ALIGN_PERCENTILE_95"
                    }
                  }
                }
                plotType = "LINE"
              }
            ]
          }
        }
      ]
    }
  })

  depends_on = [google_project_service.apis]
}
