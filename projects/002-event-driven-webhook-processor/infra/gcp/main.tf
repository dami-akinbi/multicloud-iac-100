locals {
  required_apis = toset([
    "run.googleapis.com",
    "pubsub.googleapis.com",
    "firestore.googleapis.com",
    "artifactregistry.googleapis.com",
    "cloudbuild.googleapis.com",
    "iam.googleapis.com",
  ])
}

data "google_project" "current" {
  project_id = var.project_id
}

resource "google_project_service" "apis" {
  for_each           = local.required_apis
  project            = var.project_id
  service            = each.value
  disable_on_destroy = false
}

resource "google_artifact_registry_repository" "repo" {
  location      = var.region
  repository_id = "repo-webhook-002"
  description   = "Docker images for Project 002 Event-Driven Webhook Processor"
  format        = "DOCKER"

  depends_on = [google_project_service.apis]
}

resource "google_service_account" "app_sa" {
  account_id   = "sa-webhook-002"
  display_name = "Webhook Processor 002 Runtime Service Account"

  depends_on = [google_project_service.apis]
}

resource "google_project_iam_member" "sa_firestore_user" {
  project = var.project_id
  role    = "roles/datastore.user"
  member  = "serviceAccount:${google_service_account.app_sa.email}"
}

resource "google_project_iam_member" "sa_pubsub_publisher" {
  project = var.project_id
  role    = "roles/pubsub.publisher"
  member  = "serviceAccount:${google_service_account.app_sa.email}"
}

resource "google_firestore_database" "db" {
  project                 = var.project_id
  name                    = "db-webhook-002"
  location_id             = var.region
  type                    = "FIRESTORE_NATIVE"
  delete_protection_state = "DELETE_PROTECTION_DISABLED"
  deletion_policy         = "DELETE"

  depends_on = [google_project_service.apis]
}

resource "google_pubsub_topic" "webhooks" {
  name = "topic-webhooks-002"

  depends_on = [google_project_service.apis]
}

resource "google_pubsub_topic" "dead_letter" {
  name = "topic-webhooks-dlq-002"

  depends_on = [google_project_service.apis]
}

# Allow Google-managed Pub/Sub service agent to forward failed messages to the Dead-Letter Topic
resource "google_service_account_iam_member" "pubsub_token_creator" {
  service_account_id = google_service_account.app_sa.name
  role               = "roles/iam.serviceAccountTokenCreator"
  member             = "serviceAccount:service-${data.google_project.current.number}@gcp-sa-pubsub.iam.gserviceaccount.com"
}

resource "google_pubsub_topic_iam_member" "pubsub_dlq_publisher" {
  topic  = google_pubsub_topic.dead_letter.name
  role   = "roles/pubsub.publisher"
  member = "serviceAccount:service-${data.google_project.current.number}@gcp-sa-pubsub.iam.gserviceaccount.com"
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
        name  = "PUBSUB_TOPIC_ID"
        value = google_pubsub_topic.webhooks.name
      }

      env {
        name  = "FIRESTORE_DATABASE"
        value = google_firestore_database.db.name
      }

      env {
        name  = "FIRESTORE_COLLECTION"
        value = "webhook_events"
      }

      env {
        name  = "WEBHOOK_SECRET"
        value = var.webhook_secret
      }
    }
  }

  depends_on = [
    google_project_service.apis,
    google_project_iam_member.sa_firestore_user,
    google_project_iam_member.sa_pubsub_publisher,
  ]
}

resource "google_cloud_run_v2_service_iam_member" "public_invoker" {
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_service.app.name
  role     = "roles/run.invoker"
  member   = "allUsers"
}

resource "google_pubsub_subscription" "worker_push" {
  name                 = "sub-webhooks-002"
  topic                = google_pubsub_topic.webhooks.id
  ack_deadline_seconds = 20

  push_config {
    push_endpoint = "${google_cloud_run_v2_service.app.uri}/workers/pubsub"

    oidc_token {
      service_account_email = google_service_account.app_sa.email
    }
  }

  dead_letter_policy {
    dead_letter_topic     = google_pubsub_topic.dead_letter.id
    max_delivery_attempts = 5
  }

  retry_policy {
    minimum_backoff = "1s"
    maximum_backoff = "5s"
  }

  depends_on = [
    google_service_account_iam_member.pubsub_token_creator,
    google_pubsub_topic_iam_member.pubsub_dlq_publisher,
    google_cloud_run_v2_service_iam_member.public_invoker,
  ]
}

# Allow Google-managed Pub/Sub service agent to ack/pull messages when forwarding to DLQ
resource "google_pubsub_subscription_iam_member" "pubsub_dlq_subscriber" {
  subscription = google_pubsub_subscription.worker_push.name
  role         = "roles/pubsub.subscriber"
  member       = "serviceAccount:service-${data.google_project.current.number}@gcp-sa-pubsub.iam.gserviceaccount.com"
}

resource "google_pubsub_subscription" "dlq_push" {
  name                 = "sub-webhooks-dlq-002"
  topic                = google_pubsub_topic.dead_letter.id
  ack_deadline_seconds = 20

  push_config {
    push_endpoint = "${google_cloud_run_v2_service.app.uri}/workers/dlq-sink"

    oidc_token {
      service_account_email = google_service_account.app_sa.email
    }
  }

  depends_on = [google_cloud_run_v2_service_iam_member.public_invoker]
}
