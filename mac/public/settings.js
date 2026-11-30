// Settings page: theme, connected APIs, sync, API monitor, library (platforms, tags), data and credits.
import { esc, api, toast, applyTheme, theme, tone, logo, logoW, fmtNum, fmtBytes, fmtWhen, fmtTime, ICON } from './util.js';

const APIS = ['tmdb', 'tvmaze', 'trakt'];
const API_NAME = { tmdb: 'TMDB', tvmaze: 'TVmaze', trakt: 'Trakt' };
const pct = (part, whole) => { if (!whole) return '–'; const v = 100 * part / whole; return (v === 100 || v === 0 ? v : v.toFixed(1)) + '%'; };
const API_VAR = { tmdb: 'var(--s1)', tvmaze: 'var(--s2)', trakt: 'var(--s3)' };
const STATUS = [   // status palette: never reused for series, always shown with an icon and a label
  { cls: '2xx', label: 'Success', c: 'var(--good)', icon: ICON.ok },
  { cls: '3xx', label: 'Redirect', c: 'var(--good)', icon: ICON.ok },
  { cls: '429', label: 'Rate limited', c: 'var(--warning)', icon: ICON.warn },
  { cls: '4xx', label: 'Client error / not found', c: 'var(--serious)', icon: ICON.warn },
  { cls: '5xx', label: 'Server error', c: 'var(--critical)', icon: ICON.off },
  { cls: 'network', label: 'Network failure', c: 'var(--critical)', icon: ICON.off },
];

const M = { window: '24h', api: '', live: true, errorsOnly: false, data: null, settings: null, accounts: null, timer: null, sureClear: false, ctx: null, mounted: false };

export function stop() {
  clearTimeout(M.timer);
  M.mounted = false;
  hideTip();
}

export async function render(root, ctx) {
  M.ctx = ctx;
  const first = !M.mounted;
  M.mounted = true;
  root.innerHTML = `<div class="wrap ${first ? '' : 'calm'}">
    ${ctx.headerHtml()}
    <div class="page-title ent set-head"><h1 class="disp">Settings</h1>
      <div class="set-tools">
        ${ctx.S.reviewsOpen ? `<button class="btn" type="button" data-act="triage">${ICON.flag} Review <span class="mono">${ctx.S.reviewsOpen}</span></button>` : ''}
        ${ctx.S.data.firebase_mode ? '' : `<button class="add" type="button" data-act="add">${ICON.plus}Add title</button>`}
      </div></div>
    <section class="section ent" id="s-theme"></section>
    <section class="section ent" id="s-profiles"><h2 class="disp">Profiles</h2><p>Loading…</p></section>
    ${ctx.S.data.firebase_mode ? '<section class="section ent" id="s-pipeline"></section>' : `
    <section class="section ent" id="s-apis"><h2 class="disp">Connected APIs</h2><p>Loading…</p></section>
    <section class="section ent" id="s-sync"></section>
    <section class="section ent" id="s-monitor"></section>
    <section class="section ent" id="s-library"></section>
    <section class="section ent" id="s-data"></section>
    <section class="section ent" id="s-credits"></section>`}
  </div>`;
  ctx.bindSearch();
  await refreshAll();
}

async function refreshAll() {
  try {
    M.accounts = await api('GET', '/api/firebase/accounts');
    if (!M.ctx.S.data.firebase_mode) {
      const [st, mon] = await Promise.all([api('GET', '/api/settings'), api('GET', monUrl())]);
      M.settings = st; M.data = mon;
    }
  } catch (e) { toast(e.message, true); return; }
  if (!M.mounted) return;
  paintTheme(); paintProfiles();
  if (M.ctx.S.data.firebase_mode) paintPipeline();
  else { paintApis(); paintSync(); paintMonitor(); paintLibrary(); paintData(); paintCredits(); }
  schedule();
}

function schedule() {
  clearTimeout(M.timer);
  if (!M.mounted) return;
  M.timer = setTimeout(async () => {
    if (!M.mounted) return;
    if (M.live && document.visibilityState === 'visible') {
      try {
        const next = await api('GET', '/api/firebase/accounts');
        if (M.accounts && (next.active !== M.accounts.active || !!next.enabled !== !!M.accounts.enabled)) { location.reload(); return; }
        M.accounts = next;
        if (M.mounted) paintProfiles();
        if (!M.ctx.S.data.firebase_mode) {
          const [st, mon] = await Promise.all([api('GET', '/api/settings'), api('GET', monUrl())]);
          M.settings = st; M.data = mon;
          if (M.mounted) { paintApis(); paintSync(); paintMonitor(); }
        }
      } catch (e) { /* retry next tick */ }
    }
    schedule();
  }, 5000);
}

export function onStatus() { /* the settings page refreshes itself on its own timer */ }

const monUrl = () => `/api/monitor?window=${M.window}${M.api ? '&api=' + M.api : ''}&limit=250`;

// ------------------------------------------------------------ sections

