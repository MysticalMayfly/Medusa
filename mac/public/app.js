import { favHtml, esc, api, toast, reduceMotion, theme, applyTheme, tone, onColour, logo, logoW, img, tmdbImg, posterHtml,
  fmtDay, localToday, daysBetween, ICON } from './util.js';
import * as settings from './settings.js';
import * as horror from './horror.js';
import * as tonight from './tonight.js';
import * as universes from './universes.js';
import * as triage from './triage.js';
import * as database from './database.js';

const PAGE = 60;
const KINDS = ['franchise', 'genre', 'studio'];
const KIND_LABEL = { franchise: 'Franchise', genre: 'Genre', studio: 'Studio' };

const S = {
  data: null, view: 'home', hsub: null, usub: null,
  plat: 'all', kind: 'all', unw: false, q: '', tag: { franchise: '', genre: '', studio: '' }, sort: 'default',
  lim: PAGE, prog: 0, calm: false, reviewsOpen: 0, enrich: null, lastVersion: null, lastImages: 0, lastListRefresh: 0,
};
let P = null;   // open side panel state

const $ = (sel, root = document) => root.querySelector(sel);
const app = $('#app');
const layer = $('#layer');

// ------------------------------------------------------------ data

const plats = () => S.data.platforms;
const platBy = (slug) => S.data.platforms.find((p) => p.slug === slug) || null;
const tagColour = (kind, name) => (S.data.tags.find((t) => t.kind === kind && t.name === name) || {}).colour;
const colourOf = (t) => {
  const p = platBy(t.platform);
  if (p) return tone(p.colour);
  for (const k of KINDS) for (const n of t.tags[k]) { const c = tagColour(k, n); if (c) return tone(c); }
  return tone(null);
};

async function load({ calm = false } = {}) {
  const d = await api('GET', '/api/bootstrap');
  S.data = d;
  S.reviewsOpen = d.reviews_open;
  S.enrich = d.enrich;
  if (d.theme && d.theme !== theme()) applyTheme(d.theme);
  S.calm = calm;
}

// ------------------------------------------------------------ airing (TVmaze first, the manual date as fallback)

function airing(t) {
  if (t.type !== 'show') return null;
  const today = localToday();
  const nx = t.next_ep;
  if (nx && nx.airdate) {
    const days = daysBetween(today, nx.airdate);
    if (days < 0 || days > 60) return null;
    const live = t.prev_ep && t.prev_ep.airdate && daysBetween(t.prev_ep.airdate, today) <= 21;
    const sEps = t.episodes[(nx.season || 0) - 1];
    let what, short;
    if (nx.number === 1) { what = `Season ${nx.season} premiere`; short = `S${nx.season} ${fmtDay(nx.airdate)}`; }
    else if (sEps && nx.number === sEps) { what = `Season ${nx.season} finale`; short = `S${nx.season} finale ${fmtDay(nx.airdate)}`; }
    else { what = `Season ${nx.season}, episode ${nx.number}`; short = live ? `S${nx.season} airing` : `S${nx.season}E${nx.number} ${fmtDay(nx.airdate)}`; }
    return { date: nx.airdate, days, live: !!live, what, short, source: 'TVmaze' };
  }
  if (t.airing_date) {
    const days = daysBetween(today, t.airing_date);
    if (days < 0 || days > 60) return null;
    const live = !/premiere/i.test(t.airing_note || '');
    const what = t.airing_note || 'New episode';
    return { date: t.airing_date, days, live, what, short: `${what.replace(/^Season (\d+)/, 'S$1')} ${fmtDay(t.airing_date)}`, source: 'manual' };
  }
  return null;
}

// ------------------------------------------------------------ filtering

function filtered() {
  const q = S.q.trim().toLowerCase();
  let list = S.data.titles.filter((t) =>
    (S.view === 'more' ? !t.avail : t.avail) &&   // titles with nowhere to watch live only on More
    (S.plat === 'all' || t.platform === S.plat) &&
    (S.kind === 'all' || t.type === S.kind) &&
    (!S.unw || !t.watched) &&
    KINDS.every((k) => !S.tag[k] || t.tags[k].includes(S.tag[k])) &&
    (!q || [t.title, t.notes, t.years, t.tmdb_title, ...KINDS.flatMap((k) => t.tags[k])].some((v) => v && String(v).toLowerCase().includes(q))));
  const order = Object.fromEntries(plats().map((p, i) => [p.slug, i]));
  const by = {
    default: (a, b) => (order[a.platform] ?? 99) - (order[b.platform] ?? 99) || (a.type === b.type ? 0 : a.type === 'show' ? -1 : 1) || a.id - b.id,
    title: (a, b) => a.title.localeCompare(b.title),
    year: (a, b) => (parseInt(b.years) || 0) - (parseInt(a.years) || 0) || a.title.localeCompare(b.title),
    added: (a, b) => (b.created_at || '').localeCompare(a.created_at || '') || b.id - a.id,
    rating: (a, b) => (b.score ?? -1) - (a.score ?? -1),   // the hidden combined score
  };
  return list.sort(by[S.sort] || by.default);
}

// ------------------------------------------------------------ header (shared with Settings)

const NAV = [['home', 'Home', '#/'], ['movies', 'Movies', '#/movies'], ['shows', 'TV shows', '#/shows'], ['horror', 'Horror', '#/horror'], ['more', 'More', '#/more'], ['universes', 'Universes', '#/universes']];
const browsing = () => ['home', 'movies', 'shows', 'more'].includes(S.view);

export function headerHtml() {
  const e = S.enrich;
  const sync = e && e.running
    ? `<span class="sync-pill" title="${esc(e.phase)}"><span class="spin" aria-hidden="true"></span><span class="t">${esc(shortPhase(e))}</span></span>` : '';
  const scope = S.view === 'movies' ? 'movies' : S.view === 'shows' ? 'shows' : 'titles';
  const searching = S.q.trim().length > 0 || S.searchOpen;
  return `<header class="top drop">
    <a class="brand" href="#/" data-act="home" aria-label="Home"><img class="brand-medusa" src="/icon-192.png" alt="" width="46" height="46"></a>
    <nav class="mainnav" aria-label="Sections">${NAV.map(([v, l, h]) => `<a href="${h}" data-act="nav" data-v="${v}" class="${S.view === v ? 'on' : ''}" ${S.view === v ? 'aria-current="page"' : ''}>${l}</a>`).join('')}</nav>
    <div class="top-actions">
      ${sync}
      <label class="search ${searching ? 'open' : ''}"><span class="sr">Search</span>
        <input class="srch" id="q" type="search" placeholder="Search ${scope}…" value="${esc(S.q)}" autocomplete="off" ${searching ? '' : 'tabindex="-1"'}></label>
      <button class="iconbtn" type="button" data-act="search-toggle" aria-label="Search" aria-expanded="${searching}" title="Search (/)">${ICON.search}</button>
      <button class="iconbtn" type="button" data-act="theme-toggle" aria-label="Switch to ${theme() === 'dark' ? 'light' : 'dark'} mode" title="${theme() === 'dark' ? 'Light' : 'Dark'} mode">${theme() === 'dark' ? ICON.sun : ICON.moon}</button>
      <button class="iconbtn" type="button" data-act="settings" aria-label="Settings" title="Settings">${ICON.gear}${S.reviewsOpen ? '<span class="rv-dot" aria-hidden="true"></span>' : ''}</button>
    </div>
  </header>`;
}

function shortPhase(e) {
  const p = (e.phase || '').split(':')[0];
  return e.total ? `${p} ${e.done}/${e.total}` : (p || 'Syncing');
}

// ------------------------------------------------------------ home

function render() {
  if (S.view !== 'horror') horror.stop();
  if (S.view === 'settings') { settings.render(app, ctx); return; }
  settings.stop();
  if (S.view === 'horror') { horror.render(app, ctx); return; }
  if (S.view === 'universes') { universes.render(app, ctx); return; }
  if (S.view === 'database') { database.render(app, ctx); return; }
  if (S.view === 'movies' || S.view === 'shows') { renderBrowse(); return; }
  if (S.view === 'more') { renderMore(); return; }
  document.title = 'Medusa';
  const all = S.data.titles;
  const watched = all.filter((t) => t.watched).length;
  const shows = all.filter((t) => t.type === 'show'), movies = all.filter((t) => t.type === 'movie');
  // Searching from Home shows matches across everything instead of the rows.
  const searching = S.q.trim().length > 0;
  app.innerHTML = `<div class="wrap ${S.calm ? 'calm' : ''} ${searching ? '' : 'home'}">
    ${headerHtml()}
    ${searching ? `<section class="filters" id="filters">${filtersHtml()}</section><div id="list">${listHtml()}</div>` : tonight.html(ctx)}
    ${searching ? '' : progressHtml()}
    ${creditsHtml()}
  </div>`;
  bindSearch();
  if (!searching) { tonight.after(ctx); animateProgress(); }
}

/** Movies and TV shows pages: the full, filterable collection of one type. */
function renderBrowse() {
  const show = S.view === 'shows';
  S.kind = show ? 'show' : 'movie';
  document.title = `${show ? 'TV shows' : 'Movies'} · Medusa`;
  const mine = S.data.titles.filter((t) => t.type === S.kind && t.avail);
  const going = show ? mine.filter((t) => !t.watched && t.prog_season).sort((a, b) => (b.prog_at || '').localeCompare(a.prog_at || '')) : [];
  app.innerHTML = `<div class="wrap home ${S.calm ? 'calm' : ''}">
    ${headerHtml()}
    ${tonight.heroSection(ctx, show ? 'show' : 'movie')}
    <div class="page-title ent"><h1 class="disp">${show ? 'TV shows' : 'Movies'}</h1>
      <p class="muted">${mine.filter((t) => t.watched).length} of ${mine.length} watched${show ? ` · ${going.length} in progress` : ''}</p></div>
    ${going.length ? `<section class="ent">${tonight.continueRowHtml(going, ctx)}</section>` : ''}
    <section class="filters" id="filters">${filtersHtml()}</section>
    <div id="list">${listHtml()}</div>
    ${creditsHtml()}
  </div>`;
  bindSearch();
  tonight.after(ctx);
}

