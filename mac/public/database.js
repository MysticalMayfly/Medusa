// Database browser (Settings > Database): look through every table, search, sort, ask read-only
// questions in SQL, and change single values with Edit mode on.
import { esc, api, toast, fmtBytes, fmtNum } from './util.js';

const RH = 32;   // row height in px: only the rows on screen are drawn, so very long tables scroll smoothly
const EXAMPLES = [
  ['Best reviewed, not seen yet', 'SELECT title, years, rt_score\nFROM titles\nWHERE watched = 0 AND rt_score >= 90\nORDER BY rt_score DESC'],
  ['Short films to watch', "SELECT title, years, runtime\nFROM titles\nWHERE type = 'movie' AND watched = 0 AND runtime BETWEEN 1 AND 95\nORDER BY runtime"],
  ['Franchise progress', "SELECT g.name AS franchise, COUNT(*) AS titles, SUM(t.watched) AS watched\nFROM tags g\nJOIN title_tags tt ON tt.tag_id = g.id\nJOIN titles t ON t.id = tt.title_id\nWHERE g.kind = 'franchise'\nGROUP BY g.id\nORDER BY titles DESC"],
  ['Watched per month', 'SELECT substr(watched_at, 1, 7) AS month, COUNT(*) AS watched\nFROM titles\nWHERE watched = 1 AND watched_at IS NOT NULL\nGROUP BY month\nORDER BY month DESC'],
  ['Open Review questions', "SELECT kind, COUNT(*) AS open\nFROM reviews\nWHERE status = 'open'\nGROUP BY kind"],
];

const B = { ctx: null, info: null, table: 'titles', data: null, list: [], f: {}, widths: [], sort: null, dir: 'asc', q: '', edit: false,
  row: null, last: null, sql: EXAMPLES[0][1], result: null, error: null, busy: false, timer: null };

const layer = () => document.getElementById('layer');

// ------------------------------------------------------------ loading

// Most useful tables first; anything unknown goes last, alphabetically.
const ORDER = ['titles', 'tags', 'title_tags', 'lists', 'list_items', 'services', 'platforms', 'reviews', 'images', 'settings', 'api_settings', 'meta', 'api_calls'];
const rank = (n) => (ORDER.includes(n) ? ORDER.indexOf(n) : ORDER.length);
async function loadInfo() {
  B.info = await api('GET', '/api/db/tables');
  B.info.tables.sort((x, y) => rank(x.name) - rank(y.name) || x.name.localeCompare(y.name));
}
/** The whole table in one go; sorting and filtering then happen right here in the page. */
async function loadRows() {
  B.data = await api('GET', `/api/db/rows?${new URLSearchParams({ table: B.table, all: '1' })}`);
  B.widths = colWidths();
  compute();
}

// ------------------------------------------------------------ sort and filter (every column)

