# B50: what each environment would be, checked on a plan with stand-in providers. Nothing is
# created and no cloud account is needed: terraform -chdir=infra/gcp test
mock_provider "google" {
  mock_resource "google_service_account" {
    defaults = {
      name  = "projects/kshitij-test/serviceAccounts/some-account@kshitij-test.iam.gserviceaccount.com"
      email = "some-account@kshitij-test.iam.gserviceaccount.com"
    }
  }
  mock_data "google_service_account" {
    defaults = {
      name  = "projects/kshitij-test/serviceAccounts/some-account@kshitij-test.iam.gserviceaccount.com"
      email = "some-account@kshitij-test.iam.gserviceaccount.com"
    }
  }
}
mock_provider "google-beta" {}
mock_provider "random" {}

variables {
  project        = "kshitij-test"
  project_number = "123456789"
  domain         = "learn.example.com"
  alert_email    = "alerts@example.com"
}

run "dev_stays_as_it_is" {
  command = plan
  variables {
    environment    = "dev"
    project        = null
    project_number = null
    domain         = null
  }
  assert {
    condition     = length(google_compute_global_forwarding_rule.https) == 0
    error_message = "Dev has no load balancer (cost)."
  }
  assert {
    condition     = google_sql_database_instance.main.settings[0].tier == "db-f1-micro"
    error_message = "Dev keeps the cheapest database."
  }
  assert {
    condition     = alltrue([for p in google_monitoring_alert_policy.metric : length(p.conditions) == 1])
    error_message = "Google refuses a policy with more than one PromQL condition."
  }
}

run "staging" {
  command = plan
  variables {
    environment = "staging"
  }
  assert {
    condition     = length(local.demo_phones) == 3
    error_message = "Staging signs in with test numbers."
  }
  assert {
    condition     = google_storage_bucket.papers.name == "kshitij-staging-papers"
    error_message = "Each environment has its own bucket."
  }
}

run "prod" {
  command = plan
  variables {
    environment = "prod"
  }
  assert {
    condition = alltrue([
      for s in google_cloud_run_v2_service.app : s.ingress == "INGRESS_TRAFFIC_INTERNAL_ONLY"
    ])
    error_message = "The services must answer only inside the network."
  }
  assert {
    condition     = google_cloud_run_v2_service.web.ingress == "INGRESS_TRAFFIC_INTERNAL_LOAD_BALANCER"
    error_message = "The web app must be reachable only through the load balancer."
  }
  assert {
    condition     = length(google_compute_security_policy.edge) == 1 && length(google_compute_target_https_proxy.edge) == 1
    error_message = "The load balancer needs HTTPS and Cloud Armor."
  }
  assert {
    condition = (
      google_sql_database_instance.main.settings[0].availability_type == "REGIONAL" &&
      google_sql_database_instance.main.settings[0].backup_configuration[0].point_in_time_recovery_enabled &&
      google_sql_database_instance.main.settings[0].backup_configuration[0].backup_retention_settings[0].retained_backups == 30 &&
      !google_sql_database_instance.main.settings[0].ip_configuration[0].ipv4_enabled &&
      google_sql_database_instance.main.deletion_protection
    )
    error_message = "The production database must survive a zone, go back to any minute, and stay private."
  }
  assert {
    condition = (
      !google_identity_platform_config.default.sign_in[0].phone_number[0].enabled &&
      length(random_password.demo_code) == 0 && length(random_password.test_phone_code) == 0
    )
    error_message = "Production must have no test numbers, and no sign-in until D8 is decided."
  }
  assert {
    condition     = strcontains(google_iam_workload_identity_pool_provider.github.attribute_condition, "refs/tags/v") && strcontains(google_iam_workload_identity_pool_provider.github.attribute_condition, "assertion.environment == 'prod'")
    error_message = "Only a version tag, in the approved GitHub environment, may deploy to production."
  }
}

run "prod_without_a_project_is_refused" {
  command = plan
  variables {
    environment    = "prod"
    project        = null
    project_number = null
  }
  expect_failures = [terraform_data.environment]
}

run "prod_without_a_domain_is_refused" {
  command = plan
  variables {
    environment = "prod"
    domain      = null
  }
  expect_failures = [terraform_data.environment]
}