/** More: titles with nowhere to watch in India (not streaming, free, for rent or for sale). They show nowhere else except Universes. */
function renderMore() {
  document.title = 'More · Medusa';
  const mine = S.data.titles.filter((t) => !t.avail);
  app.innerHTML = `<div class="wrap ${S.calm ? 'calm' : ''}">
    ${headerHtml()}
    <div class="page-title ent"><h1 class="disp">More</h1>
      <p class="muted">Not streaming, free, for rent or for sale in India right now · ${mine.filter((t) => t.watched).length} of ${mine.length} watched</p></div>
    <section class="filters" id="filters">${filtersHtml()}</section>
    <div id="list">${listHtml()}</div>
    ${creditsHtml()}
  </div>`;
  bindSearch();
}

function numberWord(n) { return ['Zero', 'One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine'][n] || String(n); }

function filtersHtml() {
  const all = S.data.titles.filter((t) => (S.view === 'home' || S.view === 'more' || t.type === S.kind) && (S.view === 'more' ? !t.avail : t.avail));
  const tab = (slug, inner, colour, label) => `<button class="tab ${S.plat === slug ? 'on' : ''}" style="--c:${colour}" type="button" data-act="plat" data-p="${esc(slug)}" ${label ? `aria-label="${esc(label)}"` : ''} aria-pressed="${S.plat === slug}">${inner}</button>`;
  const tagSel = (k) => {
    const opts = S.data.tags.filter((t) => t.kind === k && t.n > 0);
    if (!opts.length) return '';
    return `<label><span class="sr">${KIND_LABEL[k]}</span><select class="sel ${S.tag[k] ? 'on' : ''}" data-act="tag" data-k="${k}">
      <option value="">${k === 'franchise' ? 'Any franchise' : k === 'genre' ? 'Any genre' : 'Any studio'}</option>
      ${opts.map((t) => `<option value="${esc(t.name)}" ${S.tag[k] === t.name ? 'selected' : ''}>${esc(t.name)} (${t.n})</option>`).join('')}
    </select></label>`;
  };
  const list = filtered();
  return `<div class="tabs" role="group" aria-label="Platform">
      ${tab('all', `<span class="ic" aria-hidden="true">${ICON.grid}</span>All <span class="cnt mono">${all.length}</span>`, 'var(--fg)')}
      ${plats().filter((p) => S.plat === p.slug || all.some((t) => t.platform === p.slug)).map((p) => tab(p.slug, `<span class="ic" aria-hidden="true">${logo(p, 20, logoW(p, 16) === 16 ? 20 : 42)}</span>${p.icon_mono || !p.icon ? '' : esc(p.name)} <span class="cnt mono">${all.filter((t) => t.platform === p.slug).length}</span>`, tone(p.colour), p.name)).join('')}
    </div>
    <div class="frow">
      <div class="fgroup">
        ${S.view === 'home' || S.view === 'more' ? `<div class="segs" role="group" aria-label="Type">
          ${[['all', 'Everything'], ['show', 'Shows'], ['movie', 'Movies']].map(([k, l]) => `<button class="seg ${S.kind === k ? 'on' : ''}" type="button" data-act="kind" data-k="${k}" aria-pressed="${S.kind === k}">${l}</button>`).join('')}
        </div>` : ''}
        ${KINDS.map(tagSel).join('')}
      </div>
      <div class="fgroup">
        <span style="font-size:14px;color:var(--muted)">${list.length} ${list.length === 1 ? 'title' : 'titles'}</span>
        <label><span class="sr">Sort</span><select class="sel" data-act="sort">
          ${[['default', 'By platform'], ['added', 'Recently added'], ['title', 'Title A–Z'], ['year', 'Newest first'], ['rating', 'Top rated']].map(([k, l]) => `<option value="${k}" ${S.sort === k ? 'selected' : ''}>${l}</option>`).join('')}
        </select></label>
        <button class="chip ${S.unw ? 'on' : ''}" type="button" data-act="unw" aria-pressed="${S.unw}">${ICON.eyeSm}Unwatched only</button>
      </div>
    </div>`;
}

function cardHtml(t) {
  const a = airing(t);
  const score = t.rt_score != null ? `${t.rt_score}%` : t.tmdb_rating ? `★ ${t.tmdb_rating.toFixed(1)}` : '';
  const sub = [parseInt(t.years, 10) || '', t.type === 'show' && t.seasons ? `${t.seasons} season${t.seasons > 1 ? 's' : ''}` : '', score].filter(Boolean).join(' · ');
  const going = t.type === 'show' && !t.watched && t.prog_season;
  const pct = going && t.total_episodes ? Math.round(100 * epsDone(t) / t.total_episodes) : 0;
  const nx = going ? nextEp(t) : null;
  return `<article class="pc ${t.watched ? 'done' : ''}" data-act="open" data-id="${t.id}" tabindex="0" aria-label="${esc(t.title)}${t.watched ? ', watched' : ''}. Enter for details, W to mark watched.">
    <div class="pc-art">
      ${t.poster_id ? posterHtml(t.poster_id, 'pc-img', '') : `<span class="pc-img ph" aria-hidden="true"><b class="disp">${esc(t.title)}</b></span>`}
      ${a ? `<span class="pc-badge"><span class="dot ${a.live ? '' : 'soon'}" aria-hidden="true"></span>${esc(a.short)}</span>` : ''}
      ${favHtml(t)}
      ${t.open_reviews ? `<span class="pc-flag" title="${t.open_reviews} thing${t.open_reviews > 1 ? 's' : ''} to check in Review" aria-hidden="true"></span>` : ''}
      <button class="pc-w ${t.watched ? 'on' : ''}" type="button" data-act="watch" data-id="${t.id}" aria-pressed="${!!t.watched}" aria-label="${t.watched ? 'Mark unwatched' : 'Mark watched'}: ${esc(t.title)}" title="${t.watched ? 'Watched. Click to undo' : 'Mark watched'}">${ICON.check}</button>
      ${pct ? `<span class="pc-bar" aria-hidden="true"><i style="width:${pct}%"></i></span>` : ''}
    </div>
    <span class="pc-t">${esc(t.title)}</span>
    <span class="pc-s">${esc(going ? `S${t.prog_season} E${t.prog_episode} done` : sub)}</span>
    ${nx ? `<button type="button" class="pc-next" data-act="ep-next" data-id="${t.id}" aria-label="Watched season ${nx.s} episode ${nx.e} of ${esc(t.title)}">+ S${nx.s} E${nx.e}</button>` : ''}
  </article>`;
}

export function epsDone(t) { return (t.episodes || []).slice(0, (t.prog_season || 1) - 1).reduce((a, b) => a + b, 0) + (t.prog_episode || 0); }
export function nextEp(t) {
  const eps = t.episodes || [];
  let s = t.prog_season || 1, e = (t.prog_episode || 0) + 1;
  if (!t.prog_season) return { s: 1, e: 1 };
  if (eps.length && s <= eps.length && eps[s - 1] && e > eps[s - 1]) { s += 1; e = 1; }
  if (eps.length && s > eps.length) return null;
  return { s, e };
}

function listHtml() {
  const list = filtered();
  if (!list.length) return `<div class="empty"><b class="disp">Nothing matches</b><span>Try another platform or clear the search.</span></div>`;
  const more = list.length - S.lim;
  return `<section class="grid">${list.slice(0, S.lim).map(cardHtml).join('')}</section>
    ${more > 0 ? `<div class="center" style="margin-top:28px"><button class="more" type="button" data-act="more">Show ${Math.min(PAGE, more)} more</button></div>` : ''}`;
}

function creditsHtml() {
  return `<footer class="credits">
    <span><img src="/icons/tmdb.svg" alt="TMDB"> This product uses the TMDB API but is not endorsed or certified by TMDB.</span>
    <span>Streaming availability by JustWatch (via TMDB).</span>
    <span>Air dates from <a href="https://www.tvmaze.com" target="_blank" rel="noopener">TVmaze</a> (CC BY-SA).</span>
    <span>Ratings from <a href="https://trakt.tv" target="_blank" rel="noopener">Trakt</a>.</span>
    <span>Platform icons by <a href="https://dashboardicons.com" target="_blank" rel="noopener">Dashboard Icons</a> and <a href="https://selfh.st/icons" target="_blank" rel="noopener">selfh.st/icons</a> (CC BY 4.0).</span>
  </footer>`;
}

function refreshList({ calm = true } = {}) {
  S.calm = calm;
  const f = $('#filters'), l = $('#list');
  if (!f || !l) return render();
  f.innerHTML = filtersHtml();
  l.innerHTML = listHtml();
  l.parentElement.classList.toggle('calm', calm);
}

function bindSearch() {
  const q = $('#q');
  if (!q) return;
  q.addEventListener('input', () => {
    S.q = q.value; S.lim = PAGE;
    const pos = q.selectionStart;
    // Search works from any page: Horror, Universes and Settings hand over to the full collection.
    if (!browsing()) { S.view = 'home'; history.pushState(null, '', '#/'); }
    if ($('#list') && (S.view !== 'home' || S.q.trim())) { refreshList({ calm: false }); return; }
    render();
    const q2 = $('#q'); if (q2) { q2.focus(); q2.setSelectionRange(pos, pos); }
  });
}

