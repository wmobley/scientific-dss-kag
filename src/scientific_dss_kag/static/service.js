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

// ---- page state: sign-in card, "no access yet", or the app (MINT's AppShell with the sidebar) ----
function showView(view) {
  $("signin").hidden = view !== "signin"; $("no-access").hidden = view !== "no-access"; $("app").hidden = view !== "app";
  $("sidebar").hidden = view !== "app"; $("sidebar-toggle").hidden = view !== "app";
  $("signin-chrome").hidden = view !== "signin";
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
    showView("signin");
    clear($("who")); $("avatar").hidden = true; $("signout").hidden = true;
    const message = callbackError || (e.status !== 401 ? e.message : "");
    clear($("signin-error"), message ? el("div", { class: "alert" }, message) : "");
    return;
  }
  showUser();
  if (!me.has_access) {
    $("no-access-user").textContent = me.username;
    showView("no-access");
    return;
  }
  showView("app");
  $("members-tab").hidden = !Object.values(me.projects || {}).includes("admin");
  await loadDomains();
}

function showUser() {
  clear($("who"), me.username);
  $("avatar").textContent = (me.username || "??").slice(0, 2).toUpperCase();
  $("avatar").hidden = false;
  $("signout").hidden = Boolean(auth && auth.local);  // a local-development sign-in has no Tapis session to end
}

async function signIn(header, value) {  // local development only
  auth = { header, value, local: true };
  $("token").value = ""; $("dev-user").value = "";
  await start();
  if (!me) { auth = null; clear($("signin-error"), el("div", { class: "alert" }, "That sign-in was not accepted.")); }
}

// ---- domains (sidebar) ----
const DOMAIN_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M3 5v14a9 3 0 0 0 18 0V5"/><path d="M3 12a9 3 0 0 0 18 0"/></svg>';

async function loadDomains() {
  const data = await api("/domains");
  domains = data.domains;
  const nav = $("domain-nav");
  $("no-domains").hidden = domains.length > 0;
  for (const s of document.querySelectorAll(".tab")) if (!domains.length) s.hidden = true;
  if (!domains.length) {
    clear(nav, el("p", { class: "nav-empty" }, "None yet"));
    $("page-title").textContent = "Your domains"; clear($("page-subtitle")); return;
  }
  clear(nav, ...domains.map((d) => {
    const item = el("button", { class: "nav-item", type: "button", "data-domain": d.id, title: d.title, onclick: () => select(d) });
    item.insertAdjacentHTML("afterbegin", DOMAIN_ICON);  // a fixed icon string, never server text
    item.append(el("span", {}, d.title));
    return item;
  }));
  const keep = current && domains.find((d) => d.id === current.id);
  select(keep || domains[0]);
}

function fmt(x) { return x == null ? "–" : Number(x).toFixed(2); }

function select(d) {
  current = d;
  for (const node of document.querySelectorAll("[data-domain]")) node.classList.toggle("active", node.dataset.domain === d.id);
  $("page-title").textContent = d.title;
  const card = d.scorecard;
  const score = card ? Object.entries(card.sets).map(([name, s]) => `${name}: ${fmt(s.agreement_no_answer_as_zero)} agreement over ${s.questions} questions`).join(" · ") : "not benchmarked yet";
  const cov = card && card.coverage ? ` · ${card.coverage.ingested} of ${card.coverage.cited} cited papers` : "";
  clear($("page-subtitle"), el("span", { class: "badge " + (d.status === "published" ? "badge-default" : "badge-secondary") }, d.status),
    el("span", { class: "badge badge-outline" }, `your role: ${d.role}`), el("span", {}, `project ${d.project_id} · ${score}${cov}`));
  $("members-project").textContent = `— project ${d.project_id}`;
  clear($("answer")); clear($("explore-view")); exploration = null; showTab(activeTab());
}

// ---- work tabs (sidebar) ----
function showTab(name) {
  for (const b of document.querySelectorAll("[data-tab]")) b.classList.toggle("active", b.dataset.tab === name);
  for (const s of document.querySelectorAll(".tab")) s.hidden = !current || s.id !== `tab-${name}`;
  refreshTab();
}
function activeTab() { const b = document.querySelector("[data-tab].active"); return b ? b.dataset.tab : "ask"; }
function refreshTab() {
  if (!current) return;
  if (activeTab() === "review") loadReview().catch(showError("review-list"));
  if (activeTab() === "explore") loadExplorations().catch(showError("explore-list"));
  if (activeTab() === "build") loadBuild().catch(showError("uploads"));
  if (activeTab() === "members") loadMembers().catch(showError("member-list"));
}
function showError(target) { return (e) => clear($(target), el("div", { class: "alert" }, e.message)); }

