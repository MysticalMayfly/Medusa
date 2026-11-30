// Horror hub: the yearly India streaming lists, side by side years, franchise universes and every horror title.
// The look (four "worlds") comes from Desktop/Horror.html; ticks here are the app's own Watched flag.
import { esc, api, toast, theme, applyTheme, reduceMotion } from './util.js';
import * as stream from './horror-stream.js';
import { SPRITES, ART, EDGES } from './horror-art.js';

const WORLDS = [['medusa', 'Standard', 'i-tape'], ['grind', 'Grindhouse', 'i-drip'], ['gothic', 'Gothic', 'i-bat'], ['vhs', 'VHS', 'i-tape'], ['bmovie', 'Drive-in', 'i-ufo']];
// Light-mode stand-ins for the service colours (same as Horror.html).
const LIGHT = { NF: '#c6281c', JH: '#c2186f', PV: '#0e7680', SL: '#7d6000', AP: '#3b3a45', Z5: '#5a44c9', LP: '#4a720a',
  MU: '#1f7a5c', PX: '#1f5fc2', FT: '#7340c8', BS: '#755d2e' };
// Horror franchise pages in Notion that have no films listed yet still get a tile.
const EMPTY_HORROR = ['It', 'Saw', 'The Purge', 'Happy Death Day'];
const PAGE = 80;

const ls = (k, v) => { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (e) { return null; } };
const H = {
  ctx: null, sub: null, world: ls('hh-look') || 'medusa',
  status: 'all', avail: 'any', svc: '', scale: 'noindie', fav: false, sort: 'list', q: '',
  cstatus: 'todo', cavail: 'ready',
  astatus: 'todo', aavail: 'any', akind: 'all', asort: 'year', alim: PAGE,
  fr: null, timer: null,
};
if (!WORLDS.some(([k]) => k === H.world)) H.world = 'medusa';

// ------------------------------------------------------------ data

const D = () => H.ctx.S.data;
const byId = () => { const m = new Map(); for (const t of D().titles) m.set(t.id, t); return m; };
const svcs = () => D().services || [];
const svc = (code) => svcs().find((s) => s.code === code);
const years = () => (D().lists || []).filter((l) => l.kind === 'year' && l.genre === 'Horror').map((l) => l.year).sort();
const listFor = (y) => (D().lists || []).find((l) => l.kind === 'year' && l.genre === 'Horror' && l.year === +y);
const yearNow = () => +(D().today || '').slice(0, 4) || new Date().getFullYear();
const firstYear = (t) => parseInt(t.years, 10) || null;
const isHorror = (t) => t.tags.genre.includes('Horror');
// Horror.html's checked data first; otherwise TMDB's India providers.
const subsOf = (t) => (t.india && t.india.status === 'streaming' ? t.india.subs || [] : (t.ott || []));
const ready = (t) => subsOf(t).length > 0;

function entries(y) {
  const l = listFor(y);
  if (!l) return [];
  const m = byId();
  return D().list_items.filter((r) => r[0] === l.id).map(([, id, pos, status, note]) => ({ t: m.get(id), pos, status, note }))
    .filter((e) => e.t && e.t.avail);   // nowhere to watch → the More page
}

function tint(code) {
  const s = svc(code);
  return s ? `data-pc="${esc(code)}" style="--cd:${esc(s.colour)};--cl:${esc(LIGHT[code] || s.colour)}"` : '';
}
const fill = (s, stat) => ext(String(s).replace(/\{(\w+)\}/g, (m, k) => (stat && stat[k] != null ? stat[k] : m)));
// Notes from Horror.html carry their own links; open those outside the app.
const ext = (h) => String(h).replace(/<a /g, '<a target="_blank" rel="noopener" ');

// ------------------------------------------------------------ shared bits

const ico = (id) => `<svg class="h-ico" aria-hidden="true"><use href="#hh-${id}"/></svg>`;
const rtBadge = (t) => (t.rt_score != null ? `<span class="h-rt" title="Rotten Tomatoes Tomatometer">${t.rt_score}%</span>` : '');
const favBtn = (t) => `<button type="button" class="h-fav ${t.interested ? 'on' : ''}" data-act="hh-fav" data-id="${t.id}" aria-pressed="${!!t.interested}" title="${t.interested ? 'Interested (click to clear)' : 'Mark as interested'}"><span aria-hidden="true">${t.interested ? '♥' : '♡'}</span><span class="h-sr">Interested</span></button>`;
const frLabel = (t) => t.tags.franchise.filter((f) => f).map((f) => `<span class="h-frl">${esc(f)}</span>`).join('');

function chipsHtml(t) {
  const s = subsOf(t);
  if (!t.india && !s.length) return '<span class="h-none">No India data yet</span>';
  if (t.india && t.india.status === 'not_yet' && !s.length) return '<span class="h-none">Not streaming in India yet</span>';
  if (!s.length) return '<span class="h-none">Not streaming</span>';
  return s.map((k) => `<span class="h-pchip" ${tint(k)}>${esc((svc(k) || { name: k }).name)}</span>`).join('');
}
const rentHtml = (t) => ((t.india && t.india.rent) || []).map((r) => `<span class="h-price">${esc(r)}</span>`).join('');

