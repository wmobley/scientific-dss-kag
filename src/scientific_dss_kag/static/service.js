// Domain evidence service interface. No external scripts. All server text is inserted with textContent, never as HTML.
// Sign-in follows MINT's DYNAMO UI: "Sign in with TACC" sends the browser to Tapis's authorize page with this service's
// OAuth client (response_type=token); Tapis returns to /oauth2/callback with the access token in the URL fragment; the
// page checks the random `state` it stored, keeps the token in sessionStorage (this tab only, gone when it closes) and
// sends it as `Authorization: Bearer`. The service verifies every token with Tapis. Sign Out clears it and ends the Tapis
// session. "Local development" (a pasted token or a dev user) is kept in memory only.
"use strict";
let auth = null;          // {header: name, value, local: bool}
const TOKEN_KEY = "dss.tapisToken", STATE_KEY = "dss.oauthState";
let authConfig = null;    // {client_id, authorize_url, logout_url} from /auth-config
let me = null;
let domains = [];
let current = null;       // selected domain record

const $ = (id) => document.getElementById(id);
function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "class") node.className = v; else if (k.startsWith("on")) node.addEventListener(k.slice(2), v); else node.setAttribute(k, v);
  }
  for (const c of children) node.append(c instanceof Node ? c : document.createTextNode(c == null ? "" : String(c)));
  return node;
}
function clear(node, ...children) { node.replaceChildren(...children); }

async function api(path, options = {}) {
  const headers = Object.assign({}, options.headers || {});
  if (auth) headers[auth.header] = auth.value;
  if (options.json !== undefined) { headers["content-type"] = "application/json"; options.body = JSON.stringify(options.json); }
  const response = await fetch(path, { method: options.method || (options.body ? "POST" : "GET"), headers, body: options.body, credentials: "same-origin" });
  let data = null;
  try { data = await response.json(); } catch (_) { /* empty body */ }
  if (!response.ok) {
    const detail = data && data.detail;
    const message = (detail && (detail.message || (typeof detail === "string" ? detail : null))) || `Request failed (${response.status})`;
    const error = new Error(message); error.status = response.status; error.reasons = detail && detail.reasons; throw error;
  }
  return data;
}

// ---- sign-in (Tapis OAuth2, implicit grant) ----
function storage() { try { return window.sessionStorage; } catch (_) { return null; } }
function randomState() { const a = new Uint8Array(16); crypto.getRandomValues(a); return Array.from(a, (b) => b.toString(16).padStart(2, "0")).join(""); }

async function loadAuthConfig() {
  if (!authConfig) authConfig = await fetch("/auth-config", { credentials: "same-origin" }).then((r) => r.json());
  return authConfig;
}

async function signInWithTacc(ev) {
  if (ev) ev.preventDefault();
  const config = await loadAuthConfig();
  const state = randomState();
  const store = storage(); if (store) store.setItem(STATE_KEY, state);
  const params = new URLSearchParams({ client_id: config.client_id, response_type: "token", redirect_uri: `${location.origin}/oauth2/callback`, state });
  location.href = `${config.authorize_url}?${params}`;
}

