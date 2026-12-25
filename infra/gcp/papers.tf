# B11 decision 1 (baseline v0.26): uploaded NTA papers, private, in Mumbai. Objects are named
# by the file's SHA-256 and written once. The services' runtime identity may create and read
# objects in this bucket only; nothing else is granted and public access is refused.
resource "google_storage_bucket" "papers" {
  name                        = "${local.name}-papers"
  location                    = var.region
  storage_class               = "STANDARD"
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = false
  depends_on                  = [google_project_service.apis]
}

resource "google_storage_bucket_iam_member" "runtime_papers" {
  bucket = google_storage_bucket.papers.name
  role   = "roles/storage.objectUser"
  member = local.runtime
}

# Batch API requests and results (B04b); dev's was made by hand with the same settings.
resource "google_storage_bucket" "llm_batch" {
  count                       = local.env.batch_bucket_exists ? 0 : 1
  name                        = "${local.name}-llm-batch"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  lifecycle_rule {
    action {
      type = "Delete"
    }
    condition {
      age = 30
    }
  }
  soft_delete_policy {
    retention_duration_seconds = 0
  }
  depends_on = [google_project_service.apis]
}

resource "google_storage_bucket_iam_member" "llm_batch" {
  for_each = local.env.batch_bucket_exists ? {} : {
    runtime = local.runtime
    vertex  = "serviceAccount:service-${local.project_number}@gcp-sa-aiplatform.iam.gserviceaccount.com"
  }
  bucket     = google_storage_bucket.llm_batch[0].name
  role       = "roles/storage.objectAdmin"
  member     = each.value
  depends_on = [google_project_service_identity.vertex]
}

# On in dev since before Terraform.
resource "google_project_service" "vertex" {
  count              = local.env.batch_bucket_exists ? 0 : 1
  service            = "aiplatform.googleapis.com"
  disable_on_destroy = false
}

resource "google_project_service_identity" "vertex" {
  provider = google-beta
  count    = local.env.batch_bucket_exists ? 0 : 1
  project  = local.project
  service  = google_project_service.vertex[0].service
}
