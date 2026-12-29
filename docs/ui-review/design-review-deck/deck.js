{
const $ = (q, r = document) => r.querySelector(q), $$ = (q, r = document) => [...r.querySelectorAll(q)];
const root = document.documentElement;
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const STAR = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m12 2.8 2.8 5.9 6.4.8-4.7 4.4 1.2 6.4L12 17.2l-5.7 3.1 1.2-6.4L2.8 9.5l6.4-.8Z"/></svg>';
const TICK = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="m2.5 8.5 3.6 3.7 7.4-8.4"/></svg>';
const PEOPLE = ['a', 'b'], N = ITEMS.length;
const dark = () => root.dataset.theme ? root.dataset.theme === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches;

/* ---------- saved answers: one document per page of the deck, plus review/setup for the two names ---------- */
const isObj = v => v && typeof v === 'object' && !Array.isArray(v);
const merge = (a, b) => { const o = { ...a }; for (const k in b) o[k] = isObj(b[k]) ? merge(isObj(o[k]) ? o[k] : {}, b[k]) : b[k]; return o; };
const KEY = 'bc-review-1';
const keep = v => { try { if (v === undefined) return JSON.parse(localStorage.getItem(KEY) || 'null'); localStorage.setItem(KEY, JSON.stringify(v)); } catch (e) { return null; } };
let server = {}, pend = {}, fly = {}, there = {}, ready = {}, db = null, mode = 'wait', late = 0;
const doc = p => merge(merge(server[p] || {}, fly[p] || {}), pend[p] || {});
const ans = id => doc('answers/' + id), setup = () => doc('review/setup');
const name = k => (setup()[k] || '').trim() || (k === 'a' ? 'Reviewer 1' : 'Reviewer 2');
const col = p => p.split('/')[0];
let note = '', noteBad = false;
function status() {
  const waiting = Object.keys(pend).length + Object.keys(fly).length;
  if (mode === 'local') note = 'Saved on this device only.', noteBad = true;
  else if (mode === 'read') note = 'You can look, but you need Contributor access to save.', noteBad = true;
  else if (mode === 'lost') note = 'Lost the saved answers. Reload the page. Your changes are kept on this device.', noteBad = true;
  else if (mode === 'late') note = 'Can’t reach the saved answers yet. Your changes are kept on this device.', noteBad = true;
  else if (mode === 'wait') note = waiting ? 'Saving' : '', noteBad = false;
  else note = waiting ? 'Saving' : 'Answers save as you go.', noteBad = false;
  $$('[data-save]').forEach(el => { if (el.textContent !== note) el.textContent = note; el.classList.toggle('bad', noteBad); });
}
function change(path, patch, wait = 0) {
  pend[path] = merge(pend[path] || {}, patch);
  keep(mode === 'local' ? merge(keep() || {}, { all: { [path]: doc(path) } }) : { pend: merge(pend, {}) });
  if (mode === 'local') { server[path] = doc(path); delete pend[path]; }
  status(); paint();
  clearTimeout(change['t' + path]); change['t' + path] = setTimeout(() => flush(path), wait);
}
async function flush(path) {
  if (!db || mode === 'read' || mode === 'lost' || !ready[col(path)] || fly[path] || !pend[path]) return;
  const part = pend[path]; delete pend[path]; fly[path] = part;
  let again = 0;
  try {
    const ref = db.doc(path);
    if (there[path]) await ref.update(part); else await ref.set(doc(path));
    there[path] = true; server[path] = merge(server[path] || {}, part);
  } catch (e) {
    pend[path] = merge(part, pend[path] || {});
    if (e.code === 'invalid_argument' && there[path]) { there[path] = false; again = 50; }
    else if (e.code === 'invalid_argument') mode = 'read';
    else if (/^(revoked|not_granted|capability_disabled|capability_removed)$/.test(e.code)) mode = 'lost';
    else again = 3000 + Math.random() * 2000;
  }
  delete fly[path];
  keep(Object.keys(pend).length ? { pend } : { pend: {} });
  status();
  if (pend[path] && mode === 'live') setTimeout(() => flush(path), again);
}
function arrive(c) { ready[c] = true; if (ready.answers && ready.review) { clearTimeout(late); if (mode !== 'read' && mode !== 'lost') mode = 'live'; } status(); Object.keys(pend).filter(p => col(p) === c).forEach(flush); }
const gone = () => { clearTimeout(late); mode = 'lost'; status(); };
async function connect() {
  const use = window.claude && window.claude.use;
  const local = () => { mode = 'local'; const k = keep() || {}; server = merge(k.all || {}, server); for (const p in pend) { server[p] = doc(p); delete pend[p]; } keep({ all: server }); status(); paint(); };
  if (!use) return local();
  late = setTimeout(() => { mode = 'late'; status(); }, 10000);
  try { db = await window.claude.use('db'); } catch (e) { db = null; }
  if (!db) { clearTimeout(late); return local(); }
  db.collection('answers').onSnapshot(s => {
    s.docs.forEach(d => { server['answers/' + d.id] = d.data() || {}; there['answers/' + d.id] = true; });
    s.docChanges().forEach(c => { if (c.type === 'removed') { delete server['answers/' + c.doc.id]; there['answers/' + c.doc.id] = false; } });
    if (!s.metadata.fromCache) arrive('answers');
    paint();
  }, gone);
  db.doc('review/setup').onSnapshot(s => {
    there['review/setup'] = s.exists; server['review/setup'] = s.exists ? s.data() : {};
    if (!s.metadata.fromCache) arrive('review');
    paint();
  }, gone);
}

/* ---------- the running snippet ---------- */
const live = $('#live'), snip = $('#snip'), hold = $('#hold');
let alive = false, dev = 'desk', shade = null, club = 'red', old = false, dayv = 'mon', at = -1;
const say = m => alive && live.contentWindow.postMessage({ bc: 1, ...m }, '*');
const shadeNow = () => shade || (dark() ? 'dark' : 'light');
const scene = () => at < 0 || at >= N ? { id: 'cover', view: 'home', dev: 'desk' } : ITEMS[at];
const show = () => { const s = scene(); say({ id: s.id, mode: shadeNow(), club, phone: dev === 'phone', ...(s.ten ? { ten: s.ten } : { view: s.view, today: dayv }) }); };
addEventListener('message', e => {
  if (e.source !== live.contentWindow || !e.data || e.data.bc !== 1) return;
  if (e.data.t === 'ready') { alive = true; show(); }
  else if (e.data.t === 'shown') { snip.classList.add('on'); tools(); }
  else if (e.data.t === 'key') step(e.data.k === 'ArrowRight' ? 1 : -1);
});
function fit() {
  if (at >= N) return;
  const cs = getComputedStyle(hold), aw = hold.clientWidth - parseFloat(cs.paddingLeft) * 2, ah = hold.clientHeight - parseFloat(cs.paddingTop) - parseFloat(cs.paddingBottom);
  if (aw < 50 || ah < 50) return;
  const phone = dev === 'phone' && !old, z = !old && !phone && scene().zoom; let w, h, k;
  if (z) { // a close-up: fill the space with this part of the page, and leave the rest a scroll away
    const full = z[4] || 960; k = Math.max(Math.min(aw / z[2], ah / z[3]), aw / (full - z[0]));
    live.style.width = full + 'px'; live.style.height = z[1] + ah / k + 'px'; live.style.transform = `scale(${k}) translate(${-z[0]}px,${-z[1]}px)`;
    snip.style.width = aw + 'px'; snip.style.height = ah + 'px'; snip.classList.remove('ph'); return;
  }
  if (phone) { k = Math.min(Math.max(ah / 700, .86), 1.35, aw / 390); w = 390; h = Math.min(ah / k, 844); }
  else { w = Math.max(780, Math.min(1120, aw)); k = Math.min(1.4, aw / w); h = Math.min(ah / k, old ? w * .68 : 900); }
  live.style.width = w + 'px'; live.style.height = h + 'px'; live.style.transform = `scale(${k})`;
  snip.style.width = w * k + 'px'; snip.style.height = h * k + 'px'; snip.classList.toggle('ph', phone);
}
new ResizeObserver(fit).observe(hold);
matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => { if (!shade) { say({ mode: shadeNow() }); tools(); } });
new MutationObserver(() => { if (!shade) { say({ mode: shadeNow() }); tools(); } }).observe(root, { attributes: true, attributeFilter: ['data-theme'] });

