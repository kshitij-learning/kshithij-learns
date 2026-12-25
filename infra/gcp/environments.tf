# B50: one configuration, three environments (§14: identical Terraform, different variables).
# `var.environment` picks a row; everything else reads `local.env`. Run it through `infra/tf`,
# which keeps each environment's state and working folder apart.
#
# Staging and prod are written and validated but not created (owner, 25 Dec 2026). To create one:
# make its Google Cloud project and the bucket `kshitij-<environment>-tfstate`, then fill in `project`, `project_number`,
# and `domain`. Until then a plan
# stops at the check below. Sizes for staging and prod are proposals, to be priced and approved.
locals {
  environments = {
    dev = {
      project        = "project-a1336d01-6a53-4475-bb5"
      project_number = "548372255010"
      domain         = null
      # The app's identity was made by hand at B04a, before Terraform.
      runtime_account_exists = true
      batch_bucket_exists    = true
      db                     = { tier = "db-f1-micro", availability = "ZONAL", disk = "PD_HDD", point_in_time = false, backups = 7 }
      # db-f1-micro allows about 25 connections: two services of at most 4 each, plus jobs.
      pool               = 4
      min_instances      = 0
      max_instances      = 1
      chat_daily_cap_usd = "5"
      # Phone sign-in with test numbers only, and the demo accounts (D8): dev and staging.
      test_sign_in       = true
      monthly_budget_inr = 8500
      tutor_alert_ms     = 10000
      review_alert_days  = 3
      release_ref        = "refs/heads/main"
    }
    staging = {
      project                = null
      project_number         = null
      domain                 = null
      runtime_account_exists = false
      batch_bucket_exists    = false
      db                     = { tier = "db-f1-micro", availability = "ZONAL", disk = "PD_HDD", point_in_time = true, backups = 7 }
      pool                   = 4
      min_instances          = 0
      max_instances          = 1
      chat_daily_cap_usd     = "5"
      test_sign_in           = true
      monthly_budget_inr     = 8500
      tutor_alert_ms         = 10000
      review_alert_days      = 3
      release_ref            = "refs/tags/v"
    }
    prod = {
      project                = null
      project_number         = null
      domain                 = null
      runtime_account_exists = false
      batch_bucket_exists    = false
      # 1 vCPU and 3.75 GB allow about 100 connections: 3 services x 4 instances x 6, plus jobs.
      db                 = { tier = "db-custom-1-3840", availability = "REGIONAL", disk = "PD_SSD", point_in_time = true, backups = 30 }
      pool               = 6
      min_instances      = 1
      max_instances      = 4
      chat_daily_cap_usd = "20" # D10
      test_sign_in       = false
      monthly_budget_inr = 25000
      tutor_alert_ms     = 10000
      review_alert_days  = 3
      release_ref        = "refs/tags/v"
    }
  }
  env            = local.environments[var.environment]
  project        = coalesce(var.project, local.env.project, "not-created")
  project_number = coalesce(var.project_number, local.env.project_number, "0")
  domain         = var.domain != null ? var.domain : local.env.domain
  # Behind the load balancer everything but the load balancer is private (§14 Network).
  behind_lb = local.domain != null
  is_dev    = var.environment == "dev"
}

resource "terraform_data" "environment" {
  count = local.is_dev ? 0 : 1
  lifecycle {
    precondition {
      condition     = local.project != "not-created" && local.project_number != "0"
      error_message = "${var.environment} has no Google Cloud project yet: see environments.tf."
    }
    precondition {
      condition     = local.behind_lb
      error_message = "${var.environment} is served through the load balancer and needs a domain."
    }
  }
}
