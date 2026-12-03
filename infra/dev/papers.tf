# B11 decision 1 (baseline v0.26): uploaded NTA papers, private, in Mumbai. Objects are named
# by the file's SHA-256 and written once. The services' runtime identity may create and read
# objects in this bucket only; nothing else is granted and public access is refused.
resource "google_storage_bucket" "papers" {
  name                        = var.papers_bucket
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
