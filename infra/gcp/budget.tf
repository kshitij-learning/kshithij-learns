# B09 decision 7: email the billing account's admins at 50%, 80% and 100% of the month's
# budget for this project. The account bills in INR.
resource "google_billing_budget" "dev" {
  billing_account = var.billing_account
  display_name    = "kshitij ${var.environment} monthly"

  budget_filter {
    projects = ["projects/${local.project_number}"]
  }
  amount {
    specified_amount {
      currency_code = "INR"
      units         = tostring(local.env.monthly_budget_inr)
    }
  }
  threshold_rules {
    threshold_percent = 0.5
  }
  threshold_rules {
    threshold_percent = 0.8
  }
  threshold_rules {
    threshold_percent = 1.0
  }
  depends_on = [google_project_service.apis]
}
