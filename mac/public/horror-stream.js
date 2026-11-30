// Horror in the app's own style: a featured film, poster rows by where you can watch, and a poster wall per year.
// Used when the Horror look is "Standard"; the four classic looks (horror.js) are one click away.
import { favHtml, esc, posterHtml } from './util.js';
import * as tonight from './tonight.js';

const PAGE = 60;
const ST = { ctx: null, sub: 'browse', status: 'unseen', where: 'any', sort: 'score', lim: PAGE };

const D = () => ST.ctx.S.data;
const svcs = () => D().services || [];
const svc = (c) => svcs().find((s) => s.code === c) || { code: c, name: c, colour: '#888' };
const subsOf = (t) => (t.india && t.india.status === 'streaming' ? t.india.subs || [] : (t.ott || []));
const free = (t) => subsOf(t).filter((c) => svc(c).free);
const rent = (t) => (t.india && t.india.rent) || [];
const yr = (t) => parseInt(t.years, 10) || null;
const nowYear = () => +(D().today || '').slice(0, 4) || new Date().getFullYear();
const out = (t) => !yr(t) || yr(t) <= nowYear();
const score = (t) => t.score ?? -1;   // the hidden combined score (server side)
const byScore = (a, b) => score(b) - score(a) || a.title.localeCompare(b.title);
const rating = (t) => (t.rt_score != null ? `${t.rt_score}%` : t.tmdb_rating ? `★ ${t.tmdb_rating.toFixed(1)}` : '');
const horror = () => D().titles.filter((t) => t.tags.genre.includes('Horror') && !t.placeholder && t.avail);
const lists = () => (D().lists || []).filter((l) => l.kind === 'year' && l.genre === 'Horror').sort((a, b) => b.year - a.year);
function listTitles(l) {
  const m = new Map(D().titles.map((t) => [t.id, t]));
  return D().list_items.filter((r) => r[0] === l.id).sort((a, b) => a[2] - b[2]).map((r) => m.get(r[1])).filter((t) => t && t.avail);
}
const runtime = (m) => (m ? (m >= 60 ? `${Math.floor(m / 60)}h ${m % 60 ? `${m % 60}m` : ''}`.trim() : `${m}m`) : '');

/** Short "where" for a poster caption, and the colour of that service. */
function where(t) {
  const all = subsOf(t);
  if (all.length) { const s = svc(all[0]); return { text: s.free ? `${s.name}, free` : s.name, colour: s.colour }; }
  if (rent(t).length) return { text: 'Rent only', colour: null };
  return { text: t.india && t.india.status === 'not_yet' ? 'Not in India yet' : '', colour: null };
}
function whereLong(t) {
  const f = free(t).map((c) => svc(c).name), paid = subsOf(t).filter((c) => !svc(c).free);
  if (paid.length) return `Streaming on ${paid.map((c) => svc(c).name).slice(0, 2).join(' and ')}.`;
  if (f.length) return `Free with ads on ${f[0]}.`;
  if (subsOf(t).length) return `Streams on ${subsOf(t).map((c) => svc(c).name).slice(0, 2).join(', ')}.`;
  if (rent(t).length) return 'Rent or buy only in India.';
  return 'Not streaming in India as far as the app knows.';
}

// ------------------------------------------------------------ browse: hero + rows