function readCallback() {
  // Tapis puts the token in the fragment; fall back to the query string, as MINT does.
  const hash = new URLSearchParams(location.hash.replace(/^#/, "")), query = new URLSearchParams(location.search);
  const get = (k) => hash.get(k) || query.get(k);
  const token = get("access_token"), state = get("state"), error = get("error");
  const store = storage(); const expected = store && store.getItem(STATE_KEY);
  if (store) store.removeItem(STATE_KEY);
  history.replaceState(null, "", "/");  // the token never stays in the address bar or history
  if (error) return `Sign-in was not completed (${error}).`;
  if (!token) return "Sign-in returned no token; please try again.";
  if (!expected || state !== expected) return "Sign-in could not be verified (state mismatch); please try again.";
  if (store) store.setItem(TOKEN_KEY, token);
  return null;
}

function signOut(ev) {
  ev.preventDefault();
  const store = storage(); if (store) store.removeItem(TOKEN_KEY);
  auth = null; me = null;
  loadAuthConfig().then((c) => { location.href = c.logout_url; }, () => { location.href = "/"; });
}

async function start() {
  let callbackError = null;
  if (location.pathname === "/oauth2/callback") callbackError = readCallback();
  if (!auth || !auth.local) {
    const store = storage(); const token = store && store.getItem(TOKEN_KEY);
    auth = token ? { header: "authorization", value: "Bearer " + token, local: false } : null;
  }
  try {
    if (!auth) throw Object.assign(new Error("not signed in"), { status: 401 });
    me = await api("/me");
  } catch (e) {
    me = null;
    if (e.status === 401 && auth && !auth.local) { const store = storage(); if (store) store.removeItem(TOKEN_KEY); auth = null; }  // expired or revoked
    $("signin").hidden = false; $("app").hidden = true; $("no-access").hidden = true;
    clear($("who"));
    const message = callbackError || (e.status !== 401 ? e.message : "");
    clear($("signin-error"), message ? el("span", { class: "error" }, message) : "");
    return;
  }
  showUser();
  if (!me.has_access) {
    $("no-access-user").textContent = me.username;
    $("no-access").hidden = false; $("app").hidden = true; $("signin").hidden = true;
    return;
  }
  $("signin").hidden = true; $("no-access").hidden = true; $("app").hidden = false;
  $("members-tab").hidden = !Object.values(me.projects || {}).includes("admin");
  await loadDomains();
}

function showUser() {
  clear($("who"), me.username);
  $("avatar").textContent = (me.username || "?").slice(0, 1);
  $("avatar").hidden = false;
  $("signout").hidden = Boolean(auth && auth.local);  // a local-development sign-in has no Tapis session to end
}

async function signIn(header, value) {  // local development only
  auth = { header, value, local: true };
  $("token").value = ""; $("dev-user").value = "";
  await start();
  if (!me) { auth = null; clear($("who"), el("span", { class: "error" }, "That sign-in was not accepted.")); }
}

async function loadDomains() {
  const data = await api("/domains");
  domains = data.domains;
  const list = $("domain-list");
  if (!domains.length) { clear(list, el("p", { class: "muted" }, "No domains yet. A project admin creates one; members see it once it is published.")); return; }
  clear(list, ...domains.map((d) => {
    const card = d.scorecard;
    const sets = card ? Object.entries(card.sets).map(([name, s]) => `${name}: ${fmt(s.agreement_no_answer_as_zero)} agreement over ${s.questions} questions`).join(" · ") : "not benchmarked yet";
    const cov = card && card.coverage ? ` · ${card.coverage.ingested} of ${card.coverage.cited} cited papers` : "";
    const node = el("div", { class: "domain" + (current && current.id === d.id ? " selected" : ""), tabindex: "0", onclick: () => select(d) },
      el("strong", {}, d.title), " ", el("span", { class: "muted" }, `(${d.id}, ${d.status}, your role: ${d.role})`), el("div", { class: "muted" }, sets + cov));
    node.addEventListener("keydown", (ev) => { if (ev.key === "Enter") select(d); });
    return node;
  }));
  if (!current && domains.length) select(domains[0]);
}

function fmt(x) { return x == null ? "–" : Number(x).toFixed(2); }

function select(d) {
  current = d;
  for (const id of ["ask-domain", "review-domain", "build-domain"]) $(id).textContent = `— ${d.title}`;
  $("members-project").textContent = `— project ${d.project_id}`;
  for (const node of document.querySelectorAll(".domain")) node.classList.toggle("selected", node.textContent.includes(`(${d.id},`));
  clear($("answer")); refreshTab();
}

function showTab(name) {
  for (const b of document.querySelectorAll("nav button")) b.classList.toggle("active", b.dataset.tab === name);
  for (const s of document.querySelectorAll(".tab")) s.hidden = s.id !== `tab-${name}`;
  refreshTab();
}
function activeTab() { const b = document.querySelector("nav button.active"); return b ? b.dataset.tab : "ask"; }
function refreshTab() {
  if (!current) return;
  if (activeTab() === "review") loadReview().catch(showError("review-list"));
  if (activeTab() === "build") loadBuild().catch(showError("uploads"));
  if (activeTab() === "members") loadMembers().catch(showError("member-list"));
}
function showError(target) { return (e) => clear($(target), el("p", { class: "error" }, e.message)); }

// ---- ask ----
async function ask(ev) {
  ev.preventDefault();
  if (!current) return;
  const query = $("query").value.trim();
  if (query.length < 3) return;
  const mode = document.querySelector("input[name=mode]:checked").value;
  clear($("answer"), el("p", { class: "muted" }, mode === "in_depth" ? "Searching in depth (this can take a minute)…" : "Searching…"));
  try {
    const data = await api(`/domains/${current.id}/ask`, { json: { query, mode } });
    renderAnswer(data);
  } catch (e) { clear($("answer"), el("p", { class: "error" }, e.message)); }
}

function renderAnswer(data) {
  const out = [];
  const a = data.answer || {};
  if (a.status === "answered") {
    for (const c of a.claims || []) {
      out.push(el("div", { class: "claim" }, c.text, " ", ...(c.evidence_ids || []).map((id) => el("button", { class: "cite", onclick: (ev) => showPassage(ev.target, id) }, id))));
    }
    if ((a.gaps || []).length) out.push(el("p", { class: "muted" }, "Gaps: " + a.gaps.join("; ")));
  } else {
    out.push(el("p", { class: "muted" }, a.status === "abstained" ? "The evidence found does not support an answer." : `No answer (${(a.failure && a.failure.code) || a.status}).`));
  }
  if (data.experimental) out.push(el("p", { class: "muted" }, "In-depth mode is experimental: its gain over plain search is not yet confirmed on this service."));
  const card = data.scorecard;
  if (card) {
    out.push(el("h3", {}, "How far this domain can be trusted"));
    const rows = Object.entries(card.sets).map(([name, s]) => el("tr", {}, el("td", {}, name), el("td", {}, String(s.questions)), el("td", {}, fmt(s.agreement_no_answer_as_zero)),
      el("td", {}, fmt(s.paper_recall)), el("td", {}, fmt(s.fact_passage_recall)), el("td", { class: "muted" }, s.ceiling || "")));
    out.push(el("table", {}, el("tr", {}, ...["Question set", "Questions", "Agreement", "Right paper", "Right passage", "Known ceiling"].map((h) => el("th", {}, h))), ...rows));
    if (card.coverage) out.push(el("p", { class: "muted" }, `${card.coverage.ingested} of ${card.coverage.cited} cited papers ingested.`));
  }
  clear($("answer"), ...out);
}

async function showPassage(button, id) {
  const next = button.parentElement.querySelector(`.passage[data-id="${CSS.escape(id)}"]`);
  if (next) { next.remove(); return; }
  try {
    const p = await api(`/domains/${current.id}/passages/${encodeURIComponent(id)}`);
    button.parentElement.append(el("div", { class: "passage", "data-id": id }, el("strong", {}, p.title || p.source_id), "\n", p.passage));
  } catch (e) { button.parentElement.append(el("div", { class: "passage error" }, e.message)); }
}

// ---- review ----
async function loadReview() {
  const data = await api(`/domains/${current.id}/questions`);
  clear($("review-summary"), el("p", {}, `${data.accepted} accepted by two reviewers · ${data.pending.length} waiting · ${data.rejected.length} rejected · ${data.disagreements.length} disagreements`));
  clear($("review-list"), ...data.questions.map((q) => {
    const decide = (decision) => async () => {
      let edited_case;
      if (decision === "edit") {
        const query = prompt("Edited question", q.case.query || ""); if (query === null) return;
        const rubric = prompt("Edited reference answer", q.case.rubric || ""); if (rubric === null) return;
        edited_case = Object.assign({}, q.case, { query, rubric });
      }
      try { await api(`/domains/${current.id}/questions/${encodeURIComponent(q.id)}/review`, { json: { decision, edited_case } }); await loadReview(); }
      catch (e) { alert(e.message); }
    };
    const check = q.check ? el("div", { class: q.check.supported === false ? "error" : "muted" }, q.check.supported === false ? "Second model: no passage states this answer." : "Second model: supported.") : "";
    return el("div", { class: "question" }, el("div", {}, el("strong", {}, q.id), ` [${q.question_set}, ${q.origin}] `, q.case.query || ""),
      el("div", { class: "muted" }, "Reference: " + (q.case.rubric || "")), check,
      el("div", { class: "row" }, el("span", { class: "muted" }, `Your decision: ${q.my_decision || "none"}`),
        el("button", { class: "secondary", onclick: decide("accept") }, "Accept"), el("button", { class: "secondary", onclick: decide("edit") }, "Edit"),
        el("button", { class: "secondary", onclick: decide("reject") }, "Reject")));
  }));
}

// ---- build ----
async function loadBuild() {
  const [ups, jobs] = await Promise.all([api(`/domains/${current.id}/uploads`), api(`/domains/${current.id}/jobs`).catch(() => ({ jobs: [] }))]);
  const cov = ups.coverage ? `${ups.coverage.ingested} of ${ups.coverage.cited} cited papers ingested` : "reference list not matched yet";
  clear($("uploads"), el("p", { class: "muted" }, `${ups.uploads.length} papers uploaded · ${cov}`),
    el("table", {}, el("tr", {}, ...["File", "Pages", "Matched reference", "Extraction"].map((h) => el("th", {}, h))),
      ...ups.uploads.map((u) => el("tr", {}, el("td", {}, u.filename), el("td", {}, u.pages == null ? "–" : String(u.pages)),
        el("td", {}, u.reference_key || (u.match && u.match.key) || "–"), el("td", {}, u.extraction ? (u.extraction.ok === false ? "problem" : "ok") : "–")))));
  clear($("jobs"), el("table", {}, el("tr", {}, ...["Job", "Kind", "State", "Step", "Error"].map((h) => el("th", {}, h))),
    ...jobs.jobs.slice(-10).reverse().map((j) => el("tr", {}, el("td", {}, j.id), el("td", {}, j.kind), el("td", {}, j.state), el("td", {}, j.step || "–"), el("td", { class: "error" }, j.error || "")))));
}

async function upload(ev) {
  ev.preventDefault();
  for (const file of $("pdf").files) {
    try { await api(`/domains/${current.id}/uploads?filename=${encodeURIComponent(file.name)}`, { body: file, headers: { "content-type": "application/pdf" }, method: "POST" }); }
    catch (e) { alert(`${file.name}: ${e.message}`); }
  }
  $("pdf").value = ""; await loadBuild();
}

async function startJob(kind) {
  try { await api(`/domains/${current.id}/jobs`, { json: { kind } }); await loadBuild(); } catch (e) { alert(e.message); }
}

async function publish() {
  try { await api(`/domains/${current.id}/publish`, { method: "POST" }); clear($("publish-result"), el("p", { class: "ok" }, "Published.")); await loadDomains(); }
  catch (e) { clear($("publish-result"), el("p", { class: "error" }, e.message), ...(e.reasons || []).map((r) => el("p", { class: "muted" }, "• " + r))); }
}

// ---- members (project admins) ----
function isAdminOf(projectId) { return me && me.projects && me.projects[projectId] === "admin"; }

async function loadMembers() {
  if (!isAdminOf(current.project_id)) {
    clear($("member-list"), el("p", { class: "muted" }, "Only this project's admins manage its members."));
    $("member-form").hidden = true; return;
  }
  $("member-form").hidden = false;
  const data = await api(`/projects/${encodeURIComponent(current.project_id)}/members`);
  const rows = data.members.map((m) => el("tr", {}, el("td", {}, m.username), el("td", {}, m.role),
    el("td", {}, m.username === me.username ? el("span", { class: "muted" }, "you") :
      el("button", { class: "danger", onclick: () => removeMember(m.username) }, "Remove"))));
  clear($("member-list"), el("div", { class: "table-wrap" }, el("table", {}, el("tr", {}, ...["TACC username", "Role", ""].map((h) => el("th", {}, h))), ...rows)));
}

async function addMember(ev) {
  ev.preventDefault();
  const username = $("member-username").value.trim();
  if (!username) return;
  try {
    await api(`/projects/${encodeURIComponent(current.project_id)}/members`, { json: { username, role: $("member-role").value } });
    $("member-username").value = ""; await loadMembers();
  } catch (e) { clear($("member-list"), el("p", { class: "error" }, e.message)); }
}

async function removeMember(username) {
  if (!confirm(`Remove ${username} from project ${current.project_id}?`)) return;
  try { await api(`/projects/${encodeURIComponent(current.project_id)}/members/${encodeURIComponent(username)}`, { method: "DELETE" }); await loadMembers(); }
  catch (e) { alert(e.message); }
}

$("member-form").addEventListener("submit", addMember);
$("signin-tacc").addEventListener("click", signInWithTacc);
$("signout").addEventListener("click", signOut);
$("signin-form").addEventListener("submit", (ev) => { ev.preventDefault(); const t = $("token").value.trim(); if (t) signIn("authorization", "Bearer " + t); });
$("dev-form").addEventListener("submit", (ev) => { ev.preventDefault(); const u = $("dev-user").value.trim(); if (u) signIn("x-dev-user", u); });
$("ask-form").addEventListener("submit", ask);
$("upload-form").addEventListener("submit", upload);
$("publish").addEventListener("click", publish);
for (const b of document.querySelectorAll("nav button")) b.addEventListener("click", () => showTab(b.dataset.tab));
for (const b of document.querySelectorAll("[data-job]")) b.addEventListener("click", () => startJob(b.dataset.job));
start();