/** One film row. The checkbox marks it seen; anywhere else on the row opens its details. */
function rowHtml(t, { year = false, compact = false, note = null, soon = false } = {}) {
  const n = note != null ? note : (t.india && t.india.note) || '';
  const chk = t.india && t.india.checked;
  const yr = firstYear(t);
  const cls = ['h-tape', t.watched ? 'h-seen' : '', compact ? 'h-compact' : '', soon ? 'h-soon' : ''].join(' ');
  return `<li class="${cls}" id="hh-r-${t.id}" ${soon ? '' : `data-act="hh-seen" data-id="${t.id}"`}>
    ${soon ? `<span class="h-when">${yr || 'TBA'}</span>` : `<input type="checkbox" class="h-box" ${t.watched ? 'checked' : ''} aria-label="Seen: ${esc(t.title)}">`}
    <div class="h-cell">
      <div class="h-t"><span class="h-name">${esc(t.title)}</span>${year && yr && !soon ? `<span class="h-yr-s">${yr}</span>` : ''}<span class="h-stamp" aria-hidden="true"></span>${rtBadge(t)}</div>
      ${compact ? '' : `<div class="h-note">${chk ? `<span class="h-ok">${esc(chk)} </span>` : ''}${esc(n)}</div>`}
      <div class="h-meta">${frLabel(t)}${t.type === 'show' ? '<span class="h-frl">Series</span>' : ''}${soon ? '' : favBtn(t)}<button type="button" class="h-more" data-act="open" data-id="${t.id}">Details</button></div>
    </div>
    <div class="h-cell"><div class="h-colhead">Streaming on</div><div class="h-chips">${chipsHtml(t)}</div></div>
    ${compact ? '' : `<div class="h-cell">${rentHtml(t) ? `<div class="h-colhead">Rent or buy</div><div class="h-chips">${rentHtml(t)}</div>` : ''}</div>`}
  </li>`;
}

function topbarHtml() {
  const ys = years();
  const nav = (sub, label) => `<button type="button" class="h-yr" data-act="hh-nav" data-sub="${sub}" aria-current="${H.sub === sub}">${label}</button>`;
  return `<nav class="h-topbar" aria-label="Horror hub">
    <div class="h-wrap">
      <div class="h-years" role="group" aria-label="Sections">
        ${ys.map((y) => nav(String(y), y)).join('')}
        <span class="h-sep" aria-hidden="true"></span>
        ${ys.length > 1 ? nav('compare', 'Side by side') : ''}
        ${nav('franchises', 'Franchises')}
        ${nav('all', 'All horror')}
      </div>
      <div class="h-tools">
        ${(() => { const i = WORLDS.findIndex(([k]) => k === H.world); const [, label, ic] = WORLDS[i]; const nx = WORLDS[(i + 1) % WORLDS.length];
          return `<button type="button" class="h-look" data-act="hh-world" data-w="${nx[0]}" title="Change the look (next: ${nx[1]})" aria-label="Look: ${label}. Switch to ${nx[1]}">${ico(ic)}<span>${label}</span></button>`; })()}
        <button type="button" class="h-mode" data-act="hh-mode" aria-label="${theme() === 'dark' ? 'Switch to light' : 'Switch to dark'}" title="${theme() === 'dark' ? 'Light' : 'Dark'}">${ico(theme() === 'dark' ? 'i-sun' : 'i-moon')}</button>
      </div>
    </div>
  </nav>`;
}

function heroHtml(big, title, blurb, tally) {
  return `<header class="h-hero">
    <div class="h-stage">
      ${ART.grind}${ART.gothic}${ART.vhs}${ART.bmovie}
      <div class="h-tracking" id="hh-tracking"></div>
      <div class="h-wrap h-hero-in">
        <h1><span class="h-y ${/^\d{4}$/.test(String(big)) ? '' : 'h-word'}">${big}</span><span class="h-t">${title}</span></h1>
        <p>${blurb}</p>
        <div class="h-tally" aria-live="polite">${tally}</div>
      </div>
    </div>
    ${EDGES.drips}${EDGES.fence}${EDGES.bars}
  </header>`;
}
const tallyHtml = (n, of, label, extra = '') => `<span class="h-big" data-tally>${n}</span><span class="h-of">/ <span class="h-num">${of}</span> ${label}</span>${extra ? `<span class="h-save">${extra}</span>` : ''}`;

// ------------------------------------------------------------ year view

