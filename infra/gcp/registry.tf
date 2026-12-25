resource "google_artifact_registry_repository" "images" {
  repository_id = "kshitij"
  location      = var.region
  format        = "DOCKER"
  description   = "Service images (§14)"

  cleanup_policy_dry_run = false
  cleanup_policies {
    id     = "keep-recent"
    action = "KEEP"
    most_recent_versions {
      keep_count = 20
    }
  }
  cleanup_policies {
    id     = "delete-old"
    action = "DELETE"
    condition {
      older_than = "2592000s" # 30 days, beyond the 20 kept
    }
  }
  depends_on = [google_project_service.apis]
}

# Images are built once, on main, into dev's registry. A release copies that same image, so
# the deployers of the other environments may read it here.
resource "google_artifact_registry_repository_iam_member" "releases" {
  for_each = local.is_dev ? {
    for name, e in local.environments : name => e.project if name != "dev" && e.project != null
  } : {}
  repository = google_artifact_registry_repository.images.name
  location   = var.region
  role       = "roles/artifactregistry.reader"
  member     = "serviceAccount:kshitij-deployer@${each.value}.iam.gserviceaccount.com"
}

resource "google_artifact_registry_repository_iam_member" "deployer" {
  repository = google_artifact_registry_repository.images.name
  location   = var.region
  role       = "roles/artifactregistry.writer"
  member     = "serviceAccount:${google_service_account.deployer.email}"
}