function rows() {
  const c = horror().filter((t) => !t.watched && out(t));
  const R = [];
  const cap = (a) => a.slice(0, 30);
  const fav = c.filter((t) => t.interested).sort(byScore);
  if (fav.length) R.push({ title: 'You’re interested in', items: fav.map((t) => ({ t, sub: [rating(t), where(t).text].filter(Boolean).join(' · ') })) });

  // One row per streaming service, biggest first.
  const counts = svcs().map((s) => ({ s, list: c.filter((t) => subsOf(t).includes(s.code)).sort(byScore) }))
    .filter((x) => x.list.length >= 3).sort((a, b) => b.list.length - a.list.length);
  for (const { s, list } of counts) {
    R.push({ title: s.free ? `Free on ${s.name}` : `Streaming on ${s.name}`, colour: s.colour, link: list.length > 30 ? ['#/horror/all', `See all ${list.length}`] : null, sub: 'all', where: `svc:${s.code}`, items: cap(list).map((t) => ({ t, sub: [yr(t), rating(t)].filter(Boolean).join(' · ') })) });
  }

  // Next film in each horror franchise: the ones you've started first.
  const nexts = [];
  for (const g of D().tags.filter((x) => x.kind === 'franchise')) {
    const films = D().titles.filter((t) => t.tags.franchise.includes(g.name) && !t.placeholder && t.avail).sort((a, b) => (yr(a) || 9999) - (yr(b) || 9999));
    if (!films.length || films.filter((t) => t.tags.genre.includes('Horror')).length / films.length < 0.5) continue;
    const seen = films.filter((t) => t.watched).length;
    const next = films.find((t) => !t.watched && out(t));
    if (next) nexts.push({ t: next, sub: `${g.name} · ${seen} of ${films.length} seen`, seen });
  }
  nexts.sort((a, b) => (b.seen ? 1 : 0) - (a.seen ? 1 : 0) || b.seen - a.seen);
  if (nexts.length >= 3) R.push({ title: 'Next in your franchises', link: ['#/universes', 'All franchises'], items: nexts });

  // The year lists, in the order you curated them.
  for (const l of lists()) {
    const all = listTitles(l), left = all.filter((t) => !t.watched);
    if (left.length) R.push({ title: `${l.year} horror`, n: left.length, link: [`#/horror/${l.year}`, `See all ${all.length}`], sub: l.year,
      items: cap(left).map((t) => ({ t, sub: [rating(t), where(t).text].filter(Boolean).join(' · ') })) });
  }
  const rentOnly = c.filter((t) => !subsOf(t).length && rent(t).length).sort(byScore);
  if (rentOnly.length >= 3) R.push({ title: 'Rent or buy only', items: cap(rentOnly).map((t) => ({ t, sub: [yr(t), rating(t)].filter(Boolean).join(' · ') })) });
  return R;
}

function rowHtml(r, ri) {
  return `<div class="tn-row" data-row="${ri}">
    <div class="tn-rhead"><h2 class="disp">${r.colour ? `<i class="hs-dot" style="background:${esc(r.colour)}" aria-hidden="true"></i>` : ''}${esc(r.title)}</h2>
      ${r.link ? `<a class="tn-link" href="${r.link[0]}"${r.sub ? ` data-act="hs-tab" data-sub="${r.sub}"${r.where ? ` data-where="${esc(r.where)}"` : ''}` : ''}>${esc(r.link[1])}</a>` : ''}
      <span class="tn-arrows"><button type="button" class="iconbtn sm" data-act="tn-scroll" data-dir="-1" aria-label="Scroll ${esc(r.title)} left">‹</button><button type="button" class="iconbtn sm" data-act="tn-scroll" data-dir="1" aria-label="Scroll ${esc(r.title)} right">›</button></span></div>
    <div class="tn-track" role="list">
      ${r.items.map(({ t, sub }, i) => `<div class="tn-item" role="listitem"><button type="button" class="tn-p" data-act="open" data-id="${t.id}" data-i="${i}" tabindex="${i === 0 ? 0 : -1}" aria-label="${esc(t.title)}${sub ? ', ' + esc(sub) : ''}">
        ${posterHtml(t.poster_id, 'tn-pimg', '')}
        <span class="tn-pt">${esc(t.title)}</span>
        <span class="tn-ps">${esc(sub || '')}</span>
      </button>${favHtml(t)}</div>`).join('')}
    </div>
  </div>`;
}

// ------------------------------------------------------------ poster wall (a year, or everything)

