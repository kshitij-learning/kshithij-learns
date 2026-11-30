-- Reverses 0012. The role itself stays (it is shared by the server's databases).
ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE USAGE, SELECT ON SEQUENCES FROM studio_api_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA public
  REVOKE SELECT, INSERT, UPDATE, DELETE ON TABLES FROM studio_api_role;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM studio_api_role;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM studio_api_role;
REVOKE USAGE ON SCHEMA public FROM studio_api_role;
