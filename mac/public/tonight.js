// "Tonight": the launcher at the top of the home page. A playlist of big picks (each knows ahead whether it plays a trailer) and rows of posters
// built from what's unwatched and streaming in India. Arrow keys move between posters like a TV remote.
import { favHtml, esc, api, toast, img, posterHtml, reduceMotion } from './util.js';

const ls = (k, v) => { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (e) { return null; } };
const T = { pickId: null, seen: [], overview: new Map(), ctx: null, slides: [], idx: 0, hold: false, suspended: null, dipped: false,
  soundBlocked: false, blurred: false, keep: new Set(),
  scope: 'all', rounds: {} };   // scope: which page's carousel (all, movie, show, horror); each keeps its own round   // keep: titles marked seen this session, left in place until the app is next opened
// A pick without a trailer stays SLIDE_MS. One with a trailer plays it (revealed once YouTube's own sign has gone), fades out
// before the end, and AFTER_TRAILER later the next pick shows. See the engine further down.
const SLIDE_MS = 8000, AFTER_TRAILER = 3000, SLIDES = 8;
// Movies and shows take turns in the carousel, roughly 5 to 3.
const MIX = ['movie', 'show', 'movie', 'movie', 'show', 'movie', 'show', 'movie'];
// Slots kept for titles you marked Interested (when there are any left).
const FAV = [true, false, false, true, false, false, true, false];
// Picks already shown in the hero, remembered across reloads so the same few don't keep coming back.
let shown = []; try { shown = JSON.parse(ls('tn-shown') || '[]'); } catch (e) { shown = []; }
const remember = (id) => { if (!id) return; shown = [id, ...shown.filter((x) => x !== id)].slice(0, 400); ls('tn-shown', JSON.stringify(shown)); };

// ------------------------------------------------------------ data helpers

const D = () => T.ctx.S.data;
const svcs = () => D().services || [];
const svc = (c) => svcs().find((s) => s.code === c);
const year = (t) => parseInt(t.years, 10) || null;
const thisYear = () => +(D().today || '').slice(0, 4) || new Date().getFullYear();
const released = (t) => !year(t) || year(t) <= thisYear();
const isHorror = (t) => t.tags.genre.includes('Horror');
/** Indian services for a title: Horror.html's checked list first, else TMDB's. */
const codes = (t) => (t.india && t.india.status === 'streaming' ? t.india.subs || [] : (t.ott || []));
const free = (t) => codes(t).filter((c) => (svc(c) || {}).free);
const watchable = (t) => codes(t).length > 0;
const score = (t) => (t.score ?? 50) / 10;   // the hidden combined score (server side), 0 to 10
const candidates = () => D().titles.filter((t) => (!t.watched || T.keep.has(t.id)) && !t.placeholder && released(t) && t.type && t.avail);

/** The pool tonight's pick comes from: streaming or free first, then anything unwatched. */
const animated = (t) => (t.tmdb_genres || []).includes('Animation') || t.tags.genre.includes('Animation') || t.tags.genre.includes('Anime');
const inScope = (t) => T.scope === 'all' || (T.scope === 'horror' ? isHorror(t) : t.type === T.scope);
/** The type wanted for the nth pick: Home and Horror alternate movies and shows (MIX); Movies and TV shows are one type. */
const typeAt = (n) => (T.scope === 'movie' || T.scope === 'show' ? T.scope : MIX[n % MIX.length]);
function pool(type) {
  const base = candidates().filter((t) => !t.watched && !animated(t) && inScope(t) && (!type || t.type === type));
  // Streaming or free-with-ads first, then anything.
  const ready = base.filter(watchable);
  return (ready.length ? ready : base)
    .map((t) => ({ t, w: (t.interested ? 7 : 0) + score(t) / 2 + (isHorror(t) ? 0.5 : 0) + (t.backdrop_id ? 1 : 0) + (t.trailer_key && t.trailer_ok !== 0 ? 0.5 : 0) }))
    .sort((a, b) => b.w - a.w);
}

function choose(skip = [], type = null, fav = false) {
  const ok = (x) => !skip.includes(x.t.id) && (!fav || x.t.interested);
  let all = pool(type).filter(ok);
  if (!all.length && type && type !== T.scope) all = pool().filter(ok);
  if (!all.length && fav) return choose(skip, type, false);
  // Skip what was shown lately; once everything has been shown, start over.
  const recent = shown.slice(0, 40);
  const fresh = all.filter((x) => !recent.includes(x.t.id));
  const p = (fresh.length ? fresh : all).slice(0, 40);
  if (!p.length) return null;
  // Weighted random among the strongest, so "next" feels like a shuffle but stays good.
  const total = p.reduce((a, x) => a + x.w * x.w, 0);
  let r = Math.random() * total;
  for (const x of p) { r -= x.w * x.w; if (r <= 0) return x.t; }
  return p[0].t;
}

/** A handful of picks the hero rotates through, like a streaming home screen. */
function buildSlides() {
  const out = [];
  for (let k = 0; k < SLIDES; k++) { const n = choose([...out, ...T.seen], typeAt(k), FAV[k % FAV.length]); if (!n) break; out.push(n.id); }
  T.slides = out; T.idx = 0;
}
function current() {
  const ok = (id) => D().titles.find((x) => x.id === id) || null;   // seen this session stays until the app is next opened
  T.slides = T.slides.filter(ok);
  if (!T.slides.length) buildSlides();
  if (T.idx >= T.slides.length) T.idx = 0;
  T.pickId = T.slides[T.idx] || null;
  remember(T.pickId);
  return T.pickId ? ok(T.pickId) : null;
}

// ------------------------------------------------------------ rows

