// Universes: every franchise as a launcher tile, then each one as a timeline you can tick through.
// Release order for everything; story order for the two universes where it really differs (MCU, Star Wars).
import { esc, api, toast, tone, img, posterHtml, reduceMotion } from './util.js';

// In-universe order. Titles must match the app's titles (punctuation and case don't matter).
// Anything in the universe but not listed here goes under "Outside the main timeline".
const STORY = {
  MCU: ['Captain America: The First Avenger', 'Captain Marvel', 'Iron Man', 'Iron Man 2', 'The Incredible Hulk', 'Thor',
    'The Avengers', 'Thor: The Dark World', 'Iron Man 3', 'Captain America: The Winter Soldier', 'Guardians of the Galaxy',
    'Guardians of the Galaxy Vol. 2', 'Avengers: Age of Ultron', 'Ant-Man', 'Captain America: Civil War', 'Black Widow',
    'Black Panther', 'Spider-Man: Homecoming', 'Doctor Strange', 'Thor: Ragnarok', 'Ant-Man and the Wasp',
    'Avengers: Infinity War', 'Avengers: Endgame', 'Spider-Man: Far From Home', 'Shang-Chi and the Legend of the Ten Rings',
    'Eternals', 'Spider-Man: No Way Home', 'Doctor Strange in the Multiverse of Madness', 'Thor: Love and Thunder',
    'Black Panther: Wakanda Forever', 'Ant-Man and the Wasp: Quantumania', 'Guardians of the Galaxy Vol. 3', 'The Marvels',
    'Deadpool & Wolverine'],
  'Star Wars': ['The Acolyte', 'Star Wars: Tales of the Jedi', 'Star Wars: Episode I - The Phantom Menace',
    'Star Wars: Episode II - Attack of the Clones', 'Star Wars: Clone Wars', 'Star Wars: The Clone Wars',
    'Star Wars: Episode III - Revenge of the Sith', 'Star Wars: Tales of the Empire', 'Star Wars: Tales of the Underworld',
    'Maul – Shadow Lord', 'Star Wars: The Bad Batch', 'Solo: A Star Wars Story', 'Star Wars: Droids', 'Obi-Wan Kenobi',
    'Andor', 'Star Wars Rebels', 'Rogue One: A Star Wars Story', 'Star Wars: Episode IV - A New Hope',
    'Star Wars: Episode V - The Empire Strikes Back', 'Ewoks: Caravan of Courage', 'Ewoks: The Battle for Endor',
    'Star Wars: Ewoks', 'Star Wars: Episode VI - Return of the Jedi', 'The Mandalorian', 'The Mandalorian & Grogu',
    'The Book of Boba Fett', 'Skeleton Crew', 'Ahsoka', 'Star Wars Resistance', 'Star Wars: Episode VII - The Force Awakens',
    'Star Wars: Episode VIII - The Last Jedi', 'Star Wars: Episode IX - The Rise of Skywalker'],
};
const PALETTE = ['#E5484D', '#F76B15', '#FFC53D', '#46A758', '#12A594', '#0090FF', '#6E56CF', '#D6409F', '#AD7F58', '#8E8C99'];

const ls = (k, v) => { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (e) { return null; } };
const U = { ctx: null, order: {}, kind: 'all', hide: false };
try { U.order = JSON.parse(ls('uv-order') || '{}') || {}; } catch (e) { U.order = {}; }

// ------------------------------------------------------------ data

