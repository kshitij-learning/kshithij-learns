-- Baseline §5, §14 (B09): the database role the studio services (API and worker) run as.
--
-- A role is shared by every database on the server, so it is created only if missing and the
-- downgrade never drops it. Per-service login users are made members of it at deploy time
-- (`python -m kshitij.db.roles login`), so the services never log in as the schema owner.
-- It reads and writes rows; it does not own tables, so it cannot change the schema or drop
-- the append-only triggers, and row-level security on student tables applies to it.
DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'studio_api_role') THEN
    CREATE ROLE studio_api_role NOLOGIN;
  END IF;
END
$$;

GRANT USAGE ON SCHEMA public TO studio_api_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO studio_api_role;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO studio_api_role;
-- Tables and sequences later migrations create (as this same migrating role) get the same.
ALTER DEFAULT PRIVILEGES IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO studio_api_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO studio_api_role;
