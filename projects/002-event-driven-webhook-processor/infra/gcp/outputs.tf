output "service_url" {
  description = "Public HTTPS URL of the Cloud Run v2 Webhook Processor service"
  value       = google_cloud_run_v2_service.app.uri
}

output "artifact_registry_repo" {
  description = "Artifact Registry Docker repository path"
  value       = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.repo.repository_id}"
}

output "pubsub_topic" {
  description = "Primary Cloud Pub/Sub ingestion topic name"
  value       = google_pubsub_topic.webhooks.name
}

output "pubsub_dead_letter_topic" {
  description = "Dead-Letter Cloud Pub/Sub topic name"
  value       = google_pubsub_topic.dead_letter.name
}

output "firestore_database" {
  description = "Dedicated Cloud Firestore database name"
  value       = google_firestore_database.db.name
}
