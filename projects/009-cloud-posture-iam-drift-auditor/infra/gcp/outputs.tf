output "service_url" {
  description = "Public HTTPS URL of the Cloud Run v2 PostureWatch service"
  value       = google_cloud_run_v2_service.app.uri
}

output "artifact_registry_repo" {
  description = "Artifact Registry Docker repository path"
  value       = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.repo.repository_id}"
}

output "firestore_database" {
  description = "Dedicated Cloud Firestore database name"
  value       = google_firestore_database.db.name
}

output "reports_bucket" {
  description = "GCS bucket storing immutable JSON audit evidence"
  value       = google_storage_bucket.reports.name
}

output "workflow_name" {
  description = "Cloud Workflows daily posture scan resource name"
  value       = google_workflows_workflow.posture_scan.name
}

output "scheduler_job_name" {
  description = "Cloud Scheduler daily trigger job name"
  value       = google_cloud_scheduler_job.daily_scan.name
}