function wallSet() {
  const l = /^\d{4}$/.test(ST.sub) ? lists().find((x) => x.year === +ST.sub) : null;
  return { l, all: l ? listTitles(l) : horror() };
}

function wallFiltered(all) {
  const w = ST.where;
  let list = all.filter((t) => (ST.status === 'all' || (ST.status === 'seen') === !!t.watched) &&
    (w === 'any' || (w === 'free' && free(t).length) || (w === 'rent' && !subsOf(t).length && rent(t).length) ||
      (w.startsWith('svc:') && subsOf(t).includes(w.slice(4)))));
  if (ST.sort === 'score') list = list.slice().sort(byScore);
  else if (ST.sort === 'title') list = list.slice().sort((a, b) => a.title.localeCompare(b.title));
  else if (ST.sort === 'year') list = list.slice().sort((a, b) => (yr(b) || 0) - (yr(a) || 0) || a.title.localeCompare(b.title));
  return list;
}

function cardHtml(t) {
  const w = where(t);
  return `<article class="pc ${t.watched ? 'done' : ''}" data-act="open" data-id="${t.id}" tabindex="0" aria-label="${esc(t.title)}${t.watched ? ', seen' : ''}. Enter for details, W to mark seen.">
    <div class="pc-art">
      ${t.poster_id ? posterHtml(t.poster_id, 'pc-img', '') : `<span class="pc-img ph" aria-hidden="true"><b class="disp">${esc(t.title)}</b></span>`}
      ${favHtml(t)}
      <button class="pc-w ${t.watched ? 'on' : ''}" type="button" data-act="watch" data-id="${t.id}" aria-pressed="${!!t.watched}" aria-label="${t.watched ? 'Mark not seen' : 'Mark seen'}: ${esc(t.title)}" title="${t.watched ? 'Seen. Click to undo' : 'Mark seen'}"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m5 12.5 4.5 4.5L19 7.5"/></svg></button>
    </div>
    <span class="pc-t">${esc(t.title)}</span>
    <span class="pc-s">${w.colour ? `<i class="hs-dot" style="background:${esc(w.colour)}" aria-hidden="true"></i>` : ''}${esc([w.text, rating(t)].filter(Boolean).join(' · ') || String(yr(t) || ''))}</span>
  </article>`;
}

function wallHtml() {
  const { l, all } = wallSet();
  const seen = all.filter((t) => t.watched).length;
  const ready = all.filter((t) => !t.watched && subsOf(t).length).length;
  const list = wallFiltered(all);
  const chip = (k, v, label, colour) => `<button type="button" class="chip ${ST[k] === v ? 'on' : ''}" data-act="hs-set" data-k="${k}" data-v="${esc(v)}" aria-pressed="${ST[k] === v}">${colour ? `<i class="hs-dot" style="background:${esc(colour)}" aria-hidden="true"></i>` : ''}${esc(label)}</button>`;
  const used = svcs().filter((s) => all.some((t) => subsOf(t).includes(s.code))).map((s) => [s, all.filter((t) => subsOf(t).includes(s.code)).length]).sort((a, b) => b[1] - a[1]).map((x) => x[0]);
  const more = list.length - ST.lim;
  return `<div class="page-title ent"><h1 class="disp">${l ? `${l.year} horror` : 'All horror'}</h1>
      <p class="muted">${seen} of ${all.length} seen · ${ready} streaming in India</p></div>
    <section class="filters">
      <div class="tabs" role="group" aria-label="Seen or not">
        ${chip('status', 'unseen', 'Not seen')}${chip('status', 'seen', 'Seen')}${chip('status', 'all', 'Everything')}
        <label style="margin-left:auto"><span class="sr">Sort</span><select class="sel" data-act="hs-sort">
          ${[['score', 'Best reviewed'], ...(l ? [['list', 'Your list order']] : []), ['year', 'Newest first'], ['title', 'Title A–Z']].map(([k, n]) => `<option value="${k}" ${ST.sort === k ? 'selected' : ''}>${n}</option>`).join('')}
        </select></label>
      </div>
      <div class="tabs" role="group" aria-label="Where to watch">
        ${chip('where', 'any', 'Anywhere')}${chip('where', 'free', 'Free with ads')}
        ${used.map((s) => chip('where', `svc:${s.code}`, s.name, s.colour)).join('')}${chip('where', 'rent', 'Rent only')}
      </div>
    </section>
    <div id="hs-list">${list.length ? `<section class="grid calm">${list.slice(0, ST.lim).map(cardHtml).join('')}</section>
      ${more > 0 ? `<div class="center" style="margin-top:28px"><button class="more" type="button" data-act="hs-more">Show ${Math.min(PAGE, more)} more</button></div>` : ''}`
    : `<div class="empty"><b class="disp">Nothing here</b><span>${ST.status === 'unseen' ? 'You’ve seen everything that fits. Try “Everything”.' : 'Try another filter.'}</span></div>`}</div>`;
}