const text = (v) => (v === null || v === undefined || (typeof v === 'object' && 'blob' in v) ? '' : String(v));
const num = (s) => (s !== '' && s !== null && !isNaN(+s) ? +s : null);
/** One column filter. Plain text: contains it. Also: =x, !=x, >x, >=x, <x, <=x (numbers compare as numbers), !x (doesn't contain), empty, !empty. */
function filterFn(expr) {
  const e = expr.trim();
  if (!e) return null;
  const low = e.toLowerCase();
  if (low === 'empty') return (v) => text(v) === '';
  if (low === '!empty' || low === 'not empty') return (v) => text(v) !== '';
  const m = e.match(/^(>=|<=|!=|>|<|=)\s*(.*)$/);
  if (m) {
    const [, op, rhs] = m, rn = num(rhs), rl = rhs.toLowerCase();
    return (v) => {
      const t = text(v), n = num(t);
      const cmp = rn !== null && n !== null ? n - rn : t.toLowerCase().localeCompare(rl, undefined, { numeric: true });
      if (op === '=') return rn !== null && n !== null ? cmp === 0 : t.toLowerCase() === rl;
      if (op === '!=') return rn !== null && n !== null ? cmp !== 0 : t.toLowerCase() !== rl;
      if (t === '') return false;
      return op === '>' ? cmp > 0 : op === '>=' ? cmp >= 0 : op === '<' ? cmp < 0 : cmp <= 0;
    };
  }
  if (low.startsWith('!')) { const x = low.slice(1); return (v) => !text(v).toLowerCase().includes(x); }
  return (v) => text(v).toLowerCase().includes(low);
}
function compute() {
  const d = B.data;
  if (!d) { B.list = []; return; }
  const names = d.columns.map((c) => c.name);
  const tests = names.map((n) => filterFn(B.f[n] || '')).map((fn, i) => fn && [i, fn]).filter(Boolean);
  const q = B.q.trim().toLowerCase();
  let list = d.rows.filter((r) => tests.every(([i, fn]) => fn(r.cells[i])) && (!q || r.cells.some((v) => text(v).toLowerCase().includes(q))));
  const si = names.indexOf(B.sort);
  if (si >= 0) {
    const dir = B.dir === 'desc' ? -1 : 1;
    list = list.slice().sort((a, b) => {
      const x = a.cells[si], y = b.cells[si], tx = text(x), ty = text(y);
      if (tx === '' || ty === '') return tx === ty ? a.rowid - b.rowid : tx === '' ? 1 : -1;   // empty values always last
      const nx = typeof x === 'number' ? x : num(tx), ny = typeof y === 'number' ? y : num(ty);
      const c = nx !== null && ny !== null ? nx - ny : tx.localeCompare(ty, undefined, { numeric: true, sensitivity: 'base' });
      return c * dir || a.rowid - b.rowid;
    });
  }
  B.list = list;
}
/** Column widths from the header and a sample of the values, so the table doesn't jump while scrolling. */
function colWidths() {
  const d = B.data;
  return d.columns.map((c, i) => {
    const lens = d.rows.slice(0, 400).map((r) => Math.min(48, text(r.cells[i]).length)).sort((a, b) => a - b);
    const p90 = lens.length ? lens[Math.floor(lens.length * 0.9)] : 0;
    return Math.round(Math.min(380, Math.max(84, Math.max(c.name.length + 3, p90) * 7.6 + 30)));
  });
}

// ------------------------------------------------------------ markup

function cell(v) {
  if (v === null || v === undefined) return '<span class="db-null">empty</span>';
  if (typeof v === 'object' && 'blob' in v) return `<span class="db-null">image · ${fmtBytes(v.blob)}</span>`;
  return esc(String(v));
}

function gridHtml(columns, rows, { sortable = false, clickable = false } = {}) {
  if (!rows.length) return '<p class="db-none">No rows.</p>';
  return `<div class="db-scroll"><table class="db-grid"><thead><tr>${columns.map((c) => {
    const n = typeof c === 'string' ? c : c.name;
    if (!sortable) return `<th>${esc(n)}</th>`;
    const on = B.sort === n;
    return `<th aria-sort="${on ? (B.dir === 'desc' ? 'descending' : 'ascending') : 'none'}"><button type="button" data-act="db-sort" data-c="${esc(n)}">${esc(n)}<span aria-hidden="true">${on ? (B.dir === 'desc' ? ' ↓' : ' ↑') : ''}</span></button></th>`;
  }).join('')}</tr></thead><tbody>${rows.map((r) => {
    const cells = Array.isArray(r) ? r : r.cells;
    return `<tr ${clickable ? `data-act="db-row" data-rowid="${r.rowid}" tabindex="0"` : ''}>${cells.map((v) => `<td>${cell(v)}</td>`).join('')}</tr>`;
  }).join('')}</tbody></table></div>`;
}