function paintTheme() {
  const t = theme();
  document.getElementById('s-theme').innerHTML = `<h2 class="disp">Appearance</h2>
    <div class="segs" role="group" aria-label="Theme">
      <button class="seg ${t === 'dark' ? 'on' : ''}" type="button" data-act="theme" data-k="dark" aria-pressed="${t === 'dark'}"><span style="display:inline-flex;gap:8px;align-items:center">${ICON.moon} Dark</span></button>
      <button class="seg ${t === 'light' ? 'on' : ''}" type="button" data-act="theme" data-k="light" aria-pressed="${t === 'light'}"><span style="display:inline-flex;gap:8px;align-items:center">${ICON.sun} Light</span></button>
    </div>`;
}

function paintProfiles() {
  const el = document.getElementById('s-profiles');
  if (!el || !M.accounts) return;
  const accounts = M.accounts.accounts || [];
  const rows = accounts.map((account) => `<div class="btns" style="justify-content:space-between;align-items:center">
    <span><b>${esc(account.name || 'Profile')}</b>${account.uid === M.accounts.active ? ' <span class="muted">· Active</span>' : ''}</span>
    <span class="btns">${account.uid === M.accounts.active ? '' : `<button class="btn sm" type="button" data-act="profile-select" data-uid="${esc(account.uid)}">Use profile</button>`}
      <button class="btn sm" type="button" data-act="profile-signout" data-uid="${esc(account.uid)}">Sign out</button></span></div>`).join('');
  const pending = M.accounts.pending || 0;
  el.innerHTML = `<h2 class="disp">Profiles</h2><p>Sign in with Google to keep watched, interested and episode progress in sync.</p>
    <div class="panelbox">${rows || '<p class="muted">No Google profiles on this Mac yet.</p>'}
      ${pending ? `<p class="note">${pending} change${pending === 1 ? '' : 's'} waiting to sync.</p>` : ''}
      <div class="btns"><button class="btn" type="button" data-act="profile-login">Add Google account</button>
        ${M.accounts.active ? '<button class="btn" type="button" data-act="profile-sync">Sync profile now</button>' : ''}</div>
    </div>`;
}

function paintPipeline() {
  const el = document.getElementById('s-pipeline');
  if (!el) return;
  el.innerHTML = `<h2 class="disp">Catalogue</h2><div class="panelbox"><p>Medusa uses the Pipeline catalogue on this Mac. Open Update.app in the Pipeline folder to update it.</p><p class="note">Your profile stays available offline and sends changes when a connection is available.</p></div>`;
}

function stateBadge(a) {
  const map = {
    connected: ['Connected', 'var(--good)', ICON.ok], disabled: ['Turned off', 'var(--faint)', ICON.off],
    'no-key': ['Key missing', 'var(--warning)', ICON.warn], error: ['Last call failed', 'var(--critical)', ICON.warn],
  };
  const [l, c, ic] = map[a.state] || [a.state, 'var(--faint)', ''];
  return `<span class="state" style="--sc:${c}"><span style="color:${c};display:flex">${ic}</span>${l}</span>`;
}

function paintApis() {
  const el = document.getElementById('s-apis');
  if (!el || !M.settings) return;
  const icon = (a) => a.api === 'tvmaze' ? '<span class="ico" aria-hidden="true">TVm</span>' : `<span class="ico"><img src="/icons/${a.api}.svg" alt="" style="width:24px;height:24px"></span>`;
  el.innerHTML = `<h2 class="disp">Connected APIs</h2>
    <p>Keys live in <span class="mono">config/keys.env</span> on this Mac and are never shown or sent to the browser. Turning an API off pauses every call to it.</p>
    <div class="cards3">${M.settings.apis.map((a) => `<article class="api">
      <div class="h">${icon(a)}<span class="nm disp">${esc(a.name)}</span>
        <button type="button" class="switch" role="switch" aria-checked="${a.enabled}" data-act="api-toggle" data-api="${a.api}" aria-label="${a.enabled ? 'Turn off' : 'Turn on'} ${esc(a.name)}"></button></div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">${stateBadge(a)}
        <span class="state" style="--sc:var(--faint)">${a.key_state === 'none-needed' ? 'No key needed' : a.key_state === 'present' ? `Key saved (${esc(a.key_name)})` : `Add ${esc(a.key_name)} to keys.env`}</span></div>
      <p class="note">${esc(a.role)}</p>
      <div class="stats">
        <div><b class="mono">${fmtNum(a.calls_24h)}</b><span>calls, 24 h</span></div>
        <div><b class="mono">${pct(a.ok_24h, a.calls_24h)}</b><span>success</span></div>
        <div><b class="mono">${a.avg_ms_24h != null ? a.avg_ms_24h + ' ms' : '–'}</b><span>avg time</span></div>
      </div>
      <div class="btns" style="justify-content:space-between">
        <span class="note">Last call: ${a.last_call ? `${fmtWhen(a.last_call.ts)} · ${a.last_call.status || 'no answer'}` : 'never'}</span>
        <button class="btn sm" type="button" data-act="api-test" data-api="${a.api}" ${a.enabled ? '' : 'disabled'}>Test connection</button></div>
    </article>`).join('')}</div>`;
}