const D = () => U.ctx.S.data;
const key = (s) => String(s).toLowerCase().replace(/[’']/g, '').replace(/[^a-z0-9]+/g, ' ').trim();
export const slugOf = (name) => key(name).replace(/ /g, '-');
const year = (t) => parseInt(t.years, 10) || null;
const thisYear = () => +(D().today || '').slice(0, 4) || new Date().getFullYear();
const released = (t) => !year(t) || year(t) <= thisYear();
const svc = (c) => (D().services || []).find((s) => s.code === c);
const codes = (t) => (t.india && t.india.status === 'streaming' ? t.india.subs || [] : (t.ott || []));
const colour = (name) => {
  const tag = D().tags.find((g) => g.kind === 'franchise' && g.name === name);
  if (tag && tag.colour) return tone(tag.colour);
  let h = 0; for (const ch of name) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
  return PALETTE[h % PALETTE.length];
};

function universe(name) {
  const films = D().titles.filter((t) => t.tags.franchise.includes(name) && !t.placeholder)
    .sort((a, b) => (year(a) || 9999) - (year(b) || 9999) || a.title.localeCompare(b.title));
  const out = films.filter(released);
  const seen = out.filter((t) => t.watched).length;
  const soon = films.filter((t) => !released(t));
  const horror = films.filter((t) => t.tags.genre.includes('Horror')).length;
  const order = storyOrder(name, films);
  const next = (order && U.order[name] === 'story' ? order.main : out).find((t) => released(t) && !t.watched) || null;
  const left = out.filter((t) => !t.watched && t.type === 'movie').reduce((a, t) => a + (t.runtime || 0), 0);
  return { name, slug: slugOf(name), films, out, seen, soon, next, left, order, horror: films.length && horror / films.length >= 0.5,
    frac: out.length ? seen / out.length : 0, colour: colour(name) };
}

function storyOrder(name, films) {
  const list = STORY[name];
  if (!list) return null;
  const idx = new Map(list.map((n, i) => [key(n), i]));
  const main = films.filter((t) => idx.has(key(t.title))).sort((a, b) => idx.get(key(a.title)) - idx.get(key(b.title)));
  const outside = films.filter((t) => !idx.has(key(t.title)));
  return { main, outside };
}

// Every franchise, horror included, so there is one place to look. (The Horror hub keeps its own horror-only wall.)
const all = () => D().tags.filter((g) => g.kind === 'franchise').map((g) => universe(g.name));

// ------------------------------------------------------------ wall

function tileHtml(u, i) {
  const posters = u.films.filter((t) => t.poster_id);
  const pick = (u.next && u.next.poster_id ? [u.next] : []).concat(posters.filter((t) => t !== u.next)).slice(0, 5);
  return `<a class="uv-tile ent" href="#/universes/${u.slug}" data-act="uv-open" data-slug="${u.slug}" style="--u:${u.colour};animation-delay:${Math.min(i, 16) * 35}ms">
    <span class="uv-fan" aria-hidden="true">${pick.length ? pick.map((t, j) => `<span class="uv-fp" style="--j:${j}">${posterHtml(t.poster_id, 'uv-fimg', '')}</span>`).join('') : '<span class="uv-fempty"></span>'}</span>
    <span class="uv-tbody">
      <span class="disp uv-name">${esc(u.name)}</span>
      ${u.films.length ? `<span class="uv-bar"><i style="transform:scaleX(${u.frac.toFixed(3)})"></i></span>
      <span class="uv-stat"><b class="mono">${u.seen}</b> of ${u.out.length} seen${u.soon.length ? ` · ${u.soon.length} coming` : ''}</span>
      <span class="uv-next">${u.next ? `Up next: ${esc(u.next.title)}` : u.soon.length ? `Caught up until ${year(u.soon[0])}` : 'All seen'}</span>`
      : '<span class="uv-next">No films listed yet</span>'}
    </span>
  </a>`;
}

function wallHtml() {
  const U2 = all();
  const by = (a, b) => b.frac - a.frac || b.films.length - a.films.length || a.name.localeCompare(b.name);
  const groups = [
    ['Keep going', 'You’ve started these. The next film is waiting.', U2.filter((u) => u.seen && u.seen < u.out.length).sort(by)],
    ['Start something new', 'Not a single one seen yet.', U2.filter((u) => u.films.length && !u.seen).sort((a, b) => b.films.length - a.films.length)],
    ['Nothing listed yet', 'These came from Notion pages that were empty. Add films with the + button and tag the franchise.', U2.filter((u) => !u.films.length)],
    ['Finished', 'Every released film seen.', U2.filter((u) => u.out.length && u.seen === u.out.length).sort(by)],
  ].filter((g) => g[2].length);
  const tot = U2.reduce((a, u) => ({ n: a.n + u.out.length, s: a.s + u.seen }), { n: 0, s: 0 });
  let i = 0;
  return `<div class="uv-head ent"><span class="eyebrow">Universes</span>
      <h1 class="disp">${U2.filter((u) => u.films.length).length} universes, ${tot.s} of ${tot.n} seen</h1>
      <p>Pick one to see every film in order, with what’s next and where it streams.</p></div>
    ${groups.map(([h, sub, list]) => {
      const head = `<div class="uv-ghead"><h2 class="disp">${esc(h)} <span class="mono uv-n">${list.length}</span></h2><span class="uv-gsub">${esc(sub)}</span></div>`;
      const wall = `<div class="uv-wall ${h === 'Nothing listed yet' ? 'uv-quiet' : ''}">${list.map((u) => tileHtml(u, i++)).join('')}</div>`;
      // Finished and empty universes stay folded so what's left to watch comes first.
      return h === 'Finished' || h === 'Nothing listed yet'
        ? `<details class="uv-group uv-fold"><summary>${head}</summary>${wall}</details>`
        : `<section class="uv-group">${head}${wall}</section>`;
    }).join('')}`;
}

// ------------------------------------------------------------ one universe

const runtime = (m) => (m >= 60 ? `${Math.floor(m / 60)}h${m % 60 ? ` ${m % 60}m` : ''}` : `${m}m`);
function chips(t) {
  const c = codes(t);
  if (!c.length) return '';
  return c.slice(0, 3).map((k) => { const s = svc(k) || { name: k }; return `<span class="uv-svc" style="--c:${esc(s.colour || '#888')}">${esc(s.name)}</span>`; }).join('');
}

function rowHtml(t, u) {
  const soon = !released(t);
  const isNext = u.next && u.next.id === t.id;
  const meta = [year(t) || '', t.type === 'show' ? (t.seasons ? `${t.seasons} season${t.seasons > 1 ? 's' : ''}` : 'Series') : (t.runtime ? runtime(t.runtime) : 'Film'),
    t.rt_score != null ? `${t.rt_score}%` : t.tmdb_rating ? `★ ${t.tmdb_rating.toFixed(1)}` : ''].filter(Boolean);
  return `<li class="uv-row ${t.watched ? 'seen' : ''} ${soon ? 'soon' : ''} ${isNext ? 'next' : ''}" id="uv-r-${t.id}">
    ${soon ? `<span class="uv-when mono">${year(t) || 'TBA'}</span>` : `<button type="button" class="uv-check" data-act="uv-seen" data-id="${t.id}" aria-pressed="${t.watched}" aria-label="${t.watched ? 'Seen' : 'Mark seen'}: ${esc(t.title)}">${t.watched ? '✓' : ''}</button>`}
    <button type="button" class="uv-thumb" data-act="open" data-id="${t.id}" aria-label="Details for ${esc(t.title)}">${posterHtml(t.poster_id, 'uv-timg', '')}</button>
    <div class="uv-rtext">
      <span class="uv-rtitle">${isNext ? '<span class="uv-upnext">Up next</span>' : ''}${esc(t.title)}</span>
      <span class="uv-rmeta mono">${meta.map(esc).join(' · ')}${soon ? ' · coming' : ''}</span>
    </div>
    <div class="uv-rsvc">${chips(t)}</div>
  </li>`;
}

function detailHtml(slug) {
  const name = (D().tags.find((g) => g.kind === 'franchise' && slugOf(g.name) === slug) || {}).name;
  if (!name) return `<div class="empty"><b class="disp">No such universe</b><a href="#/universes" data-act="uv-back">Back to all universes</a></div>`;
  const u = universe(name);
  const story = u.order && U.order[name] === 'story';
  const keep = (t) => (U.kind === 'all' || t.type === U.kind) && (!U.hide || !t.watched || (u.next && u.next.id === t.id));
  const main = (story ? u.order.main : u.films).filter(keep);
  const outside = story ? u.order.outside.filter(keep) : [];
  const n = u.next;
  const bd = (n && n.backdrop_id) || (u.films.find((t) => t.backdrop_id) || {}).backdrop_id;
  const seg = (k, v, label, cur) => `<button type="button" class="seg ${cur === v ? 'on' : ''}" data-act="uv-f" data-k="${k}" data-v="${v}" aria-pressed="${cur === v}">${label}</button>`;
  return `<div class="uv-hero ent" style="--u:${u.colour};${bd ? `--bd:url('${img(bd)}')` : ''}">
      <div class="uv-hart" aria-hidden="true"></div>
      <a class="uv-back" href="#/universes" data-act="uv-back">← All universes</a>
      <div class="uv-hinfo">
        <h1 class="disp">${esc(u.name)}</h1>
        <div class="uv-hbar"><i style="transform:scaleX(${u.frac.toFixed(3)})"></i></div>
        <p class="uv-hstat"><b class="mono">${u.seen}</b> of ${u.out.length} seen${u.left ? ` · about ${runtime(u.left)} of films to go` : ''}${u.soon.length ? ` · ${u.soon.length} announced` : ''}</p>
        ${n ? `<div class="uv-nextcard">
          <span class="uv-nlabel">Up next${story ? ' in story order' : ''}</span>
          <span class="disp uv-ntitle">${esc(n.title)}</span>
          <span class="uv-nmeta">${[year(n), n.type === 'movie' && n.runtime ? runtime(n.runtime) : ''].filter(Boolean).join(' · ')} ${chips(n)}</span>
          <span class="uv-nbtns"><button type="button" class="btn pri sm" data-act="uv-seen" data-id="${n.id}">Mark watched</button><button type="button" class="btn sm" data-act="open" data-id="${n.id}">Details</button></span>
        </div>` : `<p class="uv-done">${u.films.length ? 'You’re all caught up.' : 'No films listed yet.'}</p>`}
      </div>
    </div>
    <div class="uv-controls">
      ${u.order ? `<div class="segs" role="group" aria-label="Order">${seg('order', 'release', 'Release order', story ? 'story' : 'release')}${seg('order', 'story', 'Story order', story ? 'story' : 'release')}</div>` : ''}
      <div class="segs" role="group" aria-label="Type">${seg('kind', 'all', 'Everything', U.kind)}${seg('kind', 'movie', 'Movies', U.kind)}${seg('kind', 'show', 'Shows', U.kind)}</div>
      <button type="button" class="chip ${U.hide ? 'on' : ''}" data-act="uv-f" data-k="hide" data-v="1" aria-pressed="${U.hide}">Hide watched</button>
    </div>
    ${story ? '<p class="uv-note">Story order follows the in-universe timeline, roughly as Disney+ lists it. Shows that span eras sit where they start.</p>' : ''}
    <ol class="uv-list" style="--u:${u.colour}">${main.map((t) => rowHtml(t, u)).join('') || '<li class="uv-row empty-row">Nothing here with these filters.</li>'}</ol>
    ${outside.length ? `<h2 class="disp uv-outh">Outside the main timeline</h2><ol class="uv-list" style="--u:${u.colour}">${outside.map((t) => rowHtml(t, u)).join('')}</ol>` : ''}`;
}

// ------------------------------------------------------------ page

export function render(root, ctx) {
  U.ctx = ctx;
  const sub = ctx.S.usub;
  root.innerHTML = `<div class="wrap uv ${ctx.S.calm ? 'calm' : ''}">${ctx.headerHtml()}${sub ? detailHtml(sub) : wallHtml()}</div>`;
  document.title = sub ? `${(D().tags.find((g) => g.kind === 'franchise' && slugOf(g.name) === sub) || { name: 'Universe' }).name} · Medusa` : 'Universes · Medusa';
  ctx.bindSearch();
}

function rerender() {
  const y = window.scrollY;
  U.ctx.S.calm = true;
  render(document.getElementById('app'), U.ctx);
  window.scrollTo(0, y);
}

function nav(slug) {
  U.ctx.S.usub = slug || null;
  const hash = slug ? `#/universes/${slug}` : '#/universes';
  if (location.hash !== hash) history.pushState(null, '', hash);
  U.ctx.S.calm = false;
  render(document.getElementById('app'), U.ctx);
  window.scrollTo(0, 0);
}

export const actions = {
  'uv-open': (el, ev) => { ev.preventDefault(); nav(el.dataset.slug); },
  'uv-back': (el, ev) => { ev.preventDefault(); nav(null); },
  'uv-f': (el) => {
    const { k, v } = el.dataset;
    if (k === 'hide') U.hide = !U.hide;
    else if (k === 'kind') U.kind = v;
    else if (k === 'order') {
      const name = (D().tags.find((g) => g.kind === 'franchise' && slugOf(g.name) === U.ctx.S.usub) || {}).name;
      if (name) { U.order[name] = v; ls('uv-order', JSON.stringify(U.order)); }
    }
    rerender();
  },
  'uv-seen': async (el) => {
    const id = +el.dataset.id;
    const t = D().titles.find((x) => x.id === id);
    if (!t) return;
    const on = !t.watched;
    t.watched = on;
    t.watched_at = on ? new Date().toISOString() : null;
    rerender();
    const row = document.getElementById(`uv-r-${id}`);
    if (row && on && !reduceMotion()) { row.classList.add('pop'); }
    try { await api('POST', `/api/titles/${id}/watched`, { watched: on }); }
    catch (e) { t.watched = !on; toast(e.message, true); rerender(); }
  },
};
