# Baseline §14 (B09): the dev environment. Staging and prod reuse these files with their own
# variables at B50. Applied by hand after a reviewed plan; CI only deploys new images.
terraform {
  required_version = ">= 1.9"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = ">= 6.0, < 8.0"
    }
    random = {
      source  = "hashicorp/random"
      version = ">= 3.6, < 4.0"
    }
  }
  backend "gcs" {
    bucket = "kshitij-dev-tfstate"
    prefix = "dev"
  }
}

provider "google" {
  project = var.project
  region  = var.region
  # Some APIs (billing budgets) need a quota project when called with a person's credentials.
  user_project_override = true
  billing_project       = var.project
}

locals {
  apis = [
    "artifactregistry.googleapis.com",
    "billingbudgets.googleapis.com",
    "cloudresourcemanager.googleapis.com",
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
  api_url    = "https://kshitij-api-${var.project_number}.${var.region}.run.app"
  worker_url = "https://kshitij-worker-${var.project_number}.${var.region}.run.app"
  image      = "${var.region}-docker.pkg.dev/${var.project}/kshitij/api:${var.image_tag}"
}

resource "google_project_service" "apis" {
  for_each           = toset(local.apis)
  service            = each.value
  disable_on_destroy = false
}