function paintSync() {
  const el = document.getElementById('s-sync');
  if (!el || !M.settings) return;
  const e = M.settings.enrich, d = M.settings.db;
  const pct = e.total ? Math.round(100 * e.done / e.total) : 0;
  el.innerHTML = `<h2 class="disp">Sync</h2>
    <p>New titles are matched automatically. Air dates refresh every 12 hours, Trakt ratings weekly. Your own values are never overwritten.</p>
    <div class="panelbox">
      <div class="btns" style="justify-content:space-between">
        <span>${e.running ? `<b>${esc(e.phase)}</b>${e.current ? ` · <span class="muted">${esc(e.current)}</span>` : ''}` : `<b>Idle</b> <span class="muted">· last finished ${fmtWhen(e.finished_at)}</span>`}</span>
        <span class="mono muted">${e.running && e.total ? `${e.done} / ${e.total}` : ''}</span></div>
      ${e.running ? `<div class="progress" role="progressbar" aria-valuenow="${pct}" aria-valuemin="0" aria-valuemax="100"><div style="width:${pct}%"></div></div>` : ''}
      ${e.last_error ? `<p class="note">Last problem: ${esc(e.last_error)}</p>` : ''}
      <div class="kpis">
        <div class="kpi"><b class="mono">${fmtNum(d.matched)}<span style="font-size:14px;color:var(--muted)"> / ${fmtNum(d.titles)}</span></b><span>titles matched on TMDB</span></div>
        <div class="kpi"><b class="mono">${fmtNum(d.posters)}</b><span>cover art stored</span></div>
        <div class="kpi"><b class="mono">${fmtBytes(d.image_bytes)}</b><span>images in the database</span></div>
        <div class="kpi"><b class="mono">${fmtBytes(d.bytes)}</b><span>database file</span></div>
      </div>
      <div class="btns">
        <button class="btn" type="button" data-act="sync" data-what="new">Fetch new and missing</button>
        <button class="btn" type="button" data-act="sync" data-what="airing">Refresh air dates now</button>
        <button class="btn" type="button" data-act="sync" data-what="all">${ICON.refresh} Refresh everything</button>
      </div>
    </div>`;
}

// ------------------------------------------------------------ API monitor

function bucketList(win, fmtLen) {
  // Same UTC bucket keys the server makes with strftime.
  const out = [], now = new Date();
  const n = win === '1h' ? 60 : win === '24h' ? 24 : 7;
  for (let i = n - 1; i >= 0; i--) {
    const d = new Date(now);
    if (win === '1h') d.setUTCMinutes(d.getUTCMinutes() - i);
    else if (win === '24h') d.setUTCHours(d.getUTCHours() - i);
    else d.setUTCDate(d.getUTCDate() - i);
    out.push(d.toISOString().slice(0, fmtLen));
  }
  return out;
}
function bucketLabel(win, key) {
  const d = new Date(win === '7d' ? key + 'T12:00:00Z' : win === '24h' ? key + ':00:00Z' : key + ':00Z');
  if (win === '7d') return d.toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric' });
  return d.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' });
}
function niceMax(v) {
  if (v <= 4) return 4;
  const p = Math.pow(10, Math.floor(Math.log10(v))), f = v / p;
  return (f <= 2 ? 2 : f <= 5 ? 5 : 10) * p;
}

function timeChart(d) {
  const fmtLen = d.window === '1h' ? 16 : d.window === '24h' ? 13 : 10;
  const keys = bucketList(d.window, fmtLen);
  const val = {}; keys.forEach((k) => { val[k] = { tmdb: 0, tvmaze: 0, trakt: 0, errors: 0 }; });
  d.series.forEach((r) => { if (val[r.bucket]) { val[r.bucket][r.api] = r.n; val[r.bucket].errors += r.errors; } });
  const totals = keys.map((k) => APIS.reduce((s, a) => s + val[k][a], 0));
  const max = niceMax(Math.max(1, ...totals));
  const W = 800, H = 230, L = 40, R = 8, T = 10, B = 26;
  const iw = W - L - R, ih = H - T - B, bw = iw / keys.length;
  const barW = Math.max(3, Math.min(28, bw * 0.62));
  const y = (v) => T + ih - (v / max) * ih;
  const ticks = [0, max / 4, max / 2, (3 * max) / 4, max];
  const every = Math.ceil(keys.length / 8);
  let cols = '';
  keys.forEach((k, i) => {
    const x = L + i * bw + (bw - barW) / 2;
    let base = T + ih;
    const present = APIS.filter((a) => val[k][a] > 0);
    const segs = present.map((a, j) => {
      const h = (val[k][a] / max) * ih;
      const top = base - h;
      const gap = j > 0 ? 2 : 0;   // 2px surface gap between stacked fills
      const hh = Math.max(1, h - gap);
      const yy = top;
      base = top;
      const isTop = j === present.length - 1, r = Math.min(4, barW / 2, hh);
      const path = isTop
        ? `M${x},${yy + hh} V${yy + r} Q${x},${yy} ${x + r},${yy} H${x + barW - r} Q${x + barW},${yy} ${x + barW},${yy + r} V${yy + hh} Z`
        : `M${x},${yy + hh} V${yy} H${x + barW} V${yy + hh} Z`;
      return `<path d="${path}" fill="${API_VAR[a]}"></path>`;
    }).join('');
    const tip = `<b>${esc(bucketLabel(d.window, k))}</b>` + APIS.map((a) => `<div class="r"><span><i style="--c:${API_VAR[a]}"></i>${API_NAME[a]}</span><span class="mono">${val[k][a]}</span></div>`).join('')
      + `<div class="r"><span>Errors</span><span class="mono">${val[k].errors}</span></div>`;
    cols += `<g class="col"><rect class="hl" x="${L + i * bw}" y="${T}" width="${bw}" height="${ih}" fill="var(--track)" opacity="0"></rect>${segs}
      <rect class="hit" x="${L + i * bw}" y="${T}" width="${bw}" height="${ih}" data-tip="${esc(tip)}"></rect></g>`;
  });
  const sum = (a) => keys.reduce((s, k) => s + val[k][a], 0);
  return `<div class="legend">${APIS.map((a) => `<span><i style="--c:${API_VAR[a]}"></i>${API_NAME[a]} <b class="mono" style="color:var(--fg)">${fmtNum(sum(a))}</b></span>`).join('')}</div>
    <div class="chart"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="API calls per ${d.window === '1h' ? 'minute' : d.window === '24h' ? 'hour' : 'day'}, stacked by API">
      <g class="grid">${ticks.map((t) => `<line x1="${L}" x2="${W - R}" y1="${y(t)}" y2="${y(t)}"></line>`).join('')}</g>
      ${ticks.map((t) => `<text class="axis" x="${L - 8}" y="${y(t) + 3}" text-anchor="end">${fmtNum(Math.round(t))}</text>`).join('')}
      ${keys.map((k, i) => i % every === 0 ? `<text class="axis" x="${L + i * bw + bw / 2}" y="${H - 6}" text-anchor="middle">${esc(bucketLabel(d.window, k))}</text>` : '').join('')}
      ${cols}
    </svg></div>`;
}

