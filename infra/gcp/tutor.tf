# B32: the tutor. Model Armor screens every tutor message and reply (§6.3, §8), in Mumbai
# beside the app (owner approved, 2 Dec 2026: 2M tokens a month free, then $0.10 per
# million). The tutor runs in its own service, the chat bulkhead (§4.1), from the API image.

locals {
  chat_url = "https://kshitij-chat-${local.project_number}.${var.region}.run.app"
}

resource "google_project_service" "model_armor" {
  service            = "modelarmor.googleapis.com"
  disable_on_destroy = false
}

# The three filters available in asia-south1: prompt injection and jailbreak, sensitive
# data, and harmful content (Responsible AI) at medium confidence and above.
resource "google_model_armor_template" "tutor" {
  location    = var.region
  template_id = "kshitij-tutor"

  filter_config {
    pi_and_jailbreak_filter_settings {
      filter_enforcement = "ENABLED"
      confidence_level   = "MEDIUM_AND_ABOVE"
    }
    sdp_settings {
      basic_config {
        filter_enforcement = "ENABLED"
      }
    }
    rai_settings {
      dynamic "rai_filters" {
        for_each = ["HATE_SPEECH", "HARASSMENT", "DANGEROUS", "SEXUALLY_EXPLICIT"]
        content {
          filter_type      = rai_filters.value
          confidence_level = "MEDIUM_AND_ABOVE"
        }
      }
    }
  }
  template_metadata {
    log_sanitize_operations = false # message text stays out of Model Armor's logs
  }
  depends_on = [google_project_service.model_armor]
}

resource "google_project_iam_member" "runtime_model_armor" {
  project = local.project
  role    = "roles/modelarmor.user"
  member  = local.runtime
}
