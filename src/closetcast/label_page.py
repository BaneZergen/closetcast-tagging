"""The labeling page, as one self-contained HTML file.

label_pack.py fills in __DATA__ and writes it next to a thumbs/ folder. It opens
by double-click, with no server and no install. Labels are kept in the browser
(localStorage) until the labeler downloads the CSV.
"""

PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ClosetCast labeling</title>
<style>
  :root { --bg:#f6f5f2; --panel:#fff; --ink:#1c1b19; --mute:#6b6862; --line:#d9d6cf; --pick:#1f5fbf; --pickink:#fff; --warn:#b4530a; --hint:#fff4d6; }
  @media (prefers-color-scheme: dark) {
    :root { --bg:#161513; --panel:#211f1c; --ink:#eceae5; --mute:#a09c94; --line:#3a3733; --pick:#5b9bf5; --pickink:#0c1a2e; --warn:#f0a35a; --hint:#3a3015; }
  }
  * { box-sizing:border-box; }
  body { margin:0; font:15px/1.4 system-ui, -apple-system, "Segoe UI", sans-serif; background:var(--bg); color:var(--ink); }
  header { display:flex; flex-wrap:wrap; gap:10px 16px; align-items:center; padding:10px 16px; border-bottom:1px solid var(--line); background:var(--panel); }
  header h1 { font-size:16px; margin:0 8px 0 0; }
  header input[type=text] { font:inherit; padding:6px 8px; border:1px solid var(--line); border-radius:6px; background:var(--bg); color:var(--ink); width:150px; }
  .grow { flex:1; }
  main { display:grid; grid-template-columns:minmax(0,1fr) minmax(340px,460px); gap:16px; padding:16px; }
  @media (max-width: 860px) { main { grid-template-columns:1fr; } }
  .photo { background:var(--panel); border:1px solid var(--line); border-radius:10px; display:flex; flex-direction:column; align-items:center; justify-content:center; padding:10px; min-height:300px; position:sticky; top:12px; align-self:start; }
  .photo img { max-width:100%; max-height:calc(100vh - 150px); border-radius:6px; }
  .photo .name { color:var(--mute); font-size:12.5px; margin-top:8px; word-break:break-all; }
  .panel { background:var(--panel); border:1px solid var(--line); border-radius:10px; padding:14px; }
  h2 { font-size:12.5px; text-transform:uppercase; letter-spacing:.05em; color:var(--mute); margin:14px 0 6px; font-weight:600; }
  h2:first-child { margin-top:0; }
  h3 { font-size:12px; color:var(--mute); margin:6px 0 3px; font-weight:500; }
  .row { display:flex; flex-wrap:wrap; gap:6px; }
  button { font:inherit; padding:5px 9px; border:1px solid var(--line); border-radius:7px; background:var(--bg); color:var(--ink); cursor:pointer; }
  button:hover { border-color:var(--pick); }
  button.on { background:var(--pick); color:var(--pickink); border-color:var(--pick); }
  button.primary { background:var(--ink); color:var(--bg); border-color:var(--ink); }
  button:disabled { opacity:.45; cursor:default; }
  kbd { font:11px ui-monospace, monospace; border:1px solid var(--line); border-radius:4px; padding:0 4px; margin-left:5px; color:var(--mute); background:var(--panel); }
  button.on kbd { color:var(--ink); }
  .hint { background:var(--hint); border-radius:6px; padding:5px 8px; font-size:13px; margin:0 0 6px; }
  .nav { display:flex; gap:8px; margin-top:16px; align-items:center; }
  .msg { color:var(--warn); font-size:13px; }
  .bar { height:6px; background:var(--line); border-radius:3px; overflow:hidden; width:160px; }
  .bar i { display:block; height:100%; background:var(--pick); }
  .card { max-width:640px; margin:40px auto; background:var(--panel); border:1px solid var(--line); border-radius:10px; padding:22px; }
  .card p { margin:8px 0; }
  table { border-collapse:collapse; margin:8px 0; }
  td, th { padding:3px 14px 3px 0; text-align:left; font-size:14px; }
  .skip.on { background:var(--warn); border-color:var(--warn); color:#fff; }
</style>
</head>
<body>
<header>
  <h1>ClosetCast labeling</h1>
  <label>Your name <input type="text" id="who" placeholder="e.g. nhung" autocomplete="off"></label>
  <span id="count"></span>
  <span class="bar"><i id="bar" style="width:0"></i></span>
  <span class="grow"></span>
  <button id="settleBtn" title="Compare two finished label files and settle the differences">Settle two files</button>
  <button id="dl" class="primary">Download CSV</button>
</header>
<div id="app"></div>

<script>
const DATA = __DATA__;
const FIELDS = [
  {key:'warmth',        title:'Warmth',        opts:DATA.warmth,        keys:['1','2','3','4']},
  {key:'waterproof',    title:'Waterproof',    opts:DATA.waterproof,    keys:['y','n']},
  {key:'formality',     title:'Formality',     opts:DATA.formality,     keys:['c','b','f']},
  {key:'clothing_type', title:'Clothing type (stays the same until you change it)', opts:DATA.clothing_types, keys:['m','w','u']},
];
const NEEDED = ['category','warmth','waterproof','formality','clothing_type'];
const COMPARE = NEEDED.concat(['exclude']);
const $ = id => document.getElementById(id);
const esc = s => String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));

let mode = 'label';              // 'label' or 'settle'
let queue = DATA.photos.map((_, i) => i);
let pos = 0;
let labels = {};                 // filename -> {category, warmth, ..., exclude}
let hints = {};                  // settle mode: filename -> {field: [a, b]}
let summary = null;              // settle mode: agreement counts
let note = '';

function store(get) {            // labels survive a closed tab, per labeler name
  const key = 'closetcast:' + DATA.pack_id + ':' + mode + ':' + ($('who').value.trim().toLowerCase() || '_');
  try {
    if (get) return JSON.parse(localStorage.getItem(key) || '{}');
    localStorage.setItem(key, JSON.stringify(labels));
  } catch (e) { return {}; }
}
const done = l => !!l && (l.exclude === 'yes' || NEEDED.every(k => l[k]));
const cur = () => DATA.photos[queue[pos]];
function lab(f) { if (!labels[f]) labels[f] = {}; return labels[f]; }

function firstOpen() {
  const i = queue.findIndex(q => !done(labels[DATA.photos[q].f]));
  return i === -1 ? queue.length : i;
}

function arrive() {              // carry the clothing type forward within one owner's photos
  const p = cur(); if (!p) return;
  const l = lab(p.f);
  if (!l.clothing_type && mode === 'label') {
    for (let i = pos - 1; i >= 0; i--) {
      const q = DATA.photos[queue[i]], ql = labels[q.f];
      if (q.owner !== p.owner) break;
      if (ql && ql.clothing_type) { l.clothing_type = ql.clothing_type; break; }
    }
  }
}

function setField(key, value) {
  const p = cur(); if (!p) return;
  const l = lab(p.f), was = done(l);
  l[key] = value;
  if (key === 'category' && DATA.warmth_na.includes(value)) l.warmth = 'n/a';
  if (key !== 'exclude') l.exclude = '';
  store(); note = '';
  if (!was && done(l)) { render(); setTimeout(() => go(1), 180); } else render();
}

function go(step) {
  if (step > 0 && pos < queue.length && !done(labels[cur().f])) { note = 'Finish this photo first, or mark it as not clothing.'; render(); return; }
  pos = Math.max(0, Math.min(queue.length, pos + step));
  note = ''; arrive(); render();
}

function buttons(key, opts, keys, l, h) {
  return opts.map((o, i) => {
    const tag = h ? (h[0] === o && h[1] === o ? '' : h[0] === o ? ' (A)' : h[1] === o ? ' (B)' : '') : '';
    return `<button data-k="${key}" data-v="${esc(o)}" class="${l[key] === o ? 'on' : ''}">${esc(o)}${tag}${keys && keys[i] ? `<kbd>${keys[i]}</kbd>` : ''}</button>`;
  }).join('');
}

function render() {
  const total = queue.length, n = queue.filter(q => done(labels[DATA.photos[q].f])).length;
  $('count').textContent = total ? `${n} of ${total} ${mode === 'settle' ? 'settled' : 'labeled'}` : '';
  $('bar').style.width = total ? (100 * n / total) + '%' : '0';
  $('dl').textContent = mode === 'settle' ? 'Download answer key' : 'Download CSV';
  $('settleBtn').textContent = mode === 'settle' ? 'Back to labeling' : 'Settle two files';
  const app = $('app');

  if (mode === 'label' && !$('who').value.trim()) {
    app.innerHTML = `<div class="card"><h2>Start here</h2><p>Type your name in the box at the top. Your labels are saved in this browser under that name, so you can close the tab and pick up later.</p>
      <p>${DATA.photos.length} photos to label. Label them on your own, without comparing answers with the other labeler.</p></div>`;
    return;
  }
  if (pos >= total) {
    const sum = summary ? `<h2>How often A and B agreed</h2><table><tr><th>Field</th><th>Agreed</th></tr>${summary.rows.map(r => `<tr><td>${r[0]}</td><td>${r[1]} of ${summary.both}</td></tr>`).join('')}</table>
      <p>${summary.both - total} photos matched on everything. ${total} needed settling.</p>` : '';
    app.innerHTML = `<div class="card"><h2>${total ? 'All done' : 'Nothing to settle'}</h2>${sum}
      <p>${mode === 'settle' ? 'Download the answer key and send it to Zane. It goes in <b>data/answer_key.csv</b>.' : 'Download your CSV and send it to Zane.'}</p>
      <div class="nav"><button id="dl2" class="primary">${mode === 'settle' ? 'Download answer key' : 'Download CSV'}</button>${total ? '<button id="back">Go back and review</button>' : ''}</div></div>`;
    $('dl2').onclick = download;
    if ($('back')) $('back').onclick = () => { pos = total - 1; render(); };
    return;
  }

  const p = cur(), l = lab(p.f), h = hints[p.f] || {};
  const hintLine = k => h[k] ? `<p class="hint">A said <b>${esc(h[k][0] || 'nothing')}</b>, B said <b>${esc(h[k][1] || 'nothing')}</b></p>` : '';
  let html = `<main><div class="photo"><img src="${esc(p.t)}" alt=""><div class="name">${esc(p.f)}</div></div><div class="panel">`;
  if (h.exclude) html += `<p class="hint">One labeler marked this as not clothing and the other labeled it.</p>`;
  html += `<h2>Category</h2>${hintLine('category')}`;
  for (const [group, cats] of DATA.groups) html += `<h3>${esc(group)}</h3><div class="row">${buttons('category', cats, null, l, h.category)}</div>`;
  for (const f of FIELDS) html += `<h2>${esc(f.title)}</h2>${hintLine(f.key)}<div class="row">${buttons(f.key, f.opts, f.keys, l, h[f.key])}</div>`;
  html += `<div class="nav"><button id="prev" ${pos ? '' : 'disabled'}>Back<kbd>&larr;</kbd></button>
    <button id="next" class="primary">Next<kbd>Enter</kbd></button><span class="grow"></span>
    <button id="skip" class="skip ${l.exclude === 'yes' ? 'on' : ''}">Not clothing<kbd>x</kbd></button></div>
    <p class="msg">${esc(note)}</p></div></main>`;
  app.innerHTML = html;
  app.querySelectorAll('button[data-k]').forEach(b => b.onclick = () => setField(b.dataset.k, b.dataset.v));
  $('prev').onclick = () => go(-1);
  $('next').onclick = () => go(1);
  $('skip').onclick = () => setField('exclude', 'yes');
}

document.addEventListener('keydown', e => {
  if (e.target.tagName === 'INPUT' || e.metaKey || e.ctrlKey || e.altKey || pos >= queue.length) return;
  const k = e.key.toLowerCase();
  if (k === 'enter') { e.preventDefault(); return go(1); }
  if (k === 'arrowleft') return go(-1);
  if (k === 'arrowright') return go(1);
  if (k === 'x') return setField('exclude', 'yes');
  for (const f of FIELDS) { const i = f.keys.indexOf(k); if (i !== -1) return setField(f.key, f.opts[i]); }
});

// ---- CSV in and out ----
const cell = v => /[",\n]/.test(v) ? '"' + String(v).replace(/"/g, '""') + '"' : String(v == null ? '' : v);
function toCsv(cols, rows) { return [cols.join(',')].concat(rows.map(r => cols.map(c => cell(r[c] || '')).join(','))).join('\n') + '\n'; }
function parseCsv(text) {
  const rows = []; let row = [], v = '', q = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (q) { if (c === '"') { if (text[i + 1] === '"') { v += '"'; i++; } else q = false; } else v += c; }
    else if (c === '"') q = true;
    else if (c === ',') { row.push(v); v = ''; }
    else if (c === '\n' || c === '\r') { if (c === '\r' && text[i + 1] === '\n') i++; row.push(v); v = ''; if (row.some(x => x !== '')) rows.push(row); row = []; }
    else v += c;
  }
  row.push(v); if (row.some(x => x !== '')) rows.push(row);
  const head = rows.shift().map(s => s.trim().replace(/^﻿/, '')), out = {};
  for (const r of rows) { const o = {}; head.forEach((hd, i) => o[hd] = (r[i] || '').trim()); if (o.filename) out[o.filename] = o; }
  return out;
}
function save(name, text) {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([text], {type: 'text/csv'}));
  a.download = name; document.body.appendChild(a); a.click(); a.remove();
}