const seg = (key, label, opts, cur, cls = '') => `<div class="seg ${cls}" role="group" aria-label="${label}">${opts.map(o => `<button class="b" data-tool="${key}" data-v="${o[0]}" aria-pressed="${o[0] === cur}"${o[2] ? ` aria-label="${o[2]}"` : ''}>${o[1]}</button>`).join('')}</div>`;
function tools() {
  if (at >= N) return;
  const s = scene(), on = snip.classList.contains('on'), f = document.activeElement, was = f && f.dataset && f.dataset.tool ? [f.dataset.tool, f.dataset.v] : null;
  const tip = old ? `This is ${s.was} today.` : on ? (s.tip || 'It’s running, so have a play.') : 'Loading. This is a still picture for now.';
  $('#tools').innerHTML = `<p>${tip}</p>`
    + (s.today ? seg('old', 'New or today', [['', 'New'], ['1', 'Today']], old ? '1' : '') : '')
    + (old ? '' : (s.clubs ? seg('club', 'Club colour', [['red', '<i style="background:#d4141f"></i>', 'Red'], ['navy', '<i style="background:#1f3f95"></i>', 'Navy'], ['green', '<i style="background:#0c6f47"></i>', 'Green']], club, 'sw') : '')
    + (s.days ? seg('day', 'Day', [['mon', 'Mon'], ['thu', 'Thu'], ['sat', 'Sat'], ['sun', 'Sun'], ['end', 'March']], dayv) : '')
    + seg('dev', 'Size', [['desk', 'Desktop'], ['phone', 'Phone']], dev, 'desk')
    + (s.ten ? '<button class="b" data-tool="again">Play it again</button>' : ''))
    + seg('shade', 'Light or dark', [['light', 'Light'], ['dark', 'Dark']], shadeNow())
    + `<button class="b" data-tool="big" aria-pressed="${document.body.classList.contains('big')}">Bigger</button>`;
  if (was) { const b = $$('#tools [data-tool]').find(x => x.dataset.tool === was[0] && (x.dataset.v || '') === (was[1] || '')); b && b.focus({ preventScroll: true }); }
}
function oldPic() {
  const s = scene(), o = $('#old'); o.hidden = !old;
  if (old) { o.src = `img/today-${s.today}-${s.today === 'iq' ? 'dark' : shadeNow()}.webp`; o.alt = `A picture of ${s.was} today`; }
}
$('#tools').addEventListener('click', e => {
  const b = e.target.closest('[data-tool]'); if (!b) return; const k = b.dataset.tool, v = b.dataset.v;
  if (k === 'old') { old = !!v; oldPic(); fit(); }
  if (k === 'club') { club = v; root.dataset.club = v; say({ club }); }
  if (k === 'day') { dayv = v; say({ day: v }); }
  if (k === 'dev') { dev = v; fit(); say({ phone: v === 'phone' }); }
  if (k === 'shade') { shade = v; say({ mode: v }); oldPic(); }
  if (k === 'again') show();
  if (k === 'big') { document.body.classList.toggle('big'); fit(); }
  tools();
});

