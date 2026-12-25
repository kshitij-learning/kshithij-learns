variable "environment" {
  description = "Which row of environments.tf to build."
  type        = string
  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "One of dev, staging, prod."
  }
}

# The tests set these; an environment's own values live in environments.tf.
variable "project" {
  type    = string
  default = null
}

variable "project_number" {
  type    = string
  default = null
}

variable "domain" {
  type    = string
  default = null
}

variable "region" {
  type    = string
  default = "asia-south1"
}

variable "github_repository" {
  description = "The only repository whose workflows may deploy."
  type        = string
  default     = "kshitij-learning/kshithij-learns"
}

variable "image_tag" {
  description = "Image the services and jobs start from; CI deploys later images itself."
  type        = string
  default     = "bootstrap"
}

variable "alert_email" {
  description = <<-EOT
    Who the alerts email (B51). Not in the repository, which is public: put it in
    infra/gcp/terraform.tfvars, which git ignores.
  EOT
  type        = string
  sensitive   = true
}

variable "billing_account" {
  type    = string
  default = "01287D-5B1B43-7BFF36"
}

variable "web_image" {
  description = <<-EOT
    Image kshitij-web is created from (B40). Google's public placeholder, because the web
    image is built by CI on amd64 runners; the first deploy from main replaces it.
  EOT
  type        = string
  default     = "us-docker.pkg.dev/cloudrun/container/hello"
}