function table(headers, rows) {
  return el("div", { class: "table-wrap" }, el("table", {}, el("thead", {}, el("tr", {}, ...headers.map((h) => el("th", {}, h)))), el("tbody", {}, ...rows)));
}
function cardOf(title, description, ...content) {
  return el("div", { class: "card" }, el("div", { class: "card-header" }, el("h2", { class: "card-title" }, title),
    description ? el("p", { class: "card-description" }, description) : ""), el("div", { class: "card-content" }, ...content));
}

// ---- ask ----
async function ask(ev) {
  ev.preventDefault();
  if (!current) return;
  const query = $("query").value.trim();
  if (query.length < 3) return;
  const mode = document.querySelector("input[name=mode]:checked").value;
  clear($("answer"), cardOf("Answer", null, el("p", { class: "muted" }, mode === "in_depth" ? "Searching in depth (this can take a minute)…" : "Searching…")));
  try {
    const data = await api(`/domains/${current.id}/ask`, { json: { query, mode } });
    renderAnswer(data);
  } catch (e) { clear($("answer"), el("div", { class: "alert" }, e.message)); }
}

const CITATION_MARK = /\[\s*([A-Za-z0-9_.:-]+(?:\s*[,;]\s*[A-Za-z0-9_.:-]+)*)\s*\]/g;

function renderAnswer(data) {
  const a = data.answer || {};
  const byId = Object.fromEntries((data.citations || []).map((c) => [c.id, c]));
  const order = [];   // evidence ids in order of first citation in the text: [1], [2], ...
  const number = (id) => { if (!order.includes(id)) order.push(id); return order.indexOf(id) + 1; };
  // Text with [evidence-id] marks becomes text with numbered, clickable [n] buttons (ids not retrieved stay as plain text).
  const inline = (node, text) => {
    let position = 0;
    for (const mark of text.matchAll(CITATION_MARK)) {
      const ids = mark[1].split(/\s*[,;]\s*/).filter((id) => byId[id]);
      if (!ids.length) continue;
      node.append(text.slice(position, mark.index).replace(/\s+$/, ""));
      for (const id of ids) {
        const n = number(id);
        node.append(el("button", { class: "cite", type: "button", title: byId[id].title || id, "data-ref": String(n), onclick: () => toggleReference(n) }, `[${n}]`));
      }
      position = mark.index + mark[0].length;
    }
    node.append(text.slice(position));
    return node;
  };
  const body = [];
  if (a.status === "answered" && a.text) {
    for (const paragraph of a.text.split(/\n\s*\n/)) body.push(inline(el("p", { class: "answer-text" }), paragraph));
  } else if (a.status === "answered") {  // an older-format answer: list its claims
    for (const c of a.claims || []) body.push(el("p", { class: "answer-text" }, c.text, ...(c.evidence_ids || []).map((id) => {
      const n = number(id); return el("button", { class: "cite", type: "button", onclick: () => toggleReference(n) }, `[${n}]`); })));
  } else {
    body.push(el("p", { class: "muted" }, a.status === "abstained" ? "The evidence found does not support an answer." : `No answer (${(a.failure && a.failure.code) || a.status}).`));
  }
  const notes = [];
  if ((a.gaps || []).length) notes.push(inline(el("p", { class: "muted answer-note" }, el("strong", {}, "Not covered by the evidence: ")), a.gaps.join("; ")));
  if ((a.uncertainties || []).length) notes.push(inline(el("p", { class: "muted answer-note" }, el("strong", {}, "Uncertainties: ")), a.uncertainties.join("; ")));
  if (data.experimental) notes.push(el("p", { class: "muted" }, "In-depth mode is experimental: its gain over plain search is not yet confirmed on this service."));
  const references = order.length ? el("div", { class: "references" }, el("h3", {}, "References"),
    el("ol", {}, ...order.map((id, i) => {
      const c = byId[id] || {};
      return el("li", { id: `ref-${i + 1}` }, el("button", { class: "ref-title", type: "button", onclick: () => toggleReference(i + 1) },
        c.title || c.source_id || id, c.year ? ` (${c.year})` : ""), el("span", { class: "muted ref-id" }, ` ${id}`));
    }))) : "";
  const out = [cardOf("Answer", `${order.length} passages from ${new Set(order.map((id) => (byId[id] || {}).source_id || id)).size} papers cited · ${data.mode === "in_depth" ? "in-depth" : "plain"} search`,
    ...body, ...notes, references)];
  const card = data.scorecard;
  if (card) {
    const rows = Object.entries(card.sets).map(([name, s]) => el("tr", {}, el("td", {}, name), el("td", {}, String(s.questions)), el("td", {}, fmt(s.agreement_no_answer_as_zero)),
      el("td", {}, fmt(s.paper_recall)), el("td", {}, fmt(s.fact_passage_recall)), el("td", { class: "muted" }, s.ceiling || "")));
    out.push(cardOf("How far this domain can be trusted", card.coverage ? `${card.coverage.ingested} of ${card.coverage.cited} cited papers ingested.` : null,
      table(["Question set", "Questions", "Agreement", "Right paper", "Right passage", "Known ceiling"], rows)));
  }
  clear($("answer"), el("div", { class: "stack" }, ...out));
  answerOrder = order;
}

