# B09 decision 6: the first two dashboards; domain metrics and alert policies come at B51.
locals {
  tiles = {
    platform = [
      ["Requests by service and status class", "run.googleapis.com/request_count", "cloud_run_revision", "ALIGN_RATE", "REDUCE_SUM", ["resource.label.service_name", "metric.label.response_code_class"]],
      ["Request latency p95 (ms)", "run.googleapis.com/request_latencies", "cloud_run_revision", "ALIGN_PERCENTILE_95", "REDUCE_MAX", ["resource.label.service_name"]],
      ["Instances", "run.googleapis.com/container/instance_count", "cloud_run_revision", "ALIGN_MAX", "REDUCE_SUM", ["resource.label.service_name"]],
      ["Cloud SQL CPU", "cloudsql.googleapis.com/database/cpu/utilization", "cloudsql_database", "ALIGN_MEAN", "REDUCE_MAX", []],
      ["Cloud SQL connections", "cloudsql.googleapis.com/database/postgresql/num_backends", "cloudsql_database", "ALIGN_MEAN", "REDUCE_SUM", []],
      ["Cloud SQL disk used (bytes)", "cloudsql.googleapis.com/database/disk/bytes_used", "cloudsql_database", "ALIGN_MEAN", "REDUCE_MAX", []],
    ]
    pipelines = [
      ["Queue depth", "cloudtasks.googleapis.com/queue/depth", "cloud_tasks_queue", "ALIGN_MAX", "REDUCE_SUM", ["resource.label.queue_id"]],
      ["Task attempts by response", "cloudtasks.googleapis.com/queue/task_attempt_count", "cloud_tasks_queue", "ALIGN_RATE", "REDUCE_SUM", ["resource.label.queue_id", "metric.label.response_code"]],
      ["Task delay p95 (ms)", "cloudtasks.googleapis.com/queue/task_attempt_delays", "cloud_tasks_queue", "ALIGN_PERCENTILE_95", "REDUCE_MAX", ["resource.label.queue_id"]],
      ["Worker requests by status class", "run.googleapis.com/request_count", "cloud_run_revision\" AND resource.label.service_name=\"kshitij-worker", "ALIGN_RATE", "REDUCE_SUM", ["metric.label.response_code_class"]],
    ]
  }
}

resource "google_monitoring_dashboard" "dev" {
  for_each = local.tiles
  dashboard_json = jsonencode({
    displayName = "kshitij ${var.environment}: ${each.key}"
    mosaicLayout = {
      columns = 12
      tiles = [
        for i, t in each.value : {
          xPos   = (i % 2) * 6
          yPos   = floor(i / 2) * 4
          width  = 6
          height = 4
          widget = {
            title = t[0]
            xyChart = {
              dataSets = [{
                plotType = "LINE"
                timeSeriesQuery = {
                  timeSeriesFilter = {
                    filter = "metric.type=\"${t[1]}\" AND resource.type=\"${t[2]}\""
                    aggregation = {
                      alignmentPeriod    = "60s"
                      perSeriesAligner   = t[3]
                      crossSeriesReducer = t[4]
                      groupByFields      = t[5]
                    }
                  }
                }
              }]
            }
          }
        }
      ]
    }
  })
  depends_on = [google_project_service.apis]
}

# B51: the dashboards fed by the app's own events (log_metrics.tf): title => PromQL.
locals {
  cost  = "logging_googleapis_com:user_kshitij_model_cost"
  tools = "logging_googleapis_com:user_kshitij_tutor_tool_steps"
  event_tiles = {
    runtime = [
      ["Report card p50, server ms (target: p95 under 100)", "histogram_quantile(0.5, sum by (le) (increase(${local.reports}_bucket{${local.report}}[10m])))"],
      ["Report card p95, server ms (target: under 100)", "histogram_quantile(0.95, sum by (le) (increase(${local.reports}_bucket{${local.report}}[10m])))"],
      ["Report card p99, server ms", "histogram_quantile(0.99, sum by (le) (increase(${local.reports}_bucket{${local.report}}[10m])))"],
      ["p95 by route, server ms", "histogram_quantile(0.95, sum by (le, route) (increase(${local.reports}_bucket{${local.cloud}}[10m])))"],
      ["Requests by route", "sum by (route) (increase(${local.reports}_count{${local.cloud}}[10m]))"],
      ["Server errors by route", "sum by (route) (increase(${local.reports}_count{${local.cloud},status=~\"5..\"}[10m]))"],
      ["Breakers opening", "sum by (breaker) (increase(logging_googleapis_com:user_kshitij_breaker{${local.cloud},state=\"open\"}[10m]))"],
    ]
    tutor = [
      ["First words p95, ms (target: under 1,500)", "histogram_quantile(0.95, sum by (le) (increase(${local.first}_bucket{${local.cloud},outcome=\"answered\"}[1h])))"],
      ["Replies by outcome", "sum by (outcome) (increase(${local.first}_count{${local.cloud}}[1h]))"],
      ["Tool steps per reply", "sum(increase(${local.tools}_sum{${local.cloud}}[1h])) / sum(increase(${local.tools}_count{${local.cloud}}[1h]))"],
      ["Chat model calls by status", "sum by (status) (increase(${local.calls}{${local.cloud},service=\"kshitij-chat\"}[1h]))"],
    ]
    cost = [
      ["US dollars per hour by task", "sum by (task) (increase(${local.cost}_sum{${local.cloud}}[1h]))"],
      ["US dollars per hour by service", "sum by (service) (increase(${local.cost}_sum{${local.cloud}}[1h]))"],
      ["Calls by status", "sum by (status) (increase(${local.calls}{${local.cloud}}[1h]))"],
      ["Answers that fit the schema, by task (target: 98%)", "sum by (task) (increase(${local.calls}{${local.cloud},status=\"ok\"}[1h])) / sum by (task) (increase(${local.calls}{${local.cloud},status=~\"ok|schema_invalid\"}[1h]))"],
      ["Model time p95 by tier, ms", "histogram_quantile(0.95, sum by (le, tier) (increase(logging_googleapis_com:user_kshitij_model_ms_bucket{${local.cloud}}[1h])))"],
      ["Answers reused from the cache", "sum(increase(${local.calls}{${local.cloud},status=\"cache_hit\"}[1h]))"],
    ]
  }
}

resource "google_monitoring_dashboard" "events" {
  for_each = local.event_tiles
  dashboard_json = jsonencode({
    displayName = "kshitij ${var.environment}: ${each.key}"
    mosaicLayout = {
      columns = 12
      tiles = [
        for i, t in each.value : {
          xPos   = (i % 2) * 6
          yPos   = floor(i / 2) * 4
          width  = 6
          height = 4
          widget = {
            title   = t[0]
            xyChart = { dataSets = [{ plotType = "LINE", timeSeriesQuery = { prometheusQuery = t[1] } }] }
          }
        }
      ]
    }
  })
  depends_on = [google_logging_metric.events]
}
