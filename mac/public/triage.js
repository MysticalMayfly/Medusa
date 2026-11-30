// Review triage: one question at a time, answered with a key, a click or a swipe.
// ← no / keep mine · → yes / use TMDB · 1–6 pick · ↓ later · Z undo · Esc close.
import { esc, api, toast, posterHtml, tmdbImg, reduceMotion, ICON } from './util.js';

const DECKS = [
  ['all', 'Everything'], ['series', 'Series'], ['platform', 'Platforms'], ['title', 'Titles'], ['years', 'Years'],
  ['other', 'Other differences'], ['dup', 'Duplicates'], ['match', 'TMDB matches'], ['trailer', 'Trailers'],
];
const ORDER = ['series', 'platform', 'title', 'years', 'other', 'dup', 'match', 'trailer'];
const NOUN = { series: 'series suggestions', platform: 'platform suggestions', title: 'title differences', years: 'year differences', other: 'differences' };

const T = { open: false, ctx: null, all: [], later: [], deck: 'all', decided: 0, start: 0, stack: [], queue: Promise.resolve(),
  search: {}, sure: null, placeholders: 0, loading: false };

const layer = () => document.getElementById('layer');
const groupOf = (r) => (r.kind === 'trailer' ? 'trailer' : r.kind === 'franchise' ? 'series' : r.kind === 'platform' ? 'platform' : r.kind === 'duplicate' ? 'dup'
  : r.kind === 'match' ? 'match' : r.field === 'title' ? 'title' : r.field === 'years' ? 'years' : 'other');
const parse = (v) => { if (typeof v !== 'string') return v; try { return JSON.parse(v); } catch { return v; } };
const yesNo = (r) => ['series', 'platform', 'title', 'years', 'other'].includes(groupOf(r));

function deck() {
  const list = T.all.filter((r) => T.deck === 'all' || groupOf(r) === T.deck);
  const rank = (r) => (r._front ? -1 : T.later.includes(r.id) ? 100 + T.later.indexOf(r.id) : ORDER.indexOf(groupOf(r)));
  return list.sort((a, b) => rank(a) - rank(b) || (a.theirs && b.theirs && groupOf(a) === 'series' ? String(a.theirs).localeCompare(String(b.theirs)) : 0) || a.id - b.id);
}
const current = () => deck()[0] || null;

async function fetchAll() {
  const items = await api('GET', '/api/reviews');
  T.placeholders = items.filter((r) => r.kind === 'placeholder').length;
  T.all = items.filter((r) => r.kind !== 'placeholder');
  T.ctx.S.reviewsOpen = items.length;
}

// ------------------------------------------------------------ card

function show(v) {
  v = parse(v);
  if (Array.isArray(v)) return v.join(' · ');
  if (v && typeof v === 'object') { const p = T.ctx.platBy(v.platform); return `${p ? p.name : v.platform}${v.label ? ' ' + v.label : ''}`; }
  return v ?? '—';
}
const key = (k) => `<kbd>${k}</kbd>`;
const sub = (r) => esc([r.type === 'show' ? 'Show' : r.type === 'movie' ? 'Movie' : '', r.years].filter(Boolean).join(' · '));