function tablesHtml() {
  return `<nav class="db-tables" aria-label="Tables">${B.info.tables.map((t) => `<button type="button" class="db-t ${t.name === B.table ? 'on' : ''}" data-act="db-table" data-t="${esc(t.name)}" aria-current="${t.name === B.table}">
    <span class="db-tn"><b class="mono">${esc(t.name)}</b><span class="mono db-tc">${fmtNum(t.rows)}</span></span>
    <span class="db-tnote">${esc(t.note)}</span></button>`).join('')}</nav>`;
}

function headHtml() {
  return B.data.columns.map((c) => {
    const on = B.sort === c.name;
    return `<th aria-sort="${on ? (B.dir === 'desc' ? 'descending' : 'ascending') : 'none'}"><button type="button" data-act="db-sort" data-c="${esc(c.name)}" title="Sort by ${esc(c.name)}">${esc(c.name)}<span aria-hidden="true">${on ? (B.dir === 'desc' ? ' ↓' : ' ↑') : ''}</span></button></th>`;
  }).join('');
}
const filtering = () => B.q.trim() || Object.values(B.f).some((v) => v && v.trim());
function countText() {
  const total = B.data ? B.data.rows.length : 0;
  return filtering() ? `${fmtNum(B.list.length)} of ${fmtNum(total)} rows` : `${fmtNum(total)} rows`;
}
function rowsHtml() {
  const d = B.data;
  if (!d) return '<p class="db-none">Loading…</p>';
  const cols = d.columns;
  return `<div class="db-bar">
      <label class="db-search"><span class="sr">Search every column</span><input class="fld" type="search" data-db-q placeholder="Search every column of ${esc(B.table)}…" value="${esc(B.q)}" autocomplete="off"></label>
      <span class="db-count mono" id="db-count">${countText()}</span>
      <button type="button" class="btn sm" data-act="db-unfilter" id="db-unfilter" ${filtering() || B.sort ? '' : 'hidden'}>Clear sort and filters</button>
    </div>
    <div class="db-scroll db-all" id="db-scroll">
      <table class="db-grid" style="width:${B.widths.reduce((a, b) => a + b, 0)}px">
        <colgroup>${B.widths.map((w) => `<col style="width:${w}px">`).join('')}</colgroup>
        <thead><tr id="db-head">${headHtml()}</tr>
          <tr class="db-frow">${cols.map((c, i) => `<th><input class="db-fin" type="search" data-db-col="${i}" value="${esc(B.f[c.name] || '')}" placeholder="Filter" aria-label="Filter ${esc(c.name)}" autocomplete="off" spellcheck="false"></th>`).join('')}</tr></thead>
        <tbody id="db-body"></tbody>
      </table>
    </div>
    <p class="db-hint">Every row is here: scroll down and sideways. Click a column name to sort (again to reverse). Filter boxes: text finds rows that contain it; also <span class="mono">&gt;7</span>, <span class="mono">&lt;=2020</span>, <span class="mono">=movie</span>, <span class="mono">!=0</span>, <span class="mono">!text</span>, <span class="mono">empty</span>, <span class="mono">!empty</span>. Click a row to see everything in it${B.edit ? ' and change values' : ''}.</p>`;
}