/* ---------- a page ---------- */
const decided = id => ans(id).decide || '';
const started = id => { const d = ans(id); return !!d.decide || PEOPLE.some(k => d[k] && (d[k].stars || d[k].like || d[k].note)); };
const words = (html, dir) => { const w = $('#words'); w.style.setProperty('--from', dir < 0 ? '-14px' : '14px'); w.className = ''; w.innerHTML = html; void w.offsetWidth; w.className = 'in'; };
function cover(dir) {
  words(`<h1 id="h" tabindex="-1">The new look, page by page</h1>
<p class="say">There are ${N} pages. Each one runs a piece of the new design, so you can use it while you talk about it.</p>
<p>Tick it if you like it and give it stars, from 5 down to 1. Then choose together: build it, change it or leave it.</p>
<p class="k">Applecross’s records are real. Accounts, selection, votes, fees, cards and scouting are samples with invented names.</p>
<p><a href="${PROTOTYPE}">Open the full prototype</a></p>`, dir);
  $('#form').innerHTML = `<div class="nm">${PEOPLE.map((k, i) => `<label>${i ? 'And who else?' : 'Who’s reviewing?'}<input id="nm-${k}" data-name="${k}" maxlength="30" autocomplete="off" placeholder="First name"></label>`).join('')}</div>`;
}
function page(it, dir) {
  const g = GROUPS.find(x => x.id === it.g), mates = ITEMS.filter(x => x.g === it.g);
  words(`<p class="k">${g.name}, ${mates.indexOf(it) + 1} of ${mates.length}</p><h1 id="h" tabindex="-1">${it.name}</h1><p class="say">${it.say}</p>
<dl>${[it.a, it.b, it.c].map(x => `<div><dt>${x[0]}</dt><dd>${x[1]}</dd></div>`).join('')}</dl>`, dir);
  $('#form').innerHTML = `<div class="fm">${PEOPLE.map(k => `<div class="who" data-who="${k}"><div><b id="w-${k}"></b><div class="stars" role="radiogroup" aria-label="Stars" data-k="${k}">${[1, 2, 3, 4, 5].map(n => `<button role="radio" data-star="${n}" aria-label="${n} star${n > 1 ? 's' : ''}">${STAR}</button>`).join('')}</div></div>
<div><button class="b like" data-like="${k}">${TICK}Like it</button><textarea id="n-${k}" data-note="${k}" rows="1" maxlength="2000" placeholder="What do you think?"></textarea></div></div>`).join('')}
<div class="dec"><h2 id="dh">What do we do with it?</h2><div class="row" role="radiogroup" aria-labelledby="dh">${DECIDE.map(d => `<button class="b ${d[0] === 'build' ? 'yes' : ''}" role="radio" data-decide="${d[0]}">${d[1]}</button>`).join('')}</div></div>
<div class="dec" id="needs" hidden><h2 id="nh">What needs work?</h2><div class="tags" role="group" aria-labelledby="nh">${NEEDS.map(t => `<button class="b" data-need="${t}">${t}</button>`).join('')}</div></div></div>`;
}
const grow = t => { t.style.height = 'auto'; t.style.height = Math.min(t.scrollHeight + 2, 160) + 'px'; };
const roving = (els, on) => els.forEach((b, i) => { b.setAttribute('aria-checked', i === on); b.tabIndex = i === Math.max(on, 0) ? 0 : -1; });
/* puts the saved answers on what is already on screen, and never touches a field someone is typing in */
function paint() {
  marks();
  if (at >= N) return sums();
  $$('[data-name]').forEach(i => { const v = setup()[i.dataset.name] || ''; if (document.activeElement !== i && i.value !== v) i.value = v; });
  if (at < 0) return;
  const d = ans(ITEMS[at].id);
  PEOPLE.forEach(k => {
    const p = d[k] || {}, box = $(`[data-who=${k}]`); if (!box) return;
    $('b', box).textContent = name(k); $('.stars', box).setAttribute('aria-label', `${name(k)}, stars`);
    $$('[data-star]', box).forEach((b, i) => b.classList.toggle('on', i < (p.stars || 0)));
    roving($$('[data-star]', box), (p.stars || 0) - 1);
    const l = $('[data-like]', box); l.setAttribute('aria-pressed', !!p.like); l.setAttribute('aria-label', `${name(k)} likes it`);
    const t = $('textarea', box); t.setAttribute('aria-label', `${name(k)}, note`);
    if (document.activeElement !== t && t.value !== (p.note || '')) { t.value = p.note || ''; } grow(t);
  });
  roving($$('[data-decide]'), DECIDE.findIndex(x => x[0] === d.decide));
  $('#needs').hidden = d.decide !== 'change';
  $$('[data-need]').forEach(b => b.setAttribute('aria-pressed', !!(d.needs && d.needs[b.dataset.need])));
}
function marks() {
  const done = ITEMS.filter(i => decided(i.id)).length;
  $$('#ticks button').forEach((b, i) => { const it = ITEMS[i], d = decided(it.id); b.className = d || (started(it.id) ? 'part' : ''); b.toggleAttribute('aria-current', i === at); const t = `${i + 1}. ${it.name}, ${d ? DECIDE.find(x => x[0] === d)[1].toLowerCase() : 'not decided'}`; b.setAttribute('aria-label', t); b.title = t; });
  const c = $('#nav [data-sec=answers] .n'); if (c) c.textContent = `${done} of ${N}`;
  const j = $('#jump'); if (j.options.length) ITEMS.forEach((it, i) => { const o = j.options[i + 1], d = decided(it.id), t = `${i + 1} of ${N}. ${it.name}${d ? ', ' + DECIDE.find(x => x[0] === d)[1].toLowerCase() : ''}`; if (o.textContent !== t) o.textContent = t; });
}
$('#panel').addEventListener('click', e => {
  const b = e.target.closest('button'); if (!b || at < 0 || at >= N) return; const path = 'answers/' + ITEMS[at].id, d = doc(path);
  if (b.dataset.star) { const k = b.parentElement.dataset.k, n = +b.dataset.star; change(path, { [k]: { stars: (d[k] || {}).stars === n ? 0 : n } }); }
  if (b.dataset.like) { const k = b.dataset.like; change(path, { [k]: { like: !(d[k] || {}).like } }); }
  if (b.dataset.decide) { change(path, { decide: d.decide === b.dataset.decide ? '' : b.dataset.decide }); if (d.decide !== 'change' && b.dataset.decide === 'change') $('#needs').scrollIntoView({ block: 'nearest' }); }
  if (b.dataset.need) change(path, { needs: { [b.dataset.need]: !(d.needs || {})[b.dataset.need] } });
});
$('#panel').addEventListener('input', e => {
  const t = e.target;
  if (t.dataset.note) { grow(t); change('answers/' + ITEMS[at].id, { [t.dataset.note]: { note: t.value } }, 700); }
  if (t.dataset.name) change('review/setup', { [t.dataset.name]: t.value }, 700);
});
$('#panel').addEventListener('keydown', e => {
  const g = e.target.closest('[role=radiogroup]'), d = { ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1 }[e.key]; if (!g || !d) return;
  e.preventDefault(); const l = $$('[role=radio]', g), i = l.indexOf(e.target.closest('[role=radio]')), n = l[(i + d + l.length) % l.length];
  if (n.getAttribute('aria-checked') !== 'true') n.click(); n.focus();
});

