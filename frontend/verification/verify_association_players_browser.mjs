// Drives BetterAssociation's Player Spotlight in Chromium, with the API stubbed
// at the network layer (backend: routers/association.py, services/association_players.py).
//
//   npx vite build && npx vite preview --port 5199 &
//   node frontend/verification/verify_association_players_browser.mjs [baseUrl]
//
// What a build cannot tell you: that the sidebar reaches the page; that picking a
// club asks for THAT club's players; that "Open merged" sends both profiles to the
// player read and says the merge is temporary; that a profile from another club
// can be merged and one taken out; that the season view asks for the newest year;
// that the CSV holds each profile and the merged total; that a post opens on the
// Player Spotlight layouts with the same profiles, scope and year, and draws the
// player; and that the page fits a 390px phone. SHOTS=dir saves screenshots.
import { existsSync, mkdirSync, readFileSync } from 'node:fs'
import { chromium } from 'playwright'

const BASE = process.argv[2] || 'http://127.0.0.1:5199'
const EXECUTABLE = process.env.PW_CHROMIUM || '/opt/pw-browsers/chromium'
const SHOTS = process.env.SHOTS || ''
if (SHOTS) mkdirSync(SHOTS, { recursive: true })

let pass = 0, fail = 0
const ck = (name, cond, extra = '') => {
  if (cond) { pass++; console.log(`PASS ${name}`) } else { fail++; console.log(`FAIL ${name}${extra ? `  ${extra}` : ''}`) }
}
// Every action goes through these so a build without the feature reports
// failures instead of crashing on a missing element.
const press = async (loc) => { try { await loc.first().click({ timeout: 5000 }); return true } catch { return false } }
const choose = async (loc, value) => { try { await loc.first().selectOption(value, { timeout: 5000 }); return true } catch { return false } }

const SETTINGS = { id: 'ws-1', name: 'WASTCA', short_name: 'WASTCA', slug: null, workspace_kind: 'association', logo_url: null, primary_color: '#0b1530', accent_color: '#ffc233', theme_config: null }
const A = 'aaaaaaaa-0000-0000-0000-000000000001'
const B = 'bbbbbbbb-0000-0000-0000-000000000002'
const S1 = '11111111-0000-0000-0000-000000000001'
const S2 = '11111111-0000-0000-0000-000000000002'
const S3 = '11111111-0000-0000-0000-000000000003'
const C = 'cccccccc-0000-0000-0000-000000000003'
const HIDDEN = '99999999-0000-0000-0000-000000000009'
const CLUBS = {
  clubs: [
    { id: A, name: 'Alpha Cricket Club', short: 'Alpha', logo: null, colour: null, grades: [{ id: 'g1', name: '1st Grade', team: 'Alpha 1st XI' }] },
    { id: B, name: 'Bravo Cricket Club', short: 'Bravo', on_bettercricket: true, logo: null, colour: null, grades: [{ id: 'g1', name: '1st Grade', team: 'Bravo 1st XI' }] },
    { id: C, name: 'Charlie Cricket Club', short: 'Charlie', logo: null, colour: null, grades: [{ id: 'g1', name: '1st Grade', team: 'Charlie 1st XI' }] },
  ],
  grades: [{ id: 'g1', name: '1st Grade' }], failed: [], no_sources: false,
}
const ROSTER = {
  [A]: { club: CLUBS.clubs[0], career: { status: 'ready' }, source: 'ca',
    players: [
      { pid: S1, name: 'Sam Smith', career: { matches: 50, runs: 1200, wickets: 30, catches: 21 }, season: [{ grade: '1st Grade', matches: 3, runs: 120, wickets: 2, catches: 1 }] },
      { pid: S2, name: 'Samuel Smith', career: { matches: 10, runs: 300, wickets: 8, catches: 4 }, season: [] },
    ],
    similar: [{ pids: [S1, S2], names: ['Sam Smith', 'Samuel Smith'], reason: 'similar name' }] },
  [B]: { club: CLUBS.clubs[1], career: { status: 'ready' }, source: 'club',
    players: [{ pid: S3, name: 'Sam Smith', career: { matches: 8, runs: 160, wickets: 0, catches: 2 }, season: [] }], similar: [] },
}
const rec = (o) => ({ matches: 0, inns: 0, runs: 0, not_outs: 0, balls_faced: 0, hs: 0, hs_not_out: false, fifties: 0, hundreds: 0, ducks: 0, fours: null, sixes: null,
  bowl_inns: 0, balls: 0, maidens: 0, wickets: 0, bowl_runs: 0, best_w: null, best_r: null, five_fors: 0, catches: 0, stumpings: 0, run_outs: 0,
  bat_avg: null, bat_sr: null, bowl_avg: null, bowl_sr: null, econ: null, overs: null, hs_text: null, best_text: null, ...o })
