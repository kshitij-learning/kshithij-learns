-- Reverses 0010. Grants of the worker role must be removed first.
ALTER TABLE user_roles DROP CONSTRAINT user_roles_role_check;
ALTER TABLE user_roles ADD CONSTRAINT user_roles_role_check
  CHECK (role IN ('student', 'faculty', 'ops', 'admin'));
DROP TABLE idempotency_keys;
DROP TABLE layer_status;
DROP TABLE pipeline_steps;
DROP TABLE pipeline_runs;
DROP TABLE manifest_locks;
DROP TABLE node_manifest;