/* ---------- the answers ---------- */
const stars = n => `<span class="ms" role="img" aria-label="${n || 'No'} star${n === 1 ? '' : 's'}">${[1, 2, 3, 4, 5].map(i => STAR.replace('<svg', `<svg class="${i <= n ? 'on' : ''}"`)).join('')}</span>`;
const score = id => { const l = PEOPLE.map(k => (ans(id)[k] || {}).stars || 0).filter(Boolean); return l.length ? l.reduce((a, b) => a + b) / l.length : 0; };
const needs = id => NEEDS.filter(t => (ans(id).needs || {})[t]);
const lists = () => [...DECIDE, ['', 'Not decided yet']].map(d => [...d, ITEMS.filter(i => decided(i.id) === d[0]).sort((a, b) => score(b.id) - score(a.id))]);
let drawn = '';
function sums() {
  const L = lists(), n = Object.fromEntries(L.map(l => [l[0], l[2].length])), done = N - n[''];
  const head = !done ? 'Nothing decided yet.' : `${n.build} to build, ${n.change} to change, ${n.leave} to leave.`;
  const html = `<div><div class="sh1"><div><h1 id="h" tabindex="-1">${head}</h1><p>${n[''] ? `${n['']} still to decide. ` : 'That’s all of them. '}Highest stars first in each list. Tap a name to go back to its page.</p><p data-save class="${noteBad ? 'bad' : ''}">${note}</p></div>
<button class="b red" id="docopy">Copy the answers</button>
<div class="split" role="img" aria-label="${head}">${L.map(l => l[2].length ? `<i class="${l[0]}" style="flex:${l[2].length}"></i>` : '').join('')}</div><textarea id="copy" hidden readonly aria-label="Your answers as text"></textarea></div>
${L.filter(l => l[2].length).map(l => `<section class="lst"><h2>${l[1]}<span>${l[2].length}</span></h2><ul>${l[2].map(it => { const d = ans(it.id), ne = needs(it.id); return `<li><img src="img/${it.id}.webp" alt="" loading="lazy"><div class="t"><button data-go="${it.id}">${it.name}</button><p>${GROUPS.find(g => g.id === it.g).name}</p>${l[0] === 'change' && ne.length ? `<p>Needs work: ${ne.join(', ').toLowerCase()}</p>` : ''}</div>${PEOPLE.map(k => { const p = d[k] || {}; return `<div class="sc"><b>${esc(name(k))}</b>${stars(p.stars || 0)}<p>${p.like ? 'Likes it. ' : ''}${esc(p.note)}</p></div>`; }).join('')}</li>`; }).join('')}</ul></section>`).join('')}</div>`;
  if (html === drawn) return; drawn = html;
  const f = document.activeElement, was = f && f.dataset && f.dataset.go, c = $('#copy'), open = c && !c.hidden;
  $('#sum').innerHTML = html;
  if (was) { const b = $(`#sum [data-go="${was}"]`); b && b.focus({ preventScroll: true }); }
  if (open) { $('#copy').hidden = false; $('#copy').value = text(); }
}
const text = () => 'BetterCricket design review\n' + lists().filter(l => l[2].length).map(l => `\n${l[1]} (${l[2].length})\n` + l[2].map(it => { const d = ans(it.id), ne = needs(it.id); return `- ${it.name}` + PEOPLE.map(k => { const p = d[k] || {}, b = [p.stars ? `${p.stars} star${p.stars > 1 ? 's' : ''}` : '', p.like ? 'likes it' : '', p.note ? `"${p.note.trim()}"` : ''].filter(Boolean); return b.length ? `\n    ${name(k)}: ${b.join(', ')}` : ''; }).join('') + (l[0] === 'change' && ne.length ? `\n    Needs work: ${ne.join(', ').toLowerCase()}` : ''); }).join('\n')).join('\n');
$('#sum').addEventListener('click', async e => {
  const b = e.target.closest('button'); if (!b) return;
  if (b.dataset.go) return go(ITEMS.findIndex(i => i.id === b.dataset.go));
  if (b.id === 'docopy') { const c = $('#copy'); try { await navigator.clipboard.writeText(text()); b.textContent = 'Copied'; } catch (err) { c.hidden = false; c.value = text(); c.focus(); c.select(); b.textContent = 'Copy it from the box'; } setTimeout(() => { b.textContent = 'Copy the answers'; }, 2500); }
});

