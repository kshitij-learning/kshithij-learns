output "api_url" {
  value = local.api_url
}

output "worker_url" {
  value = local.worker_url
}

output "image_repository" {
  value = "${var.region}-docker.pkg.dev/${local.project}/kshitij"
}

output "workload_identity_provider" {
  value = google_iam_workload_identity_pool_provider.github.name
}

output "deployer" {
  value = google_service_account.deployer.email
}

output "smoke_account" {
  value = google_service_account.smoke.email
}

output "tasks_account" {
  value = google_service_account.tasks.email
}

output "database_instance" {
  value = google_sql_database_instance.main.name
}

output "web_url" {
  value = local.web_url
}

output "test_phone_secret" {
  description = "gcloud secrets versions access latest --secret <this>: the test number and code."
  value       = one(google_secret_manager_secret.test_phone[*].secret_id)
}

output "chat_url" {
  value = local.chat_url
}
