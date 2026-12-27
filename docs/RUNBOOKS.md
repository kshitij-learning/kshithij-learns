# Runbooks: what to do when an alert emails you

One section per alert; each email links to its own. The alerts are in `infra/gcp/alerts.tf`.

**First, for any alert:** open the Ops Console (`/ops`), then the matching dashboard in Cloud
Monitoring (`kshitij <environment>: runtime`, `tutor`, `cost`, `pipelines`, `platform`). If it
began right after a release, roll back first and look for the cause later
([ENVIRONMENTS.md](ENVIRONMENTS.md#roll-back)).

To read a service's errors:

```bash
gcloud logging read 'resource.type="cloud_run_revision" AND severity>=ERROR' --freshness=1h --limit=20 --format='value(timestamp,resource.labels.service_name,jsonPayload.message,jsonPayload.trace_id)'
```

**To try an alert** (dev or staging, as an admin): `POST /v1/demo/alert-drill/<alert>`, with the
name of a section below. Send `availability` three times. The email should arrive within about
ten minutes. The route does not exist in production. Wait ten minutes after creating or changing an
alert: `budget` and `review-queue` miss anything logged before they start watching.

## availability

**Means:** a service is answering with server errors faster than 99.9% availability allows.

1. Which service? The incident names it. Is it one route or all of them? See "Server errors by
   route" on the `runtime` dashboard.
2. All routes: check the database on the `platform` dashboard (CPU, connections) and `/readyz`.
   503 with `Retry-After` means the connection pool is full, so look for a slow query in Query
   Insights.
3. One route: read the errors above and follow the `trace_id` in Cloud Trace.
4. Errors with no log line mean the container stopped or ran out of memory (512 MB): look for
   `Memory limit` in the service's logs.
5. A new release: roll back.

## report-latency

**Means:** report cards take over 100 ms in the server for too many students.

1. "p95 by route" on `runtime`: only reports, or everything? Everything means the database or a
   starved instance.
2. Database CPU near 100%: find the slow query in Query Insights. On the smallest instance, a
   build running at the same time is the usual cause; pause the run in the Ops Console.
3. Slow only just after quiet spells: new instances are starting. Raise `min_instances` in
   `environments.tf` (it costs money, so it needs approval).

## tutor-latency

**Means:** 1 in 20 tutor answers took too long to show its first words. The limit is 10 s for
now, not the 1.5 s target: the tutor shows nothing until the whole answer is written and checked.

1. "Tool steps per reply" on `tutor`: more steps than usual means the model is looking things up
   repeatedly; read a slow trace.
2. "Model time p95 by tier" on `cost`: if `chat` is slow, it is Vertex AI. Check
   https://status.cloud.google.com.
3. Students still get an answer or a link to their report card, so this can wait for working
   hours unless "Replies by outcome" shows mostly `fallback`.

## schema-valid

**Means:** over 2% of one task's model answers did not fit their schema. This counts first
answers, before any repair, so it fires before content suffers.

1. The incident names the task. Nothing wrong was stored: such an answer is rejected.
2. Did its prompt or model change? Look in Ops Console, Decisions.
3. If a build is running, pause it: failed answers cost money. The Cost tab shows how much.
4. `truncated` answers in "Calls by status" as well mean the output limit is too low.

## budget

**Means:** a service has spent 50%, 80% or 100% of today's cap on models. At 100% it stops
calling models by itself: builds wait, and the tutor sends a fixed message. The cap resets at
midnight UTC (05:30 IST).

1. The email shows the service, the percentage and the amounts.
2. Expected (a build is running): nothing to do at 50%. At 80%, decide whether it may finish.
3. Not expected: Ops Console, Cost, by task. Pause the run that is spending.
4. For the tutor, see whether one student sends far more than the rest. The limit is 30 messages
   a day each.
5. Raise a cap only with the owner's approval (`environments.tf`).

## breaker-open

**Means:** a dependency has kept failing for over two minutes, so calls to it are refused at
once. The incident names it.

1. `<model>@<location>`: Vertex AI. Check https://status.cloud.google.com. Practice and report
   cards do not use it and keep working; builds wait and carry on by themselves.
2. `model-armor`: the tutor declines every message, on purpose. Check that service's status and
   that the runtime account still holds `roles/modelarmor.user`.
3. Errors 429: too many calls. Pause the build.
4. It closes by itself on the first call that works. Do not restart services to clear it.

## review-queue

**Means:** the oldest draft has waited for faculty longer than the limit (3 days). Checked daily
at 09:00 IST, so there is at most one email a day.

1. Studio, Review shows the oldest first. Tell the faculty lead which chapter and step.
2. If the drafts are no longer wanted, a faculty member rejects them with a reason.
3. No emails for a long time? Check the daily job still runs:

   ```bash
   gcloud scheduler jobs describe kshitij-review-digest --location asia-south1
   ```