// Bravo is on BetterCricket, so its figures are its own records.
const SRC = { [A]: 'ca', [B]: 'club', [C]: 'ca' }
const CAREER = {
  [`${A}:${S1}`]: { name: 'Sam Smith', club: 'Alpha', club_name: 'Alpha Cricket Club', rec: rec({ matches: 50, inns: 48, runs: 1200, not_outs: 5, wickets: 30, catches: 21, hs_text: '88*', bat_avg: 27.91, best_text: '4/22', overs: '100', econ: 5.4 }) },
  [`${A}:${S2}`]: { name: 'Samuel Smith', club: 'Alpha', club_name: 'Alpha Cricket Club', rec: rec({ matches: 10, inns: 10, runs: 300, not_outs: 1, wickets: 8, catches: 4, hs_text: '102', hundreds: 1, best_text: '5/20' }) },
  [`${B}:${S3}`]: { name: 'Sam Smith', club: 'Bravo', club_name: 'Bravo Cricket Club', rec: rec({ matches: 8, inns: 8, runs: 160, catches: 2, hs_text: '61' }) },
  [`${C}:${S1}`]: { name: 'Sam Smith', club: 'Charlie', club_name: 'Charlie Cricket Club', rec: rec({ matches: 4, inns: 4, runs: 70, not_outs: 1, wickets: 3, hs_text: '33', bat_avg: 23.33 }) },
}
// The player at the other clubs. Charlie is not read until the page asks
// (?read=true); the poll after that finds Sam's own profile there.
function elsewhereOf(p, read, st) {
  const keys = p.split(',').filter(Boolean)
  if (read) st.asked = (st.asked || 0) + 1
  const done = (st.asked || 0) > 0 && (st.polls = (st.polls || 0) + 1) > 1
  const row = (k, reason) => ({ key: k, club_id: k.split(':')[0], pid: k.split(':')[1], name: CAREER[k].name, club: CAREER[k].club, club_name: CAREER[k].club_name,
    logo: null, colour: null, matches: CAREER[k].rec.matches, runs: CAREER[k].rec.runs, wickets: CAREER[k].rec.wickets, catches: 0, reason, source: SRC[k.split(':')[0]] })
  return {
    names: ['Sam Smith'],
    same: done && !keys.includes(`${C}:${S1}`) ? [row(`${C}:${S1}`, 'same profile')] : [],
    similar: keys.includes(`${B}:${S3}`) ? [] : [row(`${B}:${S3}`, 'same name')],
    more: 0,
    clubs: { total: 3, checked: done ? 3 : 2, reading: (st.asked && !done) ? ['Charlie'] : [], waiting: st.asked ? [] : ['Charlie'], failed: [], started: read ? ['Charlie'] : [] },
    lens: 'x',
  }
}
function playerOf(p, year) {
  const keys = p.split(',').filter(Boolean)
  const profiles = keys.map((k) => ({ key: k, club_id: k.split(':')[0], pid: k.split(':')[1], name: CAREER[k].name, club: CAREER[k].club, club_name: CAREER[k].club_name, logo: null, colour: null, career_status: 'ready', source: SRC[k.split(':')[0]], career: CAREER[k].rec }))
  const sum = (f) => keys.reduce((n, k) => n + (CAREER[k].rec[f] || 0), 0)
  const byClub = {}
  for (const k of keys) {
    const c = k.split(':')[0]
    const b = byClub[c] || (byClub[c] = { club_id: c, club: CAREER[k].club, club_name: CAREER[k].club_name, profiles: 0, source: SRC[c], ...rec({}) })
    b.profiles += 1
    for (const f of ['matches', 'runs', 'wickets', 'catches']) b[f] += CAREER[k].rec[f] || 0
  }
  const total = rec({ matches: sum('matches'), runs: sum('runs'), wickets: sum('wickets'), catches: sum('catches'), hundreds: sum('hundreds'), hs_text: keys.length > 1 ? '102' : CAREER[keys[0]].rec.hs_text, best_text: keys.length > 1 ? '5/20' : CAREER[keys[0]].rec.best_text })
  const season = year ? { year, rows: [{ season_id: 'x1', season: 'Premier 2025/26', club: 'Alpha', club_id: A, source: 'ca', ...rec({ matches: 8, runs: 300 }) }, { season_id: 'x2', season: 'T20 Bash 2026', club: 'Alpha', club_id: A, source: 'ca', ...rec({ matches: 4, runs: 50 }) }],
    total: rec({ matches: 12, runs: 350 }), failed: [] } : null
  return { profiles, merged: keys.length > 1, name: profiles[0].name, club: profiles[0].club, club_name: profiles[0].club_name, logo: null, colour: null,
    career: { status: 'ready', pending: [], total, by_club: Object.values(byClub).sort((a, b) => b.matches - a.matches), clubs: Object.keys(byClub).length, lens: "Each club's own record on play.cricket.com.au, all grades and seasons it holds." },
    years: ['2025-26', '2024-25'], season, as_at: '2026-12-18T00:00:00Z' }
}

