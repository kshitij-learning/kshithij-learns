# B50: the public edge of staging and prod (§14 Network, §8 Input). An external HTTPS load
# balancer is the only way in; Cloud Armor limits each address before the app sees it. Dev has
# no domain and no load balancer (cost), so its services stay public with their own sign-in.
#
# Only the web app is behind it: the browser talks to the app, whose proxy calls the API and
# chat services over the project's network.
locals {
  edge = local.behind_lb ? 1 : 0
}

resource "google_compute_global_address" "edge" {
  count      = local.edge
  name       = "${local.name}-edge"
  depends_on = [google_project_service.apis]
}

resource "google_compute_region_network_endpoint_group" "web" {
  count                 = local.edge
  name                  = "${local.name}-web"
  region                = var.region
  network_endpoint_type = "SERVERLESS"
  cloud_run {
    service = google_cloud_run_v2_service.web.name
  }
}

# Indian mobile networks put many phones behind one address, so the limit is per address and
# generous; the API limits each student on its own (30 tutor messages a day, D10).
resource "google_compute_security_policy" "edge" {
  count = local.edge
  name  = "${local.name}-edge"
  rule {
    priority = 1000
    action   = "throttle"
    match {
      versioned_expr = "SRC_IPS_V1"
      config {
        src_ip_ranges = ["*"]
      }
    }
    rate_limit_options {
      conform_action = "allow"
      exceed_action  = "deny(429)"
      enforce_on_key = "IP"
      rate_limit_threshold {
        count        = 1200
        interval_sec = 60
      }
    }
  }
  rule {
    priority = 2147483647
    action   = "allow"
    match {
      versioned_expr = "SRC_IPS_V1"
      config {
        src_ip_ranges = ["*"]
      }
    }
  }
}

resource "google_compute_backend_service" "web" {
  count                 = local.edge
  name                  = "${local.name}-web"
  load_balancing_scheme = "EXTERNAL_MANAGED"
  protocol              = "HTTPS"
  security_policy       = google_compute_security_policy.edge[0].id
  backend {
    group = google_compute_region_network_endpoint_group.web[0].id
  }
  log_config {
    enable      = true
    sample_rate = 1.0
  }
}

resource "google_compute_managed_ssl_certificate" "edge" {
  count = local.edge
  name  = "${local.name}-edge"
  managed {
    domains = [local.domain]
  }
}

resource "google_compute_ssl_policy" "edge" {
  count           = local.edge
  name            = "${local.name}-edge"
  profile         = "MODERN"
  min_tls_version = "TLS_1_2"
}

resource "google_compute_url_map" "https" {
  count           = local.edge
  name            = "${local.name}-https"
  default_service = google_compute_backend_service.web[0].id
}

resource "google_compute_target_https_proxy" "edge" {
  count            = local.edge
  name             = "${local.name}-https"
  url_map          = google_compute_url_map.https[0].id
  ssl_certificates = [google_compute_managed_ssl_certificate.edge[0].id]
  ssl_policy       = google_compute_ssl_policy.edge[0].id
}

resource "google_compute_global_forwarding_rule" "https" {
  count                 = local.edge
  name                  = "${local.name}-https"
  load_balancing_scheme = "EXTERNAL_MANAGED"
  ip_address            = google_compute_global_address.edge[0].id
  port_range            = "443"
  target                = google_compute_target_https_proxy.edge[0].id
}

# Plain HTTP only redirects.
resource "google_compute_url_map" "http" {
  count = local.edge
  name  = "${local.name}-http"
  default_url_redirect {
    https_redirect = true
    strip_query    = false
  }
}

resource "google_compute_target_http_proxy" "edge" {
  count   = local.edge
  name    = "${local.name}-http"
  url_map = google_compute_url_map.http[0].id
}

resource "google_compute_global_forwarding_rule" "http" {
  count                 = local.edge
  name                  = "${local.name}-http"
  load_balancing_scheme = "EXTERNAL_MANAGED"
  ip_address            = google_compute_global_address.edge[0].id
  port_range            = "80"
  target                = google_compute_target_http_proxy.edge[0].id
}

output "edge_address" {
  description = "Point the domain's A record here; the certificate is issued once it resolves."
  value       = one(google_compute_global_address.edge[*].address)
}