function yearFilter(e) {
  const t = e.t;
  const q = H.q.trim().toLowerCase();
  if (q && !t.title.toLowerCase().includes(q)) return false;
  if (H.status === 'seen' && !t.watched) return false;
  if (H.status === 'todo' && t.watched) return false;
  if (H.avail === 'ready' && !ready(t)) return false;
  if (H.avail === 'rent' && subsOf(t).length) return false;
  if (H.svc && !subsOf(t).includes(H.svc)) return false;
  const sc = t.india && t.india.scale;
  if (H.scale === 'noindie' ? sc === 'indie' : H.scale && sc !== H.scale) return false;
  if (H.fav && !t.interested) return false;
  return true;
}
const sorters = {
  list: (a, b) => a.pos - b.pos,
  rt: (a, b) => (b.t.score ?? -1) - (a.t.score ?? -1) || a.pos - b.pos,
  az: (a, b) => a.t.title.localeCompare(b.t.title),
};

function yearHtml(y) {
  const L = listFor(y), M = L.meta || {};
  const all = entries(y);
  const films = all.filter((e) => e.status === 'streaming');
  const notYet = all.filter((e) => e.status === 'not_yet');
  const seen = films.filter((e) => e.t.watched).length;
  const todo = films.filter((e) => !e.t.watched).length;
  const order = (M.order || []).concat(svcs().map((s) => s.code).filter((c) => !(M.order || []).includes(c)))
    .filter((c) => films.some((e) => subsOf(e.t).includes(c)));
  const stat = M.stat || {};

  const shelves = order.map((code) => {
    const s = svc(code) || { name: code };
    const on = films.filter((e) => subsOf(e.t).includes(code));
    const lit = on.filter((e) => e.t.watched).length;
    return `<div class="h-shelf" ${tint(code)}>
      <div class="h-shelf-label"><div class="h-pname"><span class="h-swatch"></span>${esc(s.name)}</div>
        ${s.free ? '<div class="h-svcnote">Free with ads</div>' : ''}</div>
      <div class="h-spines">${on.map((e) => `<button type="button" class="h-spine ${e.t.watched ? 'h-lit' : ''}" data-act="hh-jump" data-id="${e.t.id}" data-tip="${esc(e.t.title)}" aria-label="${esc(e.t.title)} on ${esc(s.name)}"></button>`).join('')}</div>
      <div class="h-count">${on.length}<small>${lit ? `${lit} seen` : ''}</small></div>
    </div>`;
  }).join('');

  return `${heroHtml(y, 'Horror, streaming in India',
    `Hollywood and international films only. Where each one streams, what it costs to rent, and which you’ve already seen. Streaming info from ${esc(M.snapshot || 'Horror.html')}.`,
    tallyHtml(seen, films.length, 'seen', todo ? `${todo} streaming you haven’t seen yet` : 'Everything streaming is seen'))}
  <main class="h-main" id="hh-main">
    <section id="hh-shelves-sec"><div class="h-wrap">
      <div class="h-sec-head"><h2>Platforms</h2><span class="h-lede">Each spine is a film on that platform. Lit spines are ones you’ve seen. Click a spine to jump to it.</span></div>
      <div>${shelves}</div>
    </div></section>
    <section><div class="h-wrap h-notes">
      <div><h3>Where the studios landed</h3><ul>${(M.studios || []).map((h) => `<li>${fill(h, stat)}</li>`).join('')}</ul></div>
    </div></section>
    <section id="hh-films"><div class="h-wrap">
      <div class="h-sec-head"><h2>Every film</h2><span class="h-lede">Click anywhere on a row to mark it seen. ♡ marks what you’re interested in.</span></div>
      ${controlsHtml(y)}
      <div class="h-thead" aria-hidden="true"><span>Seen</span><span>Film</span><span>Streaming on</span><span>Rent or buy</span></div>
      <ol class="h-tapes" id="hh-rows"></ol>
      <div class="h-empty" id="hh-empty">No films match these filters.<button type="button" data-act="hh-clear">Clear filters</button></div>
    </div></section>
    <section><div class="h-wrap">
      <div class="h-sec-head"><h2>Not streaming in India yet</h2><span class="h-lede">${esc(M.notYetNote || '')}</span></div>
      <ul class="h-cols">${notYet.map((e) => `<li class="${e.t.watched ? 'h-nyseen' : ''}">${esc(e.t.title)}${e.note ? ` <span class="h-faint">(${esc(e.note)})</span>` : ''}${e.t.watched ? ' <span class="h-tick">✓ seen</span>' : ''}</li>`).join('')}</ul>
    </div></section>
  </main>
  <footer class="h-foot"><div class="h-wrap">
    ${(M.method || []).map((h) => `<div>${ext(h)}</div>`).join('')}
    <div><b>Your ticks.</b> These are the app’s own Watched ticks, the same ones you see everywhere else in Medusa.</div>
    ${M.sources ? `<div>Sources: ${ext(M.sources)}</div>` : ''}
  </div></footer>`;
}

