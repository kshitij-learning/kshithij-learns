# B51: the app's events (src/kshitij/kernel/events.py), counted by Cloud Logging. The app
# writes one log line per event and needs no metrics library or exporter; these definitions
# turn the lines into metrics. Labels are routes, tasks and states, never ids, so there are
# few series and the free allotment covers them.
locals {
  event = "resource.type=\"cloud_run_revision\" AND jsonPayload.event.name"
  log_metrics = {
    kshitij_request_ms = {
      filter = "${local.event}=\"request\""
      value  = "ms"
      labels = ["route", "status"]
      bounds = [10, 25, 50, 75, 100, 150, 250, 500, 1000, 2500, 5000, 10000, 30000, 60000]
    }
    kshitij_model_calls = {
      filter = "${local.event}=\"model_call\""
      value  = null
      labels = ["service", "task", "model", "status"]
      bounds = []
    }
    kshitij_model_ms = {
      filter = "${local.event}=\"model_call\" AND jsonPayload.event.status=\"ok\""
      value  = "ms"
      labels = ["tier"]
      bounds = [250, 500, 1000, 2000, 4000, 8000, 15000, 30000, 60000, 120000]
    }
    kshitij_model_cost = {
      filter = "${local.event}=\"model_call\" AND jsonPayload.event.cost_usd>0"
      value  = "cost_usd"
      labels = ["service", "task"]
      bounds = [0.0001, 0.001, 0.01, 0.1, 1]
    }
    kshitij_breaker = {
      filter = "${local.event}=\"breaker\""
      value  = null
      labels = ["breaker", "state"]
      bounds = []
    }
    kshitij_tutor_first_text_ms = {
      filter = "${local.event}=\"tutor_reply\""
      value  = "first_text_ms"
      labels = ["outcome"]
      bounds = [500, 1000, 1500, 2000, 3000, 4000, 6000, 8000, 10000, 15000, 30000]
    }
    kshitij_tutor_tool_steps = {
      filter = "${local.event}=\"tutor_reply\""
      value  = "tool_steps"
      labels = []
      bounds = [0, 1, 2, 3, 4, 6, 8]
    }
  }
}

resource "google_logging_metric" "events" {
  for_each = local.log_metrics
  name     = each.key
  filter   = each.value.filter
  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = each.value.value == null ? "INT64" : "DISTRIBUTION"
    dynamic "labels" {
      for_each = each.value.labels
      content {
        key        = labels.value
        value_type = "STRING"
      }
    }
  }
  label_extractors = { for l in each.value.labels : l => "EXTRACT(jsonPayload.event.${l})" }
  value_extractor  = each.value.value == null ? null : "EXTRACT(jsonPayload.event.${each.value.value})"
  dynamic "bucket_options" {
    for_each = each.value.value == null ? [] : [1]
    content {
      explicit_buckets {
        bounds = each.value.bounds
      }
    }
  }
  depends_on = [google_project_service.apis]
}