function statusChart(d) {
  const rows = APIS.map((a) => {
    const parts = STATUS.map((s) => ({ ...s, n: (d.statuses.find((x) => x.api === a && x.cls === s.cls) || {}).n || 0 })).filter((s) => s.n);
    const total = parts.reduce((s, p) => s + p.n, 0);
    return { a, parts, total };
  });
  const used = STATUS.filter((s) => d.statuses.some((x) => x.cls === s.cls));
  return `<div class="legend">${used.map((s) => `<span><span style="color:${s.c};display:flex">${s.icon}</span>${esc(s.label)}</span>`).join('')}</div>
    <div class="hbars">${rows.map(({ a, parts, total }) => `<div class="hbar"><span class="apidot"><i style="--c:${API_VAR[a]}"></i>${API_NAME[a]}</span>
      <div class="stack" role="img" aria-label="${API_NAME[a]}: ${parts.map((p) => `${p.n} ${p.label}`).join(', ') || 'no calls'}">
        ${parts.map((p) => `<div style="--c:${p.c};width:${(100 * p.n / total).toFixed(2)}%" data-tip="${esc(`<b>${API_NAME[a]}</b><div class="r"><span>${p.label}</span><span class="mono">${p.n} (${Math.round(100 * p.n / total)}%)</span></div>`)}"></div>`).join('')}</div>
      <span class="mono" style="text-align:right">${pct((parts.find((p) => p.cls === '2xx') || { n: 0 }).n + (parts.find((p) => p.cls === '3xx') || { n: 0 }).n, total)}</span></div>`).join('')}</div>
    <p class="note">Right column: share of successful calls.</p>`;
}

function latencyChart(d) {
  const rows = APIS.map((a) => ({ a, ...(d.per_api[a] || {}) })).filter((r) => r.p50 != null);
  if (!rows.length) return '<p class="note">No calls in this window.</p>';
  const max = niceMax(Math.max(...rows.map((r) => r.p95 || r.p50)));
  const W = 560, L = 64, R = 14, rowH = 46, H = rows.length * rowH + 28;
  const x = (v) => L + (v / max) * (W - L - R);
  const ticks = [0, max / 4, max / 2, (3 * max) / 4, max];
  return `<div class="chart"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Response time per API, median to 95th percentile">
    <g class="grid">${ticks.map((t) => `<line x1="${x(t)}" x2="${x(t)}" y1="4" y2="${H - 24}"></line>`).join('')}</g>
    ${ticks.map((t) => `<text class="axis" x="${x(t)}" y="${H - 6}" text-anchor="middle">${Math.round(t)} ms</text>`).join('')}
    ${rows.map((r, i) => { const cy = 4 + i * rowH + rowH / 2; const tip = `<b>${API_NAME[r.a]}</b><div class="r"><span>Median</span><span class="mono">${r.p50} ms</span></div><div class="r"><span>95th percentile</span><span class="mono">${r.p95} ms</span></div><div class="r"><span>Average</span><span class="mono">${Math.round(r.avg_ms)} ms</span></div>`;
      return `<g><text x="${L - 12}" y="${cy + 4}" text-anchor="end" style="font-size:13px;fill:var(--fg)">${API_NAME[r.a]}</text>
        <line x1="${x(r.p50)}" x2="${x(r.p95)}" y1="${cy}" y2="${cy}" stroke="${API_VAR[r.a]}" stroke-width="2"></line>
        <circle cx="${x(r.p50)}" cy="${cy}" r="6" fill="${API_VAR[r.a]}" stroke="var(--surface)" stroke-width="2"></circle>
        <circle cx="${x(r.p95)}" cy="${cy}" r="5" fill="var(--surface)" stroke="${API_VAR[r.a]}" stroke-width="2"></circle>
        <text class="axis" x="${Math.min(x(r.p50), W - 110)}" y="${cy - 12}">${r.p50} → ${r.p95} ms</text>
        <rect class="hit" x="${L}" y="${cy - rowH / 2}" width="${W - L - R}" height="${rowH}" data-tip="${esc(tip)}"></rect></g>`; }).join('')}
  </svg></div><p class="note">Filled dot: median. Ring: 95th percentile (slowest 5% of calls are above it).</p>`;
}