/** "Your watch progress": completion ring plus one floating tile and bar per streaming service. */
function progressHtml() {
  const all = S.data.titles.filter((t) => !t.placeholder);
  const watched = all.filter((t) => t.watched).length, pct = all.length ? watched / all.length : 0;
  const shows = all.filter((t) => t.type === 'show'), movies = all.filter((t) => t.type === 'movie');
  const going = shows.filter((t) => !t.watched && t.prog_season).length;
  const per = (slug) => { const a = all.filter((t) => t.platform === slug); return { a: a.length, w: a.filter((t) => t.watched).length }; };
  const ps = plats().filter((p) => per(p.slug).a > 0);
  const rs = [-4, 5, -3, 4, -5, 3, -4, 5], dur = [5.2, 6.4, 5.8, 6.9, 5.5, 6.1, 5.9, 6.6], depth = [14, 26, 18, 30, 12, 24, 20, 28];
  return `<section class="row prog-row ent" aria-label="Your watch progress">
    <div class="box hero">
      <div style="display:flex;flex-direction:column;gap:14px;flex:1 1 280px;min-width:0">
        <span class="eyebrow">Your watch progress</span>
        <h1 class="disp"><span id="shownW">0</span> watched<br><span class="of">of ${all.length} titles</span></h1>
        <p>${shows.filter((t) => t.watched).length} of ${shows.length} shows · ${movies.filter((t) => t.watched).length} of ${movies.length} movies${going ? ` · ${going} show${going > 1 ? 's' : ''} in progress` : ''}.</p>
      </div>
      <div class="ring">
        <svg width="168" height="168" viewBox="0 0 140 140" role="img" aria-label="${Math.round(pct * 100)} percent of collection watched">
          <circle cx="70" cy="70" r="58" fill="none" stroke="var(--ring-track, var(--line))" stroke-width="12"></circle>
          <circle id="ringc" class="ringc" data-pct="${pct.toFixed(4)}" cx="70" cy="70" r="58" fill="none" stroke="var(--fg)" stroke-width="12" stroke-linecap="round" stroke-dasharray="364.42" stroke-dashoffset="364.42" transform="rotate(-90 70 70)"></circle>
        </svg>
        <div class="lbl"><span class="disp pct"><span id="shownPct" data-n="${Math.round(pct * 100)}">0</span>%</span><span style="font-size:12px;color:var(--muted)">complete</span></div>
      </div>
    </div>
    <div class="box plat-box" id="plat-box">
      <div class="tiles">
        ${ps.map((p, i) => { const x = per(p.slug); return `<a class="tile" href="#/${x.a && all.filter((t) => t.platform === p.slug && t.type === 'show').length * 2 >= x.a ? 'shows' : 'movies'}" data-act="plat-go" data-p="${esc(p.slug)}" style="--c:${tone(p.colour)};--r:${rs[i % 8]}deg;--d:${depth[i % 8]};animation-duration:${dur[i % 8]}s;animation-delay:${-i * 1.1}s" title="${esc(p.name)}: ${x.w} of ${x.a} watched">
          ${logo(p, 30, logoW(p, 18) === 18 ? 30 : 52)}<span class="mono">${x.w} / ${x.a}</span></a>`; }).join('')}
      </div>
      <div class="pbars">
        ${ps.map((p) => { const x = per(p.slug); const f = x.a ? x.w / x.a : 0; return `<div class="pbar">
          <span style="color:var(--muted)">${esc(p.name)}</span>
          <div class="track"><div class="pfill" data-frac="${f.toFixed(3)}" style="--c:${tone(p.colour)};transform:scaleX(0)"></div></div>
          <span class="mono" style="text-align:right">${Math.round(f * 100)}%</span></div>`; }).join('')}
      </div>
    </div>
  </section>`;
}

function animateProgress() {
  const box = $('#plat-box');
  if (!box) return;
  const w = $('#shownW'), pc = $('#shownPct'), ring = $('#ringc');
  const watched = S.data.titles.filter((t) => !t.placeholder && t.watched).length, pct = +ring.dataset.pct;
  const paint = (e) => {
    w.textContent = Math.round(watched * e); pc.textContent = Math.round(+pc.dataset.n * e);
    ring.setAttribute('stroke-dashoffset', (364.42 * (1 - pct * e)).toFixed(2));
    box.querySelectorAll('.pfill').forEach((el) => { el.style.transform = `scaleX(${(+el.dataset.frac * e).toFixed(3)})`; });
  };
  if (reduceMotion() || S.progDone) paint(1);
  else {
    // Count up once, when the section first scrolls into view.
    const io = new IntersectionObserver((es) => {
      if (!es.some((x) => x.isIntersecting)) return;
      io.disconnect(); S.progDone = true;
      const start = performance.now();
      const step = (now) => { const k = Math.min(1, (now - start) / 1600); paint(1 - Math.pow(1 - k, 3)); if (k < 1) requestAnimationFrame(step); };
      requestAnimationFrame(step);
    }, { threshold: 0.3 });
    io.observe(box);
  }
  // Parallax: tiles drift toward the pointer, each at its own depth.
  if (!reduceMotion()) {
    box.addEventListener('pointermove', (ev) => {
      const r = box.getBoundingClientRect();
      const x = (ev.clientX - r.left) / r.width - 0.5, y = (ev.clientY - r.top) / r.height - 0.5;
      box.style.setProperty('--px', x.toFixed(3)); box.style.setProperty('--py', y.toFixed(3));
    });
    box.addEventListener('pointerleave', () => { box.style.setProperty('--px', 0); box.style.setProperty('--py', 0); });
  }
}

