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
   > `GET https://portals.tapis.io/v3/pods/images`: `ghcr.io/wmobley/scientific-dss-kag-service` and
   > `ghcr.io/wmobley/scientific-dss-kag-search-models`. They are public images built from github.com/wmobley/scientific-dss-kag.

   The database pod uses MINT's `ghcr.io/mintproject/postgres-pgvector` (PostgreSQL 16, PostGIS 3.5, pgvector), which is
   already allowlisted for the MINT dev stack, pinned to its fixed build tag `sha-1d23b2c` (Tapis refuses digest-pinned images against the allowlist).
3. **Dry run** (default, calls nothing, secrets redacted). The first release leaves out the ingestion worker:
   `python deploy/tapis/register_pods.py --image-tag sha-<short commit> --pods db search api`
4. **Apply**, with the secrets and a portals-tenant token in the environment (same variable names as `.env.service.example`):
   `TAPIS_TOKEN=... python deploy/tapis/register_pods.py --image-tag sha-<short commit> --pods db search api --apply`
   The script stops before creating anything if an image is not allowlisted. Order: volumes (`dsskagdbdata`, `dsskaguploads`,
   `dsskagvectors`), then `dsskagdb`, `dsskagsearch`, `dsskagapi` (and `dsskagworker` when selected).
5. **Migrate** once the database pod is running: run `deploy/db-grants/apply.py` with `DSS_DB_HOST=dsskagdb.pods.portals.tapis.io`, `DSS_DB_PORT=443`,
   `DSS_DB_SSLMODE=require` and the owner credentials (`DSS_DB_USER`, `DSS_DB_PASSWORD`) from a machine you control.
   `deploy/db-init/` does not run on a Tapis pod; run `001_roles.sql` and the `ALTER ROLE` statements from
   `002_passwords.sh` once as the owner before the first migration.
6. **Load the project and domains** with `scripts/service_bootstrap.py` (owner credentials, as in step 5).
7. **Seed each large domain's vectors** into the `dsskagvectors` volume. Without this, a domain's first question embeds its
   whole corpus on the search-models pod (about 10,000 to 15,500 passages for the DSS domains), which runs far past any
   request timeout. Build the file with `scripts/seed_domain_vectors.py --project <p> --domain <d> --source
   data/vectors/vista-Qwen-Qwen3-Embedding-0.6B.json --data-dir work/seed` (database settings of the `dss_api` role; it
   writes only that domain's rows: ids, hashes, numbers), then upload it:
   `curl -X POST -H "X-Tapis-Token: $TOKEN" -F "file=@work/seed/vectors/domains/<d>/vista-Qwen-Qwen3-Embedding-0.6B.json"
   https://portals.tapis.io/v3/pods/volumes/dsskagvectors/upload/domains/<d>/vista-Qwen-Qwen3-Embedding-0.6B.json`.
   The upload cannot create folders, so the service creates `domains/<d>/` itself (at start for every domain, and when a
   domain is created); a 30 MB upload took 13 s.
8. Keep `DSS_ALLOW_JOB_SUBMISSION=0` until the first job submission has been approved. FlexServ jobs run on the portals
   system `vista-flexserv-dss`; create it once with `POST https://portals.tapis.io/v3/systems` and the body in
   `deploy/tapis/vista-flexserv.system.json`, and give each submitting user a TMS key (`docs/service.md`). Set
   `DSS_TAPIS_ALLOCATION` for the worker.

## Deployed (2026-11-30)

`dsskagdb`, `dsskagsearch` and `dsskagapi` run on `portals` with images `sha-4954863`; the query service is at
`https://dsskagapi.pods.portals.tapis.io`. Loaded: project `gw-team` with the synthetic `vbd` domain only (the groundwater
domain waits for UT Libraries' terms, because its layers hold paper text). Learned while deploying:

- **Image references:** Tapis refuses a digest-pinned image (`repo@sha256:...`) against the allowlist; pin by tag.
- **Routes settle after AVAILABLE:** for a minute or two after a pod reports AVAILABLE (`networking_live` false), its
  address serves a Tapis splash page (HTTP 503, or 400 for POST) and PostgreSQL connections end with "SSL error: unexpected
  eof". Wait for `networking_live: true` before testing or migrating.
- **PostgreSQL from outside a pod:** `dsskagdb.pods.portals.tapis.io:443`, `sslmode=require`, standard negotiation (not
  `sslnegotiation=direct`).
- **A 502 from `POST /v3/pods`** can still create the pod (seen with the 5 GB search-models image); check before retrying.
- **First question after a search-models start** takes about a minute while the models load.

## Sign-in (2026-11-30)

The web page signs people in the way MINT's DYNAMO UI does: "Sign in with TACC" sends the browser to
`https://portals.tapis.io/v3/oauth2/authorize` with the Tapis OAuth client `dsskag-prod` (owner `wmobley`, callback
`https://dsskagapi.pods.portals.tapis.io/oauth2/callback`, `response_type=token`). Tapis returns the access token in the URL
fragment; the page checks its random `state`, keeps the token in `sessionStorage` and sends it as `Authorization: Bearer`.
The service verifies every token with Tapis (userinfo) as before. Sign Out clears the token and opens
`/v3/oauth2/logout`. `DSS_OAUTH_CLIENT_ID` overrides the client (e.g. a localhost client for development).

Question review: `DSS_REQUIRED_REVIEWERS` sets how many reviewers must accept a question (default 2; the pod runs with 1).

Access comes from project membership: a signed-in user in no project gets a "No access yet" page; project admins add people
by TACC username in the Members tab (or `POST /projects/{id}/members`). `DSS_PROJECT_CREATORS` (comma-separated usernames)
says who may create projects. Scripts call the API with `Authorization: Bearer <portals token>`.

Tried first and replaced: Tapis's pod login (`tapis_auth`). A fixed `tapis_auth_response_headers` value overwrote the
forwarded token, and no other DSO service uses it to pass tokens to an app.

## Known gaps

- **Private networking is not confirmed.** Tapis Pods reach each other by `<pod_id>.pods.portals.tapis.io`. The script gives
  the database and search-models pods a networking entry because the other pods need to call them, so they may be reachable
  from outside. Protections that do not depend on the network: TLS required on the database, a separate role per service with
  only needed grants, strong passwords, and the shared secret on the search-models routes. Ask TACC whether an allow-list
  or internal-only networking exists, and use it if so.
- **Memory:** the query service keeps each domain's vector cache in memory as Python floats; the groundwater domain loads
  above 1 GB and settles near 800 MB, so the pod has 3 GB. Several large domains need more, or a compact (float32) cache.
- The request bodies in `register_pods.py` follow Subside's script and the Tapis Pods REST layout, but were not run against
  Tapis. The dry run is for you to check them.

## Roll back

`python deploy/tapis/register_pods.py --delete --apply --pods worker api search db` deletes the pods in reverse order
(`--delete` without `--apply` only prints). The volumes `dsskagdbdata`, `dsskaguploads` and `dsskagvectors` are retained, so a later
registration finds the data. Delete a volume only by hand, after checking you no longer need it.
