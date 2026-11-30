'use strict';
const $ = id => document.getElementById(id);
let lastRun = null, model = {ready: false}, health = {};

function text(tag, value, className) { const el = document.createElement(tag); el.textContent = value; if (className) el.className = className; return el; }
function readable(detail) {
  if (!detail) return 'Something went wrong.';
  if (typeof detail === 'string') return detail;
  if (detail.message) return detail.message;
  if (Array.isArray(detail)) return detail.map(d => d.msg || JSON.stringify(d)).join('; ');
  return JSON.stringify(detail);
}
async function call(path, options) {
  const response = await fetch(path, options), data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(readable(data.detail || data));
  return data;
}
const get = path => call(path);
const post = (path, body) => call(path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});

// ---------- views ----------
const views = ['ask', 'library', 'ontology', 'advanced'], loaded = {};
function show(view) {
  for (const v of views) { $('view-' + v).hidden = v !== view; $('tab-' + v + '-btn').setAttribute('aria-pressed', String(v === view)); }
  if (!loaded[view] && view === 'library') loadLibrary();
  if (!loaded[view] && view === 'ontology') loadOntology();
}
for (const v of views) $('tab-' + v + '-btn').onclick = () => show(v);

// ---------- ask ----------
function passageCard(result, number) {
  const e = result.evidence, card = text('article', '', 'evidence');
  card.append(text('h4', (number ? `[${number}] ` : '') + result.source.title), text('p', e.passage),
              text('p', `${e.id} · ${e.review_status} · source ${e.source_id} · characters ${e.start}–${e.end}`, 'meta'));
  return card;
}
function renderAnswer(result) {
  const panel = $('answer'); panel.replaceChildren();
  if (result.status === 'abstained' || !result.claims.length) {
    panel.append(text('p', "The reviewed passages in this corpus don't answer that question.", 'lead'));
  } else {
    const numbers = new Map();
    for (const claim of result.claims) for (const id of claim.evidence_ids) if (!numbers.has(id)) numbers.set(id, numbers.size + 1);
    const list = document.createElement('ul'); list.className = 'claims';
    for (const claim of result.claims) list.append(text('li', claim.text + ' ' + claim.evidence_ids.map(id => `[${numbers.get(id)}]`).join('')));
    panel.append(text('h3', 'Answer'), list, text('h3', 'Passages cited'));
    for (const c of result.citations) if (numbers.has(c.evidence.id)) panel.append(passageCard(c, numbers.get(c.evidence.id)));
  }
  const notes = [...(result.gaps || []).map(g => 'Missing: ' + g), ...(result.uncertainties || []).map(u => 'Uncertain: ' + u)];
  if (notes.length) { const d = document.createElement('details'); d.append(text('summary', 'What is missing or uncertain')); for (const n of notes) d.append(text('p', n)); panel.append(d); }
  panel.append(text('p', `Written by ${result.model || result.provider} from the passages above. Each citation is checked to be one of the retrieved passages; whether a passage truly supports a claim is not checked.`, 'meta'));
}
async function ask() {
  const query = $('query').value.trim();
  if (!query) { $('status').textContent = 'Type a question first.'; return; }
  $('ask').disabled = true; $('answer').replaceChildren();
  try {
    if (model.ready) {
      $('status').textContent = 'Finding passages and writing an answer…';
      renderAnswer(await post('/answer', {query, mode: 'hybrid', backend: 'openai', k: 5, context: []}));
      $('status').textContent = '';
    } else {
      $('status').textContent = 'No model key is set, so no answer can be written. These are the best keyword matches.';
      const run = await post('/retrieve', {query, mode: 'hybrid', backend: 'offline', k: 5, context: []});
      if (!run.results.length) $('answer').append(text('p', 'No reviewed passage matches.', 'lead'));
      run.results.forEach((r, i) => $('answer').append(passageCard(r, i + 1)));
    }
  } catch (error) { $('status').textContent = error.message; }
  finally { $('ask').disabled = false; }
  loadModelStatus();
}
$('ask').onclick = ask;
$('query').addEventListener('keydown', e => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) ask(); });

