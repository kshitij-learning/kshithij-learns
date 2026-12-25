# One image, two services (B09 decision 3), and the jobs that run before a revision goes live.
# CI deploys new images; Terraform owns everything else about them.
locals {
  common_env = {
    KSHITIJ_ENVIRONMENT           = var.environment
    KSHITIJ_GCP_PROJECT           = local.project
    KSHITIJ_LLM_PROVIDER          = "vertex"
    KSHITIJ_LLM_BATCH_BUCKET      = "${local.name}-llm-batch"
    KSHITIJ_PAPERS_BUCKET         = google_storage_bucket.papers.name
    KSHITIJ_QUEUE_PROVIDER        = "cloud_tasks"
    KSHITIJ_TASKS_LOCATION        = var.region
    KSHITIJ_WORKER_URL            = local.worker_url
    KSHITIJ_TASKS_SERVICE_ACCOUNT = google_service_account.tasks.email
    KSHITIJ_SERVICE_ACCOUNTS = jsonencode([
      google_service_account.tasks.email, google_service_account.smoke.email
    ])
    KSHITIJ_TRACE_EXPORTER   = "cloud_trace"
    KSHITIJ_DB_POOL_MAX_SIZE = tostring(local.env.pool)
  }
  services = {
    "kshitij-api"    = { url = local.api_url, public = true }
    "kshitij-worker" = { url = local.worker_url, public = false }
    "kshitij-chat"   = { url = local.chat_url, public = true } # B32: the chat bulkhead
  }
  # Only the chat service runs the tutor (B32 decision 3); dev caps chat at $5 a day, prod $20 (D10), and 30
  # messages per student (decision 5). The flag is also the tutor's kill switch.
  chat_env = {
    KSHITIJ_TUTOR_ENABLED        = "true"
    KSHITIJ_TUTOR_DAILY_MESSAGES = "30"
    KSHITIJ_LLM_DAILY_CAP_USD    = local.env.chat_daily_cap_usd
    KSHITIJ_MODEL_ARMOR_TEMPLATE = google_model_armor_template.tutor.id
  }
}

resource "google_cloud_run_v2_service" "app" {
  for_each = local.services
  name     = each.key
  location = var.region
  # Behind the load balancer (edge.tf) the services answer only inside the project's network;
  # Cloud Tasks counts as inside.
  ingress             = local.behind_lb ? "INGRESS_TRAFFIC_INTERNAL_ONLY" : "INGRESS_TRAFFIC_ALL"
  deletion_protection = false
  # The organization's domain policy refuses `allUsers`, so the API is made public with Cloud
  # Run's own switch instead (owner, 29 Nov 2026); the app still checks every sign-in. The
  # worker keeps the IAM check: only the Cloud Tasks invoker may call it.
  invoker_iam_disabled = each.value.public

  template {
    service_account = local.runtime_account.email
    scaling {
      min_instance_count = each.key == "kshitij-worker" ? 0 : local.env.min_instances
      max_instance_count = local.env.max_instances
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
    # The canary (tools/canary.py) owns the image, the revision's name and the traffic split.
    ignore_changes = [template[0].containers[0].image, template[0].revision, traffic, client, client_version]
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
          value = var.environment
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
      # Behind the load balancer the API is reachable only from inside the network.
      dynamic "vpc_access" {
        for_each = local.behind_lb ? [1] : []
        content {
          network_interfaces {
            network    = google_compute_network.main.id
            subnetwork = google_compute_subnetwork.run.id
          }
          egress = "ALL_TRAFFIC"
        }
      }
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
