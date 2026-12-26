# B51: the alerts of baseline §10. Each emails `alert_email` and links to its section of
# docs/RUNBOOKS.md; tests/ops/test_alerts.py keeps the two in step. POST
# /v1/demo/alert-drill/<alert> makes any of them fire, in dev and staging.
#
# An availability "burn rate" of 1 spends the 0.1% of failures that 99.9% allows exactly on
# time; 14.4 for an hour spends 2% of a month's. Every ratio also needs a few events, so one
# failed request on a quiet day does not wake anyone.
locals {
  runbook = "https://github.com/${var.github_repository}/blob/main/docs/RUNBOOKS.md"
  cloud   = "monitored_resource=\"cloud_run_revision\""
  # Requests that reached a service, and the ones it failed.
  served  = "run_googleapis_com:request_count{${local.cloud}}"
  failed  = "run_googleapis_com:request_count{${local.cloud},response_code_class=\"5xx\"}"
  reports = "logging_googleapis_com:user_kshitij_request_ms"
  report  = "${local.cloud},route=\"/v1/reports/{answer_id}\""
  first   = "logging_googleapis_com:user_kshitij_tutor_first_text_ms"
  calls   = "logging_googleapis_com:user_kshitij_model_calls"

  # Alerts on metrics: name => [title, { window => query }]
  metric_alerts = {
    availability = ["Requests are failing", {
      "fast: 14.4 times the allowed failures, over 1 hour" = "(sum by (service_name) (increase(${local.failed}[1h])) / sum by (service_name) (increase(${local.served}[1h])) > 0.0144) and (sum by (service_name) (increase(${local.failed}[1h])) >= 3)"
      "slow: 6 times the allowed failures, over 6 hours"   = "(sum by (service_name) (increase(${local.failed}[6h])) / sum by (service_name) (increase(${local.served}[6h])) > 0.006) and (sum by (service_name) (increase(${local.failed}[6h])) >= 3)"
    }]
    # The target allows 5% of report cards over 100 ms.
    report-latency = ["Report cards are slow", {
      "fast: half are over 100 ms, over 1 hour" = "(histogram_quantile(0.5, sum by (le) (increase(${local.reports}_bucket{${local.report}}[1h]))) > 100) and on() (sum(increase(${local.reports}_count{${local.report}}[1h])) >= 20)"
      "slow: 15% are over 100 ms, over 6 hours" = "(histogram_quantile(0.85, sum by (le) (increase(${local.reports}_bucket{${local.report}}[6h]))) > 100) and on() (sum(increase(${local.reports}_count{${local.report}}[6h])) >= 20)"
    }]
    # Not yet the 1.5 s target of §4.2: see `tutor_alert_ms` in environments.tf and v0.64.
    tutor-latency = ["The tutor is slow to answer", {
      "1 in 20 answers starts too late, over 10 minutes" = "(histogram_quantile(0.95, sum by (le) (increase(${local.first}_bucket{${local.cloud},outcome=\"answered\"}[10m]))) > ${local.env.tutor_alert_ms}) and on() (sum(increase(${local.first}_count{${local.cloud},outcome=\"answered\"}[10m])) >= 5)"
    }]
    schema-valid = ["A task's model answers do not fit its schema", {
      "more than 2% of a task's answers, over 1 hour" = "(sum by (task) (increase(${local.calls}{${local.cloud},status=\"schema_invalid\"}[1h])) / sum by (task) (increase(${local.calls}{${local.cloud},status=~\"ok|schema_invalid\"}[1h])) > 0.02) and (sum by (task) (increase(${local.calls}{${local.cloud},status=\"schema_invalid\"}[1h])) >= 3)"
    }]
    # A breaker tries again every 30 s, so four openings in five minutes is over two minutes
    # of a dependency being down while something is asking for it.
    breaker-open = ["A dependency has been down for over 2 minutes", {
      "4 openings of one breaker in 5 minutes" = "sum by (breaker) (increase(logging_googleapis_com:user_kshitij_breaker{${local.cloud},state=\"open\"}[5m])) >= 4"
    }]
  }

  # Alerts on a single log line: name => [title, filter, the least time between two emails]
  log_alerts = {
    budget       = ["Model spending has reached 50%, 80% or 100% of today's cap", "${local.event}=\"budget\"", "3600s"]
    review-queue = ["Drafts have waited too long for faculty", "${local.event}=\"review_digest\" AND jsonPayload.event.oldest_days>${local.env.review_alert_days}", "43200s"]
  }
}

resource "google_monitoring_notification_channel" "email" {
  display_name = "kshitij ${var.environment} alerts"
  type         = "email"
  labels       = { email_address = var.alert_email }
  depends_on   = [google_project_service.apis]
}

resource "google_monitoring_alert_policy" "metric" {
  for_each              = local.metric_alerts
  display_name          = "kshitij ${var.environment}: ${each.value[0]}"
  combiner              = "OR"
  severity              = "ERROR"
  notification_channels = [google_monitoring_notification_channel.email.id]
  # Google allows one PromQL condition per policy, so the windows are joined in one query
  # (`or` binds looser than the `and` and `>` inside each).
  conditions {
    display_name = join("; or ", keys(each.value[1]))
    condition_prometheus_query_language {
      query               = join(" or ", values(each.value[1]))
      duration            = "0s"
      evaluation_interval = "60s"
      # The app's metrics have no data until the first event after they are created.
      disable_metric_validation = true
    }
  }
  alert_strategy {
    auto_close = "3600s"
  }
  documentation {
    mime_type = "text/markdown"
    content   = "What to do: ${local.runbook}#${each.key}"
  }
  depends_on = [google_logging_metric.events]
}

resource "google_monitoring_alert_policy" "log" {
  for_each              = local.log_alerts
  display_name          = "kshitij ${var.environment}: ${each.value[0]}"
  combiner              = "OR"
  severity              = "WARNING"
  notification_channels = [google_monitoring_notification_channel.email.id]
  conditions {
    display_name = each.key
    condition_matched_log {
      filter = each.value[1]
    }
  }
  alert_strategy {
    auto_close = "3600s"
    notification_rate_limit {
      period = each.value[2]
    }
  }
  documentation {
    mime_type = "text/markdown"
    content   = "What to do: ${local.runbook}#${each.key}"
  }
  depends_on = [google_project_service.apis]
}

# 09:00 IST every day: the worker logs how long drafts have waited; the policy above decides.
# The Cloud Tasks identity already holds the worker role, and one more daily job is free.
resource "google_cloud_scheduler_job" "review_digest" {
  name             = "kshitij-review-digest"
  region           = var.region
  schedule         = "0 9 * * *"
  time_zone        = "Asia/Kolkata"
  attempt_deadline = "60s"
  retry_config {
    retry_count = 2
  }
  http_target {
    http_method = "POST"
    uri         = "${local.worker_url}/v1/ops/review-digest"
    oidc_token {
      service_account_email = google_service_account.tasks.email
      audience              = local.worker_url
    }
  }
  depends_on = [google_project_service.apis, google_cloud_run_v2_service.app]
}
