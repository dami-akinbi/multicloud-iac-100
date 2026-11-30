output "service_url" {
  description = "Public HTTPS URL of the Cloud Run v2 Cost Visibility & Alerting service"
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

output "bigquery_table" {
  description = "Fully qualified BigQuery cost analytics table ID"
  value       = "${var.project_id}.${google_bigquery_dataset.finops.dataset_id}.${google_bigquery_table.cost_records.table_id}"
}

output "workflow_name" {
  description = "Cloud Workflows weekly FinOps delta automation workflow"
  value       = google_workflows_workflow.weekly_finops_automation.name
}