function controlsHtml(y) {
  const L = listFor(y), order = (L.meta && L.meta.order) || [];
  const seg = (k, v, label) => `<button type="button" data-act="hh-f" data-k="${k}" data-v="${v}" aria-pressed="${H[k] === v}">${label}</button>`;
  const chip = (k, v, label, extra = '') => `<button type="button" class="h-chip" data-act="hh-f" data-k="${k}" data-v="${v}" aria-pressed="${H[k] === v}" ${extra}>${label}</button>`;
  return `<div class="h-controls">
    <div class="h-row">
      <div class="h-seg" role="group" aria-label="Seen">${seg('status', 'all', 'All films')}${seg('status', 'todo', 'Not seen')}${seg('status', 'seen', 'Seen')}</div>
      <div class="h-seg" role="group" aria-label="Availability">${seg('avail', 'any', 'Anywhere')}${seg('avail', 'ready', 'Streaming')}${seg('avail', 'rent', 'Rent only')}</div>
    </div>
    <div class="h-row" role="group" aria-label="Platform">
      ${chip('svc', '', 'Any platform')}
      ${order.map((c) => chip('svc', c, `<span class="h-swatch"></span>${esc((svc(c) || { name: c }).name)}`, tint(c))).join('')}
    </div>
    <div class="h-row">
      ${chip('scale', 'noindie', 'Hide micro-indies')}${chip('scale', '', 'Everything')}${chip('scale', 'big', 'Big studio only')}${chip('scale', 'indie', 'Indies only')}
      <button type="button" class="h-chip" data-act="hh-f" data-k="fav" data-v="toggle" aria-pressed="${H.fav}">♥ Interested</button>
      <label class="h-sortl"><span class="h-sr">Sort</span><select class="h-select" data-hh-sort="sort">
        ${[['list', 'Horror.html order'], ['rt', 'Tomatometer'], ['az', 'Title A–Z']].map(([k, l]) => `<option value="${k}" ${H.sort === k ? 'selected' : ''}>${l}</option>`).join('')}
      </select></label>
    </div>
    <div class="h-row">
      <label class="h-search">${ico('i-search')}<span class="h-sr">Search</span><input type="search" data-hh-q placeholder="Search a title" value="${esc(H.q)}" autocomplete="off"></label>
      <span class="h-count-line h-num" id="hh-count"></span>
    </div>
  </div>`;
}

function paintYearRows() {
  const y = +H.sub;
  const films = entries(y).filter((e) => e.status === 'streaming');
  const shown = films.filter(yearFilter).sort(sorters[H.sort] || sorters.list);
  let indie = false;
  const html = shown.map((e) => {
    let pre = '';
    if (H.sort === 'list' && e.t.india && e.t.india.scale === 'indie' && !indie) {
      indie = true;
      pre = '<li class="h-divider"><span>Indie shelf</span>Micro-budget films, mostly free on Plex or FOUND TV, or on Bloodstream</li>';
    }
    return pre + rowHtml(e.t, { note: e.t.india && e.t.india.note });
  }).join('');
  const rows = document.getElementById('hh-rows');
  if (!rows) return;
  rows.innerHTML = html;
  document.getElementById('hh-empty').classList.toggle('h-on', !shown.length);
  document.getElementById('hh-count').textContent = `${shown.length} of ${films.length} shown`;
}

// ------------------------------------------------------------ side by side

function compareHtml() {
  const ys = years().slice(-2);
  const seg = (k, v, label) => `<button type="button" data-act="hh-f" data-k="${k}" data-v="${v}" aria-pressed="${H[k] === v}">${label}</button>`;
  const cols = ys.map((y) => {
    const films = entries(y).filter((e) => e.status === 'streaming');
    const seen = films.filter((e) => e.t.watched).length;
    const todo = films.filter((e) => !e.t.watched).length;
    const shown = films.filter((e) => (H.cstatus === 'all' || (H.cstatus === 'todo' ? !e.t.watched : e.t.watched))
      && (H.cavail === 'any' || ready(e.t)))
      .sort((a, b) => (b.t.interested - a.t.interested) || ((b.t.score ?? -1) - (a.t.score ?? -1)) || a.pos - b.pos);
    const f = films.length ? seen / films.length : 0;
    return `<div class="h-ccol">
      <div class="h-chead">
        <button type="button" class="h-cyear" data-act="hh-nav" data-sub="${y}" title="Open ${y}">${y}</button>
        <div class="h-cstat"><b class="h-num">${seen}</b> / ${films.length} seen<br><span class="h-faint">${todo} streaming to go</span></div>
      </div>
      <div class="h-cbar"><i style="transform:scaleX(${f.toFixed(3)})"></i></div>
      <ol class="h-tapes">${shown.map((e) => rowHtml(e.t, { compact: true })).join('') || '<li class="h-divider"><span>Nothing here</span>No films match.</li>'}</ol>
    </div>`;
  }).join('');
  const tot = ys.reduce((a, y) => { const f = entries(y).filter((e) => e.status === 'streaming'); a.n += f.length; a.s += f.filter((e) => e.t.watched).length; return a; }, { n: 0, s: 0 });
  return `${heroHtml(ys.join(' · '), 'Side by side', 'Both years at once. Interested films come first, then the best reviewed. Tick as you go.', tallyHtml(tot.s, tot.n, 'seen across both'))}
  <main class="h-main"><section><div class="h-wrap">
    <div class="h-controls"><div class="h-row">
      <div class="h-seg" role="group" aria-label="Seen">${seg('cstatus', 'todo', 'Not seen')}${seg('cstatus', 'seen', 'Seen')}${seg('cstatus', 'all', 'All')}</div>
      <div class="h-seg" role="group" aria-label="Availability">${seg('cavail', 'ready', 'Streaming')}${seg('cavail', 'any', 'Anywhere')}</div>
    </div></div>
    <div class="h-compare">${cols}</div>
  </div></section></main>`;
}