const browser = await chromium.launch(existsSync(EXECUTABLE) ? { executablePath: EXECUTABLE } : {})

async function open(path, viewport = { width: 1440, height: 1000 }) {
  const ctx = await browser.newContext({ viewport, acceptDownloads: true })
  const page = await ctx.newPage()
  const calls = []
  const errors = []
  const st = {}
  page.on('pageerror', (e) => errors.push(String(e)))
  const json = (body, status = 200) => ({ status, contentType: 'application/json', body: JSON.stringify(body) })
  await page.route('**/*', async (route) => {
    const req = route.request()
    const url = req.url()
    if (!/\/api\//.test(url)) return route.continue()
    const u = new URL(url)
    const p = u.pathname
    calls.push({ method: req.method(), path: p, search: u.search })
    if (/\/auth\/me/.test(p)) return route.fulfill(json({ id: 'u1', username: 'staff', role: 'super_admin', club_id: 'ws-1', club_slug: null, club_name: 'WASTCA', workspace_kind: 'association', acting_as_club: true, can_switch_clubs: true, entitlements: { modules: ['socials'], status: 'active' } }))
    if (p.endsWith('/admin/association/clubs')) return route.fulfill(json(CLUBS))
    const club = p.match(/\/admin\/association\/clubs\/([^/]+)\/players$/)
    if (club) return route.fulfill(ROSTER[decodeURIComponent(club[1])] ? json(ROSTER[decodeURIComponent(club[1])]) : json({ detail: 'no' }, 404))
    if (p.endsWith('/admin/association/player/elsewhere')) return route.fulfill(json(elsewhereOf(u.searchParams.get('p') || '', u.searchParams.get('read') === 'true', st)))
    if (p.endsWith('/admin/association/player') && (u.searchParams.get('p') || '').includes(HIDDEN)) return route.fulfill(json({ detail: 'That player is not shown publicly by their club.' }, 404))
    if (p.endsWith('/admin/association/player')) return route.fulfill(json(playerOf(u.searchParams.get('p') || '', u.searchParams.get('year') || '')))
    if (/\/admin\/social\/templates|\/admin\/social\/media|\/admin\/social\/crests/.test(p)) return route.fulfill(json(/crests/.test(p) ? { crests: [] } : []))
    if (/\/club-admin\/settings/.test(p)) return route.fulfill(json(req.method() === 'PATCH' ? {} : SETTINGS))
    if (/\/club-admin\/players/.test(p) || /sponsors/.test(p)) return route.fulfill(json([]))
    return route.fulfill(json({}))
  })
  await page.goto(`${BASE}${path}`, { waitUntil: 'domcontentloaded' })
  return { ctx, page, calls, errors }
}

const seen = async (loc) => { try { return (await loc.count()) > 0 && await loc.first().isVisible() } catch { return false } }
const waitFor = async (loc, ms = 20000) => { try { await loc.first().waitFor({ timeout: ms }); return true } catch { return false } }
const postText = (page) => page.evaluate(() => {
  const holder = [...document.querySelectorAll('div')].find((d) => d.style.left === '-9999px' && d.style.position === 'absolute')
  return holder ? holder.innerText : ''
})
const lastPlayerCall = (calls) => [...calls].reverse().find((c) => c.path.endsWith('/admin/association/player'))
const paramsOf = (c) => new URLSearchParams(c?.search || '')

// ── The page ──────────────────────────────────────────────────────────────────
{
  const { ctx, page, calls, errors } = await open('/admin/association')
  const nav = page.getByRole('link', { name: 'Player Spotlight' })
  ck('the sidebar has Player Spotlight', await waitFor(nav))
  await press(nav)
  ck('it opens the club picker', await waitFor(page.getByTestId('club-picker')))
  await waitFor(page.getByTestId('club-option'))
  ck('the clubs of the association are listed', (await page.getByTestId('club-option').count()) === 3)
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/1-clubs.png` })

  await press(page.getByTestId('club-option').filter({ hasText: 'Alpha' }))
  await waitFor(page.getByTestId('player-option'))
  ck('picking a club asks for that club\'s players', calls.some((c) => c.path.endsWith(`/admin/association/clubs/${A}/players`)))
  ck('its players are listed', (await page.getByTestId('player-option').count()) === 2)
  ck('possible twin profiles are named', /Sam Smith \(50 games\) and Samuel Smith \(10 games\)/.test(await page.getByTestId('similar').innerText().catch(() => '')))
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/2-players.png` })

  await press(page.getByTestId('open-merged'))
  await waitFor(page.getByTestId('player-name'))
  const merged = lastPlayerCall(calls)
  ck('Open merged sends both profiles to one player read', paramsOf(merged).get('p') === `${A}:${S1},${A}:${S2}`, merged?.search)
  ck('the address carries the merge, so it reloads the same', new URL(page.url()).searchParams.get('p') === `${A}:${S1},${A}:${S2}`)
  ck('the page says the merge is temporary and saves nothing', /temporary merge.*Nothing is saved, and nothing changes in any club's records/s.test(await page.getByTestId('merge-note').innerText().catch(() => '')))
  ck('both profiles show as chips', (await page.getByTestId('profiles').getByRole('button', { name: /out of the merge/ }).count()) === 2)
  const table = await page.getByTestId('stat-block').innerText().catch(() => '')
  ck('the merged career total is on the page (1500 runs)', /Merged career[\s\S]*1500/.test(table), table.slice(0, 200))
  ck('each profile keeps its own line', /Sam Smith · Alpha[\s\S]*Samuel Smith · Alpha/.test(table))
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/3-merged.png`, fullPage: true })

  const [dl] = await Promise.all([page.waitForEvent('download', { timeout: 10000 }).catch(() => null), press(page.getByTestId('download-csv'))])
  const csv = dl ? readFileSync(await dl.path(), 'utf8') : ''
  ck('the download is named for the merged player', dl?.suggestedFilename() === 'sam-smith-merged-stats.csv', dl?.suggestedFilename())
  ck('the CSV has each profile and the merged total', /Career \(one profile\)/.test(csv) && /Career \(profiles merged\),Alpha,,50|Career \(profiles merged\),Alpha,,60/.test(csv), csv.split('\n').slice(0, 4).join(' | '))

  await press(page.getByRole('button', { name: /Take Samuel Smith out of the merge/ }))
  await page.waitForTimeout(400)
  ck('taking a profile out reads the player again with one profile', paramsOf(lastPlayerCall(calls)).get('p') === `${A}:${S1}`)
  ck('with one profile there is no merge note', (await seen(page.getByTestId('player-name'))) && !(await seen(page.getByTestId('merge-note'))))

  await press(page.getByTestId('merge-another'))
  await waitFor(page.getByTestId('add-profile'))
  await choose(page.getByTestId('add-profile').getByLabel('Club to merge from'), B)
  await waitFor(page.getByTestId('add-profile').getByTestId('player-option'))
  await press(page.getByTestId('add-profile').getByTestId('player-option'))
  await page.waitForTimeout(400)
  ck('a profile from another club can be merged', paramsOf(lastPlayerCall(calls)).get('p') === `${A}:${S1},${B}:${S3}`, lastPlayerCall(calls)?.search)

  await press(page.getByRole('group', { name: 'Figures to show' }).getByRole('button', { name: 'Season' }))
  await page.waitForTimeout(600)
  ck('the season view asks for the newest year', paramsOf(lastPlayerCall(calls)).get('year') === '2025-26', lastPlayerCall(calls)?.search)
  const st = await page.getByTestId('stat-block').innerText().catch(() => '')
  ck('each season in the year and the total are shown', /Premier 2025\/26 · Alpha[\s\S]*T20 Bash 2026 · Alpha[\s\S]*2025\/26 total/.test(st))
  ck('the season breakdown post is offered on the season view', await seen(page.getByRole('button', { name: 'Season breakdown' })))
  ck('no page errors', errors.length === 0, errors.join(' | '))

  await press(page.getByRole('button', { name: 'Player card' }))
  await page.waitForURL(/\/admin\/social-post/, { timeout: 10000 }).catch(() => {})
  const q = new URL(page.url()).searchParams
  ck('Make a post opens the editor with the player, scope and year', q.get('template') === 'PS1' && q.get('p') === `${A}:${S1},${B}:${S3}` && q.get('scope') === 'season' && q.get('year') === '2025-26', page.url())
  await waitFor(page.getByTestId('spotlight-controls'))
  await page.waitForTimeout(1500)
  const edCall = lastPlayerCall(calls)
  ck('the editor reads the same merged player for the same year', paramsOf(edCall).get('p') === `${A}:${S1},${B}:${S3}` && paramsOf(edCall).get('year') === '2025-26', edCall?.search)
  ck('the Data step names the merge as for this post only', /2 PROFILES MERGED FOR THIS POST/.test(await page.getByTestId('spotlight-controls').innerText().catch(() => '')))
  let txt = await postText(page)
  ck('the Player Card draws the player', /SMITH/.test(txt) && /2025\/26 SEASON/.test(txt), txt.slice(0, 160))
  ck('and the season figures (350 runs)', /350/.test(txt))
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/4-editor-ps1.png` })

  await press(page.getByRole('group', { name: 'Figures on the post' }).getByRole('button', { name: 'Career' }))
  await page.waitForTimeout(1200)
  ck('switching to career reads without a year', !!lastPlayerCall(calls) && paramsOf(lastPlayerCall(calls)).get('p') && paramsOf(lastPlayerCall(calls)).get('year') === null, lastPlayerCall(calls)?.search)
  txt = await postText(page)
  ck('the card now says career', /CAREER/.test(txt) && /1360/.test(txt), txt.slice(0, 200))
  ck('no editor errors', errors.length === 0, errors.join(' | '))
  await ctx.close()
}

