locals {
  required_apis = toset([
    "run.googleapis.com",
    "firestore.googleapis.com",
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
  repository_id = "repo-uptime-005"
  description   = "Docker images for Project 005 Website Uptime & Content Integrity Monitor"
  format        = "DOCKER"

  depends_on = [google_project_service.apis]
}

resource "google_service_account" "app_sa" {
  account_id   = "sa-uptime-005"
  display_name = "Website Uptime & Content Monitor 005 Runtime Service Account"

  depends_on = [google_project_service.apis]
}

resource "google_project_iam_member" "sa_firestore_user" {
  project = var.project_id
  role    = "roles/datastore.user"
  member  = "serviceAccount:${google_service_account.app_sa.email}"
}

resource "google_firestore_database" "db" {
  project                 = var.project_id
  name                    = "db-uptime-005"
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
        name  = "FIRESTORE_DATABASE"
        value = google_firestore_database.db.name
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
  ]
}

resource "google_cloud_run_v2_service_iam_member" "public_invoker" {
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_service.app.name
  role     = "roles/run.invoker"
  member   = "allUsers"
}

resource "google_workflows_workflow" "synthetic_sweep" {
  name                = "wf-uptime-sweep-005"
  region              = var.region
  description         = "Automated synthetic website uptime, latency SLA, and content-integrity sweep workflow"
  service_account     = google_service_account.app_sa.email
  deletion_protection = false

  source_contents = <<-EOF
    main:
      params: [args]
      steps:
        - init:
            assign:
              - service_url: '${google_cloud_run_v2_service.app.uri}'
        - execute_sweep:
            call: http.post
            args:
              url: '$${service_url + "/sweeps/run"}'
            result: sweep_response
        - log_sweep_summary:
            call: sys.log
            args:
              text: '$${"Synthetic Sweep Completed — Checked: " + string(sweep_response.body.checked_count) + ", Incidents: " + string(sweep_response.body.incidents_triggered)}'
              severity: "INFO"
        - finish:
            return: '$${sweep_response.body}'
  EOF

  depends_on = [google_project_service.apis]
}

resource "google_monitoring_alert_policy" "http_5xx_alert" {
  display_name = "Project 005 - Uptime Monitor 5xx Error Alert"
  combiner     = "OR"

  conditions {
    display_name = "Cloud Run 5xx Response Rate"

    condition_threshold {
      filter          = "metric.type=\"run.googleapis.com/request_count\" AND resource.type=\"cloud_run_revision\" AND resource.label.\"service_name\"=\"${var.service_name}\" AND metric.label.\"response_code_class\"=\"5xx\""
      duration        = "60s"
      comparison      = "COMPARISON_GT"
      threshold_value = 0

      aggregations {
        alignment_period   = "60s"
        per_series_aligner = "ALIGN_RATE"
      }
    }
  }

  depends_on = [google_project_service.apis]
}
