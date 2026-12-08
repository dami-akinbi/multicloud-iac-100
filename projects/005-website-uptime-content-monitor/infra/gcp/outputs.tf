output "service_url" {
  description = "Public HTTPS URL of the Cloud Run v2 Website Uptime & Content Monitor service"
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

output "workflow_name" {
  description = "Cloud Workflows synthetic uptime sweep workflow"
  value       = google_workflows_workflow.synthetic_sweep.name
}

output "alert_policy_name" {
  description = "Cloud Monitoring alert policy resource name"
  value       = google_monitoring_alert_policy.http_5xx_alert.name
}
