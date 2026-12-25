# One identity per job, each with only what it needs (§8, §14). No key files anywhere: GitHub
# signs in through Workload Identity Federation, people through gcloud impersonation.

# The services' runtime identity (baseline v0.4). Dev's was created before Terraform at B04a.
data "google_service_account" "runtime" {
  count      = local.env.runtime_account_exists ? 1 : 0
  account_id = "kshitij-edtech-app-service"
}

resource "google_service_account" "runtime" {
  count        = local.env.runtime_account_exists ? 0 : 1
  account_id   = "kshitij-runtime"
  display_name = "The API, worker and chat services"
}

resource "google_service_account" "tasks" {
  account_id   = "kshitij-tasks-invoker"
  display_name = "Cloud Tasks: calls the worker"
}

resource "google_service_account" "db_admin" {
  account_id   = "kshitij-db-admin"
  display_name = "Migration and admin jobs"
}

resource "google_service_account" "smoke" {
  account_id   = "kshitij-smoke"
  display_name = "Post-deploy smoke test (ops and admin app roles)"
}

resource "google_service_account" "deployer" {
  account_id   = "kshitij-deployer"
  display_name = "GitHub Actions: build and deploy to ${var.environment}"
}

locals {
  runtime_account = one(concat(data.google_service_account.runtime[*], google_service_account.runtime[*]))
  runtime         = "serviceAccount:${local.runtime_account.email}"
  runtime_roles = [
    "roles/aiplatform.user",
    "roles/cloudtrace.agent",
    "roles/logging.logWriter",
    "roles/monitoring.metricWriter",
    "roles/cloudtasks.enqueuer",
  ]
}

resource "google_project_iam_member" "runtime" {
  for_each = toset(local.runtime_roles)
  project  = local.project
  role     = each.value
  member   = local.runtime
}

resource "google_project_iam_member" "db_admin_logs" {
  project = local.project
  role    = "roles/logging.logWriter"
  member  = "serviceAccount:${google_service_account.db_admin.email}"
}

# Secrets: the services read only the app's URL; the jobs read the owner's URL and the app
# password they set.
resource "google_secret_manager_secret_iam_member" "runtime_db" {
  secret_id = google_secret_manager_secret.db["kshitij-db-app-url"].id
  role      = "roles/secretmanager.secretAccessor"
  member    = local.runtime
}

resource "google_secret_manager_secret_iam_member" "db_admin" {
  for_each  = toset(["kshitij-db-owner-url", "kshitij-db-app-password"])
  secret_id = google_secret_manager_secret.db[each.value].id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.db_admin.email}"
}

# The API creates tasks that carry the invoker's OIDC token, which needs actAs on it.
resource "google_service_account_iam_member" "runtime_acts_as_tasks" {
  service_account_id = google_service_account.tasks.name
  role               = "roles/iam.serviceAccountUser"
  member             = local.runtime
}

# GitHub Actions of the one repository only: dev from main; staging and prod from a version tag,
# in the GitHub environment of the same name, where prod waits for a reviewer.
resource "google_iam_workload_identity_pool" "github" {
  workload_identity_pool_id = "github"
  display_name              = "GitHub Actions"
  depends_on                = [google_project_service.apis]
}

resource "google_iam_workload_identity_pool_provider" "github" {
  workload_identity_pool_id          = google_iam_workload_identity_pool.github.workload_identity_pool_id
  workload_identity_pool_provider_id = "kshithij-learns"
  display_name                       = local.is_dev ? "kshithij-learns main" : "kshithij-learns ${var.environment}"
  # Dev's three are as created; the environment matters only where releases are approved.
  attribute_mapping = merge({
    "google.subject"       = "assertion.sub"
    "attribute.repository" = "assertion.repository"
    "attribute.ref"        = "assertion.ref"
  }, local.is_dev ? {} : { "attribute.environment" = "assertion.environment" })
  attribute_condition = join(" && ", concat(
    ["assertion.repository == '${var.github_repository}'"],
    local.is_dev ? ["assertion.ref == '${local.env.release_ref}'"] : [
      "assertion.ref.startsWith('${local.env.release_ref}')",
      "assertion.environment == '${var.environment}'",
    ],
  ))
  oidc {
    issuer_uri = "https://token.actions.githubusercontent.com"
  }
}

resource "google_service_account_iam_member" "deployer_from_github" {
  service_account_id = google_service_account.deployer.name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principalSet://iam.googleapis.com/${google_iam_workload_identity_pool.github.name}/attribute.repository/${var.github_repository}"
}

resource "google_project_iam_member" "deployer_run" {
  project = local.project
  role    = "roles/run.developer"
  member  = "serviceAccount:${google_service_account.deployer.email}"
}

# The canary reads how the new revisions are answering (tools/canary.py).
resource "google_project_iam_member" "deployer_monitoring" {
  count   = local.is_dev ? 0 : 1
  project = local.project
  role    = "roles/monitoring.viewer"
  member  = "serviceAccount:${google_service_account.deployer.email}"
}

# Deploying a service or job that runs as an account needs actAs on that account.
resource "google_service_account_iam_member" "deployer_acts_as" {
  for_each = {
    runtime  = local.runtime_account.name
    db_admin = google_service_account.db_admin.name
    smoke    = google_service_account.smoke.name
  }
  service_account_id = each.value
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${google_service_account.deployer.email}"
}