function cardHtml(r) {
  const g = groupOf(r);
  const same = T.all.filter((x) => groupOf(x) === g);
  let eye = '', q = '', detail = '', btns = '', extra = '';
  if (g === 'series') {
    const others = T.all.filter((x) => x.kind === 'franchise' && x.theirs === r.theirs).length;
    const have = T.ctx.S.data.tags.find((t) => t.kind === 'franchise' && t.name.toLowerCase() === String(r.theirs).toLowerCase());
    eye = 'Series';
    q = `Add <b>${esc(r.title)}</b> to the <b>${esc(r.theirs)}</b> series?`;
    detail = `TMDB groups it there.${have && have.n ? ` You already have this universe, with ${have.n} title${have.n > 1 ? 's' : ''}.` : others > 1 ? ` ${others} of your titles are suggested for it.` : ' It would be a new universe with this one title.'}`;
    btns = `<button type="button" class="tg-btn" data-act="tg-no">${key('←')} No</button><button type="button" class="tg-btn yes" data-act="tg-yes">Add it ${key('→')}</button>`;
  } else if (g === 'platform') {
    const s = parse(r.theirs) || {};
    eye = 'Platform';
    q = `Did <b>${esc(r.title)}</b> premiere on <b>${esc(show(s))}</b>?`;
    detail = `${esc(s.reason || 'Suggested by TMDB')}. ${r.platform ? `It is on ${esc(show({ platform: r.platform, label: r.label }))} now.` : 'It has no platform yet.'} Your rule: a title gets a platform only if it premiered there.`;
    btns = `<button type="button" class="tg-btn" data-act="tg-no">${key('←')} No</button><button type="button" class="tg-btn yes" data-act="tg-yes">Yes, set it ${key('→')}</button>`;
  } else if (g === 'trailer') {
    const ev = parse(r.theirs) || {};
    eye = 'Trailer';
    q = `Is the trailer for <b>${esc(r.title)}</b> broken?`;
    detail = `${esc(ev.reason || 'It may not play')}${ev.days ? ` (${ev.days.map(esc).join(', ')})` : ''}. Check it yourself first. Until you mark it broken, the carousel keeps using it as before.`;
    extra = `<p class="tg-detail"><a href="https://www.youtube.com/watch?v=${encodeURIComponent(r.mine)}" target="_blank" rel="noopener">Open the trailer on YouTube ↗</a></p>`;
    btns = `<button type="button" class="tg-btn" data-act="tg-no">${key('←')} Keep it</button><button type="button" class="tg-btn yes" data-act="tg-yes">Mark broken ${key('→')}</button>`;
  } else if (g === 'dup') {
    eye = 'Possible duplicate';
    q = 'Are these the same title?';
    detail = 'Keeping one merges the other into it: tags, Watched and list places carry over. A merge can’t be undone.';
    extra = `<div class="tg-pair">
      <button type="button" class="tg-opt" data-act="tg-keep" data-keep="${r.title_id}">${key('1')}<span><b>${esc(r.title)}</b><i>${esc(r.years || 'no year')}${r.watched ? ' · watched' : ''}</i></span><em>Keep this one</em></button>
      <button type="button" class="tg-opt" data-act="tg-keep" data-keep="${r.other_id}">${key('2')}<span><b>${esc(r.other_title)}</b><i>${esc(r.other_years || 'no year')}${r.other_watched ? ' · watched' : ''}</i></span><em>Keep this one</em></button></div>`;
    btns = `<button type="button" class="tg-btn" data-act="tg-no">${key('←')} They’re different</button>`;
  } else if (g === 'match') {
    const list = (T.search[r.id] || r.match_candidates || []).slice(0, 6);
    eye = 'TMDB match';
    q = `Which one is <b>${esc(r.title)}</b>${r.years ? ` (${esc(r.years)})` : ''}?`;
    detail = 'Picking one fills in the poster, runtime and where it streams.';
    extra = `<div class="tg-cands">${list.length ? list.map((c, i) => `<button type="button" class="tg-cand" data-act="tg-pick" data-type="${c.tmdb_type}" data-id="${c.tmdb_id}" title="${esc((c.overview || '').slice(0, 300))}">
        ${c.poster ? `<img src="${tmdbImg(c.poster, 'w154')}" alt="" loading="lazy">` : `<span class="ph">${ICON.film}</span>`}
        <span class="tg-cn">${key(i + 1)} <b>${esc(c.title)}</b></span><span class="tg-cy">${c.tmdb_type === 'tv' ? 'Show' : 'Movie'}${c.year ? ' · ' + c.year : ''}</span></button>`).join('')
      : '<p class="tg-none">TMDB found nothing. Try another spelling below.</p>'}</div>
      <form class="tg-search" data-tg-search><label class="sr" for="tg-q">Search TMDB</label><input class="fld" id="tg-q" type="search" value="${esc(r.title)}" autocomplete="off"><button class="btn sm" type="submit">Search TMDB</button></form>`;
    btns = `<button type="button" class="tg-btn" data-act="tg-no">${key('←')} None of these</button>`;
  } else {
    const what = { title: 'title', years: 'year', episodes: 'episode count', type: 'type' }[r.field] || r.field;
    eye = g === 'title' ? 'Title' : g === 'years' ? 'Year' : 'Difference';
    q = `Which ${what} is right for <b>${esc(r.title)}</b>?`;
    detail = g === 'years' ? 'TMDB lists a different year. Films often premiere in one year and reach India or streaming in the next.' : 'Yours is kept unless you choose TMDB’s.';
    extra = `<div class="tg-pair">
      <button type="button" class="tg-opt" data-act="tg-no">${key('←')}<span><b>${esc(show(r.mine))}</b><i>Yours</i></span><em>Keep mine</em></button>
      <button type="button" class="tg-opt" data-act="tg-yes">${key('→')}<span><b>${esc(show(r.theirs))}</b><i>TMDB</i></span><em>Use TMDB</em></button></div>`;
  }
  const bulk = NOUN[g] && same.length > 1 ? `<div class="tg-bulk">For all ${same.length} ${NOUN[g]}:
      <button type="button" data-act="tg-bulk" data-action="dismiss" data-g="${g}">${T.sure === 'dismiss' + g ? 'Click again to confirm' : g === 'series' || g === 'platform' ? 'No to all' : 'Keep mine for all'}</button>
      <button type="button" data-act="tg-bulk" data-action="accept" data-g="${g}">${T.sure === 'accept' + g ? 'Click again to confirm' : g === 'series' ? 'Add all' : g === 'platform' ? 'Yes to all' : 'Use TMDB for all'}</button></div>` : '';
  const bare = g === 'match' && !r.poster_id;   // an unmatched title has no poster of its own yet
  return `<article class="tg-card ${bare ? 'bare' : ''}" data-rid="${r.id}">
    ${bare ? '' : `<div class="tg-poster">${posterHtml(r.poster_id, 'tg-pimg', '')}</div>`}
    <div class="tg-body">
      <span class="tg-eye">${eye}<span class="tg-sub">${sub(r)}</span></span>
      <h2 class="disp tg-q">${q}</h2>
      <p class="tg-detail">${detail}</p>
      ${extra}
      <div class="tg-btns">${btns}<button type="button" class="tg-btn later" data-act="tg-later">Later ${key('↓')}</button></div>
      ${bulk}
    </div>
  </article>`;
}

