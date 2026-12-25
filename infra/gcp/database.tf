# Dev has the least expensive instance (owner, 26 Nov 2026): shared-core db-f1-micro on HDD,
# about $9.20 + $1.10 a month at Mumbai list prices. Shared core has no SLA and about 0.6 GB
# of memory, so each service keeps a small pool. PostgreSQL 16, as in local Docker and CI.
resource "google_sql_database_instance" "main" {
  name                = "${local.name}-pg16"
  database_version    = "POSTGRES_16"
  region              = var.region
  deletion_protection = true

  settings {
    edition                     = "ENTERPRISE"
    tier                        = local.env.db.tier
    availability_type           = local.env.db.availability
    disk_type                   = local.env.db.disk
    disk_size                   = 10
    disk_autoresize             = true
    deletion_protection_enabled = true

    ip_configuration {
      ipv4_enabled    = false
      private_network = google_compute_network.main.id
      ssl_mode        = "ENCRYPTED_ONLY"
    }

    backup_configuration {
      enabled    = true
      start_time = "20:30" # 02:00 IST
      # Null, not false, where it is off: dev's instance was made without the setting.
      point_in_time_recovery_enabled = local.env.db.point_in_time ? true : null
      backup_retention_settings {
        retained_backups = local.env.db.backups
      }
    }

    maintenance_window {
      day  = 7 # Sunday
      hour = 21
    }

    insights_config {
      query_insights_enabled = true
    }
  }

  depends_on = [google_service_networking_connection.services]
}

resource "google_sql_database" "kshitij" {
  name     = "kshitij"
  instance = google_sql_database_instance.main.name
}

# The schema owner, used only by the migration and admin jobs. The services log in as
# `kshitij_app`, which the admin job creates inside studio_api_role (migration 0012).
resource "random_password" "owner" {
  length  = 32
  special = false
}

resource "random_password" "app" {
  length  = 32
  special = false
}

resource "google_sql_user" "owner" {
  name     = "kshitij_owner"
  instance = google_sql_database_instance.main.name
  password = random_password.owner.result
}

locals {
  db_host = google_sql_database_instance.main.private_ip_address
  # sslmode=require: the instance accepts encrypted connections only.
  owner_url = "postgresql://kshitij_owner:${random_password.owner.result}@${local.db_host}:5432/kshitij?sslmode=require"
  app_url   = "postgresql://kshitij_app:${random_password.app.result}@${local.db_host}:5432/kshitij?sslmode=require"
}

resource "google_secret_manager_secret" "db" {
  for_each  = toset(["kshitij-db-owner-url", "kshitij-db-app-url", "kshitij-db-app-password"])
  secret_id = each.value
  replication {
    user_managed {
      replicas {
        location = var.region
      }
    }
  }
  depends_on = [google_project_service.apis]
}

resource "google_secret_manager_secret_version" "db" {
  for_each = {
    "kshitij-db-owner-url"    = local.owner_url
    "kshitij-db-app-url"      = local.app_url
    "kshitij-db-app-password" = random_password.app.result
  }
  secret      = google_secret_manager_secret.db[each.key].id
  secret_data = each.value
}