// ------------------------------------------------------------ franchises

function universes() {
  const now = yearNow();
  const names = new Set(EMPTY_HORROR);
  // A universe counts as horror when most of its films are horror (Constantine alone doesn't make DCU one).
  const n = {}, h = {};
  for (const t of D().titles) for (const f of t.tags.franchise) { n[f] = (n[f] || 0) + 1; if (isHorror(t)) h[f] = (h[f] || 0) + 1; }
  for (const f of Object.keys(h)) if (h[f] / n[f] >= 0.5) names.add(f);
  return [...names].filter((n) => D().tags.some((g) => g.kind === 'franchise' && g.name === n)).map((name) => {
    const films = D().titles.filter((t) => t.tags.franchise.includes(name))
      .sort((a, b) => (firstYear(a) || 9999) - (firstYear(b) || 9999) || a.title.localeCompare(b.title));
    const out = films.filter((t) => !firstYear(t) || firstYear(t) <= now);
    const seen = out.filter((t) => t.watched).length;
    const next = out.find((t) => !t.watched) || null;
    const soon = films.filter((t) => firstYear(t) > now);
    return { name, films, out, seen, next, soon, frac: out.length ? seen / out.length : 0 };
  }).sort((a, b) => {
    const rank = (u) => (!u.films.length ? 4 : u.seen && u.seen < u.out.length ? 0 : !u.seen ? 1 : u.soon.length ? 2 : 3);
    return rank(a) - rank(b) || b.frac - a.frac || a.name.localeCompare(b.name);
  });
}

function franchisesHtml() {
  const U = universes();
  const done = U.filter((u) => u.out.length && u.seen === u.out.length).length;
  const tot = U.reduce((a, u) => ({ n: a.n + u.out.length, s: a.s + u.seen }), { n: 0, s: 0 });
  const tile = (u) => `<button type="button" class="h-uni ${H.fr === u.name ? 'h-open' : ''} ${u.out.length && u.seen === u.out.length ? 'h-done' : ''}" data-act="hh-fr" data-name="${esc(u.name)}" aria-expanded="${H.fr === u.name}">
      <span class="h-uname">${esc(u.name)}</span>
      ${u.films.length ? `<span class="h-ubar"><i style="transform:scaleX(${u.frac.toFixed(3)})"></i></span>
      <span class="h-ustat"><b class="h-num">${u.seen}</b> / ${u.out.length} seen${u.soon.length ? ` · ${u.soon.length} coming` : ''}</span>
      <span class="h-unext">${u.next ? `Next: ${esc(u.next.title)}${firstYear(u.next) ? ` (${firstYear(u.next)})` : ''}` : u.soon.length ? `All caught up. Next: ${esc(u.soon[0].title)}` : 'All seen'}</span>`
      : '<span class="h-unext">No films listed yet</span>'}
    </button>`;
  const open = U.find((u) => u.name === H.fr);
  return `${heroHtml('Universes', 'Horror franchises', `${U.length} franchises, in the order you’re most likely to continue: ones you’ve started first. Pick one to see every film in release order.`,
    tallyHtml(tot.s, tot.n, 'seen', `${done} franchise${done === 1 ? '' : 's'} complete`))}
  <main class="h-main"><section><div class="h-wrap">
    <div class="h-wall">${U.map(tile).join('')}</div>
    ${open ? `<div class="h-timeline" id="hh-timeline">
      <div class="h-sec-head"><h2>${esc(open.name)}</h2><span class="h-lede">${open.films.length ? `${open.seen} of ${open.out.length} seen, in release order.${open.soon.length ? ' Announced films are greyed out.' : ''}` : 'Nothing listed yet. Add films with “Add title” and tag them with this franchise.'}</span></div>
      <ol class="h-tapes">${open.films.map((t) => rowHtml(t, { year: true, soon: firstYear(t) > yearNow() })).join('')}</ol>
    </div>` : ''}
  </div></section></main>`;
}

// ------------------------------------------------------------ all horror

function allFiltered() {
  const q = H.q.trim().toLowerCase();
  const list = D().titles.filter((t) => isHorror(t) && t.avail
    && (!q || t.title.toLowerCase().includes(q))
    && (H.astatus === 'all' || (H.astatus === 'todo' ? !t.watched : t.watched))
    && (H.aavail === 'any' || (H.aavail === 'ready' ? ready(t) : !t.india))
    && (H.akind === 'all' || (H.akind === 'fr' ? t.tags.franchise.length : !t.tags.franchise.length))
    && (H.scale !== 'noindie' || !(t.india && t.india.scale === 'indie'))
    && (!H.fav || t.interested));
  const by = {
    year: (a, b) => (firstYear(b) || 0) - (firstYear(a) || 0) || a.title.localeCompare(b.title),
    rt: (a, b) => (b.score ?? -1) - (a.score ?? -1),
    tmdb: (a, b) => (b.tmdb_rating || 0) - (a.tmdb_rating || 0),
    az: (a, b) => a.title.localeCompare(b.title),
    added: (a, b) => (b.created_at || '').localeCompare(a.created_at || '') || b.id - a.id,
  };
  return list.sort(by[H.asort] || by.year);
}