function doneHtml() {
  const left = T.all.length;
  return `<div class="tg-done">
    <span class="tg-stamp disp">${left ? 'Deck done' : 'All clear'}</span>
    <p>${T.decided ? `${T.decided} decided this time.` : 'Nothing to decide here.'}${left ? ` ${left} left in other decks.` : ''}</p>
    ${T.placeholders ? `<p class="tg-detail">${T.placeholders} group ${T.placeholders > 1 ? 'entries' : 'entry'} from Notion (like “Bond movies”) need the full list, where you can expand them into films.</p>` : ''}
    <div class="tg-btns">${left ? '<button type="button" class="tg-btn yes" data-act="tg-deck" data-k="all">Show everything left</button>' : ''}
      <button type="button" class="tg-btn" data-act="tg-close">Close</button></div>
  </div>`;
}

function render({ enter = true } = {}) {
  if (!T.open) return;
  const d = deck();
  const r = d[0];
  const total = T.start || 1;
  const count = (k) => T.all.filter((x) => k === 'all' || groupOf(x) === k).length;
  layer().innerHTML = `<div class="triage ${T.fresh ? 'fresh' : ''}" role="dialog" aria-modal="true" aria-label="Review" tabindex="-1">
    <header class="tg-top">
      <div class="tg-count"><b class="mono">${T.all.length}</b> left${T.decided ? ` · <b class="mono">${T.decided}</b> decided` : ''}</div>
      <div class="tg-bar" aria-hidden="true"><i style="transform:scaleX(${Math.min(1, (total - T.all.length) / total).toFixed(3)})"></i></div>
      <button type="button" class="btn sm" data-act="tg-undo" ${T.stack.length ? '' : 'disabled'}>Undo ${key('Z')}</button>
      <button type="button" class="btn sm" data-act="tg-list">Full list</button>
      <button type="button" class="iconbtn sm" data-act="tg-close" aria-label="Close review">${ICON.close}</button>
    </header>
    <div class="tg-decks" role="group" aria-label="Deck">${DECKS.filter(([k]) => k === 'all' || count(k)).map(([k, l]) => `<button type="button" class="chip ${T.deck === k ? 'on' : ''}" data-act="tg-deck" data-k="${k}" aria-pressed="${T.deck === k}">${l} <span class="mono">${count(k)}</span></button>`).join('')}</div>
    <main class="tg-stage ${enter ? 'enter' : ''}">${T.loading ? '<p class="tg-detail">Loading…</p>' : r ? cardHtml(r) : doneHtml()}</main>
    <footer class="tg-keys">${key('←')} no or keep mine · ${key('→')} yes or use TMDB · ${key('1')}–${key('6')} pick · ${key('↓')} later · ${key('Z')} undo · ${key('Esc')} close</footer>
  </div>`;
  T.fresh = false;   // only the first paint fades the whole screen in
  const root = layer().querySelector('.triage');
  if (!root.contains(document.activeElement)) root.focus({ preventScroll: true });
}