// ── Each layout draws, and a club never sees the type ────────────────────────
for (const t of ['PS2', 'PS3']) {
  const { ctx, page, errors } = await open(`/admin/social-post?template=${t}&p=${A}:${S1}&scope=season&year=2025-26`)
  await waitFor(page.getByTestId('spotlight-controls'))
  await page.waitForTimeout(1500)
  const txt = await postText(page)
  if (t === 'PS2') ck('PS2 Stat Sheet draws batting, bowling and fielding', /BATTING/.test(txt) && /FIELDING/.test(txt) && /SAM SMITH/.test(txt), txt.slice(0, 200))
  else ck('PS3 Season Breakdown draws each season and the total', /PREMIER 2025\/26/.test(txt) && /TOTAL/.test(txt) && /350 RUNS/.test(txt), txt.slice(0, 200))
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/5-editor-${t}.png` })
  ck(`${t}: no errors`, errors.length === 0, errors.join(' | '))
  await ctx.close()
}
{
  const { ctx, page } = await open('/admin/social-post?template=PS1')
  await waitFor(page.getByTestId('spotlight-controls'))
  ck('with no player the Data step sends them to Player Spotlight', /Pick a club and a player in Player Spotlight/.test(await page.getByTestId('spotlight-controls').innerText().catch(() => '')))
  await ctx.close()
}

// ── Other clubs: the association record ─────────────────────────────────────
{
  const { ctx, page, calls, errors } = await open(`/admin/association/players?club=${A}&p=${A}:${S1}`)
  const panel = page.getByTestId('elsewhere')
  ck('the player page looks at the other clubs', await waitFor(panel.getByTestId('elsewhere-coverage')))
  ck('it says how many clubs it has checked', /Checked 2 of 3 clubs/.test(await panel.getByTestId('elsewhere-coverage').innerText().catch(() => '')))
  const elseCalls = () => calls.filter((c) => c.path.endsWith('/admin/association/player/elsewhere'))
  ck('it asks for this player, and reads nothing new until asked', elseCalls().length > 0 && elseCalls().every((c) => paramsOf(c).get('p') === `${A}:${S1}` && paramsOf(c).get('read') === null), JSON.stringify(elseCalls().map((c) => c.search)))
  ck('a different profile with the same name is offered, marked as a guess', /Sam Smith · Bravo/.test(await panel.getByTestId('elsewhere-similar').innerText().catch(() => '')) && /may be someone else/.test(await panel.innerText().catch(() => '')))
  ck('nothing is offered as the same profile before Charlie is read', !(await seen(panel.getByTestId('elsewhere-same'))) && await seen(panel.getByTestId('elsewhere-check')))
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/7-other-clubs.png`, fullPage: true })

  await press(panel.getByTestId('elsewhere-check'))
  await page.waitForTimeout(400)
  ck('Check the other clubs asks for a read on the wire', elseCalls().some((c) => paramsOf(c).get('read') === 'true'), JSON.stringify(elseCalls().map((c) => c.search)))
  ck('and says the clubs are being read', await seen(panel.getByTestId('elsewhere-reading')))
  ck('the poll finds Sam\'s own profile at Charlie', await waitFor(panel.getByTestId('elsewhere-same'), 15000))
  ck('it names the club and what he did there', /Sam Smith · Charlie[\s\S]*4 games, 70 runs, 3 wkts/.test(await panel.getByTestId('elsewhere-same').innerText().catch(() => '')))
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/8-same-profile.png`, fullPage: true })

  await press(panel.getByTestId('elsewhere-same').getByRole('button', { name: /Add Sam Smith at Charlie/ }))
  await page.waitForTimeout(600)
  ck('Add puts the Charlie profile into the merge', paramsOf(lastPlayerCall(calls)).get('p') === `${A}:${S1},${C}:${S1}`, lastPlayerCall(calls)?.search)
  ck('the address carries it', new URL(page.url()).searchParams.get('p') === `${A}:${S1},${C}:${S1}`)
  await waitFor(page.getByTestId('stat-block'))
  const t = await page.getByTestId('stat-block').innerText().catch(() => '')
  ck('the career reads club by club, then the association total', /Alpha Cricket Club[\s\S]*Charlie Cricket Club[\s\S]*Association career \(2 clubs\)[\s\S]*1270/.test(t), t.slice(0, 300))
  ck('the added profile is not offered again', !(await seen(panel.getByTestId('elsewhere-same'))) && await seen(panel.getByTestId('elsewhere-coverage')))

  const [dl] = await Promise.all([page.waitForEvent('download', { timeout: 10000 }).catch(() => null), press(page.getByTestId('download-csv'))])
  const csv = dl ? readFileSync(await dl.path(), 'utf8') : ''
  ck('the CSV has a line a club and the association career', /Career at this club,Alpha Cricket Club/.test(csv) && /Career at this club,Charlie Cricket Club/.test(csv) && /Association career,Alpha \/ Charlie,,54/.test(csv), csv.split('\n').slice(0, 6).join(' | '))

  await press(page.getByRole('button', { name: 'Stat sheet' }))
  await waitFor(page.getByTestId('spotlight-controls'))
  await page.waitForTimeout(1500)
  ck('the editor names the association record', /2 PROFILES MERGED FOR THIS POST \(ASSOCIATION RECORD\)/.test(await page.getByTestId('spotlight-controls').innerText().catch(() => '')))
  const txt = await postText(page)
  ck('the stat sheet draws both clubs', /ALPHA \/ CHARLIE/.test(txt) && /1270/.test(txt), txt.slice(0, 200))
  ck('other clubs: no errors', errors.length === 0, errors.join(' | '))
  await ctx.close()
}
{
  const { ctx, page } = await open(`/admin/association/players?club=${A}&p=${A}:${S1}`, { width: 390, height: 844 })
  const drawn = await waitFor(page.getByTestId('elsewhere-coverage'))
  await page.waitForTimeout(400)
  const over = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  ck('390px: the other clubs panel fits', drawn && over <= 0, `drawn ${drawn}, overflow ${over}px`)
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/9-other-clubs-phone.png`, fullPage: true })
  await ctx.close()
}