function allHtml() {
  const all = D().titles.filter((t) => isHorror(t) && t.avail);
  const seen = all.filter((t) => t.watched).length;
  const seg = (k, v, label) => `<button type="button" data-act="hh-f" data-k="${k}" data-v="${v}" aria-pressed="${H[k] === v}">${label}</button>`;
  return `${heroHtml('Horror', 'Everything you’ve collected', 'Every title tagged Horror, from the yearly lists, your Notion pages and the franchises, in one place.', tallyHtml(seen, all.length, 'seen'))}
  <main class="h-main"><section><div class="h-wrap">
    <div class="h-controls">
      <div class="h-row">
        <div class="h-seg" role="group" aria-label="Seen">${seg('astatus', 'todo', 'Not seen')}${seg('astatus', 'seen', 'Seen')}${seg('astatus', 'all', 'All')}</div>
        <div class="h-seg" role="group" aria-label="Kind">${seg('akind', 'all', 'All')}${seg('akind', 'fr', 'Franchise')}${seg('akind', 'solo', 'Standalone')}</div>
      </div>
      <div class="h-row">
        <div class="h-seg" role="group" aria-label="Availability">${seg('aavail', 'any', 'Anywhere')}${seg('aavail', 'ready', 'Streaming')}${seg('aavail', 'none', 'No India data')}</div>
        <button type="button" class="h-chip" data-act="hh-f" data-k="fav" data-v="toggle" aria-pressed="${H.fav}">♥ Interested</button>
        <button type="button" class="h-chip" data-act="hh-f" data-k="scale" data-v="${H.scale === 'noindie' ? '' : 'noindie'}" aria-pressed="${H.scale === 'noindie'}">Hide micro-indies</button>
        <label class="h-sortl"><span class="h-sr">Sort</span><select class="h-select" data-hh-sort="asort">
          ${[['year', 'Newest first'], ['rt', 'Tomatometer'], ['tmdb', 'TMDB rating'], ['az', 'Title A–Z'], ['added', 'Recently added']].map(([k, l]) => `<option value="${k}" ${H.asort === k ? 'selected' : ''}>${l}</option>`).join('')}
        </select></label>
      </div>
      <div class="h-row"><label class="h-search">${ico('i-search')}<span class="h-sr">Search</span><input type="search" data-hh-q placeholder="Search a title" value="${esc(H.q)}" autocomplete="off"></label>
        <span class="h-count-line h-num" id="hh-count"></span></div>
    </div>
    <div class="h-thead" aria-hidden="true"><span>Seen</span><span>Film</span><span>Streaming on</span><span>Rent or buy</span></div>
    <ol class="h-tapes" id="hh-rows"></ol>
    <div class="h-empty" id="hh-empty">Nothing matches.<button type="button" data-act="hh-clear">Clear filters</button></div>
    <div class="h-morewrap" id="hh-morewrap"></div>
  </div></section></main>`;
}

function paintAllRows() {
  const list = allFiltered();
  const rows = document.getElementById('hh-rows');
  if (!rows) return;
  rows.innerHTML = list.slice(0, H.alim).map((t) => rowHtml(t, { year: true })).join('');
  document.getElementById('hh-empty').classList.toggle('h-on', !list.length);
  document.getElementById('hh-count').textContent = `${Math.min(H.alim, list.length)} of ${list.length} shown`;
  const more = list.length - H.alim;
  document.getElementById('hh-morewrap').innerHTML = more > 0 ? `<button type="button" class="h-chip" data-act="hh-more">Show ${Math.min(PAGE, more)} more</button>` : '';
}

// ------------------------------------------------------------ page

function defaultSub() {
  const last = ls('hh-sub');
  const ys = years().map(String);
  if (last && (ys.includes(last) || ['compare', 'franchises'].includes(last))) return last;
  return ys[ys.length - 1] || 'franchises';
}

export function stop() {
  clearInterval(H.timer);
  H.timer = null;
  hideTip();
}

