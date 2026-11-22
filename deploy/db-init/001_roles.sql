-- First-start database setup (runs once, as the owner role, from /docker-entrypoint-initdb.d).
-- Roles: the owner (POSTGRES_USER) runs migrations; dss_api and dss_worker are the only logins the services use.
-- Passwords are set by 002_passwords.sh from environment variables; table grants are applied after each migration
-- by deploy/db-grants/grants.sql, because the tables do not exist yet.
CREATE ROLE dss_api LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE ROLE dss_worker LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO dss_api, dss_worker;
-- pgvector must exist before the migration; the owner is a superuser inside this container.
CREATE EXTENSION IF NOT EXISTS vector;