function purposeChart(d) {
  const rows = d.purposes.slice(0, 10);
  if (!rows.length) return '<p class="note">No calls in this window.</p>';
  const max = Math.max(...rows.map((r) => r.n));
  return `<div class="hbars">${rows.map((r) => `<div class="hbar" style="grid-template-columns:minmax(0,170px) 1fr 54px">
    <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${esc(r.purpose)}"><span class="apidot"><i style="--c:${API_VAR[r.api]}"></i>${esc(r.purpose)}</span></span>
    <div class="stack" style="background:transparent"><div style="--c:${API_VAR[r.api]};width:${(100 * r.n / max).toFixed(1)}%;border-radius:0 4px 4px 0" data-tip="${esc(`<b>${API_NAME[r.api]}</b><div class="r"><span>${esc(r.purpose)}</span><span class="mono">${r.n}</span></div>`)}"></div></div>
    <span class="mono" style="text-align:right">${fmtNum(r.n)}</span></div>`).join('')}</div>`;
}

function stCell(s) {
  const cls = s == null ? 'network' : s === 429 ? '429' : s < 300 ? '2xx' : s < 400 ? '3xx' : s < 500 ? '4xx' : '5xx';
  const st = STATUS.find((x) => x.cls === cls);
  return `<span class="st" style="--sc:${st.c}"><span style="color:${st.c};display:flex">${st.icon}</span>${s == null ? 'no answer' : s}</span>`;
}

function paintMonitor() {
  const el = document.getElementById('s-monitor');
  if (!el || !M.data) return;
  const d = M.data;
  const all = Object.values(d.per_api);
  const calls = all.reduce((s, r) => s + r.n, 0), ok = all.reduce((s, r) => s + r.ok, 0);
  const bytes = all.reduce((s, r) => s + (r.bytes || 0), 0);
  const avg = calls ? Math.round(all.reduce((s, r) => s + (r.avg_ms || 0) * r.n, 0) / calls) : null;
  const recent = d.recent.filter((r) => !M.errorsOnly || r.status == null || r.status >= 400);
  const focused = document.activeElement && document.activeElement.closest && document.activeElement.closest('#s-monitor') ? document.activeElement.dataset.act : null;
  el.innerHTML = `<h2 class="disp">API monitor</h2>
    <p>Every call this app makes to TMDB, TVmaze and Trakt is logged here: when, what for, how long it took and what came back. ${fmtNum(d.total_logged)} calls logged in total.</p>
    <div class="frow">
      <div class="fgroup">
        <div class="segs sm" role="group" aria-label="Time range">${[['1h', 'Last hour'], ['24h', '24 hours'], ['7d', '7 days']].map(([k, l]) => `<button class="seg ${M.window === k ? 'on' : ''}" type="button" data-act="mon-window" data-k="${k}" aria-pressed="${M.window === k}">${l}</button>`).join('')}</div>
        <label><span class="sr">API</span><select class="sel ${M.api ? 'on' : ''}" data-act="mon-api"><option value="">All APIs</option>${APIS.map((a) => `<option value="${a}" ${M.api === a ? 'selected' : ''}>${API_NAME[a]}</option>`).join('')}</select></label>
      </div>
      <div class="fgroup">
        <button class="chip ${M.live ? 'on' : ''}" type="button" data-act="mon-live" aria-pressed="${M.live}"><span class="dot ${M.live ? '' : 'soon'}" aria-hidden="true" style="${M.live ? '' : 'animation:none'}"></span>Live</button>
        <button class="btn danger ${M.sureClear ? 'sure' : ''}" type="button" data-act="mon-clear">${ICON.trash} ${M.sureClear ? 'Click again to clear' : 'Clear log'}</button>
      </div>
    </div>
    <div class="kpis">
      <div class="kpi"><b class="mono">${fmtNum(calls)}</b><span>calls in range</span></div>
      <div class="kpi"><b class="mono">${pct(ok, calls)}</b><span>successful</span></div>
      <div class="kpi"><b class="mono">${fmtNum(calls - ok)}</b><span>failed or not found</span></div>
      <div class="kpi"><b class="mono">${avg != null ? avg + ' ms' : '–'}</b><span>average response</span></div>
      <div class="kpi"><b class="mono">${fmtBytes(bytes)}</b><span>downloaded</span></div>
    </div>
    <div class="charts">
      <div class="panelbox span2"><h3>Calls over time</h3><span class="sub">per ${M.window === '1h' ? 'minute' : M.window === '24h' ? 'hour' : 'day'}, stacked by API · hover a column for numbers</span>${timeChart(d)}</div>
      <div class="panelbox"><h3>Outcomes</h3><span class="sub">what each API answered</span>${statusChart(d)}</div>
      <div class="panelbox"><h3>Response time</h3><span class="sub">median to 95th percentile</span>${latencyChart(d)}</div>
      <div class="panelbox span2"><h3>What the calls were for</h3><span class="sub">top 10 purposes</span>${purposeChart(d)}</div>
    </div>
    <div class="panelbox">
      <div class="btns" style="justify-content:space-between"><h3>Recent calls</h3>
        <button class="chip ${M.errorsOnly ? 'on' : ''}" type="button" data-act="mon-errors" aria-pressed="${M.errorsOnly}" style="min-height:36px">Errors only</button></div>
      <div class="tbl-wrap" style="max-height:440px;overflow:auto"><table class="tbl">
        <thead><tr><th>Time</th><th>API</th><th>Purpose</th><th>Title</th><th>Status</th><th style="text-align:right">ms</th><th style="text-align:right">Size</th><th>Endpoint</th></tr></thead>
        <tbody>${recent.length ? recent.map((r) => `<tr class="${r.status == null || r.status >= 400 ? 'err' : ''}">
          <td class="mono">${fmtTime(r.ts)}</td><td><span class="apidot"><i style="--c:${API_VAR[r.api]}"></i>${API_NAME[r.api] || esc(r.api)}</span></td>
          <td>${esc(r.purpose || '')}</td><td>${esc(r.title || '')}</td><td>${stCell(r.status)}${r.error ? `<div class="note" style="font-size:11px;max-width:240px;overflow-wrap:anywhere">${esc(r.error.slice(0, 140))}</div>` : ''}</td>
          <td class="mono" style="text-align:right">${r.ms ?? ''}</td><td class="mono" style="text-align:right">${r.bytes != null ? fmtBytes(r.bytes) : ''}</td><td class="ep">${esc(r.endpoint)}</td></tr>`).join('')
          : `<tr><td colspan="8" class="muted" style="padding:20px;text-align:center">No calls ${M.errorsOnly ? 'failed ' : ''}in this range.</td></tr>`}</tbody>
      </table></div>
    </div>`;
  if (focused) { const again = el.querySelector(`[data-act="${focused}"]`); if (again) again.focus(); }
}