export function render(root, ctx) {
  H.ctx = ctx;
  // Standard look: the streaming-style page. The classic looks below keep the Horror.html layout.
  if (H.world === 'medusa') { stop(); stream.render(root, ctx); return; }
  if (!H.sub || (H.sub !== ctx.S.hsub && ctx.S.hsub)) H.sub = ctx.S.hsub || defaultSub();
  if (/^\d{4}$/.test(H.sub) && !listFor(H.sub)) H.sub = defaultSub();
  ctx.S.hsub = H.sub;
  ls('hh-sub', H.sub);
  const body = /^\d{4}$/.test(H.sub) ? yearHtml(+H.sub) : H.sub === 'compare' ? compareHtml() : H.sub === 'all' ? allHtml() : franchisesHtml();
  root.innerHTML = `<div class="wrap hh-headwrap">${ctx.headerHtml()}</div>
    <div class="hh" data-world="${H.world}" data-mode="${theme()}">
      ${SPRITES}
      ${topbarHtml()}
      ${body}
      <div class="h-tip" id="hh-tip" role="tooltip"></div>
    </div>`;
  document.title = `${/^\d{4}$/.test(H.sub) ? H.sub + ' horror' : H.sub === 'compare' ? 'Horror side by side' : H.sub === 'all' ? 'All horror' : 'Horror franchises'} · Medusa`;
  ctx.bindSearch();
  if (/^\d{4}$/.test(H.sub)) paintYearRows();
  if (H.sub === 'all') paintAllRows();
  runTracking();
  if (!H.timer) H.timer = setInterval(tickTimecode, 1000);
}

function rerender({ keepScroll = true } = {}) {
  const y = window.scrollY;
  render(document.getElementById('app'), H.ctx);
  if (keepScroll) window.scrollTo(0, y);
}
function repaintRows() { if (/^\d{4}$/.test(H.sub)) paintYearRows(); else if (H.sub === 'all') paintAllRows(); else rerender(); }

// VHS look: tracking band on switch, timecode counting up.
const t0 = Date.now();
function tickTimecode() {
  if (H.world !== 'vhs') return;
  const s = Math.floor((Date.now() - t0) / 1000);
  const tc = document.querySelector('.hh .h-art-vhs .h-timecode');
  if (tc) tc.textContent = `${Math.floor(s / 3600)}:${String(Math.floor(s / 60) % 60).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`;
}
function runTracking() {
  const t = document.getElementById('hh-tracking');
  if (!t || H.world !== 'vhs' || reduceMotion()) return;
  t.classList.remove('h-run'); void t.offsetWidth; t.classList.add('h-run');
}
function swapLook(fn) {
  if (document.startViewTransition && !reduceMotion()) document.startViewTransition(fn); else fn();
}

// ------------------------------------------------------------ seen / interested

async function setSeen(id, on, li) {
  const t = D().titles.find((x) => x.id === id);
  if (!t || t.watched === on) return;
  t.watched = on;
  t.watched_at = on ? new Date().toISOString() : null;
  paintSeen(id, on, li);
  try { await api('POST', `/api/titles/${id}/watched`, { watched: on }); }
  catch (e) { t.watched = !on; paintSeen(id, !on); toast(e.message, true); }
}

function paintSeen(id, on, li) {
  document.querySelectorAll(`.hh #hh-r-${id}`).forEach((row) => {
    row.classList.toggle('h-seen', on);
    const box = row.querySelector('.h-box');
    if (box) box.checked = on;
    if (on && row === li) { row.classList.remove('h-stamping'); void row.offsetWidth; row.classList.add('h-stamping'); }
  });
  document.querySelectorAll(`.hh .h-spine[data-id="${id}"]`).forEach((b) => b.classList.toggle('h-lit', on));
  // Counts and filtered lists catch up a moment later so the stamp is visible first.
  clearTimeout(H.later);
  H.later = setTimeout(() => {
    const filtering = (/^\d{4}$/.test(H.sub) && H.status !== 'all') || (H.sub === 'all' && H.astatus !== 'all');
    if (H.sub === 'compare' || H.sub === 'franchises' || filtering) rerender();
    else {
      const tally = document.querySelector('.hh [data-tally]');
      if (tally && /^\d{4}$/.test(H.sub)) tally.textContent = entries(+H.sub).filter((e) => e.status === 'streaming' && e.t.watched).length;
      if (tally && H.sub === 'all') tally.textContent = D().titles.filter((t) => isHorror(t) && t.watched).length;
      document.querySelectorAll('.hh .h-shelf').forEach((s) => {
        const n = s.querySelectorAll('.h-spine.h-lit').length;
        s.querySelector('.h-count small').textContent = n ? `${n} seen` : '';
      });
    }
  }, 480);
}

// ------------------------------------------------------------ tooltip for spines

function showTip(b) {
  const tip = document.getElementById('hh-tip');
  if (!tip) return;
  const t = D().titles.find((x) => x.id === +b.dataset.id);
  tip.innerHTML = `${esc(b.dataset.tip)}<span>${t && t.watched ? 'Seen' : 'Not seen yet'}</span>`;
  const r = b.getBoundingClientRect();
  tip.classList.add('h-on');
  const w = tip.offsetWidth, h = tip.offsetHeight;
  const x = Math.max(8, Math.min(r.left + r.width / 2 - w / 2, innerWidth - w - 8));
  let y = r.top - h - 8; if (y < 60) y = r.bottom + 8;
  tip.style.left = `${x}px`; tip.style.top = `${y}px`;
}
function hideTip() { const tip = document.getElementById('hh-tip'); if (tip) tip.classList.remove('h-on'); }
document.addEventListener('mouseover', (ev) => { const b = ev.target.closest && ev.target.closest('.hh .h-spine'); if (b) showTip(b); });
document.addEventListener('mouseout', (ev) => { if (ev.target.closest && ev.target.closest('.hh .h-spine')) hideTip(); });
document.addEventListener('focusin', (ev) => { const b = ev.target.closest && ev.target.closest('.hh .h-spine'); if (b) showTip(b); else hideTip(); });
addEventListener('scroll', hideTip, { passive: true });