// ------------------------------------------------------------ page

function tabsHtml() {
  const tab = (sub, label) => `<a class="chip ${ST.sub === sub ? 'on' : ''}" href="#/horror/${sub}" data-act="hs-tab" data-sub="${sub}" ${ST.sub === sub ? 'aria-current="page"' : ''}>${label}</a>`;
  return `<nav class="hs-tabs" aria-label="Horror sections">
    ${tab('browse', 'Browse')}${lists().map((l) => tab(String(l.year), String(l.year))).join('')}${tab('all', 'All horror')}
    <a class="chip" href="#/universes">Franchises</a>
    <button type="button" class="chip hs-look" data-act="hh-world" data-w="grind" title="Switch to the Grindhouse, Gothic, VHS and Drive-in looks">Classic looks</button>
  </nav>`;
}

export function render(root, ctx) {
  ST.ctx = ctx;
  const want = ctx.S.hsub;
  const sub = /^\d{4}$/.test(want || '') && lists().some((l) => l.year === +want) ? want : want === 'all' ? 'all' : 'browse';
  if (sub !== ST.sub) { ST.lim = PAGE; ST.where = ST.pend || 'any'; ST.sort = /^\d{4}$/.test(sub) ? 'list' : 'score'; ST.status = 'unseen'; }
  ST.sub = sub; ST.pend = null;
  document.title = `${sub === 'browse' ? 'Horror' : sub === 'all' ? 'All horror' : sub + ' horror'} · Medusa`;
  const rs = sub === 'browse' ? rows() : [];
  root.innerHTML = `<div class="wrap ${sub === 'browse' ? 'home' : ''} hs">
    ${ctx.headerHtml()}
    ${sub === 'browse'
    ? `${tonight.heroSection(ctx, 'horror')}<section class="tn">
        ${tabsHtml()}
        <div class="tn-rows">${rs.map(rowHtml).join('') || '<div class="empty"><b class="disp">Nothing left to watch</b><span>Every horror film in your collection is marked seen.</span></div>'}</div></section>`
    : `${tabsHtml()}${wallHtml()}`}
  </div>`;
  ctx.bindSearch();
  if (sub === 'browse') tonight.after(ctx);
}

const again = () => { const y = window.scrollY; render(document.getElementById('app'), ST.ctx); window.scrollTo(0, y); };

export const actions = {
  'hs-tab': (el, ev) => {
    ev.preventDefault();
    ST.ctx.S.hsub = el.dataset.sub; ST.pend = el.dataset.where || null;
    history.pushState(null, '', `#/horror/${el.dataset.sub}`);
    render(document.getElementById('app'), ST.ctx);
    window.scrollTo(0, 0);
  },
  'hs-set': (el) => { ST[el.dataset.k] = el.dataset.v; ST.lim = PAGE; again(); },
  'hs-sort': (el) => { ST.sort = el.value; again(); },
  'hs-more': () => { ST.lim += PAGE; again(); },
};
