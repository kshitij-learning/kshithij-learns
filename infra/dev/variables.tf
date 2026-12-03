variable "project" {
  type    = string
  default = "project-a1336d01-6a53-4475-bb5"
}

variable "project_number" {
  type    = string
  default = "548372255010"
}

variable "region" {
  type    = string
  default = "asia-south1"
}

variable "github_repository" {
  description = "The only repository whose main-branch workflows may deploy."
  type        = string
  default     = "kshitij-learning/kshithij-learns"
}

variable "image_tag" {
  description = "Image the services and jobs start from; CI deploys later images itself."
  type        = string
  default     = "bootstrap"
}

variable "billing_account" {
  type    = string
  default = "01287D-5B1B43-7BFF36"
}

variable "monthly_budget_inr" {
  description = "Budget alert for the dev project (the billing account is in INR); about $100."
  type        = number
  default     = 8500
}

variable "llm_batch_bucket" {
  description = "Created at B04b, outside Terraform."
  type        = string
  default     = "kshitij-dev-llm-batch"
}

variable "papers_bucket" {
  description = "Uploaded NTA papers (B11); created by this configuration."
  type        = string
  default     = "kshitij-dev-papers"
}

variable "content_version" {
  description = <<-EOT
    The published content version the API serves (KSHITIJ_CONTENT_VERSION; B29, B30). Empty
    means none is pinned. Load the version before pinning it, or /readyz fails.
  EOT
  type        = string
  default     = "fixture-functions-domain-v2"
}

variable "web_image" {
  description = <<-EOT
    Image kshitij-web is created from (B40). Google's public placeholder, because the web
    image is built by CI on amd64 runners; the first deploy from main replaces it.
  EOT
  type        = string
  default     = "us-docker.pkg.dev/cloudrun/container/hello"
}