let answerOrder = [];
async function toggleReference(n) {
  const item = $(`ref-${n}`); if (!item) return;
  const id = answerOrder[n - 1];
  for (const b of document.querySelectorAll(`.cite[data-ref="${n}"]`)) b.classList.toggle("active");
  const open = item.querySelector(".passage");
  if (open) { open.remove(); return; }
  item.scrollIntoView({ block: "nearest", behavior: "smooth" });
  try {
    const p = await api(`/domains/${current.id}/passages/${encodeURIComponent(id)}`);
    item.append(el("div", { class: "passage" }, p.passage));
  } catch (e) { item.append(el("div", { class: "passage error" }, e.message)); }
}

// ---- review ----
const SET_LABELS = { research: "Research questions", paragraphs: "Paragraph questions", sentences: "Sentence questions", human: "Written by people" };
const SET_ORDER = ["research", "paragraphs", "sentences", "human"];
const STATUS_BADGE = { accepted: "badge-default", pending: "badge-secondary", rejected: "badge-outline", disagreement: "badge-warn" };
let reviewFilter = "all";

async function loadReview() {
  const data = await api(`/domains/${current.id}/questions`);
  const need = data.required_reviewers || 2;
  $("review-rule").textContent = need === 1
    ? "A question enters the benchmark once a reviewer accepts it (or edits it). A rejection keeps it out."
    : `A question enters the benchmark only when ${need} reviewers accept it. Your decisions are independent of the other reviewers'.`;
  // Research questions form trees: a question per review section, with sub-questions (case.parent) per subsection.
  const byParent = {};
  for (const q of data.questions) if (q.case && q.case.parent) (byParent[q.case.parent] = byParent[q.case.parent] || []).push(q);
  const roots = data.questions.filter((q) => !(q.case && q.case.parent));
  const counts = { all: roots.length };
  for (const q of roots) counts[q.question_set] = (counts[q.question_set] || 0) + 1;
  const subCount = data.questions.length - roots.length;
  clear($("review-summary"), el("div", { class: "stack-sm" },
    el("div", { class: "row" }, el("span", { class: "badge badge-default" }, `${data.accepted} accepted`), el("span", { class: "badge badge-secondary" }, `${data.pending.length} waiting`),
      el("span", { class: "badge badge-outline" }, `${data.rejected.length} rejected`), el("span", { class: "badge badge-outline" }, `${data.disagreements.length} disagreements`),
      el("span", { class: "muted" }, need === 1 ? "Each question needs one reviewer's decision." : `Each question needs ${need} reviewers to accept it.`)),
    el("div", { class: "segmented", role: "tablist" }, ...["all", ...SET_ORDER.filter((s) => counts[s])].map((name) =>
      el("button", { type: "button", class: reviewFilter === name ? "active" : "", onclick: () => { reviewFilter = name; loadReview().catch(showError("review-list")); } },
        `${name === "all" ? "All" : SET_LABELS[name]} (${counts[name] || 0}${name === "research" && subCount ? ` + ${subCount} sub-questions` : ""})`)))));
  const shown = roots.filter((q) => reviewFilter === "all" || q.question_set === reviewFilter);
  if (!shown.length) { clear($("review-list"), el("p", { class: "empty" }, "No questions to review yet.")); return; }
  const groups = SET_ORDER.filter((name) => shown.some((q) => q.question_set === name));
  clear($("review-list"), ...groups.map((name) => el("div", { class: "review-group" },
    el("h3", { class: "group-title" }, SET_LABELS[name] || name),
    ...shown.filter((q) => q.question_set === name).map((q) => reviewTree(q, byParent[q.id] || [], need)))));
}

// A research question with its breakdown: the root item, then its sub-questions on tree lines, each with its linked questions.
function reviewTree(q, children, need) {
  const root = reviewItem(q, need, { hasChildren: children.length > 0 });
  if (!children.length) return root;
  const done = children.filter((c) => c.status === "accepted").length;
  const tree = el("ol", { class: "tree" }, ...children.map((c) => el("li", { class: "tree-node" }, reviewItem(c, need, { compact: true }))));
  const toggle = el("button", { class: "tree-toggle", type: "button", "aria-expanded": "true" },
    `Breakdown: ${children.length} sub-questions · ${done} accepted`);
  toggle.addEventListener("click", () => {
    const open = toggle.getAttribute("aria-expanded") === "true";
    toggle.setAttribute("aria-expanded", String(!open)); tree.hidden = open;
  });
  root.append(toggle, tree);
  return root;
}