/** Draws only the rows in view (plus a margin), with spacers above and below for the rest. */
function paintBody() {
  const sc = document.getElementById('db-scroll'), body = document.getElementById('db-body');
  if (!sc || !body || !B.data) return;
  const n = B.data.columns.length, list = B.list;
  if (!list.length) { body.innerHTML = `<tr><td colspan="${n}" class="db-empty">No rows match.</td></tr>`; return; }
  const headH = sc.querySelector('thead').offsetHeight;
  const first = Math.max(0, Math.floor((sc.scrollTop - headH) / RH) - 20);
  const last = Math.min(list.length, first + Math.ceil(sc.clientHeight / RH) + 40);
  let h = first ? `<tr class="db-sp" style="height:${first * RH}px"><td colspan="${n}"></td></tr>` : '';
  for (let i = first; i < last; i++) {
    const r = list[i];
    h += `<tr data-act="db-row" data-rowid="${r.rowid}" tabindex="0">${r.cells.map((v) => `<td>${cell(v)}</td>`).join('')}</tr>`;
  }
  if (last < list.length) h += `<tr class="db-sp" style="height:${(list.length - last) * RH}px"><td colspan="${n}"></td></tr>`;
  body.innerHTML = h;
}
let paintTimer = null;
document.addEventListener('scroll', (ev) => {
  if (ev.target.id !== 'db-scroll' || paintTimer) return;
  paintTimer = setTimeout(() => { paintTimer = null; paintBody(); }, 16);   // about once a frame while scrolling
}, true);
/** After a sort or filter: new count, header arrows and rows, without touching the filter boxes (so typing keeps focus). */
function repaintList({ top = true } = {}) {
  compute();
  const c = document.getElementById('db-count'); if (c) c.textContent = countText();
  const u = document.getElementById('db-unfilter'); if (u) u.hidden = !(filtering() || B.sort);
  const hd = document.getElementById('db-head'); if (hd) hd.innerHTML = headHtml();
  const sc = document.getElementById('db-scroll'); if (sc && top) sc.scrollTop = 0;
  paintBody();
}

function resultHtml() {
  if (B.error) return `<p class="db-err">${esc(B.error)}</p>`;
  const r = B.result;
  if (!r) return '';
  return `<p class="db-hint">${fmtNum(r.rows.length)} row${r.rows.length === 1 ? '' : 's'}${r.more ? ' (first 500 shown)' : ''} · ${r.ms} ms</p>${r.columns.length ? gridHtml(r.columns, r.rows) : ''}`;
}

export async function render(root, ctx) {
  B.ctx = ctx;
  if (!B.info) {
    root.innerHTML = `<div class="wrap dbp">${ctx.headerHtml()}<p class="db-none">Opening the database…</p></div>`;
    ctx.bindSearch();
    try { await loadInfo(); if (!B.info.tables.some((t) => t.name === B.table)) B.table = B.info.tables[0].name; await loadRows(); }
    catch (e) { toast(e.message, true); return; }
    if (ctx.S.view !== 'database') return;
  }
  const i = B.info;
  root.innerHTML = `<div class="wrap dbp calm">
    ${ctx.headerHtml()}
    <div class="page-title"><h1 class="disp">Database</h1><a class="btn sm" href="#/settings" data-act="settings">Back to Settings</a></div>
    <section class="section">
      <p class="db-path">One file holds everything: <span class="mono">${esc(i.path)}</span> · ${fmtBytes(i.bytes)} · ${i.tables.length} tables</p>
      <div class="db-actions">
        <button type="button" class="btn" data-act="db-reveal">Show in Finder</button>
        <a class="btn" href="/api/export" download>Export to JSON</a>
        <span class="db-edit"><button type="button" class="switch" role="switch" aria-checked="${B.edit}" data-act="db-edit" aria-label="Edit mode"></button>
          <span><b>Edit mode</b><br><span class="muted">${B.edit ? 'On: you can change values in a row.' : 'Off: look only, nothing can change.'}</span></span></span>
      </div>
    </section>
    <section class="db-main">
      ${tablesHtml()}
      <div class="db-view" id="db-view">${rowsHtml()}</div>
    </section>
    <section class="section">
      <h2 class="disp">Ask a question</h2>
      <p>Write a query in SQL. This box can only read: it cannot change or delete anything.</p>
      <div class="db-ex" role="group" aria-label="Examples">${EXAMPLES.map(([l], n) => `<button type="button" class="chip" data-act="db-example" data-n="${n}">${esc(l)}</button>`).join('')}</div>
      <label class="sr" for="db-sql">SQL query</label>
      <textarea class="fld db-sql mono" id="db-sql" rows="6" spellcheck="false">${esc(B.sql)}</textarea>
      <div class="db-actions"><button type="button" class="btn pri" data-act="db-run">Run query</button><span class="db-hint">or press ⌘ Enter</span></div>
      <div id="db-result">${resultHtml()}</div>
    </section>
  </div>`;
  document.title = 'Database · Medusa';
  ctx.bindSearch();
  paintBody();
}

