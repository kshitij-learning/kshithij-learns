# B40: sign-in for people (Identity Platform) and the web app (Next.js on Cloud Run, D11).
#
# Dev signs in with phone OTP restricted to test phone numbers (D8's demo proposal): no SMS is
# sent and nothing is charged. Real numbers, consent and the age gate wait for D8. Enabling
# Identity Platform upgrades the project for good (owner approved, 1 Dec 2026). Prod has no test
# numbers and no phone sign-in at all, so nobody can sign in there until D8 is decided.

locals {
  web_url   = "https://kshitij-web-${local.project_number}.${var.region}.run.app"
  web_image = var.web_image
  web_host  = local.behind_lb ? local.domain : trimprefix(local.web_url, "https://")
  # A fictional number (the 555-01xx range); its code is random and lives in Secret Manager.
  test_phone = "+16505550101"
  # B45: the Demo 1 accounts, each on its own test number (account id => number).
  demo_phones = local.env.test_sign_in ? {
    "demo-student-asha"  = "+16505550102"
    "demo-student-fresh" = "+16505550103"
    "demo-admin"         = "+16505550104"
  } : {}
  test = local.env.test_sign_in ? 1 : 0 # how many of each test-sign-in resource
}

resource "google_project_service" "identity" {
  for_each           = toset(["identitytoolkit.googleapis.com", "apikeys.googleapis.com"])
  service            = each.value
  disable_on_destroy = false
}

resource "random_password" "test_phone_code" {
  count   = local.test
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
  project                    = local.project
  autodelete_anonymous_users = true
  authorized_domains         = concat(local.is_dev ? ["localhost"] : [], [local.web_host])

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
      enabled = local.env.test_sign_in
      test_phone_numbers = merge(
        { for code in random_password.test_phone_code[*].result : local.test_phone => code },
        { for uid, phone in local.demo_phones : phone => random_password.demo_code[uid].result },
      )
    }
  }
  depends_on = [google_project_service.identity]
}

# The test number's code, for the owner and the local Playwright run; never in git.
resource "google_secret_manager_secret" "test_phone" {
  count     = local.test
  secret_id = "${local.name}-test-phone"
  replication {
    auto {}
  }
  depends_on = [google_project_service.apis]
}

resource "google_secret_manager_secret_version" "test_phone" {
  count  = local.test
  secret = google_secret_manager_secret.test_phone[0].id
  secret_data = jsonencode({
    phone = local.test_phone
    code  = random_password.test_phone_code[0].result
  })
}

# The demo accounts' numbers and codes (B45): read by the owner's account command and by the
# Demo 1 recording, never written to git.
resource "google_secret_manager_secret" "demo_accounts" {
  count     = local.test
  secret_id = "${local.name}-demo-accounts"
  replication {
    auto {}
  }
  depends_on = [google_project_service.apis]
}

resource "google_secret_manager_secret_version" "demo_accounts" {
  count  = local.test
  secret = google_secret_manager_secret.demo_accounts[0].id
  secret_data = jsonencode({
    for uid, phone in local.demo_phones : uid => {
      phone = phone
      code  = random_password.demo_code[uid].result
    }
  })
}

resource "google_secret_manager_secret_iam_member" "deployer_demo_accounts" {
  count     = local.test
  secret_id = google_secret_manager_secret.demo_accounts[0].id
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
      allowed_referrers = concat(["https://${local.web_host}/*"], local.is_dev ? ["http://localhost:3000/*"] : [])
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
  ingress              = local.behind_lb ? "INGRESS_TRAFFIC_INTERNAL_LOAD_BALANCER" : "INGRESS_TRAFFIC_ALL"
  deletion_protection  = false
  invoker_iam_disabled = true # public, as the API (the domain policy refuses allUsers)

  template {
    service_account = google_service_account.web.email
    scaling {
      min_instance_count = local.env.min_instances
      max_instance_count = local.env.max_instances
    }
    # Behind the load balancer the API is private, so the app's proxy goes through the network.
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
          KSHITIJ_FIREBASE_PROJECT   = local.project
          KSHITIJ_AUTH_TEST_NUMBERS  = tostring(local.env.test_sign_in) # test numbers only, no reCAPTCHA
          KSHITIJ_DEPLOY_ENVIRONMENT = var.environment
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
    ignore_changes = [template[0].containers[0].image, template[0].revision, traffic, client, client_version]
  }
  depends_on = [google_project_service.apis]
}

# After every deploy, CI signs in with the test number and plays the student loop against
# dev (B42 decision 2). The deployer may read this one secret, and no other.
resource "google_secret_manager_secret_iam_member" "deployer_test_phone" {
  count     = local.test
  secret_id = google_secret_manager_secret.test_phone[0].id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.deployer.email}"
}

# These had no `count` while dev was the only environment.
moved {
  from = random_password.test_phone_code
  to   = random_password.test_phone_code[0]
}
moved {
  from = google_secret_manager_secret.test_phone
  to   = google_secret_manager_secret.test_phone[0]
}
moved {
  from = google_secret_manager_secret_version.test_phone
  to   = google_secret_manager_secret_version.test_phone[0]
}
moved {
  from = google_secret_manager_secret.demo_accounts
  to   = google_secret_manager_secret.demo_accounts[0]
}
moved {
  from = google_secret_manager_secret_version.demo_accounts
  to   = google_secret_manager_secret_version.demo_accounts[0]
}
moved {
  from = google_secret_manager_secret_iam_member.deployer_demo_accounts
  to   = google_secret_manager_secret_iam_member.deployer_demo_accounts[0]
}
moved {
  from = google_secret_manager_secret_iam_member.deployer_test_phone
  to   = google_secret_manager_secret_iam_member.deployer_test_phone[0]
}
