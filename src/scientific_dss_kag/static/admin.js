'use strict';
const $ = id => document.getElementById(id);
let token = '', selected = null, previewId = null;
function text(tag, value, className) { const el = document.createElement(tag); el.textContent = value; if (className) el.className = className; return el; }
async function api(path, options = {}) {
  const response = await fetch(path, {...options, headers: {...(options.headers || {}), Authorization: 'Bearer ' + token}});
  const data = await response.json().catch(() => ({}));
  if (!response.ok) { const d = data.detail; throw new Error(d && d.message ? d.message : (typeof d === 'string' ? d : response.statusText)); }
  return data;
}
const json = body => ({method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
function say(message) { $('status').textContent = message; }
async function refresh() {
  const data = await api('/admin/domains');
  const body = $('domains').querySelector('tbody'); body.replaceChildren();
  for (const d of data.domains) {
    const row = document.createElement('tr');
    row.append(text('td', d.name + (d.active ? ' (active)' : '')), text('td', d.title), text('td', String(d.sources)), text('td', `${d.reviewed} / ${d.candidate}`));
    const actions = document.createElement('td');
    const use = text('button', 'Use for questions'); use.disabled = d.active;
    use.onclick = async () => { try { await api('/admin/active-domain', json({name: d.name})); say(`Questions now run against ${d.name}.`); await refresh(); } catch (e) { say(e.message); } };
    actions.append(use);
    if (d.user_created) { const pick = text('button', selected === d.name ? 'Selected' : 'Select'); pick.onclick = () => select(d.name); actions.append(pick); }
    row.append(actions); body.append(row);
  }
  if (selected) await loadSources();
}
async function select(name) { selected = name; $('selected').textContent = name; previewId = null; $('preview-panel').hidden = true; await refresh(); await loadIndex(); }
async function loadSources() {
  const data = await api(`/admin/domains/${encodeURIComponent(selected)}/sources`);
  const root = $('sources'); root.replaceChildren();
  if (!data.sources.length) root.append(text('p', 'No sources yet.'));
  for (const s of data.sources) {
    const card = text('article', '', 'evidence');
    card.append(text('h4', s.title), text('p', `${s.id} · ${s.reviewed} passages · origin ${s.origin || 'unknown'} · license ${s.license || 'unknown'}`, 'meta'));
    const del = text('button', 'Delete this source');
    del.onclick = async () => {
      if (!confirm(`Delete "${s.title}" and its ${s.reviewed + s.candidate} passages?`)) return;
      try { await api(`/admin/domains/${encodeURIComponent(selected)}/sources/${encodeURIComponent(s.id)}`, {method: 'DELETE'}); say('Deleted. Indexes are now out of date.'); await refresh(); await loadIndex(); } catch (e) { say(e.message); }
    };
    card.append(del); root.append(card);
  }
}
async function loadIndex() {
  if (!selected) return;
  const d = await api(`/admin/domains/${encodeURIComponent(selected)}/index`);
  const root = $('index'); root.replaceChildren();
  root.append(text('p', `pgvector: ${d.pgvector.state}${d.pgvector.detail ? ' (' + d.pgvector.detail + ')' : ''}. Expected cost: ${d.pgvector.expected_model_calls}.`),
              text('p', `KAG: ${d.kag.state}. ${d.kag.expected_model_calls}.`));
}
$('connect').onclick = async () => {
  token = $('token').value.trim();
  try { await refresh(); $('panels').hidden = false; say('Connected.'); } catch (e) { say(e.message); }
};
$('create').onclick = async () => {
  try { const made = await api('/admin/domains', json({name: $('new-name').value.trim(), title: $('new-title').value.trim()})); say(`Created ${made.name}.`); $('new-name').value = $('new-title').value = ''; await select(made.name); } catch (e) { say(e.message); }
};
$('preview').onclick = async () => {
  const file = $('file').files[0];
  if (!selected) return say('Select a user corpus first.');
  if (!file) return say('Choose a PDF first.');
  say('Extracting text…'); $('preview').disabled = true;
  try {
    const data = await api(`/admin/domains/${encodeURIComponent(selected)}/preview`, {method: 'POST', headers: {'Content-Type': 'application/pdf', 'X-Filename': file.name}, body: file});
    previewId = data.preview_id; $('preview-panel').hidden = false;
    $('preview-summary').textContent = `${data.filename}: ${data.pages} pages, ${data.passages.length} passages, ${data.characters} characters. This preview expires in ${Math.round(data.expires_in_seconds / 60)} minutes. ${data.warnings.join(' ')}`;
    $('meta-title').value = file.name.replace(/\.pdf$/i, '');
    const root = $('passages'); root.replaceChildren();
    for (const p of data.passages) {
      const label = document.createElement('label'); const box = document.createElement('input'); box.type = 'checkbox'; box.checked = true; box.dataset.index = String(p.index);
      label.append(box, text('span', ' ' + p.text)); root.append(label);
    }
    say('Preview ready. Nothing is stored yet.');
  } catch (e) { say(e.message); } finally { $('preview').disabled = false; }
};
$('confirm').onclick = async () => {
  const drop = [...$('passages').querySelectorAll('input')].filter(b => !b.checked).map(b => Number(b.dataset.index));
  try {
    const done = await api(`/admin/domains/${encodeURIComponent(selected)}/confirm`, json({preview_id: previewId, title: $('meta-title').value, license: $('meta-license').value, origin: $('meta-origin').value, drop}));
    say(`Stored ${done.passages} passages as reviewed. Indexes are now out of date.`); $('preview-panel').hidden = true; previewId = null; $('file').value = ''; await refresh(); await loadIndex();
  } catch (e) { say(e.message); }
};
$('rebuild-pgvector').onclick = async () => {
  if (!selected || !confirm('Rebuild the pgvector index? This makes one embedding call through the gateway.')) return;
  $('index-result').textContent = 'Rebuilding…';
  try { const r = await api(`/admin/domains/${encodeURIComponent(selected)}/reindex/pgvector`, {method: 'POST'}); $('index-result').textContent = JSON.stringify(r, null, 2); await loadIndex(); } catch (e) { $('index-result').textContent = e.message; }
};
$('export-kag').onclick = async () => {
  if (!selected) return;
  try { const r = await api(`/admin/domains/${encodeURIComponent(selected)}/reindex/kag`, {method: 'POST'}); $('index-result').textContent = `Exported ${r.rows} passages to ${r.csv_path}\n\n` + r.steps.map((s, i) => `${i + 1}. ${s}`).join('\n'); } catch (e) { $('index-result').textContent = e.message; }
};