/* ---------- moving about ---------- */
const slug = i => i < 0 ? 'start' : i >= N ? 'answers' : ITEMS[i].id;
const fromHash = () => { const h = location.hash.slice(1); return h === 'answers' ? N : ITEMS.findIndex(i => i.id === h); };
function go(i, first) {
  i = Math.max(-1, Math.min(N, i)); if (i === at && !first) return; const dir = i < at ? -1 : 1;
  $$('textarea[data-note],input[data-name]').forEach(t => t === document.activeElement && t.blur());
  at = i; old = false; dayv = 'mon'; club = i >= 0 && i < N && ITEMS[i].club || 'red'; root.dataset.club = club; document.body.classList.remove('big');
  document.body.classList.toggle('cover', i < 0);
  const sum = i >= N; $('#stage').hidden = $('#panel').hidden = sum; $('#sum').hidden = !sum;
  if (!sum) {
    const s = scene(); dev = innerWidth < 700 ? 'phone' : s.dev;
    $('#still').src = `img/${i < 0 ? 'home' : s.id}.webp`; oldPic(); i < 0 ? cover(dir) : page(s, dir); tools(); fit(); show();
    snip.style.setProperty('--from', dir < 0 ? '-28px' : '28px'); snip.classList.remove('in'); void snip.offsetWidth; snip.classList.add('in');
    $('#panel').scrollTop = 0;
    $('#sum').innerHTML = '';
  } else { drawn = ''; $('#words').innerHTML = $('#form').innerHTML = ''; $('#sum').scrollTop = 0; }
  scrollTo(0, 0); paint(); status();
  $('#prev').disabled = i < 0; $('#next').textContent = i < 0 ? 'Start' : i === N - 1 ? 'See the answers' : i === N ? 'To the start' : 'Next';
  const g = sum ? 'answers' : i < 0 ? '' : ITEMS[i].g; $$('#nav button').forEach(b => b.toggleAttribute('aria-current', b.dataset.sec === g));
  $('#jump').value = String(i);
  if (!first) { try { if (location.hash.slice(1) !== slug(i)) location.hash = slug(i); } catch (e) {} $('#live-say').textContent = i < 0 ? 'Start' : sum ? 'Your answers' : `Page ${i + 1} of ${N}, ${ITEMS[i].name}`; }
}
const step = d => at === N && d > 0 ? go(-1) : go(at + d);
$('#nav').innerHTML = [...GROUPS, { id: 'answers', name: 'Your answers', short: 'Answers' }].map(g => `<button data-sec="${g.id}"><span class="lg">${g.name}</span><span class="sh">${g.short}</span>${g.id === 'answers' ? '<span class="n"></span>' : ''}</button>`).join('');
$('#ticks').innerHTML = ITEMS.map((it, i) => `<button data-i="${i}"><i></i></button>`).join('');
$('#jump').innerHTML = '<option value="-1">Start</option>' + ITEMS.map((it, i) => `<option value="${i}"></option>`).join('') + `<option value="${N}">Your answers</option>`;
$('#nav').addEventListener('click', e => { const b = e.target.closest('button'); if (b) go(b.dataset.sec === 'answers' ? N : ITEMS.findIndex(i => i.g === b.dataset.sec)); });
$('#ticks').addEventListener('click', e => { const b = e.target.closest('button'); if (b) go(+b.dataset.i); });
$('#jump').addEventListener('change', e => go(+e.target.value));
$('#prev').addEventListener('click', () => step(-1)); $('#next').addEventListener('click', () => step(1));
addEventListener('hashchange', () => go(fromHash()));
addEventListener('keydown', e => {
  if (e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey) return;
  if (e.key === 'Escape' && document.body.classList.contains('big')) { document.body.classList.remove('big'); fit(); tools(); return; }
  if (!/^Arrow(Left|Right)$/.test(e.key) || e.target.closest && e.target.closest('input,textarea,select,[role=radiogroup]')) return;
  e.preventDefault(); step(e.key === 'ArrowRight' ? 1 : -1);
});
addEventListener('visibilitychange', () => { if (document.hidden) Object.keys(pend).forEach(flush); });

window.claude?.hot?.snapshot?.(() => ({ at, pend: merge(merge({}, fly), pend) }));
function start(d) {
  const k = keep() || {}; pend = merge(k.pend || {}, (d && d.pend) || {});
  go(d && Number.isInteger(d.at) && !location.hash ? d.at : fromHash(), true);
  live.src = 'proto.html#deck';
  connect(); status(); paint();
}
window.claude?.hot?.ready ? window.claude.hot.ready(start) : start(window.claude?.hot?.data ?? {});
}