// ---------- advanced: search ----------
const METHODS = {
  hybrid: {mode: 'hybrid', backend: 'offline'}, lexical: {mode: 'lexical', backend: 'offline'}, vectors: {mode: 'hybrid', backend: 'openai'},
  pgvector: {mode: 'hybrid', backend: 'pgvector'}, ontology: {mode: 'ontology', backend: 'offline'}, kag: {mode: 'kag', backend: 'offline'},
};
function column(run, title) {
  const col = text('div', '', 'column'); col.append(text('h3', title || run.mode), text('p', run.method, 'meta'));
  if (!run.results.length) col.append(text('p', 'No matching reviewed passages.'));
  for (const result of run.results) {
    const card = passageCard(result), e = result.evidence;
    card.append(text('p', `Ranking score ${result.score.toFixed(4)} (a ranking signal, not confidence) · tags ${e.concepts.join(', ')}`, 'meta'));
    col.append(card);
  }
  return col;
}
function kagColumn(run) {
  const col = column(run, 'Knowledge graph (KAG)');
  const answer = text('div', '');
  answer.append(text('h4', 'KAG answer'), text('p', run.kag_answer));
  if (run.answer_claims) {
    for (const claim of run.answer_claims) answer.append(text('p', claim.text || '(claim)'), text('p', `Attributed to: ${claim.evidence_ids.join(', ')}`, 'meta'));
    if (run.answer_uncited_text) answer.append(text('p', `Without a citation: ${run.answer_uncited_text}`, 'meta'));
  }
  answer.append(text('p', run.attribution, 'meta'));
  col.prepend(answer); return col;
}
$('search').onclick = async () => {
  const method = $('method').value, k = Number($('k').value), query = $('query').value.trim(), context = [$('context').value];
  if (!query) { $('search-status').textContent = 'Type your question on the Ask tab first.'; return; }
  $('search').disabled = true; $('results').replaceChildren(); $('search-status').textContent = 'Searching…';
  try {
    const out = [];
    if (method === 'compare') {
      for (const [mode, label] of [['lexical', 'Keyword only'], ['hybrid', 'Text similarity'], ['ontology', 'Ontology-aware']])
        out.push(column(await post('/retrieve', {query, mode, backend: 'offline', k, context}), label));
    } else {
      const run = await post('/retrieve', {query, ...METHODS[method], k, context});
      out.push(method === 'kag' ? kagColumn(run) : column(run, $('method').selectedOptions[0].textContent));
    }
    $('results').replaceChildren(...out); $('search-status').textContent = 'Done. Ranking scores order the passages; they are not scientific confidence.';
  } catch (error) { $('search-status').textContent = error.message; }
  finally { $('search').disabled = false; }
};

// ---------- advanced: pathway, benchmark ----------
const lines = id => $(id).value.split('\n').map(x => x.trim()).filter(Boolean);
$('validate').onclick = async () => {
  try { $('validation').textContent = JSON.stringify(await post('/validate/pathway', {objective: $('objective').value, information_needs: lines('needs'), alternatives: lines('alternatives'), uncertainties: lines('uncertainties'), evidence_ids: lines('evidence')}), null, 2); }
  catch (error) { $('validation').textContent = error.message; }
};
$('evaluate').onclick = async () => {
  $('evaluate').disabled = true;
  try { lastRun = await post('/evaluate', {k: Number($('k').value)}); $('evaluation').textContent = JSON.stringify(lastRun.summary, null, 2) + '\n' + lastRun.limitations; $('download').disabled = false; }
  catch (error) { $('evaluation').textContent = error.message; }
  finally { $('evaluate').disabled = false; }
};
$('download').onclick = () => {
  if (!lastRun) return;
  const url = URL.createObjectURL(new Blob([JSON.stringify(lastRun, null, 2)], {type: 'application/json'}));
  const link = document.createElement('a'); link.href = url; link.download = 'scientific-dss-benchmark.json'; link.click(); URL.revokeObjectURL(url);
};