// ------------------------------------------------------------ library

function paintLibrary() {
  const el = document.getElementById('s-library');
  if (!el || !M.settings) return;
  const s = M.settings;
  const kinds = [['franchise', 'Franchises'], ['genre', 'Genres'], ['studio', 'Studios']];
  el.innerHTML = `<h2 class="disp">Library</h2>
    <p>Platforms are where a title premiered. Franchises, genres and studios are tags; a title can have any number of each.</p>
    <div class="charts">
      <div class="panelbox"><h3>Platforms</h3>
        <div class="list">${s.platforms.map((p) => `<div class="li">
          <span style="width:46px;display:flex;justify-content:center">${logo(p, 22, logoW(p, 14) === 14 ? 22 : 44)}</span>
          <input class="fld name" type="text" value="${esc(p.name)}" data-act="plat-name" data-slug="${esc(p.slug)}" aria-label="Name for ${esc(p.name)}">
          <input type="color" value="${esc(p.colour)}" data-act="plat-colour" data-slug="${esc(p.slug)}" aria-label="Colour for ${esc(p.name)}">
          <span class="cnt mono">${p.n}</span>
          <button class="iconbtn sm" type="button" data-act="plat-del" data-slug="${esc(p.slug)}" aria-label="Delete ${esc(p.name)}" ${p.n ? 'disabled title="Move its titles first"' : ''}>${ICON.trash}</button></div>`).join('')}</div>
        <form class="li" data-form="plat-add" style="border-style:dashed">
          <input class="fld name" type="text" name="name" placeholder="New platform, e.g. Peacock" aria-label="New platform name">
          <input type="color" name="colour" value="#9AA0B4" aria-label="New platform colour">
          <button class="btn sm" type="button" data-act="plat-add">${ICON.plus} Add</button>
        </form>
        <p class="note">The logo is fetched from Dashboard Icons by name when you add a platform.</p>
      </div>
      <div class="panelbox"><h3>Tags</h3>
        ${kinds.map(([k, l]) => `<h3 style="font-size:13px;color:var(--muted);font-weight:500;margin-top:6px">${l}</h3>
          <div class="list">${s.tags.filter((t) => t.kind === k).map((t) => `<div class="li">
            <input type="color" value="${esc(t.colour || '#8B8A96')}" data-act="tag-colour" data-id="${t.id}" aria-label="Colour for ${esc(t.name)}">
            <input class="fld name" type="text" value="${esc(t.name)}" data-act="tag-name" data-id="${t.id}" aria-label="Rename ${esc(t.name)}">
            <span class="cnt mono">${t.n}</span>
            <button class="iconbtn sm" type="button" data-act="tag-del" data-id="${t.id}" data-n="${t.n}" aria-label="Delete tag ${esc(t.name)}">${ICON.trash}</button></div>`).join('') || '<p class="note">None yet. Add them from a title.</p>'}</div>`).join('')}
      </div>
    </div>`;
}