/** Shelves are shuffled each time you come to the home page, from a pool larger than they show, so it doesn't look the same every visit. */
let seed = Math.floor(Math.random() * 2 ** 31);
export function reshuffle() { seed = Math.floor(Math.random() * 2 ** 31); }
function shuffled(list, salt) {
  let x = (seed ^ (salt * 2654435761)) >>> 0;
  const rnd = () => { x = (x + 0x6D2B79F5) >>> 0; let t = x; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
  const a = list.slice();
  for (let i = a.length - 1; i > 0; i--) { const j = Math.floor(rnd() * (i + 1)); [a[i], a[j]] = [a[j], a[i]]; }
  return a;
}

function rows() {
  const c = candidates();
  const byScore = (a, b) => score(b) - score(a);
  const R = [];
  const fav = c.filter((t) => t.interested).sort(byScore);
  if (fav.length) R.push({ id: 'fav', title: 'You’re interested in', items: fav.map((t) => ({ t })) });
  // Franchise "what's next" lives in Universes and the Horror hub, so it isn't repeated here.
  const air = D().titles.filter((t) => t.avail).map((t) => ({ t, a: T.ctx.airing(t) })).filter((x) => x.a).sort((a, b) => a.a.date.localeCompare(b.a.date));
  if (air.length) R.push({ id: 'air', title: 'Airing now and coming up', items: air.map(({ t, a }) => ({ t, sub: a.days === 0 ? `${a.short} · today` : `${a.short} · in ${a.days}d` })) });
  const newH = c.filter((t) => isHorror(t) && year(t) >= thisYear() - 1 && watchable(t)).sort(byScore).slice(0, 60);
  if (newH.length) R.push({ id: 'newh', title: `New horror you can watch now`, items: newH.map((t) => ({ t })), link: `#/horror/${thisYear()}` });
  const shows = c.filter((t) => t.type === 'show' && !t.prog_season && (watchable(t) || t.platform)).sort(byScore).slice(0, 60);
  if (shows.length) R.push({ id: 'shows', title: 'Shows to start', items: shows.map((t) => ({ t })) });
  // One row per streaming service, best reviewed first; services with the most titles come first.
  (D().services || []).map((s) => ({ s, list: c.filter((t) => codes(t).includes(s.code)).sort(byScore).slice(0, 60) }))
    .sort((a, b) => b.list.length - a.list.length)
    .forEach(({ s, list }) => { if (list.length) R.push({ id: `svc:${s.code}`, title: `Streaming on ${s.name}`, items: list.map((t) => ({ t })) }); });
  const added = c.slice().sort((a, b) => (b.created_at || '').localeCompare(a.created_at || '') || b.id - a.id).slice(0, 40);
  if (added.length) R.push({ id: 'added', title: 'Just added to your collection', items: added.map((t) => ({ t })) });
  // A title shows in one row only (the first that claims it), so the rows don't repeat each other.
  const used = new Set();
  for (const r of R) {
    if (r.id === 'air') continue;
    r.items = r.items.filter(({ t }) => !used.has(t.id));
    r.items.forEach(({ t }) => used.add(t.id));
  }
  // Shuffle every shelf except the dated one; each keeps at most 24.
  R.forEach((r, i) => { if (r.id !== 'air') r.items = shuffled(r.items, i + 1).slice(0, 24); });
  return R.filter((r) => r.id === 'air' || r.id === 'fav' || r.items.length >= 4);
}

// ------------------------------------------------------------ markup

const runtime = (m) => (m ? `${m} min` : '');

/** IMDb and Rotten Tomatoes scores, each with its own mark. */
export function ratingsHtml(t) {
  const out = [];
  if (t.imdb_rating) out.push(`<span class="rt-badge imdb" title="IMDb rating${t.imdb_votes ? `, ${t.imdb_votes.toLocaleString()} votes` : ''}"><b>IMDb</b>${t.imdb_rating.toFixed(1)}</span>`);
  if (t.rt_score != null) out.push(`<span class="rt-badge rt ${t.rt_score >= 60 ? 'fresh' : 'rotten'}" title="Rotten Tomatoes Tomatometer: ${t.rt_score >= 60 ? 'Fresh' : 'Rotten'}"><img src="/icons/rt-${t.rt_score >= 60 ? 'fresh' : 'rotten'}.svg" alt="" width="16" height="16">${t.rt_score}%</span>`);
  return out.length ? `<span class="rt-badges">${out.join('')}</span>` : '';
}

// ------------------------------------------------------------ where to watch (titles.watch, from app/watchlinks.py)

const SVC_ICON = { NF: 'svc-NF.svg', JH: 'svc-JH.png', PV: 'svc-PV.svg', AP: 'svc-AP.svg', MU: 'svc-MU.svg', PX: 'svc-PX.svg' };
const KIND_LABEL = ['Streaming', 'Free', 'Streaming', 'Rent', 'Buy'];
/** One choice per service, best first: known streaming services, then free, then other streaming offers, then rent and buy. */
export function watchOffers(t) {
  const list = Array.isArray(t.watch) ? t.watch : [];
  const rank = (o) => { const s = o.code && svc(o.code);
    return o.type === 'flatrate' && s ? 0 : o.type === 'free' || o.type === 'ads' ? 1 : o.type === 'flatrate' ? 2 : o.type === 'rent' ? 3 : 4; };
  const seen = new Set(), urls = new Set(), out = [];
  const ranked = list.map((o) => ({ ...o, rank: rank(o) })).sort((a, b) => a.rank - b.rank);
  const streams = ranked.some((o) => o.rank <= 1 || (o.rank === 2 && o.code));   // renting only matters when it isn't streaming anywhere
  for (const o of ranked) {
    const k = o.code || o.pkg;
    if (seen.has(k) || urls.has(o.url) || (streams && o.rank >= 3)) continue;
    if (!o.code && o.rank === 2) continue;   // streaming offers the app doesn't know (phone-company bundles and the like)
    seen.add(k); urls.add(o.url);
    out.push({ ...o, label: (o.code && svc(o.code) || {}).name || o.name });
  }
  return out;
}
const svcIcon = (o, size = 20) => SVC_ICON[o.code]
  ? `<img class="tn-wico" src="/icons/${SVC_ICON[o.code]}" alt="" width="${size}" height="${size}">`
  : `<span class="tn-wico tn-wmono" aria-hidden="true">${esc((o.label || '?').replace(/[^A-Za-z0-9]/g, '').slice(0, 2).toUpperCase())}</span>`;
const PLAY = '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><path d="M7 4.8v14.4c0 .8.9 1.3 1.6.9l11.3-7.2c.6-.4.6-1.3 0-1.7L8.6 3.9C7.9 3.5 7 4 7 4.8z" fill="currentColor"/></svg>';

function watchHtml(t) {
  const offers = watchOffers(t);
  if (!offers.length) return '';
  const extra = (o) => (o.rank >= 3 ? ` · ${KIND_LABEL[o.rank]}` : '');
  if (offers.length === 1) {
    const o = offers[0];
    return `<a class="btn-watch" href="${esc(o.url)}" target="_blank" rel="noopener" data-act="tn-watch">${PLAY}<span>Watch on ${esc(o.label)}${esc(extra(o))}</span></a>`;
  }
  return `<div class="tn-wwrap">
    <button type="button" class="btn-watch" data-act="tn-wopen" aria-haspopup="listbox" aria-expanded="false">${PLAY}<span>Watch now</span>
      <span class="tn-wicons">${offers.slice(0, 3).map((o) => svcIcon(o, 18)).join('')}</span><svg class="tn-wchev" viewBox="0 0 24 24" width="14" height="14" aria-hidden="true"><path d="m6 9 6 6 6-6" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"/></svg></button>
    <div class="tn-wmenu" role="listbox" aria-label="Where to watch" hidden>
      ${offers.map((o) => `<a class="tn-wopt" role="option" href="${esc(o.url)}" target="_blank" rel="noopener" data-act="tn-watch">${svcIcon(o, 24)}<span class="tn-wname">${esc(o.label)}</span><span class="tn-wkind">${KIND_LABEL[o.rank]}</span></a>`).join('')}
    </div></div>`;
}

const HEART = '<svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true"><path d="M12 20.3s-7.6-4.6-9.3-9.2C1.5 7.8 3.6 4.6 7 4.6c2 0 3.6 1.1 5 2.9 1.4-1.8 3-2.9 5-2.9 3.4 0 5.5 3.2 4.3 6.5-1.7 4.6-9.3 9.2-9.3 9.2z"/></svg>';
const INFO = '<svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true"><circle cx="12" cy="12" r="9.2" fill="none" stroke="currentColor" stroke-width="1.8"/><path d="M12 10.6v6" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"/><circle cx="12" cy="7.4" r="1.35" fill="currentColor"/></svg>';

function rowHtml(r, ri) {
  return `<div class="tn-row" data-row="${ri}">
    <div class="tn-rhead"><h2 class="disp">${esc(r.title)} </h2>
      ${r.link ? `<a class="tn-link" href="${r.link}">See all</a>` : ''}
      <span class="tn-arrows"><button type="button" class="iconbtn sm" data-act="tn-scroll" data-dir="-1" aria-label="Scroll ${esc(r.title)} left">‹</button><button type="button" class="iconbtn sm" data-act="tn-scroll" data-dir="1" aria-label="Scroll ${esc(r.title)} right">›</button></span></div>
    <div class="tn-track" role="list">
      ${r.items.map(({ t, sub }, i) => `<div class="tn-item" role="listitem"><button type="button" class="tn-p" data-act="open" data-id="${t.id}" data-i="${i}" tabindex="${i === 0 ? 0 : -1}" aria-label="${esc(t.title)}${sub ? ', ' + esc(sub) : ''}. Enter for details, W to mark watched.">
        ${posterHtml(t.poster_id, 'tn-pimg', '')}
        <span class="tn-pt">${esc(t.title)}</span>
        <span class="tn-ps">${esc(sub || [year(t), t.rt_score != null ? `${t.rt_score}%` : t.tmdb_rating ? `★ ${t.tmdb_rating.toFixed(1)}` : ''].filter(Boolean).join(' · '))}</span>
      </button>${favHtml(t)}</div>`).join('')}
    </div>
  </div>`;
}

/** Shows you're partway through, most recent first. */
function continuing() {
  return D().titles.filter((t) => t.type === 'show' && !t.watched && t.prog_season && t.avail)
    .sort((a, b) => (b.prog_at || '').localeCompare(a.prog_at || ''));
}

/** "Continue watching": poster opens the show, the button under it logs the next episode. */
export function continueRowHtml(list, ctx) {
  if (ctx) T.ctx = ctx;
  const nextEp = T.ctx.nextEp, done = T.ctx.epsDone;
  return `<div class="tn-row tn-cont" data-row="c">
    <div class="tn-rhead"><h2 class="disp">Continue watching <span class="mono tn-n">${list.length}</span></h2></div>
    <div class="tn-track tn-ctrack" role="list">
      ${list.map((t, i) => { const nx = nextEp(t); const pct = t.total_episodes ? Math.round(100 * done(t) / t.total_episodes) : 0;
        return `<div class="tn-c" role="listitem">
        <button type="button" class="tn-p" data-act="open" data-id="${t.id}" data-i="${i}" tabindex="${i === 0 ? 0 : -1}" aria-label="${esc(t.title)}, up to season ${t.prog_season} episode ${t.prog_episode}">
          ${t.backdrop_id ? `<img class="tn-bimg" src="${img(t.backdrop_id)}" alt="" loading="lazy">` : posterHtml(t.poster_id, 'tn-bimg', '')}
          <span class="tn-cbar"><i style="width:${pct}%"></i></span>
          <span class="tn-pt">${esc(t.title)}</span>
          <span class="tn-ps">S${t.prog_season} E${t.prog_episode} done${nx ? ` · next S${nx.s} E${nx.e}` : ''}</span>
        </button>
        ${nx ? `<button type="button" class="tn-cbtn" data-act="ep-next" data-id="${t.id}">✓ Watched S${nx.s} E${nx.e}</button>` : ''}
      </div>`; }).join('')}
    </div>
  </div>`;
}

// ------------------------------------------------------------ the carousel: one hero that stays, whose parts change

function frontHtml(t) {
  if (!t) {
    return `<div class="tn-info"><span class="tn-eye">Tonight</span><h1 class="disp tn-title">Nothing left to pick</h1>
      <p class="tn-over">Everything in your collection is marked watched.</p></div>`;
  }
  const meta = [year(t), t.type === 'show' ? (t.seasons ? `${t.seasons} season${t.seasons > 1 ? 's' : ''}` : 'Series') : runtime(t.runtime)].filter(Boolean);
  const tags = [...t.tags.franchise, ...t.tags.genre].filter((g) => !(T.scope === 'horror' && g === 'Horror')).slice(0, 3);
  const ov = T.overview.get(t.id);
  const n = T.slides.length;
  return `<div class="tn-info">
      <span class="tn-eye">${{ movie: 'Movie pick', show: 'Show pick', horror: 'Horror pick' }[T.scope] || 'Tonight’s pick'}${tags.length ? ` · ${tags.map(esc).join(' · ')}` : ''}</span>
      <h1 class="disp tn-title">${esc(t.title)}</h1>
      <p class="tn-meta"><span class="mono">${meta.map(esc).join('  ·  ')}</span>${ratingsHtml(t)}</p>
      <p class="tn-over" id="tn-over">${ov ? esc(ov) : ''}</p>
      <div class="tn-btns">
        ${watchHtml(t)}
        <button type="button" class="tn-round tn-fav ${t.interested ? 'on' : ''}" data-act="tn-fav" data-id="${t.id}" aria-pressed="${!!t.interested}" aria-label="${t.interested ? 'Remove from Interested' : 'Add to Interested'}" title="${t.interested ? 'On your Interested list' : 'Add to Interested'}">${HEART}</button>
        <button type="button" class="tn-round tn-info-btn" data-act="open" data-id="${t.id}" aria-label="More info" title="More info">${INFO}</button>
        <button type="button" class="tn-round tn-seen ${t.watched ? 'on' : ''}" data-act="tn-watched" data-id="${t.id}" aria-pressed="${!!t.watched}" aria-label="${t.watched ? 'Seen. Mark not seen' : 'Mark seen'}" title="${t.watched ? 'Seen it' : 'Mark seen'}"><svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true"><path d="m5 12.5 4.5 4.5L19 7.5" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg></button>
      </div>
    </div>
    <div class="tn-poster">${posterHtml(t.poster_id, 'tn-pimg', t.title)}</div>
    ${n > 1 ? `<button type="button" class="tn-nav l" data-act="tn-prev" aria-label="Previous pick" tabindex="-1">‹</button>
    <button type="button" class="tn-nav r" data-act="tn-next" aria-label="Next pick" tabindex="-1">›</button>` : ''}`;
}
const heroLabel = () => `Tonight’s picks, ${T.idx + 1} of ${T.slides.length}. Left and right change the pick, Enter plays it.`;
function heroHtml(t) {
  return `<div class="tn-hero ${t ? '' : 'tn-empty'}" id="tn-hero" tabindex="0" role="region" aria-roledescription="carousel" aria-label="${heroLabel()}" data-title="${t ? esc(t.title) : ''}">
    <div class="tn-art" id="tn-art" aria-hidden="true" style="${t && t.backdrop_id ? `--bd:url('${img(t.backdrop_id)}')` : ''}"></div>
    <div class="tn-players" id="tn-players" aria-hidden="true"></div>
    <div class="tn-front" id="tn-front">${frontHtml(t)}</div>
  </div>`;
}

// ------------------------------------------------------------ the playlist: every pick knows its plan before it shows

const titleOf = (id) => D().titles.find((x) => x.id === id) || null;
/** A pick's plan: its trailer (unless you marked it broken in Review), or the still picture for SLIDE_MS. */
const planOf = (id) => { const t = titleOf(id); return t && t.trailer_key && t.trailer_ok !== 0 && !reduceMotion() ? t.trailer_key : null; };
const nextIdx = () => (T.idx + 1) % T.slides.length;
const prevIdx = () => (T.idx - 1 + T.slides.length) % T.slides.length;
/** Make sure there is a next pick to show (a round draws one more when it reaches its end). */
function ensureNext() {
  if (T.idx === T.slides.length - 1) {
    const n = choose(T.slides, typeAt(T.slides.length), FAV[T.slides.length % FAV.length]);
    if (n) T.slides.push(n.id);
  }
}

// ------------------------------------------------------------ YouTube players (hidden until really playing)

const ytSrc = (key, bg) => `https://www.youtube-nocookie.com/embed/${encodeURIComponent(key)}?playsinline=1&rel=0&iv_load_policy=3&modestbranding=1&enablejsapi=1&origin=${encodeURIComponent(location.origin)}`
  + (bg ? '&autoplay=0&mute=1&controls=0&disablekb=1&fs=0&cc_load_policy=0' : '&autoplay=1&fs=1');
function ytCommand(frame, func, args = []) {
  try { frame && frame.contentWindow.postMessage(JSON.stringify({ event: 'command', func, args }), '*'); } catch (e) { /* not ready */ }
}
const ytListen = (f) => { try { f.contentWindow.postMessage(JSON.stringify({ event: 'listening', id: 'tn' }), '*'); } catch (e) { /* ignore */ } };

const SIGN_S = 4.1;          // YouTube's pause sign stays 3.95 s after every start, resume or jump (measured); reveal after this
const START_AT = 900;        // a trailer pick starts its hidden player this long after it appears
const FADE = 1200;           // picture and sound fade together
const END_LEAD = 6;          // start fading this many seconds before the end, so YouTube's replay screen never comes
const NO_CONTACT = 12000, NO_START = 10000, STALL = 12000;   // ms of time on screen (paused while you are away)

const PL = new Map();        // title id -> player; kept only for the previous, current and next pick
const sendPlay = (p) => { ytListen(p.f); ytCommand(p.f, 'playVideo'); };

function makePlayer(id) {
  let p = PL.get(id);
  if (p && p.wrap.isConnected) return p;
  const key = planOf(id), host = document.getElementById('tn-players');
  if (!key || !host) return null;
  const wrap = document.createElement('div');
  wrap.className = 'tn-vid';
  const f = document.createElement('iframe');
  f.src = ytSrc(key, true); f.title = 'Trailer'; f.tabIndex = -1;
  f.allow = 'autoplay; encrypted-media; picture-in-picture';
  f.addEventListener('load', () => ytListen(f));
  wrap.appendChild(f); host.appendChild(wrap);
  p = { id, key, wrap, f, contact: false, state: null, t: 0, dur: 0, lf: 0, gateAt: Infinity, playing: false, shown: false,
    want: false, warm: 'no', vol: 0, volTimer: null, kickMs: 0, waitMs: 0, idleMs: 0, everPlayed: false, reported: new Set(), ended: false };
  PL.set(id, p);
  return p;
}
function dropPlayer(id) { const p = PL.get(id); if (!p) return; clearInterval(p.volTimer); p.wrap.remove(); PL.delete(id); }
/** Keep players only for the previous, current and next pick. */
function prunePlayers() {
  const keep = new Set([T.slides[prevIdx()], T.slides[T.idx], T.slides[nextIdx()]]);
  for (const id of [...PL.keys()]) if (!keep.has(id) || !PL.get(id).wrap.isConnected) dropPlayer(id);
}
/** Volume moves in 100 ms steps, so sound rises and falls with the picture. */
function volumeTo(p, target, ms) {
  clearInterval(p.volTimer);
  if (target > 0 && !T.soundBlocked) ytCommand(p.f, 'unMute');
  const from = p.vol, steps = Math.max(1, Math.round(ms / 100));
  let i = 0;
  p.volTimer = setInterval(() => {
    i += 1; p.vol = Math.round(from + (target - from) * (i / steps));
    ytCommand(p.f, 'setVolume', [p.vol]);
    if (i >= steps) { clearInterval(p.volTimer); if (p.vol === 0) ytCommand(p.f, 'mute'); }
  }, 100);
}
/** Ask a hidden player to play (again). It is shown only after SIGN_S of real playback. */
function startPlayer(p) {
  p.want = true; p.kickMs = 0; p.waitMs = 0; p.idleMs = 0; p.playing = false; p.gateAt = Infinity;
  ytCommand(p.f, 'setVolume', [0]); p.vol = 0;
  sendPlay(p);
}
/** Fade picture and sound out together, then pause, unseen. */
function hidePlayer(p, ms = FADE) {
  if (!p) return;
  p.want = false;
  p.wrap.classList.remove('on'); p.shown = false;
  volumeTo(p, 0, ms);
  setTimeout(() => { if (!p.want) ytCommand(p.f, 'pauseVideo'); }, ms);
}
function stopNow(p) {
  p.want = false; clearInterval(p.volTimer);
  p.wrap.classList.add('instant'); p.wrap.classList.remove('on'); p.shown = false;
  ytCommand(p.f, 'setVolume', [0]); ytCommand(p.f, 'mute'); ytCommand(p.f, 'pauseVideo'); p.vol = 0;
  setTimeout(() => p.wrap.classList.remove('instant'), 50);
}
function report(p, outcome, code) {
  if (p.reported.has(outcome)) return;
  p.reported.add(outcome);
  api('POST', '/api/trailer/report', { title_id: p.id, key: p.key, outcome, code }).catch(() => {});
}

// What YouTube tells each player, several times a second once "listening".
window.addEventListener('message', (e) => {
  let host = ''; try { host = new URL(e.origin).hostname; } catch (err) { return; }
  if (!/(^|\.)youtube(-nocookie)?\.com$/.test(host)) return;
  let p = null; for (const x of PL.values()) if (x.f.contentWindow === e.source) { p = x; break; }
  if (!p) return;
  let d; try { d = typeof e.data === 'string' ? JSON.parse(e.data) : e.data; } catch (err) { return; }
  if (!d) return;
  p.contact = true;
  if (d.event === 'onError') { onFail(p, 'error', typeof d.info === 'number' ? d.info : null); return; }
  const info = d.info && typeof d.info === 'object' ? d.info : {};
  const state = d.event === 'onStateChange' ? d.info : info.playerState;
  if (info.duration > 0) p.dur = info.duration;
  if (typeof info.videoLoadedFraction === 'number' && info.videoLoadedFraction > p.lf) { p.lf = info.videoLoadedFraction; p.waitMs = 0; }
  if (typeof info.currentTime === 'number') {
    if (info.currentTime > p.t + 0.04) { p.idleMs = 0; p.waitMs = 0; if (!p.everPlayed && p.want) { p.everPlayed = true; } }
    p.t = info.currentTime;
  }
  if (state != null) {
    if (state === 1 && !p.playing) { p.playing = true; p.gateAt = p.t + SIGN_S; }
    else if (state !== 1 && state !== 3) p.playing = false;
    // A browser that refuses sound pauses a video the moment it is unmuted: go back to silent and carry on.
    if (state === 2 && p.want && p.vol > 0) { T.soundBlocked = true; ytCommand(p.f, 'mute'); p.wrap.classList.remove('on'); p.shown = false; startPlayer(p); return; }
    p.state = state;
  }
  // Preload: once it has really played a little, pause it, unseen and buffered, until its turn.
  if (p.warm === 'warming' && p.t > 0.25) { p.warm = 'warm'; p.want = false; ytCommand(p.f, 'pauseVideo'); return; }
  if (p.id !== T.pickId || !p.want) return;
  if (p.playing && p.everPlayed) report(p, 'played');
  // Reveal only after SIGN_S of real playback, when YouTube's sign has gone.
  if (p.playing && !p.shown && !T.suspended && p.t >= p.gateAt && !(p.dur > 10 && p.t >= p.dur - END_LEAD)) {
    p.shown = true; p.wrap.classList.add('on');
    volumeTo(p, T.dipped ? 30 : 100, FADE);
    if (C.phase === 'starting') C.phase = 'playing';
  }
  // The end: fade out END_LEAD seconds before it, then pause before YouTube's replay screen.
  if ((C.phase === 'playing' || (C.phase === 'starting' && p.everPlayed)) && p.dur > 10 && p.t >= p.dur - END_LEAD) finishTrailer(p);
  else if (state === 0 && C.phase !== 'ending') finishTrailer(p);
});

// ------------------------------------------------------------ one clock for the current pick (pauses while you are away)

const C = { id: null, phase: 'idle', ms: 0, moveAt: SLIDE_MS };   // ms = time this pick has been on screen
let clock = null, lastTick = 0;
function tick() {
  const now = performance.now(), dt = Math.min(1000, now - lastTick); lastTick = now;
  if (!document.getElementById('tn-hero')) { clearInterval(clock); clock = null; return; }
  if (T.suspended || T.hold || T.slides.length < 1) return;
  C.ms += dt;
  const p = PL.get(C.id);
  if (C.phase === 'wait' && C.ms >= START_AT) {                    // trailer pick: start its hidden player
    if (p) { C.phase = 'starting'; startPlayer(p); } else C.phase = 'still';
  }
  if (C.phase === 'starting' && p && p.want) {
    p.kickMs += dt; p.waitMs += dt;
    if (!p.playing && p.kickMs >= 500) { p.kickMs = 0; sendPlay(p); }                       // it only takes commands once ready
    if (!p.contact && p.waitMs >= NO_CONTACT) onFail(p, 'nocontact');                        // never heard from it: our side, not the video
    else if (p.contact && !p.everPlayed && p.waitMs >= NO_START) onFail(p, 'nostart');       // talking, but not starting or loading
  }
  if (C.phase === 'playing' && p && p.want) {
    p.idleMs += dt;
    if (p.idleMs >= STALL) { report(p, 'stalled'); finishTrailer(p); }                       // stopped moving mid-play
  }
  if (T.slides.length > 1 && (C.phase === 'still' || C.phase === 'failed' || C.phase === 'after') && C.ms >= C.moveAt) slide(1);
  // Preload the next pick's trailer once this pick has settled.
  if (C.ms >= 1500 && (C.phase !== 'starting')) warmNext();
}
function onFail(p, outcome, code) {
  if (outcome !== 'nocontact') report(p, outcome, code);
  if (p.id !== C.id || C.phase === 'after' || C.phase === 'failed') { if (p.warm === 'warming') p.warm = 'failed'; return; }
  hidePlayer(p, p.shown ? FADE : 0);
  C.phase = 'failed'; C.moveAt = Math.max(SLIDE_MS, C.ms);   // the still picture, then on at 8 s (or now, if later)
}
function finishTrailer(p) {
  if (C.phase === 'ending' || C.phase === 'after') return;
  C.phase = 'ending';
  hidePlayer(p, FADE);
  p.ended = true;
  C.phase = 'after'; C.moveAt = C.ms + FADE + AFTER_TRAILER;
}
function warmNext() {
  if (T.slides.length < 2) return;
  ensureNext();
  const id = T.slides[nextIdx()];
  if (!planOf(id) || PL.has(id)) return;
  const p = makePlayer(id);
  if (!p) return;
  p.warm = 'warming';
  // Play it silent and unseen until it has really started, then it pauses itself (message handler).
  let tries = 0;
  const go = () => { if (!PL.has(id) || p.warm !== 'warming' || ++tries > 40) return; ytCommand(p.f, 'mute'); sendPlay(p); setTimeout(go, 500); };
  setTimeout(go, 300);
}

/** Show the pick at T.idx: picture and text change; its player (already loaded if it was the next one) takes over. */
function showCurrent() {
  const t = current();
  const hero = document.getElementById('tn-hero');
  if (!hero) return;
  hero.dataset.title = t ? t.title : '';
  hero.setAttribute('aria-label', heroLabel());
  const art = document.getElementById('tn-art');
  if (art) art.style.setProperty('--bd', t && t.backdrop_id ? `url('${img(t.backdrop_id)}')` : 'none');
  const front = document.getElementById('tn-front');
  if (front) front.innerHTML = frontHtml(t);
  Object.assign(C, { id: t ? t.id : null, ms: 0, moveAt: SLIDE_MS, phase: t && planOf(t.id) ? 'wait' : 'still' });
  if (t && planOf(t.id)) {
    const p = makePlayer(t.id);
    if (p) { p.reported = new Set(); p.everPlayed = false; if (p.ended) { ytCommand(p.f, 'seekTo', [0, true]); p.ended = false; p.t = 0; } p.warm = 'no'; }
  }
  prunePlayers();
  loadOverview();
}
async function loadOverview() {
  const id = T.pickId;
  if (!id || T.overview.has(id)) return;
  try {
    const d = await api('GET', `/api/titles/${id}`);
    T.overview.set(id, d.overview || d.tagline || '');
    const el = document.getElementById('tn-over');
    if (el && T.pickId === id) el.textContent = T.overview.get(id);
  } catch (e) { /* the synopsis is optional */ }
}

/** Change pick: the outgoing trailer's sound fades in step with the 0.3 s change, and it waits paused (kept if it is the previous one). */
function slide(delta, to) {
  const hero = document.getElementById('tn-hero');
  if (!hero || !T.slides.length) return;
  const keepFocus = hero.contains(document.activeElement);
  const out = PL.get(C.id);
  if (out) { out.want = false; hidePlayer(out, 300); }
  if (to == null && delta > 0) ensureNext();
  T.idx = to != null ? to : (T.idx + delta + T.slides.length) % T.slides.length;
  if (T.slides.length > SLIDES + 1 && T.idx > 1) { const gone = T.slides.shift(); T.idx -= 1; if (gone !== T.slides[prevIdx()]) dropPlayer(gone); }
  C.phase = 'switching';
  hero.classList.add('swap');
  setTimeout(() => {
    showCurrent();
    setTimeout(() => hero.classList.remove('swap'), 30);
    if (keepFocus) hero.focus({ preventScroll: true });
  }, reduceMotion() ? 0 : 320);
}

// ------------------------------------------------------------ away: scrolled off, window hidden, another app, a panel open

function setSuspended() {
  const hero = document.getElementById('tn-hero');
  let away = true;
  if (hero) { const r = hero.getBoundingClientRect(); away = Math.max(0, Math.min(r.bottom, window.innerHeight) - Math.max(r.top, 0)) / Math.max(1, r.height) < 0.45; }
  const layer = document.getElementById('layer');
  const panel = !!(layer && layer.querySelector('.panel, .trailer-layer, .triage'));
  const s = away || document.hidden || T.blurred || panel;
  if (s === T.suspended) return;
  T.suspended = s;
  const p = PL.get(C.id);
  if (!p) return;
  if (s) {
    if (!p.want) return;
    p.resume = true;
    // Window hidden or another app in front: macOS holds back timers in a background window, so a timed fade
    // would never finish and the trailer would keep playing. Stop it at once: hide, silence, pause.
    if (document.hidden || T.blurred) stopNow(p); else hidePlayer(p, FADE);
  }
  else if (p.resume && (C.phase === 'starting' || C.phase === 'playing')) { p.resume = false; C.phase = 'starting'; startPlayer(p); }
}
window.addEventListener('scroll', setSuspended, { passive: true });
window.addEventListener('resize', setSuspended);
// Another app in front (a Watch link opened, say): tracked from the window's own events, assuming focus at the start.
window.addEventListener('blur', () => { T.blurred = true; setTimeout(setSuspended, 50); });
window.addEventListener('focus', () => { T.blurred = false; setTimeout(setSuspended, 50); });
document.addEventListener('visibilitychange', setSuspended);
new MutationObserver(() => setSuspended()).observe(document.getElementById('layer') || document.body, { childList: true, subtree: true });

/** The Watch list open: sound dips to 30% and the picture keeps playing. */
function dip(on) {
  T.dipped = on;
  const p = PL.get(C.id);
  if (p && p.shown) volumeTo(p, on ? 30 : 100, 400);
}

// ------------------------------------------------------------ the page

/** Switch to a page's carousel, keeping the round of the page you came from for when you return. */
function useScope(scope) {
  if (scope === T.scope) return;
  T.rounds[T.scope] = { slides: T.slides, idx: T.idx };
  const r = T.rounds[scope] || { slides: [], idx: 0 };
  T.scope = scope; T.slides = r.slides; T.idx = r.idx;
}
/** The carousel alone, for Movies (movie), TV shows (show) and Horror (horror). Call after() once it is on the page. */
export function heroSection(ctx, scope) {
  T.ctx = ctx;
  useScope(scope);
  for (const id of [...PL.keys()]) dropPlayer(id);
  return `<section class="tn tn-solo" aria-label="Picks" id="tonight">${heroHtml(current())}</section>`;
}

export function html(ctx) {
  T.ctx = ctx;
  if (!D().titles.length) return '';
  useScope('all');
  for (const id of [...PL.keys()]) dropPlayer(id);   // a full redraw starts the carousel afresh
  const pick = current();
  const R = rows();
  const going = continuing();
  return `<section class="tn ent" aria-label="Tonight" id="tonight">
    ${heroHtml(pick)}
    ${going.length ? continueRowHtml(going) : ''}
    <div class="tn-rows" id="tn-rows">${R.map(rowHtml).join('')}</div>
  </section>`;
}

/** Background refresh: redraw the shelves only (not while you are moving around in them). */
export function refreshRows(ctx) {
  T.ctx = ctx;
  const el = document.getElementById('tn-rows');
  if (!el || el.contains(document.activeElement)) return;
  el.innerHTML = rows().map(rowHtml).join('');
}

/** Called after the home page is drawn: start the clock for the pick on screen. */
export async function after(ctx) {
  T.ctx = ctx;
  T.suspended = null; setSuspended();
  showCurrent();
  lastTick = performance.now();
  if (!clock) clock = setInterval(tick, 200);
}

/** Seen it: saved at once; the pick (and its place on the shelves) stays until the app is next opened. Again to undo. */
async function toggleSeen(id) {
  const t = titleOf(id);
  if (!t) return;
  const on = !t.watched;
  t.watched = on; t.watched_at = on ? new Date().toISOString() : null;
  if (on) T.keep.add(id);
  document.querySelectorAll(`.tn-seen[data-id="${id}"]`).forEach((b) => {
    b.classList.toggle('on', on); b.setAttribute('aria-pressed', on);
    b.setAttribute('aria-label', on ? 'Seen. Mark not seen' : 'Mark seen'); b.title = on ? 'Seen it' : 'Mark seen';
  });
  toast(on ? `Marked “${t.title}” seen` : `“${t.title}” is back to not seen`);
  try { await api('POST', `/api/titles/${id}/watched`, { watched: on }); }
  catch (e) { t.watched = !on; toast(e.message, true); }
}

/** Details panel "Trailer": with sound, full screen. The carousel's own trailer waits paused meanwhile. */
export function playTrailer(key, title) {
  if (!key) return;
  setHold(true);
  const bg = PL.get(C.id);
  if (bg && bg.want) { hidePlayer(bg, 300); bg.resume = true; }
  const d = document.createElement('div');
  d.className = 'trailer-layer';
  d.innerHTML = `<div class="trailer-box" role="dialog" aria-modal="true" aria-label="Trailer${title ? ': ' + esc(title) : ''}">
    <iframe src="${ytSrc(key, false)}" title="Trailer" allow="autoplay; encrypted-media; picture-in-picture; fullscreen" allowfullscreen></iframe>
    <button type="button" class="trailer-x" aria-label="Close trailer">✕</button></div>`;
  let closed = false;
  const close = () => {
    if (closed) return; closed = true;
    if (document.fullscreenElement === d) document.exitFullscreen().catch(() => {});
    d.remove(); document.removeEventListener('keydown', esc_, true); document.removeEventListener('fullscreenchange', fs_);
    setHold(false);
    if (bg && bg.resume && PL.get(C.id) === bg) { bg.resume = false; C.phase = 'starting'; startPlayer(bg); }
  };
  const esc_ = (e) => { if (e.key === 'Escape') { e.stopPropagation(); close(); } };
  const fs_ = () => { if (!document.fullscreenElement) close(); };
  d.addEventListener('click', (e) => { if (e.target === d || e.target.closest('.trailer-x')) close(); });
  document.addEventListener('keydown', esc_, true);
  document.body.appendChild(d);
  d.querySelector('.trailer-x').focus();
  // Real full screen where the browser allows it; otherwise the layer already fills the window.
  if (d.requestFullscreen) d.requestFullscreen().then(() => document.addEventListener('fullscreenchange', fs_)).catch(() => {});
}

// Holds the carousel's clock while a full-screen trailer or the "Watch now" list is open.
const setHold = (v) => { T.hold = v; };

// ------------------------------------------------------------ "Watch now" list

function menu(wrap, open) {
  if (!wrap) return;
  const btn = wrap.querySelector('.btn-watch'), list = wrap.querySelector('.tn-wmenu');
  btn.setAttribute('aria-expanded', open); list.hidden = !open; wrap.classList.toggle('open', open);
  setHold(open); dip(open);
  if (open) { const first = list.querySelector('.tn-wopt'); if (first) first.focus({ preventScroll: true }); }
}
document.addEventListener('click', (ev) => {
  const w = document.querySelector('.tn-wwrap.open');
  if (w && !w.contains(ev.target)) menu(w, false);
});

// ------------------------------------------------------------ actions (dispatched by app.js)

export const actions = {
  'tn-next': () => slide(1),
  'tn-prev': () => slide(-1),
  'tn-fav': async (el) => {
    const id = +el.dataset.id, t = D().titles.find((x) => x.id === id);
    if (!t) return;
    const on = !t.interested; t.interested = on;
    el.classList.toggle('on', on); el.setAttribute('aria-pressed', on);
    el.setAttribute('aria-label', on ? 'Remove from Interested' : 'Add to Interested');
    el.classList.remove('pop'); void el.offsetWidth; if (on) el.classList.add('pop');
    document.querySelectorAll(`.fav-btn[data-id="${id}"]`).forEach((b) => { b.classList.toggle('on', on); b.setAttribute('aria-pressed', on); });
    toast(on ? `Added “${t.title}” to Interested` : `Removed “${t.title}” from Interested`);
    try { await api('PATCH', `/api/titles/${id}`, { interested: on }); }
    catch (e) { t.interested = !on; toast(e.message, true); }
  },
  'tn-wopen': (el) => menu(el.closest('.tn-wwrap'), el.getAttribute('aria-expanded') !== 'true'),
  'tn-watch': (el) => { const w = el.closest('.tn-wwrap'); if (w) setTimeout(() => menu(w, false), 0); },
  'tn-watched': (el) => toggleSeen(+el.dataset.id),
  'tn-scroll': (el) => {
    const track = el.closest('.tn-row').querySelector('.tn-track');
    track.scrollBy({ left: +el.dataset.dir * track.clientWidth * 0.85, behavior: reduceMotion() ? 'auto' : 'smooth' });
  },
};

// Remote-style keys: arrows move between posters, W marks the focused one watched.
document.addEventListener('keydown', (ev) => {
  const hero = ev.target.closest && ev.target.closest('#tn-hero');
  if (hero && !ev.metaKey && !ev.ctrlKey && !ev.altKey) {
    const k = ev.key;
    // The "Watch now" list: up and down move, OK opens, Back or Escape closes.
    const opt = ev.target.closest('.tn-wopt');
    if (opt) {
      const opts = [...opt.parentElement.querySelectorAll('.tn-wopt')], i = opts.indexOf(opt);
      if (k === 'ArrowDown' || k === 'ArrowUp') { ev.preventDefault(); opts[(i + (k === 'ArrowDown' ? 1 : -1) + opts.length) % opts.length].focus(); return; }
      if (k === 'Escape' || k === 'Backspace' || k === 'ArrowLeft' || k === 'ArrowRight') {
        ev.preventDefault(); const w = opt.closest('.tn-wwrap'); menu(w, false); w.querySelector('.btn-watch').focus(); return;
      }
      return;   // Enter follows the link
    }
    const btns = [...hero.querySelectorAll('.tn-btns > .btn-watch, .tn-btns > .tn-wwrap > .btn-watch, .tn-btns > .tn-round')];
    const bi = btns.indexOf(ev.target);
    if (bi >= 0) {   // on one of the buttons
      if (k === 'ArrowRight' || k === 'ArrowLeft') {
        ev.preventDefault();
        const next = btns[bi + (k === 'ArrowRight' ? 1 : -1)];
        if (next) next.focus(); else slide(k === 'ArrowRight' ? 1 : -1);
        return;
      }
      if (k === 'ArrowUp') { ev.preventDefault(); hero.focus({ preventScroll: true }); return; }
      if (k === 'ArrowDown') { const f = document.querySelector('.tn .tn-p'); if (f) { ev.preventDefault(); f.focus({ preventScroll: true }); f.scrollIntoView({ block: 'nearest', behavior: reduceMotion() ? 'auto' : 'smooth' }); } return; }
      return;
    }
    if (ev.target !== hero) return;
    if (k === 'ArrowRight') { ev.preventDefault(); slide(1); return; }
    if (k === 'ArrowLeft') { ev.preventDefault(); slide(-1); return; }
    if (k === 'ArrowDown') { const b = btns[0]; if (b) { ev.preventDefault(); b.focus({ preventScroll: true }); } return; }
    if (k === 'Enter' || k === ' ') { ev.preventDefault(); const b = btns[0]; if (b) b.click(); else if (T.pickId) T.ctx.openDetail(T.pickId); return; }
    if ((k === 'w' || k === 'W') && T.pickId) { ev.preventDefault(); toggleSeen(T.pickId); return; }
    if (k === 'i' || k === 'I') { const b = hero.querySelector('.tn-fav'); if (b) { ev.preventDefault(); b.click(); } return; }
    return;
  }
  const p = ev.target.closest && ev.target.closest('.tn-p');
  if (!p) return;
  const row = p.closest('.tn-row');
  const i = +p.dataset.i;
  let target = null;
  if (ev.key === 'ArrowRight') target = row.querySelector(`.tn-p[data-i="${i + 1}"]`);
  else if (ev.key === 'ArrowLeft') target = row.querySelector(`.tn-p[data-i="${i - 1}"]`);
  else if (ev.key === 'ArrowDown' || ev.key === 'ArrowUp') {
    const other = ev.key === 'ArrowDown' ? row.nextElementSibling : row.previousElementSibling;
    if (other) { const ps = other.querySelectorAll('.tn-p'); target = ps[Math.min(i, ps.length - 1)]; }
    else if (ev.key === 'ArrowUp') {
      // top of a block: hop to the previous block's last row, or up to the hero
      const blocks = [...document.querySelectorAll('.tn .tn-row')]; const bi = blocks.indexOf(row);
      const prev = blocks[bi - 1];
      if (prev) { const ps = prev.querySelectorAll('.tn-p'); target = ps[Math.min(i, ps.length - 1)]; }
      else target = document.getElementById('tn-hero');
    } else { const blocks = [...document.querySelectorAll('.tn .tn-row')]; const nx = blocks[blocks.indexOf(row) + 1]; if (nx) { const ps = nx.querySelectorAll('.tn-p'); target = ps[Math.min(i, ps.length - 1)]; } }
  } else if (ev.key === 'w' || ev.key === 'W') { ev.preventDefault(); toggleSeen(+p.dataset.id); return; }
  if (target) {
    ev.preventDefault();
    if (target.classList.contains('tn-p')) { p.tabIndex = -1; target.tabIndex = 0; }
    target.focus({ preventScroll: true });
    target.scrollIntoView({ behavior: reduceMotion() ? 'auto' : 'smooth', block: 'nearest', inline: 'nearest' });
  }
});
