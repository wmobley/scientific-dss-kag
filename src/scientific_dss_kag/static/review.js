'use strict';
const $ = id => document.getElementById(id);
let linkData = null, qData = null, qFiles = [], qFile = null;
function el(tag, value, className) { const e = document.createElement(tag); if (value !== undefined && value !== null) e.textContent = value; if (className) e.className = className; return e; }
function say(message) { $('status').textContent = message; }
async function api(path, options = {}) {
  const response = await fetch(path, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) { const d = data.detail; throw new Error(d && d.message ? d.message : (typeof d === 'string' ? d : response.statusText)); }
  return data;
}
const post = body => ({method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
const reviewer = () => $('reviewer').value.trim();
function button(label, handler, className) { const b = el('button', label, className); b.onclick = handler; return b; }
function badge(status) { return el('span', status || 'undecided', 'badge badge-' + (status || 'undecided')); }
function shortTitle(title, n = 90) { return title && title.length > n ? title.slice(0, n - 1) + '…' : (title || ''); }

// Flash a node green (accepted) or red (rejected), then fold it shut so the change is obvious. Resolves when it is gone.
const reducedMotion = () => window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
function collapse(node, decision) {
  return new Promise(resolve => {
    if (reducedMotion()) { resolve(); return; }
    node.classList.add(decision === 'accept' ? 'flash-accept' : 'flash-reject');
    setTimeout(() => {
      node.style.maxHeight = node.offsetHeight + 'px';
      void node.offsetHeight;
      node.classList.add('collapsing');
      node.style.maxHeight = '0px';
      setTimeout(resolve, 450);
    }, 350);
  });
}
function flash(node, decision) { if (node && !reducedMotion()) node.classList.add(decision === 'accept' ? 'flash-accept' : decision === 'reject' ? 'flash-reject' : 'flash-reset'); }

// ---------- questions ----------
async function loadQuestionFiles() {
  qFiles = (await api('/review/questions')).files;
  const root = $('q-files'); root.replaceChildren();
  if (!qFiles.length) { $('q-list').replaceChildren(el('p', 'No *.draft.json files in experiments/benchmarks.')); return; }
  if (!qFile || !qFiles.some(f => f.file === qFile)) qFile = (qFiles.find(f => f.decided < f.cases) || qFiles[0]).file;
  for (const f of qFiles) {
    const b = el('button', '', 'file-tab' + (f.file === qFile ? ' active' : ''));
    b.append(el('span', f.file.replace(/\.draft\.json$/, ''), 'file-name'), el('span', `${f.cases} questions · ${f.accepted} accepted · ${f.decided - f.accepted} rejected · ${f.cases - f.decided} to go`, 'file-count'));
    b.onclick = () => { qFile = f.file; loadQuestionFiles().catch(e => say(e.message)); };
    root.append(b);
  }
  await loadQuestions();
}
async function loadQuestions() {
  if (!qFile) return;
  qData = await api('/review/questions/' + encodeURIComponent(qFile));
  const about = qData.review_title ? `Questions drafted from the review “${qData.review_title}” (${qData.review}); the review itself is excluded from retrieval.` : 'Hand-written cases with passage-level gold.';
  $('q-about').textContent = about + (qData.drafting_model ? ` Drafting model: ${qData.drafting_model}.` : '') + (qData.failures ? ` ${qData.failures} paragraph(s) failed to draft.` : '');
  renderQuestions();
}
function passageBlock(p, reviewTitle) {
  const box = el('div', '', 'passage-box');
  const isReview = p.source_id && qData.review && p.source_id === qData.review;
  const head = el('p', '', 'passage-head');
  head.append(el('strong', p.role), el('span', ' · ' + (isReview ? 'the review: ' : (p.source_kind ? p.source_kind + ': ' : '')), 'meta'), el('span', p.source_title || p.source_id || '', 'passage-title'), el('span', ' · ' + p.id, 'meta'));
  box.dataset.source = p.source_id || '';
  box.append(head, p.citations && p.citations.length ? citedText(p) : el('blockquote', p.text || '(passage not found in the loaded layer)', 'passage'));
  if (p.citations && p.citations.length) box.append(el('p', 'Citation keys: green = a gold paper of this question, blue = held in the corpus but not gold here, grey = not in the corpus. Click a key to jump to that paper\'s passages.', 'meta'));
  return box;
}
// The review paragraph with each citation key marked by whether its paper is gold for this question (2026-11-20).
function citedText(p) {
  const q = el('blockquote', '', 'passage'); let at = 0;
  for (const c of p.citations) {
    if (c.start > at) q.append(document.createTextNode(p.text.slice(at, c.start)));
    const span = el('span', p.text.slice(c.start, c.end), 'cite ' + (c.gold ? 'cite-gold' : c.source_id ? 'cite-held' : 'cite-unheld'));
    span.title = c.source_id ? `${c.key}: ${c.title}${c.gold ? ' (gold for this question)' : ' (held, not gold for this question)'}` : `${c.key}: not in the corpus`;
    if (c.source_id) {
      span.tabIndex = 0;
      const jump = () => { const card = span.closest('.qcard'); const target = card && card.querySelector(`.passage-box[data-source="${CSS.escape(c.source_id)}"]`); if (target) { target.scrollIntoView({behavior: 'smooth', block: 'center'}); flash(target, 'accept'); } else say(`${c.key}: no passage of this paper is shown for this question.`); };
      span.onclick = jump; span.onkeydown = e => { if (e.key === 'Enter') jump(); };
    }
    q.append(span); at = c.end;
  }
  if (at < p.text.length) q.append(document.createTextNode(p.text.slice(at)));
  return q;
}
function renderQuestions() {
  const filter = $('q-filter').value;
  const root = $('q-list'); root.replaceChildren();
  const tally = {accept: 0, reject: 0, open: 0}; let flagged = 0;
  let shown = 0;
  for (const q of qData.cases) {
    const state = q.decision ? q.decision.decision : 'open';
    tally[state]++; if (q.flag) flagged++;
    if (filter === 'flagged' ? !q.flag : (filter !== 'all' && filter !== state)) continue;
    shown++;
    const card = el('article', '', 'qcard');
    const left = el('div', '', 'qcol qcol-question'), right = el('div', '', 'qcol qcol-passages');
    const query = el('textarea'); query.value = q.decision && q.decision.query ? q.decision.query : q.query; query.rows = 3; query.setAttribute('aria-label', 'Question');
    const rubric = el('textarea'); rubric.value = q.decision && q.decision.rubric ? q.decision.rubric : q.rubric; rubric.rows = 4; rubric.setAttribute('aria-label', 'Reference answer');
    const who = q.decision ? ` · ${q.decision.reviewer} ${q.decision.date}` : '';
    const head = el('h4', ''); head.append(el('span', q.id), el('span', ' ', ''), badge(q.decision && q.decision.decision === 'accept' ? 'reviewed' : q.decision && q.decision.decision === 'hold' ? 'held' : (q.decision ? 'rejected' : null)), el('span', (q.capability ? ` · ${q.capability}` : '') + who, 'meta'));
    left.append(head, el('label', 'Question'), query, el('label', 'Reference answer'), rubric);
    if (q.expected_sources.length) {
      const ul = el('ul', '', 'gold-list');
      for (const s of q.expected_sources) {
        const li = el('li', (s.cited_as ? `[${s.cited_as}] ` : '') + (s.title || s.id));
        if (s.verdict) { li.append(el('span', ' ', ''), el('span', s.verdict.replace('_', ' '), 'verdict verdict-' + s.verdict)); if (s.reason) li.title = s.reason; }
        ul.append(li);
      }
      left.append(el('p', `Gold papers (cited by the paragraph and held in the corpus): ${q.expected_sources.length}`, 'meta'), ul);
      if (q.flag) left.append(el('p', `Model check: ${q.flag}. Hover a verdict for the reason; the check is a screening aid, not a decision.`, 'notice'));
    }
    if (q.cited_not_held.length) left.append(el('p', 'Also cited, not in the corpus: ' + q.cited_not_held.join(', '), 'meta'));
    if (q.answerable_without_citations) left.append(el('p', 'The drafting model judged this answerable without the citations: check that the question needs them.', 'notice'));
    const actions = el('div', '', 'actions');
    actions.append(button('Accept', () => decideQuestion(q, card, 'accept', query.value, rubric.value), 'ok'), button('Reject', () => decideQuestion(q, card, 'reject', query.value, rubric.value), 'no'), button('Reset', () => decideQuestion(q, card, 'reset')));
    left.append(actions);
    right.append(el('h5', q.passages.length ? `Passages (${q.passages.length})` : 'No passages recorded for this question'));
    for (const p of q.passages) right.append(passageBlock(p));
    card.append(left, right); card.dataset.id = q.id;
    root.append(card);
  }
  $('q-summary').textContent = `${tally.accept} accepted · ${tally.reject} rejected · ${tally.open} undecided · showing ${shown}` + (flagged ? ` · ${flagged} flagged by the model check` : '') + (qData.exported ? ` · exported to ${qData.exported}` : '');
  if (!shown) root.append(el('p', 'Nothing to show with this filter.'));
}
async function decideQuestion(q, card, decision, query, rubric) {
  if (decision !== 'reset' && !reviewer()) { say('Enter a reviewer handle first.'); $('reviewer').focus(); return; }
  try {
    await api('/review/questions/' + encodeURIComponent(qData.file), post({id: q.id, decision, reviewer: reviewer(), query, rubric}));
    const next = decision === 'reset' ? 'open' : decision, filter = $('q-filter').value;
    say(`${decision}: ${q.id}`);
    if (filter !== 'all' && filter !== next) await collapse(card, decision);  // it leaves this view: fold it away
    const y = window.scrollY; await loadQuestionFiles(); window.scrollTo(0, y);
    if (filter === 'all') flash($('q-list').querySelector(`[data-id="${CSS.escape(q.id)}"]`), decision);
  } catch (e) { say(e.message); }
}

// ---------- links ----------
async function loadLinks() {
  linkData = await api('/review/links?layer=' + encodeURIComponent($('link-layer').value.trim() || 'dss'));
  renderLinks();
}
function renderLinks() {
  const filter = $('link-filter').value, needle = $('link-search').value.trim().toLowerCase();
  const root = $('link-list'); root.replaceChildren();
  const c = linkData.counts;
  let shown = 0;
  for (const item of linkData.items) {
    const open = item.links.some(l => l.status !== 'reviewed');
    if (filter === 'open' && !open) continue;
    if (filter === 'reviewed' && open) continue;
    if (needle && !(item.passage + ' ' + item.links.map(l => l.label).join(' ')).toLowerCase().includes(needle)) continue;
    shown++;
    const card = el('article', '', 'evidence'); card.dataset.id = item.evidence_id;
    card.append(el('h4', item.evidence_id), el('p', item.source_title, 'meta'), el('blockquote', item.passage, 'passage'));
    for (const link of item.links) {
      const row = el('div', '', 'link-row'); row.dataset.entity = link.entity;
      const who = link.reviewer ? ` · ${link.reviewer} ${link.date}` : '';
      const label = el('span', '', 'link-label'); label.append(el('strong', link.label), el('span', ` (${link.class})${who} `, 'meta'), badge(link.status));
      row.append(label, button('Accept', () => decideLink(item, link, card, row, 'accept'), 'ok'), button('Reject', () => decideLink(item, link, card, row, 'reject'), 'no'), button('Reset', () => decideLink(item, link, card, row, 'reset')));
      card.append(row);
    }
    root.append(card);
  }
  $('link-summary').textContent = `${c.reviewed || 0} reviewed · ${c.candidate || 0} candidate · ${linkData.rejected} rejected so far · showing ${shown} passages`;
  if (!shown) root.append(el('p', 'Nothing to show with this filter.'));
}
async function decideLink(item, link, card, row, decision) {
  if (decision !== 'reset' && !reviewer()) { say('Enter a reviewer handle first.'); $('reviewer').focus(); return; }
  try {
    await api('/review/links', post({layer: linkData.layer, evidence_id: item.evidence_id, entity: link.entity, decision, reviewer: reviewer()}));
    say(`${decision}: ${link.label}`);
    const filter = $('link-filter').value;
    const remaining = item.links.filter(l => l !== link || decision !== 'reject');
    const stillOpen = remaining.some(l => l === link ? decision === 'reset' : l.status !== 'reviewed');
    const leaves = remaining.length === 0 || (filter === 'open' && !stillOpen) || (filter === 'reviewed' && stillOpen);
    if (leaves) await collapse(card, decision);          // the whole passage drops out of this view
    else if (decision === 'reject') await collapse(row, decision);  // just this link is gone
    const y = window.scrollY; await loadLinks(); window.scrollTo(0, y);
    if (!leaves && decision !== 'reject') flash($('link-list').querySelector(`[data-id="${CSS.escape(item.evidence_id)}"] [data-entity="${CSS.escape(link.entity)}"]`), decision);
  } catch (e) { say(e.message); }
}

// ---------- wiring ----------
function tab(name) {
  $('links-panel').hidden = name !== 'links'; $('questions-panel').hidden = name !== 'questions';
  $('tab-links').classList.toggle('active', name === 'links'); $('tab-questions').classList.toggle('active', name === 'questions');
  if (name === 'links' && !linkData) loadLinks().catch(e => say(e.message));
}
$('tab-links').onclick = () => tab('links');
$('tab-questions').onclick = () => tab('questions');
$('link-filter').onchange = () => linkData && renderLinks();
$('link-search').oninput = () => linkData && renderLinks();
$('link-layer').onchange = () => loadLinks().catch(e => say(e.message));
$('q-filter').onchange = () => qData && renderQuestions();
$('q-export').onclick = async () => {
  try { const r = await api('/review/questions/' + encodeURIComponent(qData.file) + '/export', {method: 'POST'}); say(`Wrote ${r.exported}: ${r.accepted} accepted, ${r.rejected} rejected, ${r.undecided} undecided.`); await loadQuestionFiles(); } catch (e) { say(e.message); }
};
try { $('reviewer').value = localStorage.getItem('dss-reviewer') || ''; } catch (e) { /* storage unavailable */ }
$('reviewer').oninput = () => { try { localStorage.setItem('dss-reviewer', reviewer()); } catch (e) { /* ignore */ } };
loadQuestionFiles().catch(e => say(e.message));
