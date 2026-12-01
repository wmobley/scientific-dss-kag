# Rebuild the Domain Evidence interface in React

## Status

Implemented and deployed (2026-12-01). Pull request #23 merged as `6d38746`; the `dsskagapi` pod runs
`ghcr.io/wmobley/scientific-dss-kag-service:sha-6d38746` and serves the interface at
https://dsskagapi.pods.portals.tapis.io/app/. The spec was revised twice before approval (design reviewer, architect and
skeptic; then a site-wide evaluation from screenshots); every deviation and the deploy are recorded under Decisions.

Statements marked **[assumption]** are the author's estimates or inferences, not verified facts.

## Objective

Replace the hand-written vanilla JavaScript interface of the deployed Domain Evidence service (`static/service.html`,
`service.js`, `service.css`; 216, 689 and 228 lines) with a React application built with the tools MINT's React UI
uses, so that the interface is easier to grow (the Explore tab first), is tested, and looks and behaves like the other
DSO front ends. The JSON API and the database do not change.

Non-goals: no change to the API or the database; no port of the local testbed pages (`index.html`, `admin.html`,
`review.html`); no separate UI pod; no dark mode; no new features beyond the interface improvements listed under
"Redesign scope", which the user approves item by item (Open question 2).

## User need

- **Primary user:** a project member, typically a domain scientist writing or checking a literature review, who asks
  cited questions of a published domain and explores broad research questions. Secondary: project reviewers and
  admins, who review drafted questions, build domains and manage members.
- **Job to be done:** get a cited answer or a structured exploration, read the passages behind each citation, and come
  back to an exploration later or share it with a colleague.
- **Current pain:** the Explore tab renders every part, answer, matched-paper list, sub-part and follow-up form fully
  expanded in one long card with no way to focus on one part; nothing has a URL, so reloading loses the place and an
  exploration cannot be linked; every new tab repeats the same hand-written loading, error, form and badge code; there
  are no interface tests.
- **Definition of success:** every behaviour in the inventory below works in the React interface on the pod; an
  exploration opens from its URL after a reload; a part can be collapsed and the rest of the page stays readable; the
  interface has a test suite that runs in CI; the browser console shows no Content Security Policy violation.

## Current code/system summary

- **What is served.** `service_api.py` returns `static/service.html` at `/` and `/oauth2/callback`, `service.js` and
  `service.css` by name, PNG logos under `/logos/{name}`, and a public `/auth-config` (Tapis client id and URLs). The
  Python test `PUBLIC_PATHS` in `tests/test_service_api.py` (line 16) enumerates exactly these public routes.
