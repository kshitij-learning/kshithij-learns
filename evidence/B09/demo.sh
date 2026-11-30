# B09 demo: the dev environment, live. What exists; the API answering and refusing; the worker
# refusing unsigned callers; then the exit demo as the kshitij-smoke job (a dummy pipeline run
# through Cloud Tasks), and its trace in Cloud Trace. Access tokens are fetched inside
# transcript.py and never printed.
set -euo pipefail
P=project-a1336d01-6a53-4475-bb5
R=asia-south1
API=https://kshitij-api-548372255010.asia-south1.run.app
WORKER=https://kshitij-worker-548372255010.asia-south1.run.app

gcloud sql instances list --project $P \
  --format="table(name,databaseVersion,settings.tier,settings.dataDiskType,settings.ipConfiguration.ipv4Enabled,settings.backupConfiguration.enabled,state)"
gcloud run services list --project $P --region $R --format="table(metadata.name,status.latestReadyRevisionName)"
gcloud run jobs list --project $P --region $R --format="table(metadata.name)"
gcloud tasks queues list --project $P --location $R --format="table(name.basename(),state)"
curl -s "$API/readyz"; echo
curl -s "$API/v1/me"; echo                                                    # 401: no token
curl -s -o /dev/null -w "worker, unsigned caller: %{http_code}\n" "$WORKER/readyz"  # 403
EXECUTION=$(gcloud run jobs execute kshitij-smoke --project $P --region $R --args=demo --wait \
  --format="value(metadata.name)")
uv run python evidence/B09/transcript.py "$EXECUTION"