function reviewItem(q, need, opts = {}) {
  const c = q.case || {};
  const item = el("div", { class: "question" + (opts.compact ? " question-compact" : "") });
  const statusText = q.status === "pending" ? `waiting (${q.reviews} of ${need})` : q.status;
  const label = opts.compact && c.kind ? el("span", { class: "node-kind" }, c.kind) : el("strong", {}, q.id);
  const where = opts.compact ? el("span", { class: "muted node-id" }, q.id)
    : c.section ? el("span", { class: "muted" }, `Section ${c.section}`) : el("span", { class: "badge badge-outline" }, q.origin);
  const head = el("div", { class: "row" }, label, el("span", { class: "badge " + (STATUS_BADGE[q.status] || "badge-secondary") }, statusText), where);
  const edited = q.agreed && q.agreed.query && q.agreed.query !== c.query;
  const body = [head, el("div", { class: "question-text" }, (edited ? q.agreed.query : c.query) || "", edited ? el("span", { class: "badge badge-outline edited", title: `Drafted as: ${c.query}` }, "edited") : "")];
  if (q.question_set === "research") {
    const linked = c.linked_questions || {};
    const para = linked.paragraph || [], sent = linked.sentence || [];
    if (!opts.hasChildren) {
      body.push(el("div", { class: "muted" }, para.length ? `No reference answer: scored against its ${para.length} linked paragraph questions.`
        : sent.length ? `No reference answer: scored against its ${sent.length} linked sentence questions.`
        : "Nothing to score against yet: no paragraph or sentence questions come from this part of the review."));
    }
    body.push(el("div", { class: "muted" }, `Gold papers: ${(c.expected_sources || []).length} in the corpus` + (c.cited_not_ingested ? ` · ${c.cited_not_ingested} cited works not ingested` : "")));
    if (para.length || sent.length) {
      body.push(el("details", { class: "linked" }, el("summary", {}, opts.hasChildren ? `Questions on the section's introduction (${para.length + sent.length})` : `Linked questions (${para.length} paragraph, ${sent.length} sentence)`),
        ...(para.length ? [el("div", { class: "linked-kind" }, "Paragraph"), el("ul", {}, ...para.map((x) => el("li", {}, el("span", { class: "muted" }, x.id + " "), x.query)))] : []),
        ...(sent.length ? [el("div", { class: "linked-kind" }, "Sentence"), el("ul", {}, ...sent.map((x) => el("li", {}, el("span", { class: "muted" }, x.id + " "), x.query)))] : [])));
    }
  } else {
    body.push(el("div", { class: "muted" }, "Reference: " + ((q.agreed && q.agreed.rubric) || c.rubric || "–")));
  }
  if (q.check) body.push(el("div", { class: q.check.supported === false ? "error" : "muted" }, q.check.supported === false ? "Second model: no passage states this answer." : "Second model: supported."));
  const decide = async (decision, edited_case) => {
    try { await api(`/domains/${current.id}/questions/${encodeURIComponent(q.id)}/review`, { json: { decision, edited_case } }); await loadReview(); }
    catch (e) { alert(e.message); }
  };
  const actions = el("div", { class: "row" }, el("span", { class: "muted" }, `Your decision: ${q.my_decision || "none"}`),
    el("button", { class: "btn btn-outline btn-xs", type: "button", onclick: () => decide("accept") }, "Accept"),
    el("button", { class: "btn btn-outline btn-xs", type: "button", onclick: () => openEditor(item, q, decide) }, "Edit"),
    el("button", { class: "btn btn-destructive-outline btn-xs", type: "button", onclick: () => decide("reject") }, "Reject"));
  if (q.status === "disagreement" && isAdminOf(current.project_id)) {
    const settle = (decision) => async () => {
      try { await api(`/domains/${current.id}/questions/${encodeURIComponent(q.id)}/settle`, { json: { decision } }); await loadReview(); } catch (e) { alert(e.message); }
    };
    actions.append(el("span", { class: "muted" }, "Settle:"), el("button", { class: "btn btn-outline btn-xs", type: "button", onclick: settle("accept") }, "Accept"),
      el("button", { class: "btn btn-destructive-outline btn-xs", type: "button", onclick: settle("reject") }, "Reject"));
  }
  body.push(actions);
  item.append(...body);
  return item;
}

