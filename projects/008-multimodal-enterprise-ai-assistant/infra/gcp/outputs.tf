output "service_url" {
  description = "Public HTTPS URL of the Cloud Run v2 Multimodal Enterprise AI Assistant service"
  value       = google_cloud_run_v2_service.app.uri
}

output "artifact_registry_repo" {
  description = "Artifact Registry Docker repository path"
  value       = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.repo.repository_id}"
}

output "firestore_database" {
  description = "Firestore Native database storing conversation turns and Stats-for-Nerds telemetry"
  value       = google_firestore_database.db.name
}

output "assets_bucket" {
  description = "Cloud Storage bucket storing uploaded documents and generated studio images"
  value       = google_storage_bucket.assets.name
}
