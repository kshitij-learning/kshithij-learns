# One image, two services (B09 decision 3), and the jobs that run before a revision goes live.
# CI deploys new images; Terraform owns everything else about them.
locals {
  common_env = {
    KSHITIJ_ENVIRONMENT           = "dev"
    KSHITIJ_GCP_PROJECT           = var.project
    KSHITIJ_LLM_PROVIDER          = "vertex"
    KSHITIJ_LLM_BATCH_BUCKET      = var.llm_batch_bucket
    KSHITIJ_PAPERS_BUCKET         = google_storage_bucket.papers.name
    KSHITIJ_QUEUE_PROVIDER        = "cloud_tasks"
    KSHITIJ_TASKS_LOCATION        = var.region
    KSHITIJ_WORKER_URL            = local.worker_url
    KSHITIJ_TASKS_SERVICE_ACCOUNT = google_service_account.tasks.email
    KSHITIJ_SERVICE_ACCOUNTS = jsonencode([
      google_service_account.tasks.email, google_service_account.smoke.email
    ])
    KSHITIJ_TRACE_EXPORTER = "cloud_trace"
    # db-f1-micro allows about 25 connections: two services of at most 4 each, plus jobs.
    KSHITIJ_DB_POOL_MAX_SIZE = "4"
  }
  services = {
    "kshitij-api"    = { url = local.api_url, public = true }
    "kshitij-worker" = { url = local.worker_url, public = false }
    "kshitij-chat"   = { url = local.chat_url, public = true } # B32: the chat bulkhead
  }
  # Only the chat service runs the tutor (B32 decision 3); dev caps chat at $5 a day and 30
  # messages per student (decision 5). The flag is also the tutor's kill switch.
  chat_env = {
    KSHITIJ_TUTOR_ENABLED        = "true"
    KSHITIJ_TUTOR_DAILY_MESSAGES = "30"
    KSHITIJ_LLM_DAILY_CAP_USD    = "5"
    KSHITIJ_MODEL_ARMOR_TEMPLATE = google_model_armor_template.tutor.id
  }
}

resource "google_cloud_run_v2_service" "app" {
  for_each            = local.services
  name                = each.key
  location            = var.region
  ingress             = "INGRESS_TRAFFIC_ALL"
  deletion_protection = false
  # The organization's domain policy refuses `allUsers`, so the API is made public with Cloud
  # Run's own switch instead (owner, 29 Nov 2026); the app still checks every sign-in. The
  # worker keeps the IAM check: only the Cloud Tasks invoker may call it.
  invoker_iam_disabled = each.value.public

  template {
    service_account = data.google_service_account.runtime.email
    scaling {
      min_instance_count = 0
      max_instance_count = 1
    }
    vpc_access {
      network_interfaces {
        network    = google_compute_network.main.id
        subnetwork = google_compute_subnetwork.run.id
      }
      egress = "PRIVATE_RANGES_ONLY"
    }
    containers {
      image = local.image
      resources {
        limits = { cpu = "1", memory = "512Mi" }
        # Billed only while handling requests (owner, 26 Nov 2026: least expensive). Queued
        # spans are exported during later requests and when the instance shuts down.
        cpu_idle          = true
        startup_cpu_boost = false
      }
      dynamic "env" {
        for_each = merge(
          local.common_env,
          {
            KSHITIJ_SERVICE_NAME     = each.key
            KSHITIJ_SERVICE_AUDIENCE = each.value.url
          },
          # The API and the chat service serve content (B30, B32); the worker never does.
          each.value.public && var.content_version != "" ? {
            KSHITIJ_CONTENT_VERSION = var.content_version
          } : {},
          each.key == "kshitij-chat" ? local.chat_env : {},
        )
        content {
          name  = env.key
          value = env.value
        }
      }
      env {
        name = "DATABASE_URL"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.db["kshitij-db-app-url"].secret_id
            version = "latest"
          }
        }
      }
      startup_probe {
        http_get {
          path = "/healthz"
        }
        period_seconds    = 2
        failure_threshold = 15
      }
    }
  }

  lifecycle {
    ignore_changes = [template[0].containers[0].image, client, client_version]
  }
  depends_on = [
    google_secret_manager_secret_iam_member.runtime_db,
    google_secret_manager_secret_version.db,
  ]
}

# The worker answers only Cloud Tasks.
resource "google_cloud_run_v2_service_iam_member" "worker_tasks" {
  name     = google_cloud_run_v2_service.app["kshitij-worker"].name
  location = var.region
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.tasks.email}"
}

# Migrations, and the admin commands (service login, app role grants): `python -m <module>`.
resource "google_cloud_run_v2_job" "db" {
  for_each            = { "kshitij-migrate" = ["kshitij.db.migrate", "upgrade", "head"], "kshitij-db-admin" = ["kshitij.db.roles", "--help"] }
  name                = each.key
  location            = var.region
  deletion_protection = false

  template {
    task_count = 1
    template {
      service_account = google_service_account.db_admin.email
      max_retries     = 0
      timeout         = "600s"
      vpc_access {
        network_interfaces {
          network    = google_compute_network.main.id
          subnetwork = google_compute_subnetwork.run.id
        }
        egress = "PRIVATE_RANGES_ONLY"
      }
      containers {
        image   = local.image
        command = ["python", "-m"]
        args    = each.value
        env {
          name  = "DEPLOY_ENVIRONMENT"
          value = "dev"
        }
        env {
          name = "DATABASE_URL"
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.db["kshitij-db-owner-url"].secret_id
              version = "latest"
            }
          }
        }
        env {
          name = "DB_LOGIN_PASSWORD"
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.db["kshitij-db-app-password"].secret_id
              version = "latest"
            }
          }
        }
      }
    }
  }

  lifecycle {
    ignore_changes = [template[0].template[0].containers[0].image, client, client_version]
  }
  depends_on = [
    google_secret_manager_secret_iam_member.db_admin,
    google_secret_manager_secret_version.db,
  ]
}

# The smoke test and the exit demo run inside the project as the smoke account, with its own
# Google-signed token (the domain policy forbids people outside the organization acting as
# it). `gcloud run jobs execute kshitij-smoke --args=demo` runs the demo.
resource "google_cloud_run_v2_job" "smoke" {
  name                = "kshitij-smoke"
  location            = var.region
  deletion_protection = false

  template {
    task_count = 1
    template {
      service_account = google_service_account.smoke.email
      max_retries     = 0
      timeout         = "600s"
      containers {
        image   = local.image
        command = ["python", "-m", "kshitij.ops.smoke"]
        args    = ["smoke"]
        env {
          name  = "API_URL"
          value = local.api_url
        }
        env {
          name  = "CHAT_URL" # B32: one tutor question after each deploy
          value = local.chat_url
        }
      }
    }
  }

  lifecycle {
    ignore_changes = [template[0].template[0].containers[0].image, client, client_version]
  }
}