function openEditor(item, q, decide) {
  if (item.querySelector(".editor")) return;
  const c = q.case || {};
  const query = el("textarea", { class: "input textarea", rows: "2", "aria-label": "Question" }); query.value = c.query || "";
  const rubric = el("textarea", { class: "input textarea", rows: "3", "aria-label": "Reference answer" }); rubric.value = c.rubric || "";
  const editor = el("form", { class: "editor stack-sm" }, el("label", { class: "field-label" }, "Question"), query,
    ...(q.question_set === "research" ? [] : [el("label", { class: "field-label" }, "Reference answer"), rubric]),
    el("div", { class: "row" }, el("button", { class: "btn btn-primary btn-xs", type: "submit" }, "Save and accept"),
      el("button", { class: "btn btn-ghost btn-xs", type: "button", onclick: () => editor.remove() }, "Cancel")));
  editor.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const edited = { query: query.value.trim() };
    if (q.question_set !== "research") edited.rubric = rubric.value.trim();
    if (!edited.query) return;
    decide("edit", edited);
  });
  item.append(editor);
  query.focus();
}

// ---- build ----
async function loadBuild() {
  const [ups, jobs] = await Promise.all([api(`/domains/${current.id}/uploads`), api(`/domains/${current.id}/jobs`).catch(() => ({ jobs: [] }))]);
  const cov = ups.coverage ? `${ups.coverage.ingested} of ${ups.coverage.cited} cited papers ingested` : "reference list not matched yet";
  clear($("uploads"), el("p", { class: "muted" }, `${ups.uploads.length} papers uploaded · ${cov}`),
    ups.uploads.length ? table(["File", "Pages", "Matched reference", "Extraction"], ups.uploads.map((u) => el("tr", {}, el("td", {}, u.filename), el("td", {}, u.pages == null ? "–" : String(u.pages)),
      el("td", {}, u.reference_key || (u.match && u.match.key) || "–"), el("td", {}, u.extraction ? (u.extraction.ok === false ? "problem" : "ok") : "–")))) : "");
  clear($("jobs"), jobs.jobs.length ? table(["Job", "Kind", "State", "Step", "Error"], jobs.jobs.slice(-10).reverse().map((j) => el("tr", {}, el("td", {}, j.id), el("td", {}, j.kind),
    el("td", {}, el("span", { class: "badge badge-secondary" }, j.state)), el("td", {}, j.step || "–"), el("td", { class: "error" }, j.error || "")))) : el("p", { class: "muted" }, "No jobs yet."));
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
  try { await api(`/domains/${current.id}/publish`, { method: "POST" }); clear($("publish-result"), el("div", { class: "alert alert-ok" }, "Published.")); await loadDomains(); }
  catch (e) { clear($("publish-result"), el("div", { class: "alert" }, e.message, ...(e.reasons || []).map((r) => el("div", {}, "• " + r)))); }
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
  clear($("member-list"), table(["TACC username", "Role", ""], data.members.map((m) => el("tr", {}, el("td", {}, m.username),
    el("td", {}, el("span", { class: "badge " + (m.role === "admin" ? "badge-default" : "badge-secondary") }, m.role)),
    el("td", {}, m.username === me.username ? el("span", { class: "muted" }, "you") :
      el("button", { class: "btn btn-destructive-outline", type: "button", onclick: () => removeMember(m.username) }, "Remove"))))));
}

async function addMember(ev) {
  ev.preventDefault();
  const username = $("member-username").value.trim();
  if (!username) return;
  try {
    await api(`/projects/${encodeURIComponent(current.project_id)}/members`, { json: { username, role: $("member-role").value } });
    $("member-username").value = ""; await loadMembers();
  } catch (e) { clear($("member-list"), el("div", { class: "alert" }, e.message)); }
}

async function removeMember(username) {
  if (!confirm(`Remove ${username} from project ${current.project_id}?`)) return;
  try { await api(`/projects/${encodeURIComponent(current.project_id)}/members/${encodeURIComponent(username)}`, { method: "DELETE" }); await loadMembers(); }
  catch (e) { alert(e.message); }
}


// ---- explore (research-question explorer: docs/design/2026-12-01-research-question-explorer.md) ----
// Break the question down (one model call), check the parts, show the papers whose notes match each part (no model call),
// answer each part separately (one call each, side by side), then break a part down further or ask follow-ups.
let exploration = null, exploreOrder = [];
const PART_STATUS = { pending: ["not answered", "badge-secondary"], running: ["answering…", "badge-secondary"], answered: ["answered", "badge-default"],
  failed: ["no answer", "badge-warn"], stale: ["question changed", "badge-warn"] };
const xbase = () => `/domains/${current.id}/explorations/${exploration.id}`;
const papersPerPart = () => Number($("explore-papers").value) || 5;

async function loadExplorations() {
  const data = await api(`/domains/${current.id}/explorations`);
  const rows = data.explorations || [];
  clear($("explore-list"), rows.length ? el("ul", { class: "explore-saved" }, ...rows.map((x) => el("li", {},
    el("button", { class: "ref-title", type: "button", onclick: () => openExploration(x.id) }, x.question),
    el("span", { class: "muted" }, ` · ${x.created_by} · ${(x.created_at || "").slice(0, 10)}`),
    x.promoted_question_id ? el("span", { class: "badge badge-outline" }, "in review questions") : "")))
    : el("p", { class: "muted" }, "No explorations yet."));
}

