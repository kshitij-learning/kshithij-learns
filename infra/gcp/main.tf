# Baseline §14 (B09, B50): every environment, one at a time (environments.tf). Applied by hand
# through `infra/tf` after a reviewed plan; CI only deploys new images.
terraform {
  required_version = ">= 1.9"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = ">= 6.0, < 8.0"
    }
    google-beta = {
      source  = "hashicorp/google-beta"
      version = ">= 6.0, < 8.0"
    }
    random = {
      source  = "hashicorp/random"
      version = ">= 3.6, < 4.0"
    }
  }
  backend "gcs" {} # bucket and prefix come from infra/tf
}

provider "google" {
  project = local.project
  region  = var.region
  # Some APIs (billing budgets) need a quota project when called with a person's credentials.
  user_project_override = true
  billing_project       = local.project
}

provider "google-beta" {
  project               = local.project
  region                = var.region
  user_project_override = true
  billing_project       = local.project
}

locals {
  apis = [
    "artifactregistry.googleapis.com",
    "billingbudgets.googleapis.com",
    "cloudresourcemanager.googleapis.com",
    "cloudscheduler.googleapis.com",
    "cloudtasks.googleapis.com",
    "cloudtrace.googleapis.com",
    "compute.googleapis.com",
    "iam.googleapis.com",
    "iamcredentials.googleapis.com",
    "logging.googleapis.com",
    "monitoring.googleapis.com",
    "run.googleapis.com",
    "secretmanager.googleapis.com",
    "servicenetworking.googleapis.com",
    "sqladmin.googleapis.com",
    "sts.googleapis.com",
  ]
  # Cloud Run service URLs are fixed by name, project number and region, so each service can
  # be told its own and the worker's URL before either exists.
  name       = "kshitij-${var.environment}"
  api_url    = "https://kshitij-api-${local.project_number}.${var.region}.run.app"
  worker_url = "https://kshitij-worker-${local.project_number}.${var.region}.run.app"
  image      = "${var.region}-docker.pkg.dev/${local.project}/kshitij/api:${var.image_tag}"
}

resource "google_project_service" "apis" {
  for_each           = toset(local.apis)
  service            = each.value
  disable_on_destroy = false
}