// ---------- library and ontology ----------
async function loadLibrary() {
  try {
    const data = await get('/corpus'); loaded.library = true;
    $('library-note').textContent = `Corpus ${data.domain} (${data.synthetic ? 'synthetic teaching material' : 'your documents'}), fingerprint ${data.corpus_hash.slice(0, 12)}.`;
    const root = $('library'); root.replaceChildren();
    if (!data.sources.length) root.append(text('p', 'This corpus has no articles yet.'));
    for (const source of data.sources) {
      const card = text('article', '', 'evidence'), heading = text('h4', ''), open = text('button', source.title), detail = text('div', '');
      open.className = 'link'; heading.append(open);
      open.onclick = async () => {
        if (detail.childNodes.length) { detail.replaceChildren(); return; }
        try { const full = await get('/corpus/' + encodeURIComponent(source.id)); detail.append(text('p', full.text), text('p', `Source address: ${full.uri || 'none'}`, 'meta')); }
        catch (error) { detail.append(text('p', error.message)); }
      };
      card.append(heading, text('p', `${source.id} · origin ${source.origin || 'unknown'} · license ${source.license || 'unknown'} · ${source.reviewed} reviewed, ${source.candidate} candidate`, 'meta'));
      for (const p of source.passages) {
        card.append(text('p', p.passage, p.in_retrieval ? '' : 'candidate'),
                    text('p', `${p.id} · ${p.in_retrieval ? 'reviewed' : 'candidate, not used'} · tags ${p.concepts.join(', ')}`, 'meta'));
      }
      card.append(detail); root.append(card);
    }
  } catch (error) { $('library-note').textContent = error.message; }
}
async function loadOntology() {
  try {
    const data = await get('/ontology'); loaded.ontology = true;
    $('ontology-note').textContent = `Version ${data.version}. ${data.note}`;
    const classes = $('ontology-classes'); classes.replaceChildren();
    for (const c of data.classes) classes.append(text('dt', c.label), text('dd', c.comment));
    const body = $('ontology-relations').querySelector('tbody'); body.replaceChildren();
    for (const r of data.relations) { const tr = document.createElement('tr'); for (const cell of [r.domain, r.label, r.range]) tr.append(text('td', cell)); body.append(tr); }
  } catch (error) { $('ontology-note').textContent = error.message; }
}

// ---------- status ----------
async function loadModelStatus() {
  try {
    const data = await get('/integrations'); $('integrations').textContent = JSON.stringify(data, null, 2);
    const o = data.openai || {};
    model = {ready: o.state === 'enabled' && o.configured, info: o};
    for (const value of ['vectors']) $('method').querySelector(`option[value="${value}"]`).disabled = !model.ready;
    const corpus = `Corpus: ${health.domain || '…'}${health.synthetic === false ? ' (your documents)' : ' (synthetic teaching material)'}`;
    $('using').textContent = model.ready
      ? `${corpus} · Answers: ${o.response_model} · Embeddings: ${o.embedding_model} · Endpoint: ${o.endpoint_host} (shared; about 100 calls a minute for everyone) · ${o.http_attempts} of ${o.http_attempt_limit} model calls used since the server started`
      : `${corpus} · No model key: set OPENAI_API_KEY in .env and restart to get written answers (the default endpoint is Tejas). Keyword search still works.`;
  } catch (error) { $('using').textContent = error.message; }
}
fetch('/health').then(r => r.json()).then(h => {
  health = h;
  if (h.admin_enabled) { const link = document.createElement('a'); link.href = '/admin'; link.textContent = 'Corpus admin'; link.className = 'navlink'; document.querySelector('nav').append(link); }
  return loadModelStatus();
}).catch(error => { $('using').textContent = error.message; });