async function openExploration(id) {
  exploration = await api(`/domains/${current.id}/explorations/${id}`);
  renderExploration();
  $("explore-view").scrollIntoView({ block: "start", behavior: "smooth" });
}

async function startExploration(ev) {
  ev.preventDefault();
  if (!current) return;
  const question = $("explore-question").value.trim();
  if (question.length < 3) return;
  clear($("explore-view"), cardOf("Breaking the question down…", null, el("p", { class: "muted" }, "One model call; this takes a few seconds.")));
  try {
    exploration = await api(`/domains/${current.id}/explorations`, { json: { question } });
    exploration = await api(`${xbase()}/plan`, { method: "POST" });
    renderExploration();
    await attachAll();
    loadExplorations().catch(() => {});
  } catch (e) { clear($("explore-view"), el("div", { class: "alert" }, e.message)); }
}

// The papers whose notes (summary cards) match each part: search models only, one part at a time (the pod takes one request at once).
async function attachAll(parts) {
  for (const p of parts || exploration.parts.filter((x) => x.kind === "part" && !x.attached.length)) {
    try { exploration = await api(`${xbase()}/parts/${p.id}/notes`, { json: { count: papersPerPart() } }); renderExploration(); }
    catch (e) { notice(e.message); return; }
  }
}

async function answerParts(parts) {
  for (const p of parts) p.status = "running";
  renderExploration();
  const results = await Promise.allSettled(parts.map((p) => api(`${xbase()}/parts/${p.id}/answer`, { method: "POST" })));
  const failed = results.find((r) => r.status === "rejected");
  exploration = await api(xbase());
  renderExploration();
  if (failed) notice(failed.reason.message);
}

async function exploreAction(path, options, waiting) {
  if (waiting) notice(waiting);
  try { exploration = await api(`${xbase()}${path}`, options); renderExploration(); }
  catch (e) { notice(e.message); }
}

// The part's narrower questions become sub-parts, which are answered straight away (one call each).
async function expandPart(p) {
  try {
    exploration = await api(`${xbase()}/parts/${p.id}/expand`, { method: "POST" });
    await answerParts(exploration.parts.filter((c) => c.parent_id === p.id && c.kind === "subpart" && c.status !== "answered"));
  } catch (e) { notice(e.message); }
}

function notice(message) {
  const box = $("explore-notice");
  if (box) clear(box, message ? el("div", { class: "alert" }, message) : "");
}