// ------------------------------------------------------------ decisions

/** Server calls run one after another so fast key presses and Undo stay in order. */
function enqueue(fn) {
  T.queue = T.queue.then(fn).catch(async (e) => {
    toast(e.message, true);
    try { await fetchAll(); } catch (e2) { /* keep what we have */ }
    render({ enter: false });
  });
  return T.queue;
}

function leave(dir, then) {
  const card = layer().querySelector('.tg-card');
  if (!card || reduceMotion()) { then(); return; }
  card.classList.add(dir === 'right' ? 'out-right' : dir === 'left' ? 'out-left' : 'out-down');
  setTimeout(then, 170);
}

function decide(action, body = {}, dir = action === 'accept' ? 'right' : 'left') {
  const r = current();
  if (!r) return;
  T.sure = null;
  // Take the card out straight away; the request follows.
  T.all = T.all.filter((x) => x.id !== r.id);
  // Accepting a title, year or type closes that title's other differences on those fields.
  if (action === 'accept' && r.kind === 'diff' && ['title', 'years', 'type'].includes(r.field)) {
    T.all = T.all.filter((x) => !(x.kind === 'diff' && x.title_id === r.title_id && ['title', 'years', 'type'].includes(x.field)));
  }
  if (action === 'accept' && r.kind === 'duplicate') {
    // The merged-away title's other questions disappear with it.
    const drop = body.keep === r.title_id ? r.other_id : r.title_id;
    T.all = T.all.filter((x) => x.title_id !== drop && x.other_id !== drop);
  }
  T.decided += 1;
  T.ctx.S.reviewsOpen = Math.max(0, T.ctx.S.reviewsOpen - 1);
  const entry = { ids: [r.id], can: false, n: 1 };
  T.stack.push(entry);
  enqueue(async () => { const res = await api('POST', `/api/reviews/${r.id}/${action}`, body); entry.can = !!res.undo; });
  leave(dir, () => render());
}

function later() {
  const r = current();
  if (!r) return;
  delete r._front;
  T.later = T.later.filter((id) => id !== r.id).concat(r.id);
  leave('down', () => render());
}

async function undo() {
  const entry = T.stack.pop();
  if (!entry) return;
  await enqueue(async () => {
    if (!entry.can) { toast('That one can’t be undone here. Merges are final; for a TMDB match, open the title and use “Change TMDB match”.', true); return; }
    const res = await api('POST', '/api/reviews/undo', { ids: entry.ids });
    if (res.failed.length) toast(`${res.failed.length} could not be undone: ${res.failed[0].error}`, true);
    T.decided = Math.max(0, T.decided - res.done);
    await fetchAll();
    // Bring the undone card back to the front.
    T.later = T.later.filter((id) => !entry.ids.includes(id));
    const back = T.all.find((x) => x.id === entry.ids[0]);
    if (back) { back._front = true; if (T.deck !== 'all' && groupOf(back) !== T.deck) T.deck = groupOf(back); }
    if (res.done) toast(entry.n > 1 ? `${res.done} decisions undone` : 'Undone');
  });
  render();
}

function bulk(action, g) {
  if (T.sure !== action + g) { T.sure = action + g; render({ enter: false }); return; }
  T.sure = null;
  const ids = T.all.filter((x) => groupOf(x) === g).map((x) => x.id);
  T.loading = true; render({ enter: false });
  enqueue(async () => {
    const res = await api('POST', '/api/reviews/bulk', { action, ids });
    T.stack.push({ ids: res.ids, can: true, n: res.ids.length });
    T.decided += res.done;
    toast(`${res.done} decided${res.failed.length ? `, ${res.failed.length} could not be applied: ${res.failed[0].error}` : ''}`, !!res.failed.length);
    await fetchAll();
  }).finally(() => { T.loading = false; render(); });
}