// ------------------------------------------------------------ events (dispatched by app.js)

export const actions = {
  ...stream.actions,
  'hh-nav': (el, ev, ctx) => {
    const sub = el.dataset.sub;
    if (sub === H.sub) return;
    H.sub = sub; H.q = ''; H.alim = PAGE;
    ctx.S.hsub = sub;
    const hash = `#/horror/${sub}`;
    if (location.hash !== hash) history.pushState(null, '', hash);
    window.scrollTo(0, 0);
    rerender({ keepScroll: false });
  },
  'hh-world': (el) => {
    const w = el.dataset.w;
    if (w === H.world) return;
    if (w === 'medusa' || H.world === 'medusa') { H.world = w; ls('hh-look', w); rerender({ keepScroll: false }); window.scrollTo(0, 0); return; }
    swapLook(() => {
      H.world = w; ls('hh-look', w);
      const root = document.querySelector('.hh');
      root.dataset.world = w;
      runTracking();
      rerender();
    });
  },
  'hh-mode': async (el, ev, ctx) => {
    const t = theme() === 'dark' ? 'light' : 'dark';
    swapLook(() => { applyTheme(t); rerender(); });
    try { await api('POST', '/api/settings', { theme: t }); ctx.S.data.theme = t; } catch (e) { toast(e.message, true); }
  },
  'hh-f': (el) => {
    const { k, v } = el.dataset;
    if (k === 'fav') H.fav = !H.fav; else H[k] = v;
    H.alim = PAGE;
    if (H.sub === 'compare') { rerender(); return; }
    el.closest('[role="group"], .h-row').querySelectorAll(`[data-k="${k}"]`).forEach((b) => b.setAttribute('aria-pressed', String(k === 'fav' ? H.fav : b.dataset.v === H[k])));
    repaintRows();
  },
  'hh-clear': () => {
    Object.assign(H, { status: 'all', avail: 'any', svc: '', scale: 'noindie', fav: false, q: '', astatus: 'all', aavail: 'any', akind: 'all', alim: PAGE });
    rerender();
  },
  'hh-more': () => { H.alim += PAGE; paintAllRows(); },
  'hh-seen': (el, ev) => {
    if (ev.target.closest('a, button, select, label') && !ev.target.classList.contains('h-box')) return;
    const sel = window.getSelection && window.getSelection();
    if (sel && String(sel).length > 0 && el.contains(sel.anchorNode)) return;
    const id = +el.dataset.id;
    if (!ev.target.classList.contains('h-box')) { H.ctx.openDetail(id); return; }
    const box = el.querySelector('.h-box');
    const on = ev.target === box ? box.checked : !(D().titles.find((x) => x.id === id) || {}).watched;
    setSeen(id, on, el);
  },
  'hh-fav': async (el) => {
    const id = +el.dataset.id;
    const t = D().titles.find((x) => x.id === id);
    if (!t) return;
    t.interested = !t.interested;
    el.classList.toggle('on', t.interested);
    el.setAttribute('aria-pressed', String(t.interested));
    el.querySelector('span').textContent = t.interested ? '♥' : '♡';
    try { await api('PATCH', `/api/titles/${id}`, { interested: t.interested }); }
    catch (e) { t.interested = !t.interested; toast(e.message, true); rerender(); }
  },
  'hh-jump': (el) => {
    const id = +el.dataset.id;
    let row = document.getElementById(`hh-r-${id}`);
    if (!row) { actions['hh-clear'](); row = document.getElementById(`hh-r-${id}`); }
    if (!row) return;
    row.scrollIntoView({ behavior: reduceMotion() ? 'auto' : 'smooth', block: 'center' });
    row.classList.add('h-flash'); setTimeout(() => row.classList.remove('h-flash'), 1200);
  },
  'hh-fr': (el) => {
    const n = el.dataset.name;
    H.fr = H.fr === n ? null : n;
    rerender();
    const tl = document.getElementById('hh-timeline');
    if (tl && H.fr) tl.scrollIntoView({ behavior: reduceMotion() ? 'auto' : 'smooth', block: 'start' });
  },
};

document.addEventListener('input', (ev) => {
  if (!ev.target.matches || !ev.target.matches('.hh [data-hh-q]')) return;
  H.q = ev.target.value; H.alim = PAGE;
  repaintRows();
});
document.addEventListener('change', (ev) => {
  const s = ev.target.dataset && ev.target.dataset.hhSort;
  if (!s) return;
  H[s] = ev.target.value; H.alim = PAGE;
  repaintRows();
});
