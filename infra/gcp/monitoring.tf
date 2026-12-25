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