// ------------------------------------------------------------ open / close

export async function open(ctx) {
  T.ctx = ctx;
  Object.assign(T, { open: true, fresh: true, all: [], later: [], decided: 0, stack: [], search: {}, sure: null, deck: 'all', loading: true });
  document.body.style.overflow = 'hidden';
  render();
  try { await fetchAll(); } catch (e) { toast(e.message, true); }
  T.start = T.all.length;
  T.loading = false;
  render();
}

async function close() {
  if (!T.open) return;
  T.open = false;
  layer().innerHTML = '';
  document.body.style.overflow = '';
  await T.queue;
  if (T.decided || T.stack.length) {
    await T.ctx.load({ calm: true });
    const y = window.scrollY; T.ctx.render(); window.scrollTo(0, y);
    T.ctx.pollSoon();
  }
}

export const actions = {
  triage: (el, ev, ctx) => open(ctx),
  'tg-close': () => close(),
  'tg-list': async () => { const ctx = T.ctx; await close(); ctx.openReviews(); },
  'tg-yes': () => decide('accept'),
  'tg-no': () => decide('dismiss'),
  'tg-keep': (el) => decide('accept', { keep: +el.dataset.keep }, 'right'),
  'tg-pick': (el) => decide('accept', { tmdb_type: el.dataset.type, tmdb_id: +el.dataset.id }, 'right'),
  'tg-later': () => later(),
  'tg-undo': () => undo(),
  'tg-deck': (el) => { T.deck = el.dataset.k; T.sure = null; T.all.forEach((x) => { delete x._front; }); render(); },
  'tg-bulk': (el) => bulk(el.dataset.action, el.dataset.g),
};

document.addEventListener('keydown', (ev) => {
  if (!T.open) return;
  if (ev.key === 'Escape') { ev.preventDefault(); close(); return; }
  if (ev.target.matches && ev.target.matches('input, textarea, select')) return;
  if (ev.metaKey || ev.ctrlKey || ev.altKey) return;
  const r = current();
  const k = ev.key;
  if (k === 'z' || k === 'Z') { ev.preventDefault(); undo(); return; }
  if (!r || T.loading) return;
  if (k === 'ArrowDown' || k === 's' || k === 'S') { ev.preventDefault(); later(); }
  else if (k === 'ArrowLeft') { ev.preventDefault(); decide('dismiss'); }
  else if (k === 'ArrowRight' && yesNo(r)) { ev.preventDefault(); decide('accept'); }
  else if (/^[1-6]$/.test(k)) {
    const n = +k - 1;
    const el = groupOf(r) === 'dup' ? layer().querySelectorAll('[data-act="tg-keep"]')[n] : groupOf(r) === 'match' ? layer().querySelectorAll('[data-act="tg-pick"]')[n] : null;
    if (el) { ev.preventDefault(); el.click(); }
  }
});

document.addEventListener('submit', async (ev) => {
  if (!T.open || !ev.target.matches('[data-tg-search]')) return;
  ev.preventDefault();
  const r = current();
  const q = ev.target.querySelector('input').value.trim();
  if (!r || !q) return;
  try { T.search[r.id] = await api('GET', `/api/tmdb/search?q=${encodeURIComponent(q)}`); render({ enter: false }); const i = document.getElementById('tg-q'); if (i) i.value = q; }
  catch (e) { toast(e.message, true); }
});

// Swipe left or right on a yes/no card.
let sx = null, sy = null;
document.addEventListener('touchstart', (ev) => { if (T.open && ev.target.closest('.tg-card')) { sx = ev.touches[0].clientX; sy = ev.touches[0].clientY; } }, { passive: true });
document.addEventListener('touchend', (ev) => {
  if (sx == null) return;
  const dx = ev.changedTouches[0].clientX - sx, dy = ev.changedTouches[0].clientY - sy;
  sx = null;
  const r = current();
  if (!T.open || !r || Math.abs(dx) < 70 || Math.abs(dx) < Math.abs(dy) * 1.5) return;
  if (dx < 0) decide('dismiss'); else if (yesNo(r)) decide('accept');
}, { passive: true });