function download() {
  const left = queue.filter(q => !done(labels[DATA.photos[q].f])).length;
  if (mode === 'settle') {
    if (left) { note = `${left} photos still need settling.`; render(); return; }
    const rows = DATA.photos.filter(p => done(labels[p.f]) && labels[p.f].exclude !== 'yes').map(p => Object.assign({filename: p.f, owner: p.owner, set: ''}, labels[p.f]));
    return save('answer_key.csv', toCsv(['filename','owner','set','category','warmth','waterproof','formality','clothing_type'], rows));
  }
  const who = $('who').value.trim().toLowerCase().replace(/[^a-z0-9]+/g, '') || 'me';
  const rows = DATA.photos.filter(p => done(labels[p.f])).map(p => Object.assign({filename: p.f, owner: p.owner, labeler: who}, labels[p.f], {exclude: labels[p.f].exclude === 'yes' ? 'yes' : ''}));
  if (left && !confirm(`${left} photos are not labeled yet. Download the ${rows.length} finished ones anyway?`)) return;
  save(`labels_${who}.csv`, toCsv(['filename','owner','category','warmth','waterproof','formality','clothing_type','exclude','labeler'], rows));
}

// ---- settle mode ----
function startSettle(A, B) {
  mode = 'settle'; labels = {}; hints = {}; queue = [];
  const tally = {}; COMPARE.forEach(k => tally[k] = 0); let both = 0;
  const norm = (o, k) => k === 'exclude' ? (o.exclude === 'yes' ? 'yes' : '') : (o[k] || '').toLowerCase();
  DATA.photos.forEach((p, i) => {
    const a = A[p.f], b = B[p.f];
    if (!a && !b) { queue.push(i); return; }
    if (!a || !b) { hints[p.f] = {category: [a ? a.category : '', b ? b.category : '']}; queue.push(i); return; }
    both++;
    const l = {}, h = {}; let same = true;
    for (const k of COMPARE) {
      const x = norm(a, k), y = norm(b, k);
      if (x === y) { tally[k]++; l[k] = x; }
      else { same = false; h[k] = [x, y]; }
    }
    labels[p.f] = l;
    if (!same) { hints[p.f] = h; queue.push(i); }
  });
  summary = {both, rows: COMPARE.filter(k => k !== 'exclude').map(k => [k.replace('_', ' '), tally[k]])};
  const saved = store(true);     // resume a settle session that was closed
  for (const q of queue) { const f = DATA.photos[q].f; if (done(saved[f])) labels[f] = saved[f]; }
  pos = firstOpen(); render();
}

