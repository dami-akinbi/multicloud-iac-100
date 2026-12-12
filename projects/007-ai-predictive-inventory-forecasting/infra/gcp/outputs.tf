output "service_url" {
  description = "Public HTTPS URL of the Cloud Run v2 Predictive Inventory & Forecasting service"
  value       = google_cloud_run_v2_service.app.uri
}

output "artifact_registry_repo" {
  description = "Artifact Registry Docker repository path"
  value       = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.repo.repository_id}"
}

output "bigquery_dataset" {
  description = "BigQuery dataset ID storing SKU demand forecast events"
  value       = google_bigquery_dataset.dataset.dataset_id
}

output "bigquery_table" {
  description = "BigQuery table ID storing append-only SKU events"
  value       = google_bigquery_table.events.table_id
}

output "workflow_name" {
  description = "Cloud Workflows procurement digest workflow"
  value       = google_workflows_workflow.procurement_digest.name
}