// ── A club on BetterCricket is read from its own records ────────────────────
{
  const { ctx, page, calls, errors } = await open('/admin/association/players')
  await waitFor(page.getByTestId('club-option'))
  const marks = page.getByTestId('on-bettercricket')
  const marked = await page.getByTestId('club-option').filter({ has: marks }).allInnerTexts().catch(() => [])
  ck('the club picker marks the club on BetterCricket, and only that one', marked.length === 1 && /Bravo/.test(marked[0]) && (await page.getByTestId('club-option').count()) === 3, JSON.stringify(marked))
  ck('and says those clubs are read from their own records', /read from its own records/.test(await page.getByTestId('club-picker').innerText().catch(() => '')))
  await press(page.getByTestId('club-option').filter({ hasText: 'Bravo' }))
  await waitFor(page.getByTestId('player-option'))
  const note = await page.getByTestId('career-note').innerText().catch(() => '')
  ck("Bravo's list says it is the club's own records, not play.cricket", /Bravo is on BetterCricket, so these are its own records/.test(note) && !/play\.cricket/.test(note), note)
  await press(page.getByTestId('player-option').first())
  await waitFor(page.getByTestId('player-name'))
  ck("the profile is marked as Bravo's club record", /CLUB RECORD/.test(await page.getByTestId('profile-source').first().innerText().catch(() => '')))
  const panel = page.getByTestId('elsewhere')
  await waitFor(panel.getByTestId('elsewhere-coverage'))
  ck('bravo: no errors', errors.length === 0, errors.join(' | '))
  await ctx.close()
}
{
  const { ctx, page } = await open(`/admin/association/players?club=${A}&p=${A}:${S1},${B}:${S3}`)
  await waitFor(page.getByTestId('player-name'))
  const tags = await page.getByTestId('profile-source').allInnerTexts().catch(() => [])
  ck('each merged profile says where it is read from (Alpha play.cricket, Bravo club record)', tags.join('|') === 'PLAY.CRICKET|CLUB RECORD', tags.join('|'))
  const [dl] = await Promise.all([page.waitForEvent('download', { timeout: 10000 }).catch(() => null), press(page.getByTestId('download-csv'))])
  const csv = dl ? readFileSync(await dl.path(), 'utf8') : ''
  const lines = csv.split('\n')
  ck('the CSV has a Source column', /,Source$/.test(lines[0]), lines[0].slice(-40))
  ck("each line names its source, the merged line both", lines.some((l) => /^Sam Smith,Career \(one profile\),Alpha.*,play\.cricket\.com\.au$/.test(l)) && lines.some((l) => /^Sam Smith,Career \(one profile\),Bravo.*,Club records on BetterCricket$/.test(l)) && lines.some((l) => /,play\.cricket\.com\.au \+ Club records on BetterCricket$/.test(l)), lines.map((l) => l.split(',').slice(0, 3).join(',') + ' … ' + l.split(',').pop()).join(' | '))
  await ctx.close()
}
{
  const { ctx, page } = await open(`/admin/association/players?club=${A}&p=${A}:${S1}`)
  const panel = page.getByTestId('elsewhere')
  await waitFor(panel.getByTestId('elsewhere-similar'))
  const t = await panel.getByTestId('elsewhere-similar').innerText().catch(() => '')
  ck("Bravo's Sam in Other clubs is marked as Bravo's club record", /Sam Smith · Bravo[\s\S]*CLUB RECORD ON BETTERCRICKET/.test(t), t)
  await press(panel.getByTestId('elsewhere-check'))
  await waitFor(panel.getByTestId('elsewhere-same'), 15000)
  const same = await panel.getByTestId('elsewhere-same').innerText().catch(() => '')
  ck("while Charlie's row, read from play.cricket, is not", /Sam Smith · Charlie/.test(same) && !/CLUB RECORD/.test(same), same)
  await ctx.close()
}
{
  const { ctx, page } = await open(`/admin/association/players?club=${A}&p=${A}:${S1},${B}:${S3}`, { width: 390, height: 844 })
  const drawn = await waitFor(page.getByTestId('profile-source'))
  await page.waitForTimeout(400)
  const over = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  ck('390px: the source tags fit', drawn && over <= 0, `drawn ${drawn}, overflow ${over}px`)
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/10-sources-phone.png`, fullPage: true })
  await ctx.close()
}
{
  const { ctx, page } = await open('/admin/association/players', { width: 1440, height: 900 })
  await waitFor(page.getByTestId('on-bettercricket'))
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/11-club-picker.png` })
  await ctx.close()
}
{
  const { ctx, page } = await open(`/admin/association/players?club=${B}&p=${B}:${HIDDEN}`)
  const shown = await waitFor(page.getByRole('alert').filter({ hasText: 'not shown publicly' }))
  ck('a player the club keeps off its public site says so', shown, await page.getByTestId('player-card').innerText().catch(() => ''))
  await ctx.close()
}

// ── A phone ──────────────────────────────────────────────────────────────────
{
  const { ctx, page, errors } = await open(`/admin/association/players?club=${A}&p=${A}:${S1},${A}:${S2}`, { width: 390, height: 844 })
  const drawn = await waitFor(page.getByTestId('player-name'))
  await page.waitForTimeout(500)
  const over = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  ck('the page fits a 390px phone (the stat tables scroll inside themselves)', drawn && over <= 0, `drawn ${drawn}, overflow ${over}px`)
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/6-phone.png`, fullPage: true })
  ck('phone: no errors', errors.length === 0, errors.join(' | '))
  await ctx.close()
}

await browser.close()
console.log(`\n${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