- **The middleware** (`service_api.py` lines 209–238) rejects cross-site writes, caps body size, logs each request, and
  sets on every response `X-Content-Type-Options`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store`, and
  `Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors
  'none'; base-uri 'none'; form-action 'self'`. No inline scripts or styles are allowed.
- **One page, five tabs.** `service.html` lays out MINT's AppShell by hand (dark header with TACC and UT branding,
  collapsible sidebar listing domains and work tabs, footer). Tabs: Ask, Explore, Review questions, Build domain,
  Members (project admins). Pre-app states: sign-in (TACC button, and on loopback a "Local development" form with a
  pasted token or a dev username), "no access yet", "no domains". Tabs are not in the URL.
- **`service.js`.** DOM helpers `$`/`el`/`clear`; an `api()` wrapper that sends the auth header, unwraps
  `{detail: {code, message, reasons}}` into an `Error` with `status` and `reasons`, and never clears the session itself;
  `start()` clears a stored Tapis token only when `GET /me` returns 401 and the sign-in is not the dev kind. Tapis
  sign-in copied from MINT's implicit flow (random `state` in `sessionStorage`, token in `sessionStorage` under
  `dss.tapisToken`, `Authorization: Bearer`). One render function per tab. Citation marks `[evidence-id]` become
  numbered buttons that fetch and show the passage. All server text is inserted with `textContent`.
- **Behaviour inventory** (everything the React interface must keep; built from reading `service.js`):
  - Auth: TACC sign-in, callback with `state` check and the fragment removed from the URL, sign out through Tapis
    logout, pasted-token and dev-username sign-in on loopback kept in memory only, token cleared only on a 401 from
    `/me` at start, "no access yet" when `me.has_access` is false, project creators count as having access.
  - Shell: domain list in the sidebar with the published/draft marker, "no domains" hides the tabs, Members tab only
    for admins of a project, sidebar collapse, page title and subtitle per domain.
  - Ask: plain and in-depth modes; the answer card with cited paragraphs, the older claims-format answer, the scorecard
    table, gaps and uncertainties with citations; numbered references with passage toggle.
  - Explore: break down, edit breakdown (1–5 parts, 3 narrower questions each, "changing a part clears its answer"),
    papers per part (5/10/15), notes fetched one part at a time with the loop stopping at the first failure, "Show
    papers whose notes match", remove a paper, answer / answer all / answer again, statuses `pending running answered
    failed stale` with their badges, abstained wording, break down further, follow-ups (up to 5 per part), overview and
    rewrite overview, add to review questions (and the "in review questions as ..." badge), delete when `can_delete`,
    saved explorations list with author, date and the promoted badge.
  - Review: question list and tree, decision buttons, the editor that hides the rubric for research questions, the
    admin Settle action for disagreements, the summary and rule text.
  - Build: uploads table with coverage line, sequential uploads with a per-file alert, jobs table (last 10, newest
    first; a failed jobs fetch shows "No jobs yet" rather than an error, because members cannot read jobs), start
    jobs (the API's cancel and retry have no buttons in the page), publish with the `reasons` list on failure. No
    polling exists today, and no button is disabled while its request runs.
  - Members: list, add with role, remove, only for admins.

### What the current interface gets wrong (evaluation from screenshots, 2026-12-01)

Method: the service was run in memory with seeded data (a published and a draft domain, seven review questions across
the four sets including a research question with two sub-questions, three uploads, a running and a cancelled job, a
fully worked exploration with sub-parts, a follow-up and an overview, four members), signed in as a project admin, and
every tab was captured at desktop width plus the Explore tab at phone width. Script:
`/private/tmp/claude-502/-Users-wmobley-Documents-Github-agents/98c486dd-334c-45f9-8430-209c971e2dcb/scratchpad/demo_service.py`;
screenshots in `shots/` beside it. The React work should keep this seeded app as a development harness (proposed:
`scripts/demo_service.py`) because its responses are also the MSW fixtures.

Shell and behaviour shared by every tab:

- The sidebar truncates domain titles ("Vector-borne disease spe…") and shows no status, so the published and the
  draft domain look identical; a user in several projects gets one flat list with no project grouping.
- The page header packs status, role, project, benchmark agreement and paper coverage into one line of small grey
  text ("sentences: 1.00 agreement over 1 questions" also reads badly). This is domain-level trust information with
  no home of its own.
- Content stretches to the full width of the main pane (about 900 px of running text at 1200 px); answers need a
  reading width.
- Every tab opens with its input card, so the answer or the opened exploration starts below the fold.
- Feedback is browser `alert` and `confirm` dialogs; a question under three characters does nothing at all; buttons
  stay enabled while a request runs (double submits are possible); loading is one line of text; there are no empty
  states beyond a grey sentence.
- Build and its Publish button appear for every role, though only admins may run jobs or publish; members who click
  get an error dialog.
- Internal identifiers are prominent (`q-r-1`, `ev-predictors`, `job-99a16d47da48`); dates are raw ISO strings.
- Accessibility: the review filter has `role="tablist"` but its buttons have no tab role or selected state; sidebar
  items carry no current-page marker; reference ids are 11 px.

Ask:

- The answer card does not restate the question, and asking again replaces the previous answer, so there is no
  session history to compare answers.
- "How far this domain can be trusted" appears only after a question and repeats under every answer; it belongs to
  the domain, not the answer.
- References expose evidence ids beside each title.

Explore:

- Every part, its answer, its matched papers, its sub-parts and a follow-up field are fully expanded, so a worked
  exploration is three screens long; at phone width each part shows three stacked follow-up inputs.
- The exploration's question is set in the same 16 px as the "Explore a research question" card title, so the page
  has no clear top; the four actions (Edit breakdown, Rewrite overview, Add to review questions, Delete) carry equal
  weight with Delete beside them.
- Saved explorations is a bullet list below the opened exploration with no status, part count or highlight for the
  one that is open.
- The breakdown editor swaps the whole view for stacks of unlabelled inputs (label, question, narrower questions are
  told apart only by placeholder text, which disappears once filled).

Review:

- The question id is the boldest element on each row; the question text comes second.
- Every row carries "Your decision: none" plus Accept, Edit and Reject, and the whole domain is one page. With a real
  domain (hundreds of drafted questions) there is no pagination, no "next undecided" flow and no keyboard path, so a
  two-reviewer pass is slow.
- Status badges double up ("waiting (0 of 2)" next to "drafted"); the origin badge adds little.

Build:

- The native file input is unstyled; there is no drop zone, no per-file progress during the sequential uploads, and
  errors come one dialog per file.
- The four pipeline buttons give no sense of order or of what has run; the description sentence carries that.
- Job states are all the same grey badge; cancel and retry exist in the API but not in the page; a running job never
  updates until the tab is reopened.

Members: sound; the role legend is one long sentence, and changing a role has no confirmation.

Missing surfaces: the API has `POST /projects`, `POST /domains`, `PUT /domains/{id}/references` and job `cancel` and
`retry`, but the page calls none of them, so admins create projects and domains and set the reference list with
scripts. Every API error carries a `code` (`daily_limit`, `busy`, `quota`, `index_not_ready`, `search_unavailable`,
`models_unavailable`, `not_found`, `cross_site`, `too_large`), but the page shows only the raw message.
- **Image and deploy.** `Dockerfile.service` is a single Python stage; `pip install .` (hatchling) packages
  `src/scientific_dss_kag`. hatchling excludes files ignored by git from the wheel unless they are listed as
  `artifacts`; today `[tool.hatch.build.targets.wheel.force-include]` adds the ontology, domains, knowledge and benchmark
  folders. `.github/workflows/build-images.yml` builds on push to `main` when `src/**` and a few other paths change,
  tagged `sha-<commit>` and `latest`. The pod `dsskagapi` is registered with `deploy/tapis/register_pods.py
  --image-tag sha-...` by the user; the pod runs `sha-d0af1c5`. The Tapis OAuth client's redirect URL is
  `https://dsskagapi.pods.portals.tapis.io/oauth2/callback`.
- **Local run.** `DSS_SERVICE_MODE=1 DSS_AUTH_MODE=dev uv run uvicorn scientific_dss_kag.api:app --port 8093`
  (docs/service.md).
- **Routing facts.** Starlette's router returns the first route that matches path and method; a route that matches the
  path but not the method is only remembered for a 405 if nothing matches fully (`starlette/routing.py`, `Router.app`).
  So a page route can share a path with an API `POST`, but never with an API `GET`. The API has `GET` routes at
  `/projects/{project_id}/members`, `/domains/{domain_id}` and nine paths under it.
- **MINT's React UI (the template).** React 18, TypeScript strict, Vite 5, Tailwind 3 + shadcn/ui (Radix primitives,
  CVA, clsx, tailwind-merge), React Router 6, Vitest + Testing Library + MSW, ESLint 9 flat config + Prettier; Node 24
  or newer (`package.json`; its CLAUDE.md's "20" is stale). Layout in `src/components/layout/`, auth in `src/lib/auth/`
  (supports the authorization-code flow with PKCE and the implicit flow; tokens in `localStorage`), shadcn primitives in
  `src/components/ui/`, `src/components/common/`, pages in `src/pages/`. Shipped as its own nginx container with a
  runtime `env-config.js`; data layer Apollo over GraphQL. Its Radix Dialog, Select and Popover depend on
  `react-remove-scroll`, which injects a `<style>` element through `react-style-singleton` (it can carry a nonce from
  `get-nonce`); Radix ScrollArea renders an inline `<style>` too **[assumption, from memory; verify in PR 1]**.

## Proposed design

Everything in this section is proposed and pending the user's approval unless the Decisions section says otherwise.

### Scope

In scope: the deployed Domain Evidence interface, the whole behaviour inventory above, and the Explore tab redesign
(approved separately). Out of scope: the local testbed pages; they are not deployed, serve the researcher running the
testbed on one machine, and can be ported later in their own spec.

### Stack (copied from MINT's React UI)

| Concern | Choice | Why |
|---|---|---|
| View | React 18 + TypeScript (strict, `noUncheckedIndexedAccess`) | MINT's choice; typed API shapes |
| Build | Vite 5 | MINT's choice |
| Look | TACC Core-Styles (`@tacc/core-styles` 2.59.2, MIT, pure CSS): its tokens, elements and components | TACC's shared design system (Core-Portal, TACC User Portal, DesignSafe, Hazmapper); already used by the DSO app `modflow-suite/flopy-interactive`; the user's choice |
| Layout | Tailwind CSS 3 for layout utilities only, with its colour and spacing scales mapped to Core-Styles tokens and preflight off | One spacing and colour vocabulary; Tailwind's reset would fight Core-Styles' element rules |
| Behaviour | Radix primitives without shadcn's styling (accordion, collapsible, tabs, tooltip, toast), styled with Core-Styles tokens | Accessible behaviour that Core-Styles does not provide |
| Routing | React Router 6, `BrowserRouter` with `basename="/app"` | MINT's choice; gives each domain, tab and exploration a URL |
| Server state | TanStack Query 5 | REST counterpart of MINT's Apollo cache: loading and error state, refetch after writes |
| API types | `openapi-typescript` (dev only) generating `lib/api-types.ts` from the service's `/openapi.json` | Types cannot drift from the Python models; a test fails when they do |
| Tests | Vitest + Testing Library + MSW 2, `vitest-axe` for accessibility | MINT's choice; MSW handlers mirror the Python test fixtures |
| Loading | `React.lazy` per route, a bundle-size budget checked in CI | Members and Build code does not load for members |
| Lint and format | ESLint 9 flat config, Prettier with the Tailwind plugin | MINT's config, copied |
| Node | 24 or newer; the user has 26 | |

Not copied from MINT: Apollo and GraphQL codegen (the service is REST); react-hook-form and zod (the forms are a
textarea and a select; add them only if a form grows); maps; the nginx container and `env-config.js` (runtime
configuration comes from the same-origin `/auth-config`); the PKCE flow and `localStorage` (see Authentication).

How the three fit together: Core-Styles supplies the look (classes such as `c-button`, `c-button--primary`,
`c-button--secondary`, `c-card`, `c-pill`, `c-tag`, `c-message--type-error`, `c-form`, `c-nav`, `c-data-list`,
`c-callout`, `o-table-wrap`, `o-section`, `s-header`, `s-footer`, `u-dark-context`, and the table and heading
elements), imported layer by layer from `dist/` (settings, generics, elements, then only the components used) inside
CSS cascade layers, as Core-Styles' own quickstart does. Tailwind utilities handle flex, grid, gap, width and
responsive variants, with `theme.spacing` and `theme.colors` pointing at the Core-Styles custom properties and
`corePlugins.preflight` off. Radix primitives supply behaviour where Core-Styles has no component: accordion,
collapsible, tabs, tooltip and toast, each styled with the same tokens. Not used under the strict CSP: Radix Select
(a styled native `<select>`, which Core-Styles' form layer covers), modal Dialog and AlertDialog (`window.confirm` as
today, or Dialog with `modal={false}`), ScrollArea (`overflow-auto`). A test fails the suite if any `<style>`
element appears in the document (see Risks).

What Core-Styles gives, from its token file and bundles: a neutral scale (#fff, #f4f4f4, #d7d7d7, #afafaf, #707070,
#484848, #222), the TACC accent blue (#003399 normal, #3d6acc light, #aac7ff and #caddfe lighter), secondary (warm
brown) and tertiary (teal) families, semantic families `success`, `warning`, `danger`, `info` and `extra` each with
`x-light` to `x-dark` steps and a `weak` tint, a spacing scale `--global-space--xx-small` 2 px, `x-small` 4, `small`
8, `normal` 16, `large` 24, `x-large` 48, border widths 1 to 5 px, font weights, and Benton Sans (self-hosted `.otf`
files in the package) as the portal sans. Its `base.css` also imports Roboto from Google Fonts and `portal.css`
embeds an icon font as a data URI; the layer-by-layer import avoids both (see Risks).

Dependencies are pinned to exact versions in `package.json` with a committed `package-lock.json`, matching how the
Python side pins. **[assumption]** About 25 production and development packages. The complete list is attached to the
PR 1 description for approval before merge (memory: third-party code needs approval).

### Where it lives and how it is served

```
scientific-dss-kag/
  ui/                                  # the React application (new)
    package.json, package-lock.json, vite.config.ts (base: '/app/'), tsconfig.json, tailwind.config.ts,
    postcss.config.js, components.json, eslint.config.js, vitest.config.ts, index.html, README.md, CLAUDE.md
    src/ ...                            # see Structure; the TACC and UT logos are imported assets
  src/scientific_dss_kag/static/app/   # Vite's build output: git-ignored, listed as a hatch artifact so the wheel keeps it
```

Served from the API, same origin, with the whole interface under one prefix the API never uses:

| Route | Response |
|---|---|
| `GET /` | 307 redirect to `/app/` |
| `GET /app` and `GET /app/{path:path}` except `/app/assets/...` | `static/app/index.html`, `Cache-Control: no-store` |
| `GET /app/assets/{name}` | the hashed bundle, `Cache-Control: public, max-age=31536000, immutable`; `name` must match `^[A-Za-z0-9._-]+$` and exist, else JSON 404 (no filesystem join with user input) |
| `GET /oauth2/callback` | `static/app/index.html` (Tapis returns here; unchanged URL) |
| `/auth-config`, `/health` | unchanged |
| `/service.js`, `/service.css`, `/logos/{name}` | removed in PR 3 |

The middleware's `Cache-Control: no-store` becomes a default (`setdefault`) so the asset route's header survives. A
test cross-checks `app.routes` and fails if any API route starts with `/app` or `/oauth2`. Trailing-slash and `HEAD`
behaviour is covered by tests (`redirect_slashes` stays on).

If `static/app/index.html` is missing, `GET /app` returns a plain HTML page saying how to build the interface, so a
source checkout still starts and `pytest` passes without Node. `Dockerfile.service` asserts the file exists before
`pip install` and again in the final image, so the fallback can never ship.

Client routes (within `/app`):

```
/                                      first domain's Ask tab, or sign-in / no-access / no-domains
/domains/:id/ask
/domains/:id/explore                   saved explorations and the new-question form
/domains/:id/explore/:eid              one exploration
/domains/:id/review
/domains/:id/build
/projects/:pid/members
/*                                     not found (also used for a domain the user can no longer see)
```

### Authentication

Same flow as today, in TypeScript, structured like MINT's `src/lib/auth/`:

- `oauth2-adapter.ts`: authorize URL from `/auth-config`, `response_type=token`, random `state` in `sessionStorage`,
  redirect URI `window.location.origin + "/oauth2/callback"`; logout through Tapis. This deliberately keeps the
  implicit flow that is deployed and registered with Tapis today rather than MINT's PKCE flow (the service holds no
  client secret and verifies every token with Tapis; changing the flow is out of scope).
- `callback.ts`: runs once in `main.tsx` before the router mounts: reads the fragment, checks `state`, stores the
  token, strips the fragment with `history.replaceState`, and then the app renders. Running before React means
  StrictMode's double effects cannot consume the `state` twice.
- `token-store.ts`: Tapis token in `sessionStorage` under `dss.tapisToken` (same key as today, so during the
  side-by-side period both interfaces share one sign-in); dev sign-ins in memory only.
- `AuthProvider.tsx` + `useAuth()`: `{status, me, signIn, signOut, header}`. The 401 rule is the current one and no
  wider: a stored Tapis token is cleared only when `GET /me` fails with 401 at start; `api.ts` never clears anything;
  a 401 from any other call shows that call's error.
- `api.ts`: one fetch wrapper that adds the auth header, sends JSON, and throws `ApiError {status, code, message,
  reasons}`. TanStack Query is configured with `retry: false` for `ApiError`, so 4xx errors are neither retried nor
  delayed.

### Structure

```
ui/src/
  main.tsx                     callback.ts first, then providers: QueryClient, Auth, Router (basename /app)
  App.tsx                      route table
  lib/
    api.ts                     fetch wrapper and ApiError
    auth/                      oauth2-adapter.ts, callback.ts, token-store.ts, AuthProvider.tsx, useAuth.ts
    queries/                   TanStack Query hooks, one file per resource:
                               me.ts, domains.ts, ask.ts, explorations.ts, questions.ts, uploads.ts, jobs.ts, members.ts
    serial.ts                  a module-level serial queue (the notes fetch runs one part at a time)
    citations.ts               [evidence-id] marks -> numbered references (pure; unit-tested)
    api-types.ts               generated from /openapi.json by openapi-typescript (committed; a test regenerates and diffs)
    errors.ts                  API error code -> message and action
    drafts.ts                  per-domain drafts in sessionStorage
  components/
    ui/                        thin React wrappers over Core-Styles classes (Button, Card, Pill, Message, Field,
                               Table) and the Radix behaviours styled with Core tokens (Accordion, Collapsible,
                               Tabs, Tooltip, Toast)
    layout/                    AppShell, Header (Core-Styles s-header with TACC and UT branding), Sidebar, Footer
                               (s-footer); layout copied from MINT, look from Core-Styles
    common/                    ErrorBoundary, EmptyState, LoadingState, RequireAccess, NativeSelect
    evidence/                  CitedText, ReferenceList, PassageToggle (fetches /passages/{id}), Scorecard, GapsList
    ask/                       AskForm, AnswerCard
    explore/                   ExplorationList, NewExplorationForm, ExplorationHeader (actions, promote, delete),
                               PartNavigator, PartAccordion, PartCard, PapersForPart, FollowUps, BreakdownEditor,
                               OverviewCard
    review/                    QuestionList, QuestionItem, QuestionEditor, SettleControls, ReviewSummary
    build/                     UploadForm, UploadTable, JobTable, JobControls, PublishPanel
    members/                   MemberList, AddMemberForm
  pages/                       SignInPage, NoAccessPage, NoDomainsPage, DomainLayout, AskPage, ExplorePage,
                               ExplorationPage, ReviewPage, BuildPage, MembersPage, NotFoundPage
  styles/globals.css           cascade layers: Core-Styles settings, generics, elements, the used components; then
                               the app's semantic tokens mapped onto Core-Styles tokens; then Tailwind utilities
  test/                        setup.ts (fails on any <style> element), msw/handlers.ts (responses copied from the
                               Python test fixtures), render.tsx
```

Folders are created when their first component lands, not up front.

### Redesign scope (Open question 2)

The user asked for the whole site to be evaluated with the rewrite. Each item below answers a finding in the
evaluation; none changes the API. "Core" items are proposed as part of the port; "Next" items are proposed for a
follow-up if the user prefers a smaller first release.

Core, shared:

1. **URLs** for domain, tab and exploration (the router), with the review filter in the query string.
2. **Sidebar**: full titles with a status dot (published or draft), grouped by project when the user has more than
   one; a current-page marker.
3. **Header and a Trust panel**: the header keeps title, status and role; benchmark agreement and paper coverage move
   to a "How far this domain can be trusted" panel opened from the header, which also replaces the scorecard that
   today repeats under every answer.
4. **Reading width** of about 72 characters for answers and questions; the page itself capped at 1,100 px.
5. **Feedback**: toasts for success and failure in place of `alert`; inline validation messages (a question under
   three characters says so); buttons disabled with a spinner while their request runs; skeleton loaders; designed
   empty states.
6. **Role-aware navigation**: Build only for reviewers and admins, Members only for admins, Publish and job buttons
   only for admins, uploads wherever the role allows them.
7. **Identifiers and dates**: question, evidence and job ids shown small on hover or copy, not in the reading line;
   dates humanised ("today", "3 days ago") with the full date on hover.
8. **Accessibility**: real tabs for the review filter, `aria-current` on navigation, 12 px minimum text; focus moves
   to an answer when it arrives and the answer region is announced (`aria-live`); focus returns after dialogs; a skip
   link; an axe check in every page test.
9. **Errors by code**: each API error code maps to a specific message and action (for `search_unavailable`: "the
   search models are starting; the first question after a restart takes about a minute, try again shortly"; for
   `daily_limit`: when it resets and, for in-depth, the plain-mode alternative; for `busy`: wait for the running
   request). Unknown codes fall back to the server message.
10. **Drafts, return route and unsaved edits**: typed questions are kept per domain in `sessionStorage` so switching
    tabs does not lose them; after a sign-in redirect the user returns to the page they were on (the route is carried
    in the OAuth `state`); leaving the breakdown or question editor with unsaved edits asks first (router blocker).
11. **Fresh data for concurrent reviewers**: queries refetch on window focus and after every mutation; Review and
    Explore pages show the other reviewer's or member's changes without a reload.
12. **Admin surfaces the page lacks today**: create project (for `DSS_PROJECT_CREATORS`), create domain, set the
    review's reference list, and job Cancel and Retry, all on the existing routes.
13. **An error boundary** per route with a "copy details" button (route, time, error) for bug reports.

Core, Ask: the answer card restates the question; a session history (client-side, newest first) lets earlier answers
be reopened; mode and the experimental note stay; the Trust panel's column names (agreement, right paper, right
passage, known ceiling) get tooltip definitions and a link to the service docs.

Core, Explore (the items first discussed on 2026-12-01):

- **Parts are an accordion.** Each top-level part is an `Accordion` item: header with label, status badge and answer
  preview; body with the answer, a collapsed "Papers whose notes match (n)" section, actions and children. Open state
  is component state keyed by part id and survives refetches. Default open: the part the user acted on, else the first
  unanswered.
- **A part navigator** at the top: one chip per part with a status dot; "3 of 5 answered"; clicking scrolls to and
  opens that part; "Expand all / Collapse all".
- **Sub-parts and follow-ups** show as counts on the parent and open on click; follow-ups collect under one section.
- **The follow-up input appears on demand** rather than as an empty field in every part.
- **Saved explorations are the list page**; opening one navigates to its URL, so it can be linked and reloaded.
- **In-flight state.** `running` is client-only today. The React version keeps an in-flight set per exploration in
  the serial queue module and merges it into the rendered status, so a refetch cannot erase it. Navigating away does
  not cancel requests already sent (the server is doing the work anyway); the queue drops the parts not yet sent and
  the page refetches on return.
- **Hierarchy and actions.** The exploration's question becomes the page title; one primary action at a time (Answer
  all, then Write an overview), the rest secondary, Delete in an overflow menu with a confirmation.
- **The breakdown editor** gets labelled fields and edits in place rather than replacing the page.
- **No new features otherwise**: same endpoints, same order (plan, then notes one part at a time, then answers in
  parallel), same caps.

Core, Review: question text first and the id secondary; one status badge per row; a **queue mode** beside the list
(the next undecided question, progress "12 of 80", Accept / Edit / Reject with keyboard shortcuts A, E, R) for the
two-reviewer pass; Accept and Reject apply optimistically with an Undo toast (a decision can be changed, so undo is
just the opposite call); the research-question tree keeps its collapsible breakdown.

Core, Build: a styled drop zone with per-file progress and inline errors; the pipeline as a stepper (Process, Check,
Benchmark, Publish) showing which steps have run and the latest job state of each; job states coloured (queued,
running, done, failed, cancelled) with Cancel and Retry buttons wired to the existing routes.

Core, Members: a role legend as three short lines; a confirmation when changing a role.

### Visual and interaction rules

The design system for the interface. The implementer follows these; a reviewer checks the screenshots against them.

Hierarchy and layout:

- One page title per view: the tab's subject (the question asked, the exploration's question, "Review questions",
  "Build") is the h1; the domain becomes a breadcrumb with its status badge. Headings nest in order (h1, h2, h3).
- Type and spacing come from Core-Styles: Benton Sans, its heading scale, and the `--global-space--*` steps (2, 4,
  8, 16, 24, 48 px) as the only spacing values; Tailwind's spacing scale is replaced by that list.
- The input card is full size only while nothing is shown; once an answer or exploration exists it collapses to one
  line at the top of the page, so content starts above the fold.
- Cited reading uses two columns at 1,100 px and above: the answer in a 72-character reading column, references and
  the opened passage in a side panel, so a citation click never scrolls the reader away. Below that width the panel
  becomes a drawer.

Consistency:

- Button grammar: one primary button per view (the action that moves the work forward), outline for the others,
  destructive styling and separation for Delete and Remove only, ghost for Cancel. Destructive actions are never
  adjacent to a primary.
- Badge vocabulary: status (published, draft, answered, waiting, running, failed, cancelled) carries colour; origin
  and role (drafted, human, member, admin) use the outline style; never two badges that say the same thing; job and
  part states share one colour set.
- Native controls (file input, selects) are styled to the system but remain native elements, as the security rule
  requires.
- Tables: numbers right-aligned, empty values as a muted dash, a row hover, sticky header on long tables.
- Semantic colour tokens defined on Core-Styles' families: `status-published` and `state-done` on `success`
  (`x-dark` text on `x-light`), `status-draft` and `state-queued` on `info`, `state-running` on `extra`,
  `state-failed` on `danger`, `state-cancelled` on `info`, `warning` on `warning`, and `citation` on the accent blue
  (`--global-color-accent--light`, #3d6acc). Components use these names, never a raw grey or the accent for a status
  (today "answered" is painted in the near-black primary).
- Cards group a form or a table. Running text, answers, question lists and trees sit directly on the page under a
  heading, so the page is not a stack of equal white boxes.
- Identity comes from TACC Core-Styles (the same system as the TACC User Portal and DesignSafe), the evidence idiom
  (numbered citations, passage panel, tree lines) and the plain, specific copy. No decorative gradients,
  illustrations or stock imagery; icons stay lucide, as in MINT, for consistency across DSO.

Interaction:

- Progressive disclosure: matched papers, sub-parts, follow-ups, linked questions and breakdown trees default closed
  with a count on the header; open state persists while the view is open.
- Motion only for expand and collapse, skeletons that match the final layout, and toasts; all honour the reduced-
  motion preference.
- Destructive actions confirm in a dialog that names the thing; reversible actions (review decisions) get Undo
  instead of a confirmation.
- Terms (agreement, right paper, known ceiling, candidate, in-depth) get a dotted underline and a tooltip where they
  appear; card descriptions shrink to one sentence or go.
- Empty states, errors and helper lines are one plain sentence that says what to do next, specific to the situation
  ("No drafted questions yet. Run Check drafted questions under Build."), never generic ("No data") and never jokey.
- Hover and pressed states are defined once for buttons, rows, navigation items and citations, and used everywhere.

Responsive:

- Below 900 px the sidebar is a drawer, cards are full-bleed with 16 px gutters, trees drop connector lines and
  indent 12 px, action rows stack; touch targets are at least 40 px.

Accessibility:

- Contrast checked on badges and muted text; visible focus rings on every control; headings in order; the earlier
  list (live regions, focus management, skip link, axe checks) applies.

Next (follow-up unless the user wants them now):

- Refreshing the jobs table while a job runs (polling; a new feature with a request cost).
- Keyboard submit (Cmd+Enter) in the Ask and Explore forms.
- Phone layout: parts as a single column with shallower indentation and the sidebar as a drawer.
- Dark mode.
- Remaining daily budget in the interface ("12 of 140 exploring calls left today"): needs a new route that reports
  the caps and today's usage.
- Export an answer or an exploration as Markdown with its citations and passages.
- Browser-driven end-to-end tests against the seeded demo server (Playwright installs a browser, which needs its
  own approval).

### Data flow

```
browser ── React Router ──> page ── TanStack Query hook ──> lib/api.ts ── fetch (Bearer) ──> service_api.py
                                            │                                                   │
                                            └── cache per key (domain, exploration, questions) <── JSON
mutations (ask, plan, answer, review, upload, publish) invalidate the keys they change; no polling (as today).
```

Build and ship:

```
ui/ (npm ci, npm run build) ──> src/scientific_dss_kag/static/app/ ──> pip install . ──> image ──> pod
```

`Dockerfile.service` gains a first stage `FROM node:24-alpine` (digest pinned like the Python stage) that builds `ui/`
and whose `dist/` is copied into `static/app/` in the Python stage before `pip install`, with the existence assertions
above. `pyproject.toml` lists `src/scientific_dss_kag/static/app/**` under hatch `artifacts`. `.dockerignore` adds
`ui/node_modules` and `ui/dist`. `build-images.yml` adds `ui/**` to its path filters. `tests.yml` gains a Node job:
`npm ci`, `npm run lint`, `npm run typecheck`, `npm test`, `npm run build`, and a check that the built `index.html`
contains no inline `<script>` or `<style>`.

### Migration plan

One pull request (the user's decision), built on a branch in three slices so each can be checked before the next:

1. **Shell and Ask.** `ui/` scaffold, shell, auth, sidebar, the Ask tab, the `/app` routes, hatch artifact, Docker
   stage and CI. Checked locally against the seeded demo app: sign-in states, ask, passage, the Trust panel, zero CSP
   violations on the built app served by the API.
2. **The other tabs.** Explore, Review, Build, Members, the pre-app states, tests for each item of the behaviour
   inventory and each approved redesign item.
3. **Switch over.** `/` redirects to `/app/`; `service.html`, `service.js`, `service.css` and `/logos` are deleted;
   `PUBLIC_PATHS`, docs and the DSO architecture page are updated.

Each slice ends with a design check: the seeded demo app is screenshotted at desktop and phone widths and compared
against the Visual and interaction rules before the next slice starts, so no slice ships as an unreviewed generated
layout.

Before merging, the branch is checked on Tapis: `build-images.yml` already pushes a `sha-` tag on a manual
`workflow_dispatch`, so the user can deploy the branch image to `dsskagapi`, run the pod checklist in the test plan,
and roll back to the current tag if anything fails. The merge then deploys as usual.

## Files likely affected

- New: `ui/**` (**[assumption]** 3,500–5,000 lines of TypeScript, TSX, CSS and tests, given the behaviour inventory
  and the Explore redesign; not compared against MINT's counts).
- `src/scientific_dss_kag/service_api.py`: a `PAGE_PREFIX = "/app"` constant, the page and asset handlers, the
  `setdefault` cache header, the redirect at `/`, the missing-build fallback.
- `src/scientific_dss_kag/static/`: `service.html`, `service.js`, `service.css`, `logos/` removed in PR 3; `app/` is
  build output (git-ignored).
- `pyproject.toml` (hatch `artifacts`), `Dockerfile.service`, `.dockerignore`, `.gitignore`,
  `.github/workflows/build-images.yml`, `.github/workflows/tests.yml`.
- `tests/test_service_api.py`: `PUBLIC_PATHS`, page, asset, redirect, cache-header, CSP and route cross-check tests.
- `docs/service.md`, `README.md`, `CONTRIBUTING.md`, `deploy/README.md`.
- DSO architecture: `docs/services/scientific-dss-kag.md`, `docs/dev/local-setup.md`, `docs/dev/port-reference.md`.

## API/schema changes

None to the JSON API or the database. HTTP surface of the service:

| Change | Detail |
|---|---|
| Added | `GET /app`, `GET /app/{path}` (page), `GET /app/assets/{name}` (bundles), `GET /` now redirects |
| Removed (PR 3) | `GET /service.js`, `GET /service.css`, `GET /logos/{name}` |
| Unchanged | `/health`, `/auth-config`, `/oauth2/callback`, every signed-in route |

The Vite dev server (port 5175, the user's decision; to be registered in the DSO port reference, where 5173 and 5174
are taken by Stories and Subside) proxies `/me`, `/domains`, `/projects`, `/auth-config` and `/oauth2` to the local service
on 8093, so development stays same-origin and dev sign-in keeps working. The dev server injects inline scripts for hot
reload and is never behind the CSP; only the built app is.

## Risks and tradeoffs

- **Content Security Policy.** The policy forbids inline scripts and styles and stays byte-for-byte unchanged.
  Vite's production build emits only external files; Tailwind is a stylesheet; React sets `style` props through the
  CSSOM, which `style-src 'self'` allows. What breaks it: Radix components that inject a `<style>` element (Select,
  modal Dialog and AlertDialog through `react-remove-scroll`; ScrollArea). Controls: the allowed-component list above,
  a jsdom test that fails when any `<style>` element is inserted during any page test, the CI check on the built
  `index.html`, and the PR 1 console check on the built app served by the API (not the dev server). Fallback if a
  needed component cannot avoid it: a per-response nonce templated into `index.html` by the server, as `/docs` already
  does for Swagger, passed to `react-style-singleton` through `get-nonce`'s `setNonce`. Never `'unsafe-inline'`.
- **Core-Styles under the CSP.** `base.css` imports Roboto from Google Fonts (an external stylesheet and font, both
  blocked) and `portal.css` embeds an icon font as a data URI (blocked, since `font-src` falls back to `'self'`).
  Control: import the layers and components individually from `dist/` so neither file is loaded; Benton Sans ships
  as files in the package and Vite bundles them same-origin. If a needed component turns out to require the icon
  font, the one-line change `font-src 'self' data:` is recorded as a decision; the Google import is never allowed.
- **Core-Styles and Tailwind together.** Core-Styles styles elements (`body`, headings, `th`, `input`) and
  Tailwind's preflight resets them; preflight is turned off and Core-Styles loads in an earlier cascade layer. Core-
  Styles was written for server-rendered portal pages, so some components (forms, navigation) expect specific
  markup; the wrappers in `components/ui/` reproduce that markup once. The package is pinned (2.59.2) and upgraded
  deliberately, with the design check catching visual drift.
- **Divergence from MINT's React UI.** MINT uses shadcn's styling; this interface uses Core-Styles. Layout, auth,
  routing, data and test patterns still copy MINT, so the two stay alike where it matters for maintenance, and the
  look matches the TACC portals rather than MINT.
- **Route shadowing.** Solved by the `/app` prefix: no API route can start with `/app`, and a test enforces that.
- **Packaging.** A git-ignored build folder is dropped by hatchling unless listed as an artifact, and a missing build
  would otherwise ship silently as the fallback page. Controls: the hatch `artifacts` entry, two Dockerfile assertions,
  and a test that builds the wheel in CI and lists `static/app/index.html` in it.
- **Behavioural drift during the rewrite.** Controlled by the behaviour inventory (each item becomes a test or a
  manual check), MSW handlers copied from the Python fixtures, and the side-by-side period in PR 1 and 2.
- **Sign-in regressions cannot be rolled back for sessions already issued.** Tokens are tab-scoped
  (`sessionStorage`), so a rollback plus a new tab recovers; a bad callback page would show as "state mismatch" on the
  sign-in page, which is the rollback trigger.
- **Bigger image build.** **[assumption]** A Node stage adds a few minutes to `build-images.yml`; the runtime image
  grows only by the bundle (**[assumption]** under 1 MB).
- **Dependency footprint.** **[assumption]** About 25 npm packages replace zero. Exact pins, lockfile, `npm audit`
  reporting in CI, and the list approved with PR 1.
- **Two toolchains.** Contributors need Node for the interface; the API and `pytest` still run without it.

## Alternatives considered

Rejected by the user: keeping vanilla JavaScript and improving the Explore tab in place (the user asked for React for
the whole site).

Rejected by the author, open to the user's veto:

- **Separate UI pod with nginx, like MINT and Upstream.** Cleanest separation and browser routing for free; costs a
  second image and pod, CORS on the API, moving the Tapis redirect URL and a runtime `env-config.js`. The service
  already serves its page same-origin. A later split changes only `api.ts`'s base URL and the callback origin.
- **Hash routing.** Needs no server routes and cannot collide, but the Tapis token also arrives in the fragment on the
  callback, and the links are uglier. The `/app` prefix removes the collision problem that made this attractive.
- **Page routes without a prefix** (first draft). Collides with `GET /projects/{id}/members` today and with any future
  API `GET`; dropped.
- **shadcn/ui styling, as MINT uses** (first and second drafts). Replaced by TACC Core-Styles at the user's request:
  Core-Styles is TACC's shared system, is pure CSS with no inline styles, and is already a dependency of the DSO app
  `flopy-interactive`, which imports its base and portal bundles and uses `c-button`, `c-card`, `c-pill`,
  `c-message` and `c-page`. Radix stays for behaviour.
- **Next.js or another framework.** No DSO front end uses one; MINT's React UI is the template.
- **Hand-written data hooks instead of TanStack Query.** Fewer dependencies but re-implements caching, invalidation
  and loading state for about eight resources.
- **Porting the local testbed pages too.** Doubles the work for pages that are not deployed; deferred.
- **Adding job polling or other features during the port.** Parity first; features after.

## Test plan

Interface (Vitest, jsdom, MSW), from the behaviour inventory:

- `lib/citations.ts`: one or several ids per mark, unknown ids left as text, numbering shared across parts, order.
- `lib/api.ts`: auth header, `{detail}` unwrapping including `reasons`, no session clearing on 401, `retry: false`.
- Auth: authorize URL from `/auth-config`; callback state check; running `callback.ts` twice does not fail; wrong
  state leaves the user signed out with the message; 401 from `/me` clears a Tapis token but not a dev sign-in.
- `lib/serial.ts`: notes requests run one at a time, the loop stops at the first failure, in-flight parts render as
  running after a refetch, unmount drops unsent parts.
- Each page renders loading, empty, error and populated states; Explore adds collapse and expand, open state across
  a refetch, navigator counts and scrolling, the five-part limit, promote, delete only when `can_delete`, the stale
  badge; Review adds the hidden rubric for research questions and Settle; Build adds sequential uploads, the
  swallowed jobs error, `reasons` on publish failure.
- `lib/errors.ts`: every known code has a message; unknown codes show the server text.
- Drafts survive a tab switch; the return route survives sign-in; the editors block navigation with unsaved edits.
- Review refetches on window focus; an optimistic decision rolls back when the call fails; Undo issues the opposite call.
- The admin forms (project, domain, reference list, job cancel and retry) call the right routes and show their errors.
- Every page test runs an axe check and fails on violations.
- A test regenerates `api-types.ts` from the FastAPI app's schema and fails if it differs from the committed file.
- CI fails if the main bundle exceeds the budget (**[assumption]** 250 KB gzipped to start).
- The test setup fails any test during which a `<style>` element is added to the document.
- Coverage threshold 30 percent to start (MINT's floor; the inventory tests will put it well above that, and the
  threshold is raised in PR 2).

Service (pytest):

- `PUBLIC_PATHS` updated. `GET /` redirects to `/app/`. Each client route under `/app` returns `index.html` with
  `no-store`. `/app/assets/<hashed>` carries the immutable header through the full middleware stack; `/app/assets/..%2F`
  and unknown names return JSON 404. No route in `app.routes` starts with `/app` or `/oauth2` except the page routes.
  The CSP header is unchanged. With `static/app/` absent, `GET /app` returns the fallback page. `HEAD` and trailing
  slashes behave. A CI step builds the wheel and asserts `static/app/index.html` is inside it.

On the pod with the branch image before merge, and again after (manual; the user runs the deploy; results recorded
under Decisions), each with its pass line:

- Sign in with TACC: lands on `/app` signed in as the user. Sign out: back to the sign-in page, Tapis session ended.
- A non-member: "no access yet" page, no sidebar.
- Each tab against the `vbd` domain: the inventory item behaves as on the old page.
- An exploration URL pasted into a new tab: opens that exploration after sign-in.
- Hard reload on any deep link: the same page, not a 404.
- Browser console on the built app: zero CSP reports.
- Rollback trigger: any of the above fails. Action: the user re-registers the pod with the previous `sha-` tag.

## Documentation plan

- `docs/service.md`: Pieces table (`ui/`), Run it locally (npm steps and the dev port), the Explore tab changes.
- `README.md`, `CONTRIBUTING.md`, `deploy/README.md`: Node requirement and the `ui/` commands.
- `ui/README.md` pointing back to this spec; `ui/CLAUDE.md` modelled on MINT's.
- DSO architecture site: `docs/services/scientific-dss-kag.md` (stack row, start locally, interface section),
  `docs/dev/port-reference.md` and `docs/dev/local-setup.md` for the Vite port; commit and push from
  `DSO-Architecture/` (approval needed for the push).

## Rollout/rollback plan

- The branch image is deployed once for the pod checklist, then the merged image. The user runs each deploy with
  `register_pods.py --image-tag`.
- Rollback is redeploying the previous `sha-` tag (currently `sha-d0af1c5`). No data migration is involved. Held
  sign-ins are tab-scoped, so a new tab after rollback is clean.
- The Tapis OAuth client needs no change (same host, same callback path).

## Open questions

1. Scope: the deployed service interface only (recommended), or the local testbed pages too?
2. Redesign scope: approve the "Core" list as written, or strike items (each is independent); and should any "Next"
   item move into this release?
3. Serving: same origin from the API pod under `/app` (recommended), or a separate nginx UI pod like MINT and Upstream?
4. Data layer: TanStack Query (recommended) or hand-written hooks?
5. Dark mode: keep light only (recommended; the tokens are ready for a `.dark` class later)?
6. Content Security Policy: the default is to keep it unchanged and avoid the components that inject inline styles
   (native select, non-modal dialogs, plain scrolling). Say so if you would rather have the server stamp each page
   with a one-time code that allows those styles.
7. Should the seeded demo server used for this evaluation be committed as `scripts/demo_service.py` (recommended: it is
   the development harness and the source of the interface test fixtures)?

Decided: Vite dev port 5175; one pull request.

## Decisions

- 2026-12-01: the user asked for the whole site in React rather than improving the Explore tab in vanilla JavaScript.
  The inline Explore-tab recommendations from the same day (accordion parts, remembered open state, navigator,
  saved-explorations list page, on-demand follow-up input) are folded into this spec as the Explore redesign, subject
  to Open question 2.
- 2026-12-01, review of the first draft (design reviewer, architect, skeptic; findings verified against the code):
  - Page routes moved under `/app`: the draft's `/projects/:pid/members` page collided with the API's `GET` of the same
    path (`service_api.py:311`). Starlette's partial-match fall-through holds only for method mismatches.
  - The middleware sets `Cache-Control: no-store` on every response (`service_api.py:234`); it becomes a default so
    the asset header survives.
  - Radix Select, modal Dialog and ScrollArea inject `<style>` elements and would violate the CSP; they are excluded
    and a test guards against any `<style>` insertion. A server nonce is the documented fallback.
  - hatchling drops git-ignored files; `static/app/**` is listed as a hatch artifact and the Dockerfile asserts the
    build exists, so the fallback page can never ship.
  - The draft misdescribed two behaviours "as service.js does": there is no job polling, and `api()` never clears the
    session (only `start()` does, on a 401 from `/me`, and not for dev sign-ins). Corrected; a behaviour inventory
    was added so the rewrite is checked item by item.
  - The callback runs before the router mounts to survive StrictMode double effects; the notes fetch gets a serial
    queue with an unmount policy; `ApiError` keeps `reasons`.
  - The temporary `/app` alias became the permanent prefix, which also lets the new callback page be exercised on
    Tapis in PR 1 while the old page keeps working through the shared `sessionStorage` key.
  - Estimates were marked as assumptions and the size estimate raised.
- 2026-12-01, site-wide evaluation: at the user's request the evaluation widened from the Explore tab to every tab.
  The service was run in memory with seeded data and screenshotted (method and findings in "What the current
  interface gets wrong"). Two corrections to the inventory came out of it: the page has no job cancel or retry
  buttons, and no button is disabled while a request runs. The findings became the "Redesign scope" list, split into
  Core and Next for the user to approve.

## User feedback / decisions

- 2026-12-01: the user prefers the whole site in React rather than Explore-only improvements.
- 2026-12-01: evaluate the entire site as part of the refactor, not only the Explore tab.
- 2026-12-01: approved for implementation ("Great lets do it"). The open questions were closed with the recommended
  defaults: deployed interface only; the Core redesign list as written; same-origin serving under `/app`; TanStack
  Query; light mode only; the strict Content Security Policy kept, avoiding the components that inject inline
  styles; the seeded demo server committed as `scripts/demo_service.py`.
- 2026-12-01: use TACC Core-Styles for the styling.
- 2026-12-01: Vite dev port 5175.
- 2026-12-01: one pull request, not three. The migration plan and rollout were rewritten accordingly.
- 2026-12-01: the user approved folding in the engineering practices proposed after the evaluation: the four admin
  surfaces the page lacks, generated API types, error messages by code, drafts and return route and unsaved-edit
  guard, refetch on focus, code-splitting with a bundle budget, focus management and live regions, optimistic
  decisions with undo, scorecard tooltips, axe checks, and an error boundary with copy details. Remaining budget
  display, Markdown export and browser-driven tests went to the Next list.
- 2026-12-01: the Visual and interaction rules were added at the user's request and checked against the pitfalls in
  "How to break the AI-generated UI curse" (dev.to, Ashok Naik, 2025-08-14). Added as a result: semantic colour
  tokens, cards only for forms and tables, an identity statement, defined hover states, specific (never generic or
  jokey) copy, and a design check at the end of each slice. Knowingly accepted: the shadcn slate base palette and
  lucide icons, because consistency with MINT and the other DSO front ends matters more here than a bespoke look;
  rejected for this audience: the article's playful copy, textured or overlapping layouts, custom illustration and
  interaction sounds.
- 2026-12-01, implementation deviation: the API's OpenAPI document types request bodies (16 schemas) but no response
  (every route returns a plain dict, so each 200 schema is empty). Generating TypeScript from it would type only
  requests. Decision: no `openapi-typescript`; `lib/api-types.ts` is written by hand from the Python return
  statements, and a Python test checks that every route in the app appears in the client's route list, so a new or
  renamed route fails the suite until the client follows.
- 2026-12-01, implementation deviations and findings (branch `react-interface`):
  - Core-Styles' portal font is Roboto loaded from Google Fonts (`settings/font.css`), which the policy forbids. The
    interface declares Benton Sans itself from the package's font files and sets it as the sans font; the font tokens
    and weights are defined in `globals.css` rather than imported.
  - The router is React Router's data router (`createBrowserRouter`), not `BrowserRouter`, because `useBlocker` (the
    unsaved-edits guard) needs it. Tests use `createMemoryRouter`; jsdom's `AbortController` is swapped for Node's in
    the test setup because the data router builds a `Request` on every navigation.
  - Radix Tabs was dropped: the review filters are toggle buttons with `aria-pressed` (axe flagged the tab roles
    without rendered tab panels). Radix Accordion, Collapsible, Tooltip and Toast are used.
  - The admin surfaces include a small "add a question written by a person" form (the API's `POST
    /domains/{id}/questions`), which the inventory had not listed.
  - FastAPI's `@app.get` does not answer HEAD; the page routes are registered for GET and HEAD.
  - The demo server (`scripts/demo_service.py`) skips knowledge layers whose text is user-local in the checkout.
  - Measured: first-load JavaScript 120 KB gzipped (budget 150 KB, checked in CI); 29 interface tests including axe
    checks on five pages; 778 Python tests pass with the new route tests.
  - Design check from screenshots of the built interface against the seeded demo (all seven views): the TACC look,
    semantic status colours, accordion with navigator, side-column references, review filters and queue, pipeline
    stepper with job states and Cancel/Retry all render as designed. Fixed from the check: Delete separated from the
    other actions, reference numbers aligned to the first line, "1 disagreement" pluralised.
- 2026-12-01, approvals ("I approve all 4"): the commit, push and pull request (#23); the npm dependency list as pinned
  in `ui/package.json`, including the esbuild and rollup native binaries that Vite brings; the pod check with the branch
  image before merge; and leaving the Next-list items (job polling, Markdown export, remaining-budget display,
  browser-driven tests) to a follow-up. The DSO architecture docs were committed and pushed. The pod registration
  dry run was not executed from this session (the tool refused it as a deployment action); the command is in the pull
  request and below for the user to run: `python deploy/tapis/register_pods.py --image-tag sha-8708145 --pods api`,
  then with `--apply` and `TAPIS_TOKEN` set; rollback is `--image-tag sha-d0af1c5`.
- 2026-12-01, deploy (the user: "its merged you have permission to deploy"; a Tapis token was minted from the
  credentials in `.env` at the user's instruction and written to `work/.portals-token`, mode 600):
  - Image `sha-6d38746` was built by `build-images.yml` on the merge to `main` and confirmed on the registry before the
    update. `register_pods.py --image-tag sha-6d38746 --pods api --apply`, then `GET /v3/pods/dsskagapi/restart`: a
    `PUT` changes the definition but does not recreate the container, the restart call is a GET, and `POST` is
    refused. The pod was back in about a minute.
  - Incident and recovery: `register_pods.py` sends the pod's whole environment from the local shell, and the local
    `.env.service` held a different database password and search secret than the live pods. The first update left
    the API answering 500 on every signed-in route ("password authentication failed for user dss_api"). Recovery
    within minutes: the real values were read from the `dsskagdb` and `dsskagsearch` pod definitions (the owner can
    read them), the api pod was updated again with those values plus the live `DSS_PROJECT_CREATORS` and
    `DSS_REQUIRED_REVIEWERS` (which the local file also lacked), and restarted. Hash comparison afterwards: the api
    pod's database password and search secret match the database and search pods.
  - Not recoverable the same way: the previous `DSS_TOKEN_KEY` had no second copy, so the api pod now runs with the
    key from `.env.service`. The key encrypts tokens stored for job submission, which is switched off on the pod
    (`DSS_ALLOW_JOB_SUBMISSION=0`); a token stored under the old key cannot be read and is stored again on the next
    sign-in that needs it. `OPENAI_API_KEY` also comes from `.env.service`; a plain question against `vbd` answered
    in 5.8 s with 4 citations, so the model path works.
  - Verified live: `/` redirects to `/app/`; `/app/` and deep links return the page with `Cache-Control: no-store`
    and the unchanged Content Security Policy; bundles and the Benton Sans files carry the year-long immutable header;
    the page has no inline script or style and the stylesheet no external URL; `/service.js` and `/logos/*` are
    gone; `/me` and `/domains` work with a Tapis token; `/auth-config` names `dsskag-prod`.
  - Not verified from this session: the browser sign-in round trip through Tapis and a console free of policy reports
    (needs a browser session with TACC credentials); the pages against the live domains with real data. The old
    image `sha-d0af1c5` remains the rollback.
  - Lesson for the deploy script: before `--apply`, compare the secret values it would send with the live pods
    (hashes only) and carry the live values over; the script should do this itself.
- 2026-12-01, after the deploy (the user: should Build be top-level? "isn't build a domain for building a new
  domain?"): the old label "Build domain" on a per-domain page read as "create a domain". Decided: creating a domain
  is the top-level step and building it (papers, pipeline, publish) stays under the domain. Changes: the top-level
  page is "New domain" (the create-domain form first, with "Create domain and open Build"; project creation folded
  under it for the few who may create projects); the domain pages are Ask, Explore, Review, Build; a draft domain
  opens on Build for reviewers and admins and a published one on Ask (`lib/landing.ts`, used by the sidebar, the home
  route and the domain index route). Also fixed from the user's screenshot of the live manage page: form rows aligned
  their controls to the bottom, so a field with a hint pushed its neighbours out of line; rows now align to the top
  and side-by-side fields use a grid.
- 2026-12-01: the user chose TACC Core-Styles (https://tacc.github.io/Core-Styles/) for the look. Checked: npm
  `@tacc/core-styles` 2.59.2, MIT, pure CSS built with PostCSS, tokens in `src/lib/tokens.json`, Benton Sans shipped
  as files, `dist/` offers whole bundles and per-layer files; `base.css` pulls Roboto from Google Fonts and
  `portal.css` embeds an icon font as a data URI, so the interface imports layers individually to keep the CSP
  unchanged. The DSO app `modflow-suite/flopy-interactive` already depends on it. Stack, structure, visual rules,
  risks and alternatives updated; shadcn's styling dropped, Radix kept for behaviour, Tailwind kept for layout with
  its scales mapped to Core-Styles tokens.
- 2026-12-01: the user asked what the Content Security Policy question meant; explained in plain terms (the page may
  only use scripts and styles from the service's own files; some ready-made components write inline styles that the
  rule blocks). The default stands as option 6 above until the user says otherwise.
