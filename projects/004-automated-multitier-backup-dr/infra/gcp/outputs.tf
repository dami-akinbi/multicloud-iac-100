output "service_url" {
  description = "Public HTTPS URL of the Cloud Run v2 Multi-Tier Backup & DR service"
  value       = google_cloud_run_v2_service.app.uri
}

output "artifact_registry_repo" {
  description = "Artifact Registry Docker repository path"
  value       = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.repo.repository_id}"
}

output "backup_bucket_name" {
  description = "Geo-redundant multi-region Cloud Storage backup bucket with versioning and 30d/90d lifecycle rules"
  value       = google_storage_bucket.backup_vault.name
}

output "firestore_database" {
  description = "Dedicated Cloud Firestore database name"
  value       = google_firestore_database.db.name
}

output "workflow_name" {
  description = "Cloud Workflows daily morning backup verification workflow"
  value       = google_workflows_workflow.daily_digest_automation.name
}
