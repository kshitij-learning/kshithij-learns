# One queue per job class (B07 decision 1). The engine retries steps itself, so a queue
# retries only a delivery that failed to reach the worker.
locals {
  queues = {
    transcription = 4
    mapping       = 8
    layers        = 8
    matching      = 8
    default       = 4
  }
}

resource "google_cloud_tasks_queue" "steps" {
  for_each = local.queues
  name     = each.key
  location = var.region

  rate_limits {
    max_concurrent_dispatches = each.value
    max_dispatches_per_second = 5
  }
  retry_config {
    max_attempts  = 5
    min_backoff   = "5s"
    max_backoff   = "300s"
    max_doublings = 4
  }
  stackdriver_logging_config {
    sampling_ratio = 1.0
  }
  depends_on = [google_project_service.apis]
}
