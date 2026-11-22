#!/bin/sh
# Set the service role passwords from the environment, without writing them to disk or the shell history.
set -eu
: "${DSS_DB_API_PASSWORD:?DSS_DB_API_PASSWORD is required}"
: "${DSS_DB_WORKER_PASSWORD:?DSS_DB_WORKER_PASSWORD is required}"
psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
  -v api_pw="$DSS_DB_API_PASSWORD" -v worker_pw="$DSS_DB_WORKER_PASSWORD" <<'SQL'
ALTER ROLE dss_api PASSWORD :'api_pw';
ALTER ROLE dss_worker PASSWORD :'worker_pw';
SQL