function renderExploration() {
  if (!exploration) return clear($("explore-view"));
  const x = exploration, byId = x.citations || {};
  exploreOrder = [];
  const number = (id) => { if (!exploreOrder.includes(id)) exploreOrder.push(id); return exploreOrder.indexOf(id) + 1; };
  const cited = (node, text) => {  // [evidence-id] marks become numbered buttons shared by the whole exploration
    let position = 0;
    for (const mark of text.matchAll(CITATION_MARK)) {
      const ids = mark[1].split(/\s*[,;]\s*/).filter((id) => byId[id]);
      if (!ids.length) continue;
      node.append(text.slice(position, mark.index).replace(/\s+$/, ""));
      for (const id of ids) {
        const n = number(id);
        node.append(el("button", { class: "cite", type: "button", title: byId[id].title || id, "data-xref": String(n), onclick: () => toggleExploreReference(n) }, `[${n}]`));
      }
      position = mark.index + mark[0].length;
    }
    node.append(text.slice(position));
    return node;
  };
  const tops = x.parts.filter((p) => p.kind === "part");
  const childrenOf = (id) => x.parts.filter((p) => p.parent_id === id);
  const node = (p) => {
    const [statusText, badge] = PART_STATUS[p.status] || [p.status, "badge-secondary"];
    const item = el("div", { class: "question question-compact explore-part" },
      el("div", { class: "row" }, el("span", { class: "node-kind" }, p.kind === "followup" ? "Follow-up" : p.kind === "subpart" ? "Narrower question" : p.label),
        el("span", { class: "badge " + badge }, statusText)),
      el("div", { class: "question-text" }, p.question));
    if (p.answer) for (const para of p.answer.split(/\n\s*\n/)) item.append(cited(el("p", { class: "answer-text" }), para));
    else if (p.status === "failed") item.append(el("p", { class: "muted" }, p.failure === "abstained" ? "The papers found do not support an answer to this part." : `No answer (${p.failure || "failed"}).`));
    if (p.kind !== "followup") {
      const attached = p.attached || [];
      if (attached.length) {
        const usedNote = p.status === "answered" ? ` · ${attached.filter((a) => a.cited).length} cited by the answer` : "";
        item.append(el("details", { class: "linked" }, el("summary", {}, `Papers whose notes match this part (${attached.length})${usedNote}`),
          el("ul", { class: "notes" }, ...attached.map((a) => el("li", {},
            el("div", { class: "row" }, el("strong", {}, a.title || a.source_id), a.year ? el("span", { class: "muted" }, String(a.year)) : "",
              a.cited === true ? el("span", { class: "badge badge-default" }, "cited") : a.cited === false ? el("span", { class: "badge badge-outline" }, "not cited") : "",
              el("button", { class: "btn btn-outline btn-xs", type: "button", title: "Remove this paper from the part",
                onclick: () => exploreAction(`/parts/${p.id}`, { method: "PATCH", json: { remove_paper: a.source_id } }) }, "Remove")),
            a.summary ? el("div", { class: "muted" }, a.summary) : "",
            (a.findings || []).length ? el("ul", { class: "findings" }, ...a.findings.map((f) => el("li", {}, f))) : ""))),
          el("p", { class: "muted" }, "Notes are model-written summaries of each paper, shown as a guide. Answers cite the papers' own passages and search the whole domain.")));
      } else if (p.kind === "part") {
        item.append(el("button", { class: "btn btn-outline btn-xs", type: "button", onclick: () => attachAll([p]) }, "Show papers whose notes match"));
      }
      const actions = el("div", { class: "row" });
      if (p.status !== "running") actions.append(el("button", { class: "btn btn-outline btn-xs", type: "button", onclick: () => answerParts([p]) }, p.status === "answered" ? "Answer again" : "Answer"));
      if (p.kind === "part" && p.facets.length && !childrenOf(p.id).some((c) => c.kind === "subpart"))
        actions.append(el("button", { class: "btn btn-outline btn-xs", type: "button", onclick: () => expandPart(p) }, `Break down further (${p.facets.length})`));
      const input = el("input", { class: "input", maxlength: "1000", placeholder: "Ask a follow-up about this part" });
      actions.append(el("form", { class: "row followup", onsubmit: (ev) => { ev.preventDefault(); const q = input.value.trim(); if (q.length >= 3)
        exploreAction(`/parts/${p.id}/followups`, { json: { question: q } }, "Answering the follow-up…"); } }, input, el("button", { class: "btn btn-outline btn-xs", type: "submit" }, "Ask")));
      item.append(actions);
    }
    const kids = childrenOf(p.id);
    if (kids.length) item.append(el("ol", { class: "tree" }, ...kids.map((c) => el("li", { class: "tree-node" }, node(c)))));
    return item;
  };
  const unanswered = tops.filter((p) => p.status !== "answered" && p.status !== "running");
  const head = el("div", { class: "row" },
    unanswered.length ? el("button", { class: "btn btn-primary", type: "button", onclick: () => answerParts(unanswered) }, `Answer ${unanswered.length === tops.length ? "all parts" : `${unanswered.length} remaining parts`}`) : "",
    el("button", { class: "btn btn-outline", type: "button", onclick: () => editBreakdown() }, "Edit breakdown"),
    tops.some((p) => p.status === "answered") ? el("button", { class: "btn btn-outline", type: "button",
      onclick: () => exploreAction("/overview", { method: "POST" }, "Writing an overview from the part answers…") }, x.overview ? "Rewrite overview" : "Write an overview") : "",
    x.promoted_question_id ? el("span", { class: "badge badge-outline" }, `In review questions as ${x.promoted_question_id}`)
      : el("button", { class: "btn btn-outline", type: "button", onclick: promoteExploration }, "Add to review questions"),
    x.can_delete ? el("button", { class: "btn btn-destructive-outline", type: "button", onclick: deleteExploration }, "Delete") : "");
  const overview = x.overview ? el("div", { class: "explore-overview" }, el("h3", {}, "Overview"),
    ...x.overview.split(/\n\s*\n/).map((para) => cited(el("p", { class: "answer-text" }), para)),
    el("p", { class: "muted" }, "Written from the part answers below, which stay the main answer.")) : "";
  const tree = el("ol", { class: "tree" }, ...tops.map((p) => el("li", { class: "tree-node" }, node(p))));
  const references = exploreOrder.length ? el("div", { class: "references" }, el("h3", {}, "References"),
    el("ol", {}, ...exploreOrder.map((id, i) => { const c = byId[id] || {};
      return el("li", { id: `xref-${i + 1}` }, el("button", { class: "ref-title", type: "button", onclick: () => toggleExploreReference(i + 1) },
        c.title || c.source_id || id, c.year ? ` (${c.year})` : ""), el("span", { class: "muted ref-id" }, ` ${id}`)); }))) : "";
  clear($("explore-view"), cardOf(x.question, x.axis ? `Broken down by: ${x.axis}` : "Not broken down yet",
    el("div", { id: "explore-notice" }), head, overview, tree, references));
}

