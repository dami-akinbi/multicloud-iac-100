locals {
  required_apis = toset([
    "run.googleapis.com",
    "firestore.googleapis.com",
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
  repository_id = "repo-triage-006"
  description   = "Docker images for Project 006 Intelligent Customer Inquiry & Triage Manager"
  format        = "DOCKER"

  depends_on = [google_project_service.apis]
}

resource "google_service_account" "app_sa" {
  account_id   = "sa-triage-006"
  display_name = "Customer Inquiry & Triage Manager 006 Runtime Service Account"

  depends_on = [google_project_service.apis]
}

resource "google_project_iam_member" "sa_firestore_user" {
  project = var.project_id
  role    = "roles/datastore.user"
  member  = "serviceAccount:${google_service_account.app_sa.email}"
}

resource "google_project_iam_member" "sa_aiplatform_user" {
  project = var.project_id
  role    = "roles/aiplatform.user"
  member  = "serviceAccount:${google_service_account.app_sa.email}"
}

resource "google_firestore_database" "db" {
  project                 = var.project_id
  name                    = "db-triage-006"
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
        name  = "GCP_REGION"
        value = var.region
      }

      env {
        name  = "FIRESTORE_DATABASE"
        value = google_firestore_database.db.name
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
        name  = "ESCALATION_WEBHOOK_URL"
        value = var.escalation_webhook_url
      }
    }
  }

  depends_on = [
    google_project_service.apis,
    google_project_iam_member.sa_firestore_user,
    google_project_iam_member.sa_aiplatform_user,
  ]
}

resource "google_cloud_run_v2_service_iam_member" "public_invoker" {
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_service.app.name
  role     = "roles/run.invoker"
  member   = "allUsers"
}

resource "google_workflows_workflow" "escalation_digest" {
  name                = "wf-triage-escalation-006"
  region              = var.region
  description         = "Automated P1/P2 customer inquiry escalation summary workflow"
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
              url: '$${service_url + "/reports/escalation-summary"}'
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