$('settleBtn').onclick = () => {
  if (mode === 'settle') { mode = 'label'; hints = {}; summary = null; queue = DATA.photos.map((_, i) => i); labels = store(true); pos = firstOpen(); arrive(); return render(); }
  $('app').innerHTML = `<div class="card"><h2>Settle two label files</h2>
    <p>Pick the two finished CSVs. Photos where both labelers agree are accepted as they are. You only see the ones where they differ.</p>
    <p><label>Labeler A <input type="file" id="fa" accept=".csv"></label></p>
    <p><label>Labeler B <input type="file" id="fb" accept=".csv"></label></p>
    <div class="nav"><button id="goSettle" class="primary">Compare</button><span class="msg" id="smsg"></span></div></div>`;
  $('goSettle').onclick = async () => {
    const fa = $('fa').files[0], fb = $('fb').files[0];
    if (!fa || !fb) { $('smsg').textContent = 'Pick both files first.'; return; }
    startSettle(parseCsv(await fa.text()), parseCsv(await fb.text()));
  };
};
$('dl').onclick = download;
$('who').oninput = () => { if (mode !== 'label') return; labels = store(true); pos = firstOpen(); arrive(); render(); };

try { $('who').value = localStorage.getItem('closetcast:who') || ''; } catch (e) {}
$('who').addEventListener('change', () => { try { localStorage.setItem('closetcast:who', $('who').value.trim()); } catch (e) {} });
labels = store(true); pos = firstOpen(); arrive(); render();
</script>
</body>
</html>
"""
