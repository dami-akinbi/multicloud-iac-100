locals {
  required_apis = toset([
    "run.googleapis.com",
    "firestore.googleapis.com",
    "storage.googleapis.com",
    "workflows.googleapis.com",
    "cloudscheduler.googleapis.com",
    "cloudresourcemanager.googleapis.com",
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
  repository_id = "repo-posture-009"
  description   = "Docker images for Project 009 PostureWatch"
  format        = "DOCKER"

  depends_on = [google_project_service.apis]
}

resource "google_service_account" "app_sa" {
  account_id   = "sa-posture-009"
  display_name = "PostureWatch 009 Least-Privilege Runtime SA"

  depends_on = [google_project_service.apis]
}

resource "google_project_iam_member" "sa_firestore_user" {
  project = var.project_id
  role    = "roles/datastore.user"
  member  = "serviceAccount:${google_service_account.app_sa.email}"
}

resource "google_project_iam_member" "sa_workflows_invoker" {
  project = var.project_id
  role    = "roles/workflows.invoker"
  member  = "serviceAccount:${google_service_account.app_sa.email}"
}

resource "google_project_iam_member" "sa_wide_scan" {
  count   = var.enable_wide_scan ? 1 : 0
  project = var.project_id
  role    = "roles/iam.securityReviewer"
  member  = "serviceAccount:${google_service_account.app_sa.email}"
}

resource "google_storage_bucket" "reports" {
  name                        = "gcs-posture009-${var.project_id}-${random_string.suffix.result}"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = true

  depends_on = [google_project_service.apis]
}

resource "google_project_iam_custom_role" "bucket_meta_reader" {
  role_id     = "posture009_bkt_${random_string.suffix.result}"
  title       = "PostureWatch 009 Bucket Metadata Reader"
  description = "Read-only bucket configuration and IAM policy inspection without object content access"
  permissions = ["storage.buckets.get", "storage.buckets.getIamPolicy"]
}

resource "google_project_iam_custom_role" "run_meta_reader" {
  role_id     = "posture009_run_${random_string.suffix.result}"
  title       = "PostureWatch 009 Cloud Run Metadata Reader"
  description = "Read-only Cloud Run service metadata inspection"
  permissions = ["run.services.get"]
}

resource "google_storage_bucket_iam_member" "sa_bucket_meta" {
  bucket = google_storage_bucket.reports.name
  role   = google_project_iam_custom_role.bucket_meta_reader.name
  member = "serviceAccount:${google_service_account.app_sa.email}"
}

resource "google_storage_bucket_iam_member" "sa_report_writer" {
  bucket = google_storage_bucket.reports.name
  role   = "roles/storage.objectCreator"
  member = "serviceAccount:${google_service_account.app_sa.email}"
}

resource "google_storage_bucket_iam_member" "sa_report_reader" {
  bucket = google_storage_bucket.reports.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${google_service_account.app_sa.email}"
}

resource "google_firestore_database" "db" {
  project                 = var.project_id
  name                    = "db-posture-009"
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
        name  = "GCP_BUCKET_NAME"
        value = google_storage_bucket.reports.name
      }
      env {
        name  = "GCP_SERVICE_NAME"
        value = var.service_name
      }
      env {
        name  = "FIRESTORE_DATABASE"
        value = google_firestore_database.db.name
      }
      env {
        name  = "ENABLE_WIDE_SCAN"
        value = tostring(var.enable_wide_scan)
      }
    }
  }

  depends_on = [
    google_project_service.apis,
    google_project_iam_member.sa_firestore_user,
    google_storage_bucket_iam_member.sa_bucket_meta,
  ]
}

resource "google_cloud_run_v2_service_iam_member" "sa_run_meta" {
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_service.app.name
  role     = google_project_iam_custom_role.run_meta_reader.name
  member   = "serviceAccount:${google_service_account.app_sa.email}"
}

resource "google_cloud_run_v2_service_iam_member" "public_invoker" {
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_service.app.name
  role     = "roles/run.invoker"
  member   = "allUsers"
}

resource "google_workflows_workflow" "posture_scan" {
  name                = "wf-posture-scan-009"
  region              = var.region
  description         = "Automated daily read-only posture scan workflow"
  service_account     = google_service_account.app_sa.email
  deletion_protection = false

  source_contents = <<-EOF
    main:
      params: [args]
      steps:
        - run_scan:
            call: http.post
            args:
              url: '${google_cloud_run_v2_service.app.uri}/scans/live'
              body:
                scope: "project_009"
            result: scan_resp
        - log_done:
            call: sys.log
            args:
              text: '$${"PostureWatch Scan Complete: " + scan_resp.body.scan.scan_id}'
              severity: "INFO"
        - finish:
            return: '$${scan_resp.body.scan}'
  EOF

  depends_on = [google_project_service.apis]
}

resource "google_cloud_scheduler_job" "daily_scan" {
  name             = "sch-posture-daily-009"
  region           = var.region
  description      = "Triggers PostureWatch Cloud Workflow daily at 06:00 UTC"
  schedule         = "0 6 * * *"
  time_zone        = "UTC"
  attempt_deadline = "180s"

  http_target {
    http_method = "POST"
    uri         = "https://workflowexecutions.googleapis.com/v1/${google_workflows_workflow.posture_scan.id}/executions"
    body        = base64encode("{}")

    oauth_token {
      service_account_email = google_service_account.app_sa.email
    }
  }

  depends_on = [google_project_iam_member.sa_workflows_invoker]
}