async function toggleExploreReference(n) {
  const item = $(`xref-${n}`); if (!item) return;
  const id = exploreOrder[n - 1];
  for (const b of document.querySelectorAll(`.cite[data-xref="${n}"]`)) b.classList.toggle("active");
  const open = item.querySelector(".passage");
  if (open) { open.remove(); return; }
  item.scrollIntoView({ block: "nearest", behavior: "smooth" });
  try { const p = await api(`/domains/${current.id}/passages/${encodeURIComponent(id)}`); item.append(el("div", { class: "passage" }, p.passage)); }
  catch (e) { item.append(el("div", { class: "passage error" }, e.message)); }
}

function editBreakdown() {
  const tops = exploration.parts.filter((p) => p.kind === "part");
  const rows = el("div", { class: "stack-sm" });
  const addRow = (p = {}) => {
    const row = el("div", { class: "question question-compact breakdown-row" },
      el("input", { class: "input", maxlength: "120", placeholder: "Short label", value: p.label || "" }),
      el("textarea", { class: "input textarea", rows: "2", maxlength: "1000", placeholder: "The part's question" }),
      el("textarea", { class: "input textarea", rows: "2", placeholder: "Narrower questions, one per line (up to 3)" }),
      el("div", { class: "row" }, el("button", { class: "btn btn-destructive-outline btn-xs", type: "button", onclick: () => row.remove() }, "Remove part")));
    row.dataset.id = p.id || "";
    row.querySelectorAll("textarea")[0].value = p.question || "";
    row.querySelectorAll("textarea")[1].value = (p.facets || []).join("\n");
    rows.append(row);
  };
  tops.forEach(addRow);
  const save = async () => {
    const parts = [...rows.children].map((r) => { const [label] = r.querySelectorAll("input"); const [q, f] = r.querySelectorAll("textarea");
      return { ...(r.dataset.id ? { id: r.dataset.id } : {}), label: label.value.trim(), question: q.value.trim(),
        facets: f.value.split("\n").map((s) => s.trim()).filter((s) => s.length >= 3).slice(0, 3) }; }).filter((p) => p.question.length >= 3);
    if (!parts.length || parts.length > 5) return alert("Keep between one and five parts.");
    try {
      exploration = await api(`${xbase()}/parts`, { method: "PUT", json: { parts } });
      renderExploration();
      await attachAll();
    } catch (e) { alert(e.message); }
  };
  clear($("explore-view"), cardOf("Edit the breakdown", "Changing a part's question clears its answer, its papers and anything under it.", rows,
    el("div", { class: "row" }, el("button", { class: "btn btn-outline", type: "button", onclick: () => rows.children.length < 5 ? addRow() : alert("Five parts at most.") }, "Add a part"),
      el("button", { class: "btn btn-primary", type: "button", onclick: save }, "Save breakdown"),
      el("button", { class: "btn btn-outline", type: "button", onclick: renderExploration }, "Cancel"))));
}

async function promoteExploration() {
  try {
    const out = await api(`${xbase()}/promote`, { method: "POST" });
    exploration.promoted_question_id = out.question_id; renderExploration();
    notice(`Added to the review questions as ${out.question_id}; it is reviewed like any other question.`);
  } catch (e) { notice(e.message); }
}

async function deleteExploration() {
  if (!confirm("Delete this exploration for everyone in the project?")) return;
  try { await api(xbase(), { method: "DELETE" }); exploration = null; clear($("explore-view")); await loadExplorations(); }
  catch (e) { notice(e.message); }
}

function toggleSidebar() {
  const collapsed = document.querySelector(".shell").classList.toggle("collapsed");
  $("sidebar-toggle").setAttribute("aria-label", collapsed ? "Expand sidebar" : "Collapse sidebar");
}

$("member-form").addEventListener("submit", addMember);
$("signin-tacc").addEventListener("click", signInWithTacc);
$("signin-chrome").addEventListener("click", signInWithTacc);
$("signout").addEventListener("click", signOut);
$("sidebar-toggle").addEventListener("click", toggleSidebar);
$("signin-form").addEventListener("submit", (ev) => { ev.preventDefault(); const t = $("token").value.trim(); if (t) signIn("authorization", "Bearer " + t); });
$("dev-form").addEventListener("submit", (ev) => { ev.preventDefault(); const u = $("dev-user").value.trim(); if (u) signIn("x-dev-user", u); });
$("ask-form").addEventListener("submit", ask);
$("explore-form").addEventListener("submit", startExploration);
$("upload-form").addEventListener("submit", upload);
$("publish").addEventListener("click", publish);
for (const b of document.querySelectorAll("[data-tab]")) b.addEventListener("click", () => showTab(b.dataset.tab));
for (const b of document.querySelectorAll("[data-job]")) b.addEventListener("click", () => startJob(b.dataset.job));
start();