function countUp() {
  if (reduceMotion()) { S.prog = 1; return render(); }
  const start = performance.now();
  const total = S.data.titles.length, watched = S.data.titles.filter((t) => t.watched).length, pct = total ? watched / total : 0;
  const step = (now) => {
    S.prog = Math.min(1, (now - start) / 1600);
    const ease = 1 - Math.pow(1 - S.prog, 3);
    const w = $('#shownW'), pc = $('#shownPct'), ring = $('#ringc');
    if (w) w.textContent = Math.round(watched * ease);
    if (pc) pc.textContent = Math.round(pct * 100 * ease);
    if (ring) ring.setAttribute('stroke-dashoffset', (364.42 * (1 - pct * ease)).toFixed(2));
    document.querySelectorAll('.pfill').forEach((el) => { el.style.transform = `scaleX(${(+el.dataset.frac * ease).toFixed(3)})`; });
    if (S.prog < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

// ------------------------------------------------------------ panels

function closePanel() {
  P = null;
  layer.innerHTML = '';
  document.body.style.overflow = '';
}

function panelFrame(inner, { wide = false, label = 'Panel' } = {}) {
  layer.innerHTML = `<button class="scrim" type="button" aria-label="Close" data-act="close"></button>
    <aside class="panel ${wide ? 'wide' : ''}" role="dialog" aria-modal="true" aria-label="${esc(label)}">${inner}</aside>`;
  document.body.style.overflow = 'hidden';
}

const closeBtn = (cls = '') => `<button type="button" class="iconbtn sm ${cls}" data-act="close" aria-label="Close panel">${ICON.close}</button>`;

// ---- shared edit form (Add and Edit use the same fields)

function formHtml(d) {
  const plOpts = `<option value="">No platform</option>` + plats().map((p) => `<option value="${esc(p.slug)}" ${d.platform === p.slug ? 'selected' : ''}>${esc(p.name)}</option>`).join('');
  const seasons = d.episodes || [];
  return `
    <label class="lbl-col">Title<input class="fld" data-f="title" type="text" value="${esc(d.title)}" placeholder="e.g. Severance" required></label>
    <div class="lbl-col">Type
      <div class="segs" role="group" aria-label="Type">
        ${['show', 'movie'].map((k) => `<button class="seg ${d.type === k ? 'on' : ''}" type="button" data-act="f-type" data-k="${k}">${k === 'show' ? 'Show' : 'Movie'}</button>`).join('')}
      </div></div>
    <div class="two">
      <label class="lbl-col">Platform (where it premiered)<select class="fld" data-f="platform">${plOpts}</select></label>
      <label class="lbl-col">Years<input class="fld" data-f="years" type="text" value="${esc(d.years || '')}" placeholder="2024, 2019–2023 or 2022–Present"></label>
    </div>
    ${d.platform === 'hbo' ? `<div class="lbl-col">HBO label
      <div class="segs sm" role="group" aria-label="HBO label">${['HBO', 'MAX'].map((k) => `<button class="seg ${d.label === k ? 'on' : ''}" type="button" data-act="f-label" data-k="${k}">${k}</button>`).join('')}</div></div>` : ''}
    ${d.type === 'show' ? `<div class="lbl-col">Seasons and episodes
      <div class="seasons">
        ${seasons.map((n, i) => `<div class="season"><span>Season ${i + 1}</span>
          <input class="fld mono" type="number" min="0" max="999" inputmode="numeric" data-ep="${i}" value="${n}" aria-label="Episodes in season ${i + 1}">
          <button type="button" class="iconbtn sm" data-act="f-season-del" data-i="${i}" aria-label="Remove season ${i + 1}">${ICON.close}</button></div>`).join('')}
        <div><button type="button" class="ghost" data-act="f-season-add">${ICON.plus} Add season</button>
          <span class="note" style="display:inline;margin-left:8px">${seasons.length} ${seasons.length === 1 ? 'season' : 'seasons'} · ${seasons.reduce((a, b) => a + (+b || 0), 0)} episodes</span></div>
      </div></div>` : ''}
    <div class="two">
      <label class="lbl-col">Tomatometer %<input class="fld mono" data-f="rt_score" type="number" min="0" max="100" inputmode="numeric" value="${d.rt_score ?? ''}" placeholder="e.g. 88"></label>
      <div class="lbl-col">Interested
        <span style="display:flex;align-items:center;gap:10px;min-height:42px"><button type="button" class="switch" role="switch" aria-checked="${!!d.interested}" data-act="f-fav" aria-label="Interested"></button><span class="muted">${d.interested ? '♥ On your Interested list' : 'Not marked'}</span></span></div>
    </div>
    <label class="lbl-col">Notes<textarea class="fld" data-f="notes" placeholder="Anything you want to remember">${esc(d.notes || '')}</textarea></label>
    ${KINDS.map((k) => `<div class="lbl-col">${KIND_LABEL[k]}
      <div class="tagedit">
        ${(d.tags[k] || []).map((n, i) => `<span class="tg" style="--c:${tone(tagColour(k, n))}"><i></i>${esc(n)}<button type="button" data-act="f-tag-del" data-k="${k}" data-i="${i}" aria-label="Remove ${esc(n)}">${ICON.close}</button></span>`).join('')}
        <input type="text" list="dl-${k}" data-tagin="${k}" placeholder="Add ${k}… (Enter)" aria-label="Add ${k}">
        <datalist id="dl-${k}">${S.data.tags.filter((t) => t.kind === k).map((t) => `<option value="${esc(t.name)}">`).join('')}</datalist>
      </div></div>`).join('')}
    <div class="two">
      <label class="lbl-col">Next air date (used when TVmaze has none)<input class="fld" data-f="airing_date" type="date" value="${esc(d.airing_date || '')}"></label>
      <label class="lbl-col">Air date note<input class="fld" data-f="airing_note" type="text" value="${esc(d.airing_note || '')}" placeholder="Season 3 premiere"></label>
    </div>
    <label class="lbl-col" style="flex-direction:row;align-items:center;gap:12px;color:var(--fg);font-size:15px">
      <button type="button" class="switch" role="switch" aria-checked="${!!d.watched}" data-act="f-watched" aria-label="Watched"></button> Watched</label>`;
}

function readForm() {
  const d = P.draft;
  layer.querySelectorAll('[data-f]').forEach((el) => { d[el.dataset.f] = el.value; });
  layer.querySelectorAll('[data-ep]').forEach((el) => { d.episodes[+el.dataset.ep] = el.value === '' ? 0 : +el.value; });
  layer.querySelectorAll('[data-tagin]').forEach((el) => { if (el.value.trim()) addTag(el.dataset.tagin, el.value); el.value = ''; });
  return d;
}

function addTag(k, name) {
  name = name.trim();
  if (!name) return;
  const known = S.data.tags.find((t) => t.kind === k && t.name.toLowerCase() === name.toLowerCase());
  if (known) name = known.name;
  if (!P.draft.tags[k].includes(name)) P.draft.tags[k].push(name);
}

function payload(d) {
  return {
    title: d.title, type: d.type || null, platform: d.platform || null, label: d.platform === 'hbo' ? (d.label || 'MAX') : null,
    years: d.years || null, episodes: d.type === 'show' ? d.episodes.map((n) => +n || 0) : [], notes: d.notes || '',
    watched: !!d.watched, airing_date: d.airing_date || null, airing_note: d.airing_note || null, tags: d.tags,
    interested: !!d.interested, rt_score: d.rt_score === '' || d.rt_score == null ? null : +d.rt_score,
  };
}

// ---- detail / edit

async function openDetail(id) {
  P = { kind: 'detail', id, loading: true };
  panelFrame(`<div class="pin"><div class="ph-head"><h2 class="disp">Loading…</h2>${closeBtn()}</div></div>`, { label: 'Title details' });
  try {
    const t = { ...(S.data.titles.find((x) => x.id === id) || {}), ...(await api('GET', `/api/titles/${id}`)) };
    P = { kind: 'detail', id, t, draft: { ...t, episodes: [...t.episodes], tags: { franchise: [...t.tags.franchise], genre: [...t.tags.genre], studio: [...t.tags.studio] } }, sure: false };
    renderDetail();
  } catch (e) { toast(e.message, true); closePanel(); }
}

function reviewLine(r) {
  const show = (v) => (Array.isArray(v) ? `[${v.join(', ')}]` : v && typeof v === 'object' ? (platBy(v.platform)?.name || v.platform) + (v.label ? ' ' + v.label : '') : v ?? '—');
  const parse = (v) => { try { return JSON.parse(v); } catch { return v; } };
  if (r.kind === 'diff') return `<b>${esc(r.field)}</b>: yours <s>${esc(show(parse(r.mine)))}</s> · TMDB <ins>${esc(show(parse(r.theirs)))}</ins>`;
  if (r.kind === 'platform') { const s = parse(r.theirs); return `Suggested platform: <ins>${esc(show(s))}</ins> <span class="muted">(${esc(s.reason)})</span>`; }
  if (r.kind === 'franchise') return `TMDB lists it in the series <ins>${esc(r.theirs)}</ins>`;
  if (r.kind === 'match') return 'Not matched on TMDB yet. Pick the right one in the Review list.';
  if (r.kind === 'duplicate') return 'Possible duplicate of another title. Resolve it in the Review list.';
  if (r.kind === 'placeholder') return 'This Notion entry is a group of titles. Expand it in the Review list.';
  return esc(r.kind);
}

// ---- detail building blocks. Every view reads the same title record (S.data.titles), so a change here shows everywhere.

const svcBy = (c) => (S.data.services || []).find((x) => x.code === c);
const indiaCodes = (t) => (t.india && t.india.status === 'streaming' ? t.india.subs || [] : (t.ott || []));

function quickBarHtml(t) {
  return `<div class="quick">
    <button type="button" class="qbtn ${t.watched ? 'on' : ''}" data-act="d-watch" aria-pressed="${!!t.watched}">${t.watched ? ICON.check + ' Watched' : ICON.eye + ' Mark watched'}</button>
    <button type="button" class="qbtn ${t.interested ? 'on fav' : ''}" data-act="d-fav" aria-pressed="${!!t.interested}">${t.interested ? '♥ Interested' : '♡ Interested'}</button>
    ${t.trailer_key ? `<button type="button" class="qbtn" data-act="d-trailer" data-k="${esc(t.trailer_key)}" data-t="${esc(t.title)}">▶ Trailer</button>` : ''}
    ${tonight.ratingsHtml(t)}
  </div>`;
}

function progressPanelHtml(t) {
  if (t.type !== 'show') return '';
  const eps = t.episodes || [];
  if (!eps.length) return `<div class="pg"><b>Your progress</b><span class="muted">Add seasons and episodes below to track where you are.</span></div>`;
  const s = t.prog_season || 1, e = t.prog_episode || 0;
  const nx = nextEp(t);
  const done = epsDone(t), total = eps.reduce((a, b) => a + b, 0);
  return `<div class="pg">
    <div class="pg-head"><b>Your progress</b><span class="muted mono">${t.watched ? 'Finished' : t.prog_season ? `${done} of ${total} episodes` : 'Not started'}</span></div>
    <div class="prog-track big"><i style="width:${t.watched ? 100 : total ? Math.round(100 * done / total) : 0}%"></i></div>
    <div class="pg-row">
      <label>Season <select class="fld" data-pg="s">${eps.map((n, i) => `<option value="${i + 1}" ${i + 1 === s ? 'selected' : ''}>${i + 1}</option>`).join('')}</select></label>
      <label>Last episode watched <select class="fld" data-pg="e">${Array.from({ length: Math.max(eps[s - 1] || 1, 1) }, (_, i) => `<option value="${i + 1}" ${i + 1 === e ? 'selected' : ''}>${i + 1}</option>`).join('')}</select></label>
      <button type="button" class="btn sm" data-act="prog-set">Set</button>
    </div>
    <div class="btns">
      ${nx && !t.watched ? `<button type="button" class="btn pri sm" data-act="prog-next">${t.prog_season ? `Watched S${nx.s} E${nx.e}` : 'Start: watched S1 E1'}</button>` : ''}
      ${t.prog_season ? '<button type="button" class="btn sm" data-act="prog-clear">Reset progress</button>' : ''}
    </div>
  </div>`;
}

function indiaHtml(t, prov) {
  const codes = indiaCodes(t);
  const rent = (t.india && t.india.rent) || [];
  if (!codes.length && !rent.length && !prov.length) return t.india && t.india.status === 'not_yet' ? '<dt>Streaming in India</dt><dd>Not streaming in India yet</dd>' : '';
  const chips = codes.map((c) => { const x = svcBy(c) || { name: c }; return `<span class="svc ${x.free ? 'free' : ''}" style="--c:${esc(x.colour || '#888')}">${esc(x.name)}${x.free ? ' · free' : ''}</span>`; }).join('');
  return `<dt>Streaming in India</dt><dd>${chips || esc(prov.join(', '))}${rent.length ? `<div class="muted" style="margin-top:6px">Rent or buy: ${esc(rent.join(', '))}</div>` : ''}${t.india && t.india.note ? `<div class="muted" style="margin-top:4px">${esc(t.india.note)}</div>` : ''}</dd>`;
}

function listsHtml(t) {
  const ids = (S.data.list_items || []).filter((x) => x[1] === t.id).map((x) => x[0]);
  const ls = (S.data.lists || []).filter((l) => ids.includes(l.id));
  return ls.length ? `<dt>On your lists</dt><dd>${ls.map((l) => `<a href="#/horror/${l.year}" data-act="close">${esc(l.name)}</a>`).join(', ')}</dd>` : '';
}

function renderDetail() {
  const { t, draft } = P;
  const p = platBy(t.platform);
  const links = [
    t.tmdb_id && [`https://www.themoviedb.org/${t.tmdb_type}/${t.tmdb_id}`, 'TMDB'],
    t.trakt_slug && [`https://trakt.tv/${t.tmdb_type === 'tv' ? 'shows' : 'movies'}/${t.trakt_slug}`, 'Trakt'],
    t.tvmaze_id && [`https://www.tvmaze.com/shows/${t.tvmaze_id}`, 'TVmaze'],
    t.imdb_id && [`https://www.imdb.com/title/${t.imdb_id}/`, 'IMDb'],
    t.providers && t.providers.link && [t.providers.link, 'Where to watch (IN)'],
  ].filter(Boolean);
  const prov = t.providers ? [...new Set([...(t.providers.flatrate || []), ...(t.providers.free || []), ...(t.providers.ads || [])])] : [];
  const reviewsHtml = (t.reviews || []).filter((r) => ['diff', 'platform', 'franchise'].includes(r.kind)).map((r) => `<div class="callout warn">
      <span style="color:var(--warning);display:flex;margin-top:2px">${ICON.warn}</span>
      <div class="grow">${reviewLine(r)}</div>
      <div class="btns"><button class="btn sm" type="button" data-act="rv-accept" data-rid="${r.id}">${r.kind === 'diff' ? 'Use TMDB' : 'Accept'}</button>
      <button class="btn sm" type="button" data-act="rv-dismiss" data-rid="${r.id}">${r.kind === 'diff' ? 'Keep mine' : 'Dismiss'}</button></div></div>`).join('');
  const other = (t.reviews || []).filter((r) => !['diff', 'platform', 'franchise'].includes(r.kind));
  const a = airing(t);
  layer.querySelector('.panel').innerHTML = `
    <div class="hero-img" style="${t.backdrop_id ? `background-image:url('${img(t.backdrop_id)}')` : ''}">${closeBtn('x')}</div>
    <div class="pin" style="padding-top:0">
      <div class="detail-top">${posterHtml(t.poster_id, 'poster', t.title)}
        <div style="display:flex;flex-direction:column;gap:6px;min-width:0">
          <span style="display:flex;gap:8px;align-items:center">${p ? logo(p, 18, logoW(p, 14) === 14 ? 18 : 38) : ''}<span class="muted" style="font-size:13px">${esc([t.type === 'show' ? 'Show' : t.type === 'movie' ? 'Movie' : '', t.years, t.runtime ? `${t.runtime} min` : ''].filter(Boolean).join(' · '))}</span></span>
          <h2 class="disp">${esc(t.title)}</h2>
          ${t.tmdb_title && t.tmdb_title !== t.title ? `<span class="muted" style="font-size:13px">TMDB: ${esc(t.tmdb_title)}</span>` : ''}
        </div></div>
      ${quickBarHtml(t)}
      ${progressPanelHtml(t)}
      ${t.tagline ? `<p class="note" style="font-style:italic">${esc(t.tagline)}</p>` : ''}
      ${t.overview ? `<p style="margin:0;line-height:1.55;font-size:14.5px">${esc(t.overview)}</p>` : ''}
      ${a ? `<div class="callout"><span class="dot ${a.live ? '' : 'soon'}" style="margin-top:6px" aria-hidden="true"></span><div class="grow"><b>${a.live ? 'Airing now' : 'Coming up'}</b> · ${esc(a.what)} on ${esc(fmtDay(a.date))} (${a.days === 0 ? 'today' : `in ${a.days} day${a.days === 1 ? '' : 's'}`}) <span class="muted">· ${esc(a.source)}</span></div></div>` : ''}
      <dl class="kv">
        ${t.tmdb_rating ? `<dt>TMDB rating</dt><dd>★ ${t.tmdb_rating.toFixed(1)}</dd>` : ''}
        ${t.trakt_rating ? `<dt>Trakt rating</dt><dd>★ ${(t.trakt_rating).toFixed(1)} <span class="muted">(${(t.trakt_votes || 0).toLocaleString('en-IN')} votes)</span></dd>` : ''}
        ${t.tmdb_genres && t.tmdb_genres.length ? `<dt>TMDB genres</dt><dd>${esc(t.tmdb_genres.join(', '))}</dd>` : ''}
        ${t.networks && t.networks.length ? `<dt>Original network</dt><dd>${esc(t.networks.join(', '))}</dd>` : ''}
        ${t.rt_score != null ? `<dt>Tomatometer</dt><dd>${t.rt_score}%</dd>` : ''}
        ${indiaHtml(t, prov)}
        ${listsHtml(t)}
        ${t.tmdb_status ? `<dt>Status</dt><dd>${esc(t.tmdb_status)}</dd>` : ''}
        <dt>Source</dt><dd>${esc(t.source)}</dd>
        <dt>TMDB match</dt><dd>${esc({ matched: 'Matched', pending: 'Waiting to sync', review: 'Needs your pick', none: 'Not found on TMDB', skipped: 'Skipped', placeholder: 'Group entry' }[t.match_status] || t.match_status)}</dd>
      </dl>
      ${links.length ? `<div class="links">${links.map(([u, l]) => `<a href="${esc(u)}" target="_blank" rel="noopener">${esc(l)} ↗</a>`).join('')}</div>` : ''}
      ${reviewsHtml}
      ${other.length ? `<div class="callout warn"><span style="color:var(--warning);display:flex;margin-top:2px">${ICON.warn}</span><div class="grow">${other.map(reviewLine).join('<br>')}</div><button class="btn sm" type="button" data-act="reviews">Open review</button></div>` : ''}
      ${S.data.firebase_mode ? '' : `<button type="button" class="fold-btn" data-act="d-edit" aria-expanded="${!!P.editOpen}"><span>Edit details</span><span aria-hidden="true">${P.editOpen ? '−' : '+'}</span></button>`}
      ${!S.data.firebase_mode && P.editOpen ? `${formHtml(draft)}
      <div class="btns" style="margin-top:6px">
        <button class="btn pri" type="button" data-act="save">Save changes</button>
        <button class="btn" type="button" data-act="refresh-one">${ICON.refresh} Refresh from APIs</button>
        <button class="btn" type="button" data-act="rematch">Change TMDB match</button>
        <button class="btn danger ${P.sure ? 'sure' : ''}" type="button" data-act="delete">${ICON.trash} ${P.sure ? 'Click again to delete' : 'Delete'}</button>
      </div>` : ''}
    </div>`;
}

// ---- add

function openAdd() {
  P = { kind: 'add', step: 'search', q: '', type: '', results: null, busy: false, pick: null,
    draft: { title: '', type: 'show', platform: '', label: 'MAX', years: '', episodes: [], notes: '', watched: false, airing_date: '', airing_note: '', tags: { franchise: [], genre: [], studio: [] } } };
  panelFrame('', { label: 'Add a title' });
  renderAdd();
  setTimeout(() => { const i = layer.querySelector('#addq'); if (i) i.focus(); }, 60);
}

function renderAdd() {
  const pane = layer.querySelector('.panel');
  if (P.step === 'search') {
    pane.innerHTML = `<div class="pin">
      <div class="ph-head"><h2 class="disp">Add a title</h2>${closeBtn()}</div>
      <p class="note">Search TMDB and pick the right one. Cover art, seasons and episodes are filled in for you and saved in your local database.</p>
      <form class="lbl-col" data-form="addsearch" style="gap:10px">
        <label class="search" style="max-width:none"><span class="ic" aria-hidden="true">${ICON.search}</span><span class="sr">Search TMDB</span>
          <input class="srch" id="addq" type="search" placeholder="e.g. Severance" value="${esc(P.q)}" autocomplete="off"></label>
        <div class="segs sm" role="group" aria-label="Type">${[['', 'Both'], ['show', 'Shows'], ['movie', 'Movies']].map(([k, l]) => `<button class="seg ${P.type === k ? 'on' : ''}" type="button" data-act="add-type" data-k="${k}">${l}</button>`).join('')}</div>
      </form>
      <div class="results" aria-live="polite">
        ${P.busy ? '<p class="note">Searching TMDB…</p>' : ''}
        ${P.results && !P.results.length ? '<p class="note">Nothing found on TMDB.</p>' : ''}
        ${(P.results || []).map((r, i) => `<button type="button" class="result" data-act="add-pick" data-i="${i}">
          ${r.poster ? `<img src="${tmdbImg(r.poster, 'w92')}" alt="" loading="lazy">` : `<span class="poster ph">${ICON.film}</span>`}
          <span class="rt"><b>${esc(r.title)}</b><span>${r.tmdb_type === 'tv' ? 'Show' : 'Movie'}${r.year ? ' · ' + r.year : ''}${S.data.titles.some((t) => t.tmdb_id === r.tmdb_id && t.tmdb_type === r.tmdb_type) ? ' · already in your collection' : ''}</span><span>${esc(r.overview)}</span></span></button>`).join('')}
      </div>
      <button type="button" class="ghost" data-act="add-manual">Not on TMDB? Enter it by hand</button>
    </div>`;
    const i = pane.querySelector('#addq');
    if (i) {
      i.addEventListener('input', () => { P.q = i.value; clearTimeout(P.timer); P.timer = setTimeout(addSearch, 380); });
    }
    return;
  }
  const pk = P.pick;
  const sug = pk && pk.suggestion;
  pane.innerHTML = `<div class="pin">
    <div class="ph-head"><button type="button" class="iconbtn sm" data-act="add-back" aria-label="Back to search">${ICON.back}</button><h2 class="disp" style="flex:1">${pk ? 'Check and save' : 'Add by hand'}</h2>${closeBtn()}</div>
    ${pk ? `<div style="display:flex;gap:14px">${pk.poster ? `<img class="poster" style="width:72px;height:108px" src="${tmdbImg(pk.poster, 'w185')}" alt="">` : ''}<p class="note" style="font-size:14px">${esc(pk.overview || '')}</p></div>` : ''}
    ${sug && P.draft.platform !== sug.platform ? `<div class="callout"><div class="grow">Suggested platform: <b>${esc(platBy(sug.platform)?.name || sug.platform)}${sug.label ? ' (' + esc(sug.label) + ')' : ''}</b><br><span class="muted">${esc(sug.reason)}</span></div>
      <button class="btn sm" type="button" data-act="add-usesug">Use it</button></div>` : ''}
    ${pk && !sug ? `<p class="note">No streaming premiere found on TMDB (for example a cinema release). Leave the platform empty, or pick one yourself.</p>` : ''}
    ${pk && pk.collection && !P.draft.tags.franchise.includes(pk.collection) ? `<div class="callout"><div class="grow">TMDB lists it in the series <b>${esc(pk.collection)}</b>.</div><button class="btn sm" type="button" data-act="add-usecoll">Add as franchise</button></div>` : ''}
    ${formHtml(P.draft)}
    <button class="add" type="button" data-act="add-save" style="justify-content:center;margin-top:8px">Save to collection</button>
  </div>`;
}

async function addSearch() {
  if (!P || P.kind !== 'add') return;
  const q = P.q.trim();
  if (q.length < 2) { P.results = null; renderAdd(); return; }
  P.busy = true; renderAddResultsOnly();
  try { P.results = await api('GET', `/api/tmdb/search?q=${encodeURIComponent(q)}${P.type ? '&type=' + P.type : ''}`); }
  catch (e) { toast(e.message, true); P.results = []; }
  P.busy = false;
  renderAddResultsOnly();
}

function renderAddResultsOnly() {
  const input = layer.querySelector('#addq');
  const pos = input ? input.selectionStart : null;
  renderAdd();
  const i2 = layer.querySelector('#addq');
  if (i2) { i2.focus(); if (pos != null) i2.setSelectionRange(pos, pos); }
}

// ---- review list

async function openReviews() {
  P = { kind: 'reviews', items: null, coll: {} };
  panelFrame(`<div class="pin"><div class="ph-head"><h2 class="disp">Review</h2>${closeBtn()}</div><p class="note">Loading…</p></div>`, { wide: true, label: 'Review list' });
  await loadReviews();
}

async function loadReviews() {
  try { P.items = await api('GET', '/api/reviews'); } catch (e) { toast(e.message, true); return; }
  S.reviewsOpen = P.items.length;
  renderReviews();
}

function renderReviews() {
  const items = P.items;
  const groups = [
    ['match', 'Pick the right TMDB match', 'These titles could not be matched with confidence. Pick one, or skip it to keep the title without TMDB data.'],
    ['placeholder', 'Group entries from Notion', 'These Notion lines name a whole series. Expand one into its films, or edit or delete it.'],
    ['duplicate', 'Possible duplicates', 'Two rows point to the same TMDB title. Keep one (tags and Watched are merged), or dismiss if they are different.'],
    ['platform', 'Platform suggestions', 'Where TMDB says the title premiered. Nothing changes until you accept.'],
    ['franchise', 'Franchise suggestions', 'TMDB lists these films in a series. Accept to add the franchise tag.'],
    ['diff', 'Differences from TMDB', 'Your value is kept unless you choose TMDB’s.'],
    ['trailer', 'Trailers that may not play', 'Check each one on YouTube. Until you mark a trailer broken, the carousel keeps using it as before.'],
  ];
  const fieldName = { title: 'Title', years: 'Years', episodes: 'Episodes per season', type: 'Type' };
  const parse = (v) => { if (typeof v !== 'string') return v; try { return JSON.parse(v); } catch { return v; } };
  const show = (v) => { v = parse(v); return Array.isArray(v) ? v.join(' · ') : v && typeof v === 'object' ? `${platBy(v.platform)?.name || v.platform}${v.label ? ' ' + v.label : ''}` : (v ?? '—'); };
  const row = (r) => {
    const poster = posterHtml(r.poster_id, 'poster', '');
    let what = '', btns = '';
    if (r.kind === 'match') {
      const cands = r.match_candidates || [];
      what = `<b>${esc(r.title)}</b><span class="muted">${esc([r.type, r.years].filter(Boolean).join(' · ') || 'No year')}</span>`;
      btns = `<label><span class="sr">Search TMDB for ${esc(r.title)}</span><input class="fld" style="min-height:34px;width:190px" type="search" data-rvq="${r.id}" value="${esc(P.coll['q' + r.id] ?? r.title)}"></label>
        <button class="btn sm" type="button" data-act="rv-search" data-rid="${r.id}">Search again</button><button class="btn sm" type="button" data-act="rv-dismiss" data-rid="${r.id}">Skip</button>`;
      const extra = (P.coll['s' + r.id] || null);
      const list = extra || cands;
      return `<div class="rv">${poster}<div class="what">${what}</div><div class="btns">${btns}</div>
        <div class="cands">${list.length ? list.map((c) => `<button type="button" class="cand" data-act="rv-pick" data-rid="${r.id}" data-type="${c.tmdb_type}" data-id="${c.tmdb_id}">
          ${c.poster ? `<img src="${tmdbImg(c.poster, 'w92')}" alt="" loading="lazy">` : `<span class="poster ph">${ICON.film}</span>`}
          <span><b>${esc(c.title)}</b><br><span class="muted">${c.tmdb_type === 'tv' ? 'Show' : 'Movie'}${c.year ? ' · ' + c.year : ''}</span></span></button>`).join('') : '<span class="note">No results. Try “Search again” with another spelling.</span>'}</div></div>`;
    }
    if (r.kind === 'placeholder') {
      const found = P.coll['c' + r.id];
      return `<div class="rv">${poster}<div class="what"><b>${esc(r.title)}</b><span class="muted">${esc(r.source || '')}</span></div>
        <div class="btns"><button class="btn sm" type="button" data-act="rv-coll" data-rid="${r.id}" data-q="${esc(r.title.replace(/\b(movies|films|specials)\b/i, '').trim())}">Find the series</button>
        <button class="btn sm" type="button" data-act="open" data-id="${r.title_id}">Edit</button></div>
        ${found ? `<div class="cands">${found.length ? found.map((c) => `<button type="button" class="cand" data-act="rv-expand" data-tid="${r.title_id}" data-cid="${c.id}" data-name="${esc(c.name)}">
          ${c.poster ? `<img src="${tmdbImg(c.poster, 'w92')}" alt="" loading="lazy">` : `<span class="poster ph">${ICON.film}</span>`}<span><b>${esc(c.name)}</b><br><span class="muted">Expand into films</span></span></button>`).join('') : '<span class="note">No film series found.</span>'}</div>` : ''}</div>`;
    }
    if (r.kind === 'duplicate') {
      what = `<b>${esc(r.title)}</b> <span class="muted">(${esc(r.years || '—')})</span><span class="vs">and <ins>${esc(r.other_title)}</ins> (${esc(r.other_years || '—')})</span>`;
      btns = `<button class="btn sm" type="button" data-act="rv-accept" data-rid="${r.id}" data-keep="${r.title_id}">Keep “${esc(r.title)}”</button>
        <button class="btn sm" type="button" data-act="rv-accept" data-rid="${r.id}" data-keep="${r.other_id}">Keep “${esc(r.other_title)}”</button>
        <button class="btn sm" type="button" data-act="rv-dismiss" data-rid="${r.id}">Not duplicates</button>`;
    } else if (r.kind === 'platform') {
      const s = parse(r.theirs);
      what = `<b>${esc(r.title)}</b><span class="vs">${r.mine ? `<s>${esc(show(r.mine))}</s> →` : 'No platform →'} <ins>${esc(show(s))}</ins></span><span class="muted">${esc(s.reason)}</span>`;
      btns = `<button class="btn sm" type="button" data-act="rv-accept" data-rid="${r.id}">Accept</button><button class="btn sm" type="button" data-act="rv-dismiss" data-rid="${r.id}">Dismiss</button>`;
    } else if (r.kind === 'trailer') {
      const ev = parse(r.theirs) || {};
      what = `<b>${esc(r.title)}</b><span class="vs">${esc(ev.reason || 'It may not play')}${ev.days ? ` (${ev.days.map(esc).join(', ')})` : ''}</span><a class="muted" href="https://www.youtube.com/watch?v=${encodeURIComponent(r.mine)}" target="_blank" rel="noopener">Open on YouTube ↗</a>`;
      btns = `<button class="btn sm" type="button" data-act="rv-dismiss" data-rid="${r.id}">Keep</button><button class="btn sm" type="button" data-act="rv-accept" data-rid="${r.id}">Mark broken</button>`;
    } else if (r.kind === 'franchise') {
      what = `<b>${esc(r.title)}</b><span class="vs">Add franchise <ins>${esc(r.theirs)}</ins></span>`;
      btns = `<button class="btn sm" type="button" data-act="rv-accept" data-rid="${r.id}">Add</button><button class="btn sm" type="button" data-act="rv-dismiss" data-rid="${r.id}">Dismiss</button>`;
    } else {
      what = `<b>${esc(r.title)}</b><span class="vs">${esc(fieldName[r.field] || r.field)}: yours <s>${esc(show(r.mine))}</s> · TMDB <ins>${esc(show(r.theirs))}</ins></span>`;
      btns = `<button class="btn sm" type="button" data-act="rv-dismiss" data-rid="${r.id}">Keep mine</button><button class="btn sm" type="button" data-act="rv-accept" data-rid="${r.id}">Use TMDB</button>`;
    }
    return `<div class="rv">${poster}<div class="what">${what}</div><div class="btns">${btns}</div></div>`;
  };
  const bulk = (ids, accept, dismiss) => ids.length > 1 ? `<div class="btns">
    ${accept ? `<button class="btn sm" type="button" data-act="rv-bulk" data-action="accept" data-ids="${ids.join(',')}">${esc(accept)}</button>` : ''}
    <button class="btn sm" type="button" data-act="rv-bulk" data-action="dismiss" data-ids="${ids.join(',')}">${esc(dismiss)}</button></div>` : '';
  let body = '';
  for (const [kind, title, help] of groups) {
    const rows = items.filter((r) => r.kind === kind);
    if (!rows.length) continue;
    if (kind === 'diff') {
      for (const f of ['title', 'years', 'episodes', 'type']) {
        const fr = rows.filter((r) => r.field === f);
        if (!fr.length) continue;
        body += `<section class="rv-group"><header><h3 class="disp">${esc(title)}: ${esc(fieldName[f])} <span class="cnt mono">${fr.length}</span></h3>
          ${bulk(fr.map((r) => r.id), 'Use TMDB for all', 'Keep mine for all')}</header><p class="note">${esc(help)}</p>${fr.map(row).join('')}</section>`;
      }
      continue;
    }
    const ids = rows.map((r) => r.id);
    body += `<section class="rv-group"><header><h3 class="disp">${esc(title)} <span class="cnt mono">${rows.length}</span></h3>
      ${['platform', 'franchise'].includes(kind) ? bulk(ids, 'Accept all', 'Dismiss all') : ''}</header><p class="note">${esc(help)}</p>${rows.map(row).join('')}</section>`;
  }
  layer.querySelector('.panel').innerHTML = `<div class="pin">
    <div class="ph-head"><h2 class="disp">Review <span class="cnt mono">${items.length}</span></h2>${closeBtn()}</div>
    <p class="note">Things TMDB found that differ from your data, and choices only you can make. Nothing changes without your click.</p>
    ${items.length ? body : '<div class="empty"><b class="disp">All clear</b><span>Nothing left to review.</span></div>'}
  </div>`;
}

// ------------------------------------------------------------ actions

/** Update where you are in a show; everything that shows the title redraws from the same record. */
async function progress(id, body) {
  try {
    const r = await api('POST', `/api/titles/${id}/progress`, body);
    const t = S.data.titles.find((x) => x.id === id);
    if (t) Object.assign(t, { prog_season: r.prog_season, prog_episode: r.prog_episode, prog_at: r.prog_at, watched: r.watched });
    toast(r.finished ? `Finished “${t ? t.title : 'the show'}”. Marked watched.` : r.prog_season ? `Up to S${r.prog_season} E${r.prog_episode}${t ? ` of ${t.title}` : ''}` : 'Progress cleared');
    const y = window.scrollY;
    if (P && P.kind === 'detail' && P.id === id) { P.t = { ...P.t, ...r }; P.draft.watched = r.watched; renderDetail(); }
    render(); window.scrollTo(0, y);
  } catch (e) { toast(e.message, true); }
}

async function toggleWatched(id) {
  const t = S.data.titles.find((x) => x.id === id);
  if (!t) return;
  t.watched = !t.watched;
  t.watched_at = t.watched ? new Date().toISOString() : null;
  if ($('#list')) refreshList({ calm: true });
  try {
    await api('POST', `/api/titles/${id}/watched`, { watched: t.watched }); await load({ calm: true });
    if ($('#tonight') && $('#list')) refreshList({ calm: true }); else render();   // never restart a playing carousel
  }
  catch (e) { t.watched = !t.watched; refreshList(); toast(e.message, true); }
}

const actions = {
  home: (el, ev) => { ev.preventDefault(); S.q = ''; go('home'); },
  nav: (el, ev) => { ev.preventDefault(); const v = el.dataset.v; if (v === 'universes') S.usub = null; if (v !== S.view) { S.plat = 'all'; S.tag = { franchise: '', genre: '', studio: '' }; S.lim = PAGE; } go(v); },
  'ep-next': (el, ev) => { ev.stopPropagation(); progress(+el.dataset.id, { action: 'next' }); },
  'prog-set': () => {
    const s = +layer.querySelector('[data-pg="s"]').value, e = +layer.querySelector('[data-pg="e"]').value;
    progress(P.id, { action: 'set', season: s, episode: e });
  },
  'prog-next': () => progress(P.id, { action: 'next' }),
  'prog-clear': () => progress(P.id, { action: 'clear' }),
  'd-edit': () => { if (P.editOpen) readForm(); P.editOpen = !P.editOpen; renderDetail(); },
  'd-watch': async () => {
    const id = P.id; const on = !P.t.watched;
    try {
      await api('POST', `/api/titles/${id}/watched`, { watched: on });
      const t = S.data.titles.find((x) => x.id === id); if (t) { t.watched = on; t.watched_at = on ? new Date().toISOString() : null; }
      P.t.watched = on; P.draft.watched = on; renderDetail(); const y = window.scrollY; render(); window.scrollTo(0, y);
      toast(on ? `Marked “${P.t.title}” watched` : 'Marked unwatched');
    } catch (e) { toast(e.message, true); }
  },
  'd-fav': async () => {
    const id = P.id; const on = !P.t.interested;
    try {
      await api('PATCH', `/api/titles/${id}`, { interested: on });
      const t = S.data.titles.find((x) => x.id === id); if (t) t.interested = on;
      P.t.interested = on; P.draft.interested = on; renderDetail(); const y = window.scrollY; render(); window.scrollTo(0, y);
    } catch (e) { toast(e.message, true); }
  },
  'f-fav': () => { readForm(); P.draft.interested = !P.draft.interested; rerenderForm(); },
  settings: () => go('settings'),
  horror: (el, ev) => { ev.preventDefault(); go('horror'); },
  universes: (el, ev) => { ev.preventDefault(); S.usub = null; go('universes'); },
  'plat-go': (el, ev) => {
    ev.preventDefault();
    Object.assign(S, { plat: el.dataset.p, kind: 'all', unw: false, q: '', lim: PAGE });
    go(el.getAttribute('href').includes('shows') ? 'shows' : 'movies');
  },
  plat: (el, ev) => {
    ev.preventDefault();
    S.plat = el.dataset.p; S.lim = PAGE;
    refreshList({ calm: false });
    if (el.classList.contains('tile')) $('#filters').scrollIntoView({ behavior: reduceMotion() ? 'auto' : 'smooth' });
  },
  kind: (el) => { S.kind = el.dataset.k; S.lim = PAGE; refreshList({ calm: false }); },
  unw: () => { S.unw = !S.unw; S.lim = PAGE; refreshList({ calm: false }); },
  more: () => { S.lim += PAGE; refreshList({ calm: true }); },
  open: (el) => openDetail(+el.dataset.id),
  watch: (el, ev) => { ev.stopPropagation(); toggleWatched(+el.dataset.id); },
  fav: async (el, ev) => {
    ev.stopPropagation();
    const id = +el.dataset.id, t = S.data.titles.find((x) => x.id === id);
    if (!t) return;
    const on = !t.interested;
    const paint = (v) => document.querySelectorAll(`.fav-btn[data-id="${id}"]`).forEach((b) => {
      b.classList.toggle('on', v); b.setAttribute('aria-pressed', v);
      b.setAttribute('aria-label', `${v ? 'Remove from Interested' : 'Add to Interested'}: ${t.title}`); b.title = v ? 'Interested. Click to remove' : 'Add to Interested';
    });
    t.interested = on; paint(on);
    const h = document.querySelector(`.tn-fav[data-id="${id}"]`); if (h) { h.classList.toggle('on', on); h.setAttribute('aria-pressed', on); }
    toast(on ? `Added “${t.title}” to Interested` : `Removed “${t.title}” from Interested`);
    try { await api('PATCH', `/api/titles/${id}`, { interested: on }); }
    catch (e) { t.interested = !on; paint(!on); toast(e.message, true); }
  },
  add: () => openAdd(),
  'd-trailer': (el) => tonight.playTrailer(el.dataset.k, el.dataset.t),
  'search-toggle': () => {
    const q = $('#q'); const l = q && q.closest('.search');
    if (!l) return;
    const open = !l.classList.contains('open') || !q.value;
    if (l.classList.contains('open') && !q.value) { l.classList.remove('open'); S.searchOpen = false; q.tabIndex = -1; return; }
    l.classList.add('open'); S.searchOpen = true; q.tabIndex = 0; q.focus();
  },
  'theme-toggle': (el) => {
    const t = theme() === 'dark' ? 'light' : 'dark';
    applyTheme(t);
    api('POST', '/api/settings', { theme: t }).catch(() => {});
    el.innerHTML = t === 'dark' ? ICON.sun : ICON.moon;
    el.setAttribute('aria-label', `Switch to ${t === 'dark' ? 'light' : 'dark'} mode`);
  },
  reviews: () => openReviews(),
  close: () => closePanel(),

  // form
  'f-type': (el) => { readForm(); P.draft.type = el.dataset.k; rerenderForm(); },
  'f-label': (el) => { readForm(); P.draft.label = el.dataset.k; rerenderForm(); },
  'f-season-add': () => { readForm(); P.draft.episodes.push(P.draft.episodes.at(-1) || 8); rerenderForm(); },
  'f-season-del': (el) => { readForm(); P.draft.episodes.splice(+el.dataset.i, 1); rerenderForm(); },
  'f-tag-del': (el) => { readForm(); P.draft.tags[el.dataset.k].splice(+el.dataset.i, 1); rerenderForm(); },
  'f-watched': () => { readForm(); P.draft.watched = !P.draft.watched; rerenderForm(); },

  save: async (el) => {
    readForm();
    el.disabled = true;
    try {
      await api('PATCH', `/api/titles/${P.id}`, payload(P.draft));
      toast('Saved');
      await load({ calm: true });
      render();
      await openDetail(P.id);
    } catch (e) { toast(e.message, true); el.disabled = false; }
  },
  delete: async () => {
    if (!P.sure) { readForm(); P.sure = true; renderDetail(); return; }
    try { await api('DELETE', `/api/titles/${P.id}`); closePanel(); toast('Deleted'); await load({ calm: true }); render(); }
    catch (e) { toast(e.message, true); }
  },
  'refresh-one': async () => {
    try { await api('POST', `/api/titles/${P.id}/refresh`); toast('Refreshing from TMDB, TVmaze and Trakt…'); pollSoon(); }
    catch (e) { toast(e.message, true); }
  },
  rematch: () => {
    const t = P.t;
    P = { kind: 'add', step: 'search', q: t.title, type: t.type || '', results: null, busy: false, pick: null, rematchId: t.id, draft: null };
    renderAdd(); addSearch();
  },

  // add
  'add-type': (el) => { P.type = el.dataset.k; addSearch(); },
  'add-manual': () => { P.step = 'form'; P.pick = null; P.draft.title = P.q; renderAdd(); },
  'add-back': () => { readForm(); P.step = 'search'; renderAdd(); },
  'add-pick': async (el) => {
    const r = P.results[+el.dataset.i];
    if (P.rematchId) {
      try { await api('POST', `/api/titles/${P.rematchId}/rematch`, { tmdb_type: r.tmdb_type, tmdb_id: r.tmdb_id }); toast('Match changed. Fetching details…'); closePanel(); pollSoon(); }
      catch (e) { toast(e.message, true); }
      return;
    }
    el.disabled = true;
    try {
      const pv = await api('GET', `/api/tmdb/preview?type=${r.tmdb_type}&id=${r.tmdb_id}`);
      P.pick = pv;
      Object.assign(P.draft, { title: pv.title, type: pv.type, years: pv.years || '', episodes: pv.episodes || [], platform: '', label: 'MAX' });
      P.step = 'form';
      renderAdd();
    } catch (e) { toast(e.message, true); el.disabled = false; }
  },
  'add-usesug': () => { readForm(); P.draft.platform = P.pick.suggestion.platform; P.draft.label = P.pick.suggestion.label || 'MAX'; renderAdd(); },
  'add-usecoll': () => { readForm(); P.draft.tags.franchise.push(P.pick.collection); renderAdd(); },
  'add-save': async (el) => {
    readForm();
    const body = payload(P.draft);
    if (P.pick) body.tmdb = { type: P.pick.tmdb_type, id: P.pick.tmdb_id };
    el.disabled = true;
    try {
      const t = await api('POST', '/api/titles', body);
      closePanel();
      toast(`Added ${t.title}. Fetching cover art…`);
      Object.assign(S, { plat: t.platform || 'all', kind: 'all', unw: false, q: '', tag: { franchise: '', genre: '', studio: '' }, sort: 'added', lim: PAGE });
      await load();
      render();
      pollSoon();
    } catch (e) { toast(e.message, true); el.disabled = false; }
  },

  // review
  'rv-accept': async (el) => resolveReview(el, 'accept', el.dataset.keep ? { keep: +el.dataset.keep } : {}),
  'rv-dismiss': async (el) => resolveReview(el, 'dismiss', {}),
  'rv-pick': async (el) => resolveReview(el, 'accept', { tmdb_type: el.dataset.type, tmdb_id: +el.dataset.id }),
  'rv-bulk': async (el) => {
    el.disabled = true;
    try {
      const r = await api('POST', '/api/reviews/bulk', { action: el.dataset.action, ids: el.dataset.ids.split(',').map(Number) });
      toast(`${r.done} done${r.failed.length ? `, ${r.failed.length} could not be applied: ${r.failed[0].error}` : ''}`, !!r.failed.length);
      await afterReview();
    } catch (e) { toast(e.message, true); el.disabled = false; }
  },
  'rv-search': async (el) => {
    const rid = el.dataset.rid;
    const q = (layer.querySelector(`[data-rvq="${rid}"]`) || {}).value || '';
    if (!q.trim()) return;
    P.coll['q' + rid] = q;
    el.disabled = true;
    try { P.coll['s' + rid] = await api('GET', `/api/tmdb/search?q=${encodeURIComponent(q.trim())}`); renderReviews(); }
    catch (e) { toast(e.message, true); el.disabled = false; }
  },
  'rv-coll': async (el) => {
    try { P.coll['c' + el.dataset.rid] = await api('GET', `/api/tmdb/collections?q=${encodeURIComponent(el.dataset.q)}`); renderReviews(); }
    catch (e) { toast(e.message, true); }
  },
  'rv-expand': async (el) => {
    el.disabled = true;
    try {
      const r = await api('POST', `/api/titles/${el.dataset.tid}/expand`, { collection_id: +el.dataset.cid });
      toast(`${el.dataset.name}: ${r.added} films added`);
      await afterReview();
    } catch (e) { toast(e.message, true); el.disabled = false; }
  },
};

async function resolveReview(el, action, body) {
  el.disabled = true;
  try {
    await api('POST', `/api/reviews/${el.dataset.rid}/${action}`, body);
    if (P && P.kind === 'detail') {
      await load({ calm: true }); render(); await openDetail(P.id); return;
    }
    await afterReview();
  } catch (e) { toast(e.message, true); el.disabled = false; }
}

async function afterReview() {
  await loadReviews();
  await load({ calm: true });
  render();
  pollSoon();
}

function rerenderForm() {
  if (P.kind === 'detail') renderDetail(); else renderAdd();
}

// ------------------------------------------------------------ events

document.addEventListener('click', (ev) => {
  const el = ev.target.closest('[data-act]');
  if (!el || el.tagName === 'SELECT') return;
  const fn = actions[el.dataset.act] || settings.actions[el.dataset.act] || horror.actions[el.dataset.act] || tonight.actions[el.dataset.act] || universes.actions[el.dataset.act] || triage.actions[el.dataset.act] || database.actions[el.dataset.act];
  if (fn) fn(el, ev, ctx);
});
document.addEventListener('change', (ev) => {
  const el = ev.target;
  if (el.dataset.pg === 's' && P && P.t) {
    // Season picked: offer that season's episodes.
    const n = (P.t.episodes || [])[+el.value - 1] || 1;
    const e = layer.querySelector('[data-pg="e"]');
    if (e) e.innerHTML = Array.from({ length: n }, (_, i) => `<option value="${i + 1}">${i + 1}</option>`).join('');
    return;
  }
  if (el.dataset.act === 'hs-sort') { horror.actions['hs-sort'](el, ev, ctx); return; }
  if (el.dataset.act === 'tag') { S.tag[el.dataset.k] = el.value; S.lim = PAGE; refreshList({ calm: false }); }
  else if (el.dataset.act === 'sort') { S.sort = el.value; S.lim = PAGE; refreshList({ calm: false }); }
  else if (el.dataset.f === 'platform' && P && P.draft) { readForm(); rerenderForm(); }
  else if (settings.changes[el.dataset.act]) settings.changes[el.dataset.act](el, ev, ctx);
});
document.addEventListener('keydown', (ev) => {
  if (ev.key === 'Escape' && P) { closePanel(); return; }
  if (ev.key === '/' && !P && !/^(INPUT|TEXTAREA|SELECT)$/.test(ev.target.tagName)) { ev.preventDefault(); const q = $('#q'); if (q && !q.closest('.search').classList.contains('open')) actions['search-toggle'](); else if (q) q.focus(); return; }
  if (ev.key === 'Escape' && ev.target.id === 'q' && !ev.target.value) { actions['search-toggle'](); ev.target.blur(); return; }
  const rvq = ev.target.closest && ev.target.closest('[data-rvq]');
  if (rvq && ev.key === 'Enter') { ev.preventDefault(); actions['rv-search'](layer.querySelector(`[data-act="rv-search"][data-rid="${rvq.dataset.rvq}"]`)); return; }
  const tin = ev.target.closest && ev.target.closest('[data-tagin]');
  if (tin && ev.key === 'Enter') { ev.preventDefault(); readForm(); rerenderForm(); const again = layer.querySelector(`[data-tagin="${tin.dataset.tagin}"]`); if (again) again.focus(); return; }
  const card = ev.target.closest && ev.target.closest('article.pc');
  if (card && (ev.key === 'Enter' || ev.key === ' ') && ev.target === card) { ev.preventDefault(); openDetail(+card.dataset.id); return; }
  // Remote-style grid: arrows move between cards (row by row), W marks watched, N logs the next episode.
  if (card && ev.target === card) {
    const cards = [...document.querySelectorAll('.grid article.pc')];
    const i = cards.indexOf(card);
    const cols = Math.max(1, Math.round(card.closest('.grid').clientWidth / card.getBoundingClientRect().width));
    const step = { ArrowRight: 1, ArrowLeft: -1, ArrowDown: cols, ArrowUp: -cols }[ev.key];
    if (step) {
      const nx = cards[i + step];
      if (nx) { ev.preventDefault(); nx.focus({ preventScroll: true }); nx.scrollIntoView({ behavior: reduceMotion() ? 'auto' : 'smooth', block: 'nearest' }); }
      else if (step > 0 && ev.key === 'ArrowDown' && $('[data-act="more"]')) { ev.preventDefault(); actions.more(); setTimeout(() => { const c2 = document.querySelectorAll('.grid article.pc')[i + step]; if (c2) c2.focus(); }, 50); }
      return;
    }
    if (ev.key === 'w' || ev.key === 'W') { ev.preventDefault(); const id = +card.dataset.id; toggleWatched(id).then(() => { const c = document.querySelector(`.grid article.pc[data-id="${id}"]`); if (c) c.focus({ preventScroll: true }); }); return; }
    if ((ev.key === 'n' || ev.key === 'N') && card.querySelector('[data-act="ep-next"]')) { ev.preventDefault(); progress(+card.dataset.id, { action: 'next' }); }
  }
});
document.addEventListener('submit', (ev) => { ev.preventDefault(); if (P && P.kind === 'add') addSearch(); });

// ------------------------------------------------------------ routing + polling

function parseHash() {
  const h = location.hash || '';
  if (h === '#/settings') return { view: 'settings', sub: null };
  const m = h.match(/^#\/horror(?:\/([\w-]+))?$/);
  if (m) return { view: 'horror', sub: m[1] || null };
  const u = h.match(/^#\/universes(?:\/([\w-]+))?$/);
  if (u) return { view: 'universes', sub: u[1] || null };
  if (h === '#/database') return { view: 'database', sub: null };
  if (h === '#/movies') return { view: 'movies', sub: null };
  if (h === '#/shows') return { view: 'shows', sub: null };
  if (h === '#/more') return { view: 'more', sub: null };
  return { view: 'home', sub: null };
}

function go(view) {
  if (view === 'home' && S.view !== 'home') tonight.reshuffle();   // a fresh order each time you come back
  S.view = view;
  if (view === 'horror') S.hsub = null;   // the hub opens on the section you used last
  const hash = view === 'settings' ? '#/settings' : view === 'horror' ? '#/horror' : view === 'universes' ? (S.usub ? `#/universes/${S.usub}` : '#/universes')
    : view === 'movies' ? '#/movies' : view === 'shows' ? '#/shows' : view === 'more' ? '#/more' : view === 'database' ? '#/database' : '#/';
  if (view === 'home' || view === 'more') S.kind = 'all';
  if (location.hash !== hash) history.pushState(null, '', hash);
  window.scrollTo(0, 0);
  S.calm = false;
  render();
}
window.addEventListener('popstate', () => { const r = parseHash(); S.view = r.view; S.hsub = r.sub; S.usub = r.view === 'universes' ? r.sub : null; render(); });

let pollTimer;
async function poll() {
  clearTimeout(pollTimer);
  try {
    const st = await api('GET', '/api/status');
    const wasRunning = S.enrich && S.enrich.running;
    S.enrich = st.enrich;
    const changed = st.version !== S.lastVersion || st.images !== S.lastImages || st.reviews_open !== S.reviewsOpen;
    S.reviewsOpen = st.reviews_open;
    const finished = wasRunning && !st.enrich.running;
    if (browsing() && S.lastVersion !== null && (finished || (changed && Date.now() - S.lastListRefresh > 10000))) {
      // While a sync runs only the cards and header update (new posters appear); the rest redraws once it finishes.
      S.lastListRefresh = Date.now();
      await load({ calm: true });
      // Home: only the shelves update, so the carousel (and its trailer) is never restarted by a background refresh.
      if (S.view === 'home' && !$('#list')) { tonight.refreshRows(ctx); repaintHeader(); }
      else if (finished && !P && !$('#tonight')) { const y = window.scrollY; render(); window.scrollTo(0, y); }
      else { refreshList({ calm: true }); repaintHeader(); }
    } else if (S.data.firebase_mode && changed && S.lastVersion !== null && !P && S.view !== 'settings') {
      await load({ calm: true });
      const y = window.scrollY; render(); window.scrollTo(0, y);
    } else if (browsing()) {
      repaintHeader();
    }
    S.lastVersion = st.version; S.lastImages = st.images;
    if (S.view === 'settings') settings.onStatus(st);
  } catch (e) { /* server restarting; try again */ }
  pollTimer = setTimeout(poll, S.enrich && S.enrich.running ? 4000 : 20000);
}
function pollSoon() { clearTimeout(pollTimer); pollTimer = setTimeout(poll, 1500); }

function repaintHeader() {
  const h = $('header.top');
  if (!h) return;
  const q = $('#q'), focused = document.activeElement === q, pos = q ? q.selectionStart : null;
  const nav = h.nextElementSibling;
  if (nav && nav.classList.contains('mainnav')) nav.remove();
  h.outerHTML = headerHtml().replace('class="top drop"', 'class="top"');
  bindSearch();
  if (focused) { const q2 = $('#q'); q2.focus(); if (pos != null) q2.setSelectionRange(pos, pos); }
}

// Shared with settings.js
const ctx = { S, api, toast, load, render, go, headerHtml, openDetail: (id) => openDetail(id), progress: (id, b) => progress(id, b), airing: (t) => airing(t), nextEp, epsDone, openReviews: () => openReviews(), bindSearch: () => bindSearch(), pollSoon, plats, platBy };

(async function start() {
  try {
    await load();
    await new Promise((ok) => setTimeout(ok, (window.bootWait || 0) - performance.now()));   // the loading screen's 10 s
    const r = parseHash();
    S.view = r.view; S.hsub = r.sub; S.usub = r.view === 'universes' ? r.sub : null;
    render();
    poll();
  } catch (e) {
    app.innerHTML = `<div class="wrap"><div class="empty"><b class="disp">Can’t reach the app server</b><span>${esc(e.message)}</span></div></div>`;
  }
  const boot = document.getElementById('boot');   // lift the loading screen away
  if (boot) { boot.classList.add('out'); setTimeout(() => boot.remove(), 800); }
})();