const paintRows = () => { const v = document.getElementById('db-view'); if (v) v.innerHTML = rowsHtml(); paintBody(); };
async function refresh() {
  const sc = document.getElementById('db-scroll'), y = sc ? sc.scrollTop : 0;
  try { await loadRows(); } catch (e) { toast(e.message, true); }
  paintRows();
  const sc2 = document.getElementById('db-scroll'); if (sc2) { sc2.scrollTop = y; paintBody(); }
}

// ------------------------------------------------------------ one row

function rowPanelHtml() {
  const r = B.row;
  const fields = r.columns.map((c, n) => {
    const v = r.cells[n];
    const blob = v && typeof v === 'object' && 'blob' in v;
    const locked = !B.edit || c.pk || blob;
    const text = v === null || v === undefined ? '' : blob ? `image · ${fmtBytes(v.blob)}` : String(v);
    const long = text.length > 60 || text.includes('\n');
    return `<div class="db-f">
      <label for="db-f-${n}"><b class="mono">${esc(c.name)}</b><span class="muted">${esc(c.type.toLowerCase() || 'any')}${c.pk ? ' · id' : ''}${v === null ? ' · empty' : ''}</span></label>
      ${long ? `<textarea class="fld mono" id="db-f-${n}" data-db-f="${n}" rows="${Math.min(8, Math.ceil(text.length / 70) + 1)}" ${locked ? 'readonly' : ''}>${esc(text)}</textarea>`
        : `<input class="fld mono" id="db-f-${n}" data-db-f="${n}" value="${esc(text)}" ${locked ? 'readonly' : ''}>`}
      ${!locked && !c.notnull && v !== null ? `<button type="button" class="db-clear" data-act="db-clear" data-n="${n}">Make empty</button>` : ''}
    </div>`;
  }).join('');
  const img = B.table === 'images' ? `<img class="db-img" src="/img/${r.cells[r.columns.findIndex((c) => c.name === 'id')]}" alt="">` : '';
  return `<button class="scrim" type="button" aria-label="Close" data-act="db-row-close"></button>
    <aside class="panel" role="dialog" aria-modal="true" aria-label="Row details"><div class="pin">
      <div class="ph-head"><h2 class="disp">${esc(B.table)} <span class="cnt mono">row ${r.rowid}</span></h2><button type="button" class="iconbtn sm" data-act="db-row-close" aria-label="Close">✕</button></div>
      <p class="note">${B.edit ? 'Change a value and press Save. Each save changes one row only.' : 'Edit mode is off, so this is look-only. Switch it on at the top of the page to change values.'}</p>
      ${img}${fields}
      ${B.edit ? `<div class="db-actions"><button type="button" class="btn pri" data-act="db-save">Save changes</button>
        ${B.last && B.last.table === B.table && B.last.rowid === r.rowid ? `<button type="button" class="btn" data-act="db-undo">Undo last change</button>` : ''}</div>` : ''}
    </div></aside>`;
}

async function openRow(rowid) {
  try { B.row = await api('GET', `/api/db/row?table=${encodeURIComponent(B.table)}&rowid=${rowid}`); }
  catch (e) { toast(e.message, true); return; }
  layer().innerHTML = rowPanelHtml();
  document.body.style.overflow = 'hidden';
}
function closeRow() { if (!B.row) return; B.row = null; layer().innerHTML = ''; document.body.style.overflow = ''; }

async function setCell(n, value) {
  const c = B.row.columns[n];
  const res = await api('POST', '/api/db/cell', { table: B.table, rowid: B.row.rowid, column: c.name, value });
  B.last = { table: B.table, rowid: B.row.rowid, column: c.name, old: res.old };
}
async function afterChange(msg) {
  toast(msg);
  const id = B.row.rowid;
  await refresh();
  await openRow(id);
  B.ctx.load({ calm: true }).catch(() => {});   // the rest of the app picks the change up
}

