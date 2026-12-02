# B40: sign-in for people (Identity Platform) and the web app (Next.js on Cloud Run, D11).
#
# Dev signs in with phone OTP restricted to test phone numbers (D8's demo proposal): no SMS is
# sent and nothing is charged. Real numbers, consent and the age gate wait for D8. Enabling
# Identity Platform upgrades the project for good (owner approved, 1 Dec 2026).

locals {
  web_url   = "https://kshitij-web-${var.project_number}.${var.region}.run.app"
  web_image = var.web_image
  # A fictional number (the 555-01xx range); its code is random and lives in Secret Manager.
  test_phone = "+16505550101"
  # B45: the Demo 1 accounts, each on its own test number (account id => number).
  demo_phones = {
    "demo-student-asha"  = "+16505550102"
    "demo-student-fresh" = "+16505550103"
    "demo-admin"         = "+16505550104"
  }
}

resource "google_project_service" "identity" {
  for_each           = toset(["identitytoolkit.googleapis.com", "apikeys.googleapis.com"])
  service            = each.value
  disable_on_destroy = false
}

resource "random_password" "test_phone_code" {
  length  = 6
  lower   = false
  upper   = false
  special = false
}

resource "random_password" "demo_code" {
  for_each = local.demo_phones
  length   = 6
  lower    = false
  upper    = false
  special  = false
}

resource "google_identity_platform_config" "default" {
  project                    = var.project
  autodelete_anonymous_users = true
  authorized_domains         = ["localhost", trimprefix(local.web_url, "https://")]

  # Identity Platform refuses even test numbers outside its SMS allowlist. Only the test
  # number's country is allowed; a real number there still needs a reCAPTCHA token, which the
  # dev client never sends, so no real SMS goes out.
  sms_region_config {
    allowlist_only {
      allowed_regions = ["US"]
    }
  }

  sign_in {
    email { # off, as Google stores it; stated so plans show no drift
      enabled           = false
      password_required = false
    }
    phone_number {
      enabled = true
      test_phone_numbers = merge(
        { (local.test_phone) = random_password.test_phone_code.result },
        { for uid, phone in local.demo_phones : phone => random_password.demo_code[uid].result },
      )
    }
  }
  depends_on = [google_project_service.identity]
}

# The test number's code, for the owner and the local Playwright run; never in git.
resource "google_secret_manager_secret" "test_phone" {
  secret_id = "kshitij-dev-test-phone"
  replication {
    auto {}
  }
  depends_on = [google_project_service.apis]
}

resource "google_secret_manager_secret_version" "test_phone" {
  secret = google_secret_manager_secret.test_phone.id
  secret_data = jsonencode({
    phone = local.test_phone
    code  = random_password.test_phone_code.result
  })
}

# The demo accounts' numbers and codes (B45): read by the owner's account command and by the
# Demo 1 recording, never written to git.
resource "google_secret_manager_secret" "demo_accounts" {
  secret_id = "kshitij-dev-demo-accounts"
  replication {
    auto {}
  }
  depends_on = [google_project_service.apis]
}

resource "google_secret_manager_secret_version" "demo_accounts" {
  secret = google_secret_manager_secret.demo_accounts.id
  secret_data = jsonencode({
    for uid, phone in local.demo_phones : uid => {
      phone = phone
      code  = random_password.demo_code[uid].result
    }
  })
}

resource "google_secret_manager_secret_iam_member" "deployer_demo_accounts" {
  secret_id = google_secret_manager_secret.demo_accounts.id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.deployer.email}"
}

# The browser key the Firebase SDK sends. It is visible to anyone who loads the page and
# grants no data access: it may call only the sign-in APIs, only from the web app's origins.
resource "google_apikeys_key" "web" {
  name         = "kshitij-web"
  display_name = "kshitij web sign-in (browser)"
  restrictions {
    api_targets {
      service = "identitytoolkit.googleapis.com"
    }
    api_targets {
      service = "securetoken.googleapis.com"
    }
    browser_key_restrictions {
      allowed_referrers = ["${local.web_url}/*", "http://localhost:3000/*"]
    }
  }
  depends_on = [google_project_service.identity]
}

# The web app's own identity: it reads nothing in the project, so it holds no roles.
resource "google_service_account" "web" {
  account_id   = "kshitij-web"
  display_name = "Web app (Next.js): no project roles"
}

resource "google_service_account_iam_member" "deployer_acts_as_web" {
  service_account_id = google_service_account.web.name
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${google_service_account.deployer.email}"
}

resource "google_cloud_run_v2_service" "web" {
  name                 = "kshitij-web"
  location             = var.region
  ingress              = "INGRESS_TRAFFIC_ALL"
  deletion_protection  = false
  invoker_iam_disabled = true # public, as the API (the domain policy refuses allUsers)

  template {
    service_account = google_service_account.web.email
    scaling {
      min_instance_count = 0
      max_instance_count = 1
    }
    containers {
      image = local.web_image
      ports {
        container_port = 3000
      }
      resources {
        limits            = { cpu = "1", memory = "512Mi" }
        cpu_idle          = true
        startup_cpu_boost = false
      }
      # Read at request time, so one image serves every environment.
      dynamic "env" {
        for_each = {
          KSHITIJ_API_URL            = local.api_url
          KSHITIJ_CHAT_URL           = local.chat_url # B43: the tutor's routes go to the chat bulkhead
          KSHITIJ_FIREBASE_API_KEY   = google_apikeys_key.web.key_string
          KSHITIJ_FIREBASE_PROJECT   = var.project
          KSHITIJ_AUTH_TEST_NUMBERS  = "true" # dev: test numbers only, no reCAPTCHA
          KSHITIJ_DEPLOY_ENVIRONMENT = "dev"
        }
        content {
          name  = env.key
          value = env.value
        }
      }
      startup_probe {
        http_get {
          path = "/api/health"
        }
        period_seconds    = 2
        failure_threshold = 15
      }
    }
  }

  lifecycle {
    ignore_changes = [template[0].containers[0].image, client, client_version]
  }
  depends_on = [google_project_service.apis]
}

# After every deploy, CI signs in with the test number and plays the student loop against
# dev (B42 decision 2). The deployer may read this one secret, and no other.
resource "google_secret_manager_secret_iam_member" "deployer_test_phone" {
  secret_id = google_secret_manager_secret.test_phone.id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.deployer.email}"
}
