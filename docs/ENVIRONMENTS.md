# Environments: create, release, roll back, restore

Written for B50 (25 Dec 2026). **Staging and production do not exist yet**: the owner chose to
write and check the code without creating anything. The steps below for them have not been run.

| | dev | staging | prod |
|---|---|---|---|
| Released by | every merge to `main` | a version tag | the same tag, after a reviewer approves |
| Reached through | Cloud Run addresses | load balancer, Cloud Armor | load balancer, Cloud Armor |
| Sign-in | test numbers only | test numbers only | **none until D8 is decided** |
| Database | smallest, one zone | smallest, one zone, any-minute restore for 7 days | 1 vCPU, two zones, any-minute restore, 30 daily backups |

One Terraform configuration, `infra/gcp`, builds all three; `infra/gcp/environments.tf` holds
the differences. `infra/tf <environment> <arguments>` runs it. The sizes for staging and prod
are proposals: price and approve them before creating anything.

## Create an environment

Each step costs money or changes access, so it needs the owner's approval first.

1. Create the Google Cloud project, link billing, and create its state bucket
   `kshitij-<environment>-tfstate` in `asia-south1` with versioning on.
2. Put its project, number and domain in `environments.tf`; merge.
3. `infra/tf dev plan`, then apply: lets the new deployer read dev's images.
4. `infra/tf <environment> plan -target=google_artifact_registry_repository.images`, then apply.
   Copy one API image into that registry under the tag `bootstrap`: the services need an image
   to start from.
5. `infra/tf <environment> plan`, review, apply. Point the domain at the `edge_address` output;
   the certificate is issued once it resolves.
6. Set up the database, in this order: run the `kshitij-migrate` job; run `kshitij-db-admin` with
   `--args="kshitij.db.roles,login,kshitij_app,--member-of,studio_api_role"`; then grant the app
   roles with `kshitij.db.roles,grant,<account email>,<role>,--by,<you>`: `worker` to the
   tasks-invoker account, `ops` and `admin` to the smoke account.
7. In GitHub, create the environment (`staging` or `prod`). For `prod`, require a reviewer and
   allow only `v*` tags. Add the repository variables `STAGING_PROJECT` and
   `STAGING_PROJECT_NUMBER`, or `PROD_PROJECT` and `PROD_PROJECT_NUMBER`. Releases start working
   once they exist.

Faculty and ops use the Studio through the load balancer like everyone else. The MCP address
(`/mcp`) is not reachable from outside in staging and prod.

## Release

Tag a commit on `main` whose CI run, including the deploy to dev, passed: `v1.4.0`. The release
copies that commit's images, migrates, and moves traffic to the new revisions: the smoke test
first, then 10%, then 100%, waiting ten minutes at each step to read the error rate
(`tools/canary.py`). The API services go first, then the web app. About 50 minutes per
environment.

## Roll back

**Automatic:** a failed smoke test, or server errors above 1.44% (at least three), puts every
service in that group back on the revision it had, and the release fails. If the web app fails,
the API services stay on the new version; the old web app works with them.

**By hand,** for a fault found later. List the revisions, then name the good one, for each
service:

```bash
gcloud run revisions list --service kshitij-api --region asia-south1 --project <project>
```

```bash
gcloud run services update-traffic kshitij-api --to-revisions=<revision>=100 --region asia-south1 --project <project>
```

The database is not rolled back. Migrations are additive, so the previous version runs on the
newer schema. Its `/readyz` answers 503 because the schema is ahead of it; nothing routes on
that. Do not run a downgrade in production without a fresh backup: it can drop data.

A stopped or cancelled release may leave traffic split. The next release refuses to start until
one revision has 100%.

## Restore the database

**Which way?**

| What happened | Do this | You lose |
|---|---|---|
| Bad data written at a known time | Copy to the minute before | nothing, if you merge by hand |
| Database damaged or lost | Restore last night's backup in place | everything since 02:00 IST |

**Copy to a point in time** (staging and prod; dev keeps no logs for this). It makes a second
instance, which is charged until deleted:

```bash
gcloud sql instances clone kshitij-prod-pg16 kshitij-prod-check --point-in-time '2027-01-15T09:30:00Z' --project <project>
```

**Restore in place** overwrites the live database and cannot be undone. Take a backup first
(`gcloud sql backups create`), stop writes, and have the owner approve:

```bash
gcloud sql backups list --instance kshitij-prod-pg16 --project <project>
```

```bash
gcloud sql backups restore <backup id> --restore-instance kshitij-prod-pg16 --project <project>
```

## Restore drill

Proves a backup can be used, without touching the live database. **Not yet done; B50's exit
("restore from backup demonstrated") stays open until it is.** Dev can do it: it needs approval
for a second small instance for about an hour.

1. Create an instance `kshitij-dev-drill` with the live one's version, tier, region and private
   network.
2. Restore the newest backup into it:
   `gcloud sql backups restore <backup id> --backup-instance kshitij-dev-pg16 --restore-instance kshitij-dev-drill`.
   Check the restore instance's name twice.
3. Find its private address, then compare it with the live database. The check only reads:

   ```bash
   gcloud run jobs execute kshitij-db-admin --args="kshitij.db.restored,<private address>" --region asia-south1 --wait
   ```

4. The job fails if the schema version differs, a table is missing, or a table is empty that is
   not empty live. Its log lists every table's row count on both sides. Record the time taken.
5. Delete `kshitij-dev-drill` (its own deletion protection must be off).

Do this before the first production release, then every three months.