// ------------------------------------------------------------ actions

export const actions = {
  database: (el, ev, ctx) => { if (ev) ev.preventDefault(); ctx.go('database'); },
  'db-table': async (el) => {
    B.table = el.dataset.t; B.sort = null; B.q = ''; B.f = {}; B.data = null;
    const v = document.getElementById('db-view'); if (v) v.innerHTML = '<p class="db-none">Loading every row…</p>';
    await loadRows().catch((e) => toast(e.message, true)); B.ctx.render();
  },
  'db-sort': (el) => { const c = el.dataset.c; if (B.sort === c) B.dir = B.dir === 'asc' ? 'desc' : 'asc'; else { B.sort = c; B.dir = 'asc'; } repaintList(); },
  'db-unfilter': () => { B.sort = null; B.q = ''; B.f = {}; paintRows(); },
  'db-row': (el) => openRow(+el.dataset.rowid),
  'db-row-close': () => closeRow(),
  'db-edit': () => { B.edit = !B.edit; B.ctx.render(); },
  'db-reveal': async () => { try { await api('POST', '/api/db/reveal', {}); } catch (e) { toast(e.message, true); } },
  'db-example': (el) => { B.sql = EXAMPLES[+el.dataset.n][1]; const t = document.getElementById('db-sql'); if (t) t.value = B.sql; run(); },
  'db-run': () => run(),
  'db-save': async (el) => {
    const changed = [];
    layer().querySelectorAll('[data-db-f]').forEach((f) => {
      const n = +f.dataset.dbF, v = B.row.cells[n];
      if (f.readOnly) return;
      const was = v === null || v === undefined ? '' : String(v);
      if (f.value !== was) changed.push([n, f.value]);
    });
    if (!changed.length) { toast('Nothing changed'); return; }
    el.disabled = true;
    try { for (const [n, v] of changed) await setCell(n, v); await afterChange(changed.length > 1 ? `${changed.length} values saved` : 'Saved'); }
    catch (e) { toast(e.message, true); el.disabled = false; }
  },
  'db-clear': async (el) => {
    try { await setCell(+el.dataset.n, null); await afterChange('Made empty'); } catch (e) { toast(e.message, true); }
  },
  'db-undo': async () => {
    const l = B.last;
    if (!l) return;
    try {
      await api('POST', '/api/db/cell', { table: l.table, rowid: l.rowid, column: l.column, value: l.old });
      B.last = null;
      await afterChange(`${l.column} put back`);
    } catch (e) { toast(e.message, true); }
  },
};

async function run() {
  const t = document.getElementById('db-sql');
  if (t) B.sql = t.value;
  const out = document.getElementById('db-result');
  if (out) out.innerHTML = '<p class="db-hint">Running…</p>';
  try { B.result = await api('POST', '/api/db/query', { sql: B.sql }); B.error = null; }
  catch (e) { B.result = null; B.error = e.message; }
  if (out) out.innerHTML = resultHtml();
}

document.addEventListener('input', (ev) => {
  if (!ev.target.matches) return;
  if (ev.target.matches('[data-db-q]')) B.q = ev.target.value;
  else if (ev.target.matches('[data-db-col]')) B.f[B.data.columns[+ev.target.dataset.dbCol].name] = ev.target.value;
  else return;
  clearTimeout(B.timer);
  B.timer = setTimeout(() => repaintList(), 120);
});
document.addEventListener('keydown', (ev) => {
  if (ev.key === 'Escape' && B.row) { closeRow(); return; }
  if (ev.key === 'Enter' && (ev.metaKey || ev.ctrlKey) && ev.target.id === 'db-sql') { ev.preventDefault(); run(); return; }
  const tr = ev.target.closest && ev.target.closest('tr[data-act="db-row"]');
  if (tr && ev.target === tr && (ev.key === 'Enter' || ev.key === ' ')) { ev.preventDefault(); openRow(+tr.dataset.rowid); }
});