function paintData() {
  const el = document.getElementById('s-data');
  if (!el || !M.settings) return;
  const b = M.settings.backups;
  const d = M.settings.db;
  el.innerHTML = `<h2 class="disp">Database</h2>
    <p>Everything the app knows lives in one file: <span class="mono" style="font-size:12.5px;overflow-wrap:anywhere">${esc(d.path)}</span> · ${fmtBytes(d.bytes)} · ${fmtNum(d.titles)} titles.</p>
    <div class="btns">
      <a class="btn pri" href="#/database" data-act="database">Open the database</a>
      <button class="btn" type="button" data-act="db-reveal">Show in Finder</button>
    </div>
    <h2 class="disp" style="margin-top:14px">Backup and export</h2>
    <p>Export saves every title, tag and setting as JSON (no images). Full backup copies the whole database, cover art included. A JSON backup is also made automatically each time the app starts (the last 10 are kept).</p>
    <div class="btns">
      <a class="btn pri" href="/api/export" download>${ICON.download} Export to JSON</a>
      <button class="btn" type="button" data-act="backup">${ICON.download} Full backup (with cover art)</button>
    </div>
    <div class="panelbox"><h3>Saved backups <span class="muted" style="font-weight:400">· in data/backups</span></h3>
      <div class="list">${b.length ? b.slice(0, 14).map((x) => `<div class="li"><span class="name mono" style="font-size:13px">${esc(x.name)}</span>
        <span class="cnt">${x.kind === 'full' ? 'Full' : 'JSON'}</span><span class="mono muted" style="font-size:12px">${fmtBytes(x.bytes)}</span>
        <a class="btn sm" href="/api/backups/${encodeURIComponent(x.name)}" download>Download</a></div>`).join('') : '<p class="note">No backups yet.</p>'}</div></div>`;
}

function paintCredits() {
  const el = document.getElementById('s-credits');
  if (!el) return;
  el.innerHTML = `<h2 class="disp">Credits</h2>
    <div class="panelbox" style="gap:10px;font-size:14px;line-height:1.5">
      <span><img src="/icons/tmdb.svg" alt="TMDB" style="height:14px;vertical-align:-2px"> This product uses the TMDB API but is not endorsed or certified by TMDB. Posters, backdrops and metadata © their owners via <a href="https://www.themoviedb.org" target="_blank" rel="noopener">themoviedb.org</a>.</span>
      <span>Streaming availability in India: JustWatch, through TMDB.</span>
      <span>Episode air dates: <a href="https://www.tvmaze.com" target="_blank" rel="noopener">TVmaze</a>, licensed CC BY-SA 4.0.</span>
      <span>Ratings and IDs: <a href="https://trakt.tv" target="_blank" rel="noopener">Trakt</a>.</span>
      <span>Platform logos: <a href="https://dashboardicons.com" target="_blank" rel="noopener">Dashboard Icons</a>, and <a href="https://selfh.st/icons" target="_blank" rel="noopener">selfh.st/icons</a> (Prime Video and HBO Max), licensed CC BY 4.0.</span>
      <span>Fonts: Bricolage Grotesque, Geist and Geist Mono (SIL Open Font License).</span>
    </div>`;
}

// ------------------------------------------------------------ tooltip

let tipEl = null;
function hideTip() { if (tipEl) tipEl.style.display = 'none'; }
document.addEventListener('mousemove', (ev) => {
  const t = ev.target.closest && ev.target.closest('[data-tip]');
  if (!t) { hideTip(); return; }
  if (!tipEl) { tipEl = document.createElement('div'); tipEl.className = 'tip'; tipEl.setAttribute('role', 'tooltip'); document.body.appendChild(tipEl); }
  tipEl.innerHTML = t.dataset.tip;
  tipEl.style.display = 'block';
  const r = tipEl.getBoundingClientRect();
  let x = ev.clientX + 14, y = ev.clientY + 14;
  if (x + r.width > innerWidth - 8) x = ev.clientX - r.width - 14;
  if (y + r.height > innerHeight - 8) y = ev.clientY - r.height - 14;
  tipEl.style.left = x + 'px'; tipEl.style.top = y + 'px';
});
document.addEventListener('mouseleave', hideTip);

// ------------------------------------------------------------ actions

async function reloadSettings() {
  try { M.settings = await api('GET', '/api/settings'); } catch (e) { toast(e.message, true); return; }
  paintApis(); paintSync(); paintLibrary(); paintData();
}
async function reloadMonitor() {
  try { M.data = await api('GET', monUrl()); } catch (e) { toast(e.message, true); return; }
  paintMonitor();
}

