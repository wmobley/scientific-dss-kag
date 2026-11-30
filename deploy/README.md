# Deploying the domain evidence service

Design: `docs/design/2026-11-22-domain-evidence-service.md`. Four pods on Tapis Pods (`portals` tenant), following the DSO
pattern: `dsskagdb` (database), `dsskagsearch` (search models), `dsskagapi` (query service), `dsskagworker` (ingestion worker).

## Run it locally

```
cp .env.service.example .env.service     # fill in the placeholders; .env.service must stay git-ignored
docker compose -f compose.service.yaml --env-file .env.service up --build
```

The query service is on `http://127.0.0.1:8091`. The database and search-models containers have no host port and sit on an
internal-only network. `migrate` runs once as the owner role (migrations, then `deploy/db-grants/grants.sql`); the services
log in as `dss_api` and `dss_worker`, created by `deploy/db-init/`. Passwords are set at the first start of an empty volume;
to change them later, `ALTER ROLE` inside the database or remove the `db-data` volume.

## Deploy to Tapis Pods (steps for you; each needs your approval)

1. **Build and push the images.** `.github/workflows/build-images.yml` builds both for `linux/amd64` on every push to `main`
   that touches the image sources (or by hand from the Actions tab) and pushes `ghcr.io/wmobley/scientific-dss-kag-service` and
   `ghcr.io/wmobley/scientific-dss-kag-search-models`, tagged `sha-<short commit>` and `latest`. After the first run, set both
   packages to public in GitHub. Deploy with a pinned tag: `--image-tag sha-<short commit>`.
2. **Ask the TACC administrator to allowlist the image paths.** Suggested text:
   > Please add these image repositories to the Tapis Pods image allowlist for the `portals` tenant, so they appear in
   > `GET https://portals.tapis.io/v3/pods/images`: `ghcr.io/<owner>/scientific-dss-kag-service`,
   > `ghcr.io/<owner>/scientific-dss-kag-search-models`, and `pgvector/pgvector` (PostgreSQL 16 with pgvector; we pin it by
   > digest). They are public images built from github.com/<owner>/scientific-dss-kag. Please also confirm whether a pod can
   > be reached only from other pods in the tenant (no public address), and the memory limit for one pod (the search-models
   > pod needs about 6 GB).
3. **Dry run** (default, calls nothing, secrets redacted):
   `python deploy/tapis/register_pods.py --owner <owner>`
4. **Apply**, with the secrets and a portals-tenant token in the environment (same variable names as `.env.service.example`):
   `TAPIS_TOKEN=... python deploy/tapis/register_pods.py --owner <owner> --apply`
   The script stops before creating anything if an image is not allowlisted. Order: volumes, then `dsskagdb`,
   `dsskagsearch`, `dsskagapi`, `dsskagworker`.
5. **Migrate** once the database pod is running: run `deploy/db-grants/apply.py` with `DSS_DB_HOST=dsskagdb.pods.portals.tapis.io`,
   `DSS_DB_SSLMODE=require` and the owner credentials (`DSS_DB_USER`, `DSS_DB_PASSWORD`) from a machine you control.
   `deploy/db-init/` does not run on a Tapis pod; run `001_roles.sql` and the `ALTER ROLE` statements from
   `002_passwords.sh` once as the owner before the first migration.
6. Keep `DSS_ALLOW_JOB_SUBMISSION=0` until the first job submission has been approved.

## Known gaps

- **Private networking is not confirmed.** Tapis Pods reach each other by `<pod_id>.pods.portals.tapis.io`. The script gives
  the database and search-models pods a networking entry because the other pods need to call them, so they may be reachable
  from outside. Protections that do not depend on the network: TLS required on the database, a separate role per service with
  only needed grants, strong passwords, and the shared secret on the search-models routes. Ask TACC whether an allow-list
  or internal-only networking exists, and use it if so.
- The request bodies in `register_pods.py` follow Subside's script and the Tapis Pods REST layout, but were not run against
  Tapis. The dry run is for you to check them.

## Roll back

`python deploy/tapis/register_pods.py --delete --apply --pods worker api search db` deletes the pods in reverse order
(`--delete` without `--apply` only prints). The volumes `dsskagdbdata` and `dsskaguploads` are retained, so a later
registration finds the data. Delete a volume only by hand, after checking you no longer need it.