export const actions = {
  'profile-login': async (el) => {
    el.disabled = true;
    try { await api('POST', '/api/firebase/login', {}); toast('Finish signing in with Google in your browser.'); }
    catch (e) { toast(e.message, true); }
    el.disabled = false;
  },
  'profile-select': async (el) => {
    el.disabled = true;
    try { await api('POST', '/api/firebase/select', {uid: el.dataset.uid}); location.reload(); }
    catch (e) { toast(e.message, true); el.disabled = false; }
  },
  'profile-signout': async (el) => {
    el.disabled = true;
    try { await api('POST', '/api/firebase/signout', {uid: el.dataset.uid}); location.reload(); }
    catch (e) { toast(e.message, true); el.disabled = false; }
  },
  'profile-sync': async (el) => {
    el.disabled = true;
    try { await api('POST', '/api/firebase/sync', {}); toast('Sync requested.'); }
    catch (e) { toast(e.message, true); }
    el.disabled = false;
  },
  theme: async (el, ev, ctx) => {
    const t = el.dataset.k;
    applyTheme(t);
    paintTheme(); paintApis(); paintLibrary(); paintMonitor();
    try { await api('POST', '/api/settings', { theme: t }); } catch (e) { toast(e.message, true); }
    if (ctx) ctx.S.data.theme = t;
  },
  'api-toggle': async (el) => {
    const on = el.getAttribute('aria-checked') !== 'true';
    el.setAttribute('aria-checked', String(on));
    try { await api('POST', `/api/apis/${el.dataset.api}/enabled`, { enabled: on }); toast(`${API_NAME[el.dataset.api]} turned ${on ? 'on' : 'off'}`); }
    catch (e) { toast(e.message, true); }
    reloadSettings();
  },
  'api-test': async (el) => {
    el.disabled = true; el.textContent = 'Testing…';
    try {
      const r = await api('POST', `/api/apis/${el.dataset.api}/test`);
      toast(r.ok ? `${API_NAME[el.dataset.api]} answered in ${r.ms} ms` : `${API_NAME[el.dataset.api]}: ${r.error}`, !r.ok);
    } catch (e) { toast(e.message, true); }
    await reloadSettings(); reloadMonitor();
  },
  sync: async (el, ev, ctx) => {
    try {
      await api('POST', '/api/sync', { what: el.dataset.what });
      toast({ new: 'Fetching new and missing titles…', airing: 'Refreshing air dates…', all: 'Refreshing everything. This takes a few minutes.' }[el.dataset.what]);
      setTimeout(reloadSettings, 1200);
      if (ctx) ctx.pollSoon();
    } catch (e) { toast(e.message, true); }
  },
  'mon-window': (el) => { M.window = el.dataset.k; reloadMonitor(); },
  'mon-live': () => { M.live = !M.live; paintMonitor(); },
  'mon-errors': () => { M.errorsOnly = !M.errorsOnly; paintMonitor(); },
  'mon-clear': async () => {
    if (!M.sureClear) { M.sureClear = true; paintMonitor(); setTimeout(() => { M.sureClear = false; if (M.mounted) paintMonitor(); }, 4000); return; }
    M.sureClear = false;
    try { const r = await api('DELETE', '/api/monitor'); toast(`Cleared ${fmtNum(r.cleared)} logged calls`); } catch (e) { toast(e.message, true); }
    reloadMonitor(); reloadSettings();
  },
  backup: async (el) => {
    el.disabled = true; const label = el.innerHTML; el.textContent = 'Backing up…';
    try { const r = await api('POST', '/api/backup'); toast(`Saved ${r.name} (${fmtBytes(r.bytes)})`); } catch (e) { toast(e.message, true); }
    el.disabled = false; el.innerHTML = label;
    reloadSettings();
  },
  'plat-add': async (el, ev, ctx) => {
    const f = el.closest('form');
    const name = f.elements.name.value.trim();
    if (!name) { toast('Type a platform name first', true); return; }
    el.disabled = true;
    try {
      const r = await api('POST', '/api/platforms', { name, colour: f.elements.colour.value });
      toast(r.icon ? `${name} added with its logo` : `${name} added (no logo found on Dashboard Icons)`);
      if (ctx) await ctx.load({ calm: true });
    } catch (e) { toast(e.message, true); }
    reloadSettings();
  },
  'plat-del': async (el, ev, ctx) => {
    try { await api('DELETE', `/api/platforms/${el.dataset.slug}`); toast('Platform removed'); if (ctx) await ctx.load({ calm: true }); } catch (e) { toast(e.message, true); }
    reloadSettings();
  },
  'tag-del': async (el, ev, ctx) => {
    const n = +el.dataset.n;
    if (n && el.dataset.sure !== '1') { el.dataset.sure = '1'; el.classList.add('danger', 'sure'); toast(`Used by ${n} titles. Click again to remove the tag from them.`); return; }
    try { await api('DELETE', `/api/tags/${el.dataset.id}`); toast('Tag removed'); if (ctx) await ctx.load({ calm: true }); } catch (e) { toast(e.message, true); }
    reloadSettings();
  },
};

export const changes = {
  'mon-api': (el) => { M.api = el.value; reloadMonitor(); },
  'plat-name': async (el, ev, ctx) => { try { await api('PATCH', `/api/platforms/${el.dataset.slug}`, { name: el.value }); toast('Renamed'); if (ctx) await ctx.load({ calm: true }); } catch (e) { toast(e.message, true); } reloadSettings(); },
  'plat-colour': async (el, ev, ctx) => { try { await api('PATCH', `/api/platforms/${el.dataset.slug}`, { colour: el.value.toUpperCase() }); if (ctx) await ctx.load({ calm: true }); } catch (e) { toast(e.message, true); } reloadSettings(); },
  'tag-name': async (el, ev, ctx) => { try { await api('PATCH', `/api/tags/${el.dataset.id}`, { name: el.value }); toast('Renamed'); if (ctx) await ctx.load({ calm: true }); } catch (e) { toast(e.message, true); } reloadSettings(); },
  'tag-colour': async (el, ev, ctx) => { try { await api('PATCH', `/api/tags/${el.dataset.id}`, { colour: el.value.toUpperCase() }); if (ctx) await ctx.load({ calm: true }); } catch (e) { toast(e.message, true); } reloadSettings(); },
};
