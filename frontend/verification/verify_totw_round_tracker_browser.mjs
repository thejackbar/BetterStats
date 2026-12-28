// Team of the Week on the Round Tracker (/admin/performance) in an association
// socials workspace, and the post it opens, driven in Chromium with the API
// stubbed at the network layer. No fixtures needed: the round and the pool are
// made up here, shaped as routers/performance.py and GET /admin/social/totw
// (services/social_competition.competition_totw) return them.
//
//   npx vite build && npx vite preview --port 5199 &
//   node frontend/verification/verify_totw_round_tracker_browser.mjs [baseUrl]
//
// SHOTS=dir saves screenshots.
import { existsSync, mkdirSync } from 'node:fs'
import { chromium } from 'playwright'

const BASE = process.argv[2] || 'http://127.0.0.1:5199'
const EXECUTABLE = process.env.PW_CHROMIUM || '/opt/pw-browsers/chromium'
const SHOTS = process.env.SHOTS || ''
if (SHOTS) mkdirSync(SHOTS, { recursive: true })

let pass = 0, fail = 0
const ck = (name, cond, extra = '') => {
  if (cond) { pass++; console.log(`PASS ${name}`) } else { fail++; console.log(`FAIL ${name}${extra ? `  ${extra}` : ''}`) }
}

const LINK_A = 'https://play.cricket.com.au/grade/aaaaaaaa-0000-0000-0000-00000000000a?week=2026-12-07'
const LINK_B = 'https://play.cricket.com.au/grade/bbbbbbbb-0000-0000-0000-00000000000b?week=2026-12-07'
const SETTINGS = { id: 'ws-1', name: 'Hills Association', short_name: 'HA', slug: null, workspace_kind: 'association', logo_url: null, primary_color: '#0b1530', accent_color: '#ffc233', theme_config: null }

const pullOf = (grade) => ({
  kind: 'round', grade, round: 'Round 7', date: '2026-12-12', label: 'SAT 12 DEC', results: [], not_played: [], skipped: [],
  batting: [], bowling: [], performers: [], milestones: [], fielders: [], catches: [], run_outs: [], upsets: [], ladder: [], next_round: { fixtures: [] },
})
const ROUND = {
  id: 'r1', round_label: 'Round 7', round_date: '2026-12-12',
  data: { competitions: [
    { key: 'ga', name: 'A Grade', link: LINK_A, pull: pullOf('A Grade'), pulled_at: '2026-12-13T01:00:00Z' },
    { key: 'gb', name: 'B Grade', link: LINK_B, pull: pullOf('B Grade'), pulled_at: '2026-12-13T01:00:00Z' },
  ], notes: '' },
}

// 16 players, best first, three clubs. Kinds: 2 WK, 6 BAT, 3 AR, 5 BOWL.
const KINDS = ['BAT', 'BOWL', 'AR', 'BAT', 'WK', 'BOWL', 'BAT', 'BOWL', 'AR', 'BAT', 'BOWL', 'WK', 'BAT', 'AR', 'BOWL', 'BAT']
const CLUBS = ['NORTH', 'SOUTH', 'EAST']
const POOL = KINDS.map((kind, i) => ({
  guid: `p${i}`, pid: null, first: 'Player', last: `No${String(i + 1).padStart(2, '0')}`, short: `P No${i + 1}`,
  kind, keeper: kind === 'WK', points: 200 - i * 10,
  batting: kind === 'BOWL' ? null : { r: 80 - i * 3, b: 60, notOut: false },
  bowling: kind === 'BOWL' || kind === 'AR' ? { w: 4, r: 20 + i, m: 0 } : null,
  fielding: { catches: kind === 'WK' ? 2 : 0, stumpings: 0, run_outs: 0 },
  club: CLUBS[i % 3], clubId: `club-${i % 3}`, clubLogo: null, grade: CLUBS[i % 3], opp: CLUBS[(i + 1) % 3],
}))
const names = (arr) => arr.map(p => `Player ${p.last}`)
const poolFor = (cap) => {
  // The server's cap: a club's players past `cap` drop below everyone who fits.
  let players = POOL
  if (cap > 0) {
    const seen = {}
    const tiers = POOL.map((p, i) => { const n = seen[p.clubId] || 0; seen[p.clubId] = n + 1; const t = Math.floor(n / cap); return [t, i, t ? { ...p, overCap: true } : p] })
    players = tiers.sort((a, b) => a[0] - b[0] || a[1] - b[1]).map(x => x[2])
  }
  return { kind: 'round', neutral: true, season: '2026/27', grade: 'A Grade, B Grade', round: 'Round 7', label: 'SAT 12 DEC', clubs: 3, cap, mode: 'week', players, skipped: [] }
}

const browser = await chromium.launch(existsSync(EXECUTABLE) ? { executablePath: EXECUTABLE } : {})

async function open(path, viewport, store) {
  const ctx = await browser.newContext({ viewport })
  const page = await ctx.newPage()
  const calls = [], errors = []
  page.on('pageerror', (e) => errors.push(String(e)))
  const json = (body, status = 200) => ({ status, contentType: 'application/json', body: JSON.stringify(body) })
  await page.route('**/*', async (route) => {
    const req = route.request()
    const url = req.url()
    if (!/\/api\//.test(url)) return route.continue()
    const u = new URL(url)
    calls.push({ method: req.method(), path: u.pathname, params: Object.fromEntries(u.searchParams), body: req.postData() })
    if (/\/auth\/me/.test(url)) return route.fulfill(json({
      id: 'u1', username: 'staff', role: 'super_admin', club_slug: null, club_name: 'Hills Association', workspace_kind: 'association',
      acting_as_club: true, home_club_name: 'BetterCricket', can_switch_clubs: true, entitlements: { modules: ['socials'], status: 'active' },
    }))
    if (u.pathname.endsWith('/admin/social/totw')) return route.fulfill(json(poolFor(Number(u.searchParams.get('cap') || 0))))
    if (u.pathname.endsWith('/admin/performance/rounds') && req.method() === 'GET') return route.fulfill(json({ rounds: [{ id: store.id, round_label: store.round_label, round_date: store.round_date }] }))
    if (/\/admin\/performance\/rounds\/r1\/season$/.test(u.pathname)) return route.fulfill(json({ competitions: [] }))
    if (/\/admin\/performance\/rounds\/r1$/.test(u.pathname)) {
      if (req.method() === 'PATCH') Object.assign(store, JSON.parse(req.postData() || '{}'))
      return route.fulfill(json(store))
    }
    if (/\/admin\/social\/crests/.test(url)) return route.fulfill(json({ crests: [] }))
    if (/\/admin\/social\/templates|\/admin\/social\/media/.test(url)) return route.fulfill(json([]))
    if (/\/club-admin\/settings/.test(url)) return route.fulfill(json(SETTINGS))
    if (/\/club-admin\/players/.test(url)) return route.fulfill(json([]))
    if (/sponsors/.test(url)) return route.fulfill(json([]))
    return route.fulfill(json({}))
  })
  await page.goto(`${BASE}${path}`, { waitUntil: 'domcontentloaded' })
  return { ctx, page, calls, errors }
}

const teamNames = async (page) => page.getByTestId('totw-player').evaluateAll(els => els.map(e => e.querySelector('.truncate')?.firstChild?.textContent || ''))
const totwCalls = (calls) => calls.filter(c => c.path.endsWith('/admin/social/totw'))
const lastPatch = (calls) => { const p = calls.filter(c => c.method === 'PATCH').pop(); return p ? JSON.parse(p.body) : null }

const store = JSON.parse(JSON.stringify(ROUND))
let postUrl = ''
{
  const { ctx, page, calls, errors } = await open('/admin/performance', { width: 1400, height: 1000 }, store)
  const section = page.getByTestId('section-totw')
  await page.getByTestId('section-glance').waitFor({ timeout: 25000 })
  await section.waitFor({ timeout: 5000 }).catch(() => {})
  const present = await section.isVisible()
  ck('the Team of the Week section is on the page', present)
  if (!present) { await browser.close(); console.log(`\n${pass} passed, ${fail} failed`); process.exit(1) }
  await page.getByTestId('totw-team').waitFor({ timeout: 15000 })

  const first = totwCalls(calls)[0]
  ck('the pool is read for both grades, space separated', first?.params.q === `${LINK_A} ${LINK_B}`, JSON.stringify(first?.params))
  ck('no club cap is sent by default', first && !('cap' in first.params))

  // Default: Fantasy mix by position, 4 BAT, 1 WK, 3 AR, 3 BOWL in batting order.
  let got = await teamNames(page)
  ck('default team is 11 players', got.length === 11, String(got.length))
  const seats = await page.getByTestId('totw-player').evaluateAll(els => els.map(e => e.querySelector('span')?.textContent))
  ck('default team reads BAT x4, WK, AR x3, BWL x3', seats.join(',') === 'BAT,BAT,BAT,BAT,WK,AR,AR,AR,BWL,BWL,BWL', seats.join(','))
  ck('the keeper is the best keeper (No05), not the second (No12)', got.includes('Player No05') && !got.includes('Player No12'))
  ck('Fantasy mix preset is lit', (await page.getByTestId('totw-preset-fantasy').getAttribute('aria-pressed')) === 'true')
  ck('the make-up shows how many of each kind played', /6 played/.test(await section.innerText()))

  // Bowling heavy: 5 bowlers, and all 5 bowlers in the pool are in.
  await page.getByTestId('totw-preset-bowling').click()
  got = await teamNames(page)
  const bowlers = POOL.filter(p => p.kind === 'BOWL')
  ck('bowling heavy picks every one of the 5 bowlers', names(bowlers).every(n => got.includes(n)), got.join(','))
  ck('bowling heavy is still 11', got.length === 11)

  // A seat raised past what played is backfilled and warned.
  for (let i = 0; i < 2; i++) await page.getByTestId('totw-seat-WK').getByRole('button', { name: /More/ }).click()
  ck('a keeper seat short is warned', /Short by 1 wicketkeeper/.test(await firstOr(page.getByTestId('totw-warn'))))
  ck('the short seat is filled from the rest, team stays 13', (await teamNames(page)).length === 13)

  // Best performers, 8: the top 8 of the pool in rank order.
  await page.getByRole('tab', { name: 'Best performers' }).click()
  for (let i = 0; i < 3; i++) await page.getByTestId('totw-size').getByRole('button', { name: /Fewer/ }).click()
  got = await teamNames(page)
  ck('best performers 8 is the top 8 in order', got.join(',') === names(POOL.slice(0, 8)).join(','), got.join(','))
  ck('the size stepper stops at 6', await (async () => { for (let i = 0; i < 4; i++) { const b = page.getByTestId('totw-size').getByRole('button', { name: /Fewer/ }); if (await b.isEnabled()) await b.click() } return (await teamNames(page)).length === 6 })())
  await page.getByTestId('totw-size').getByRole('button', { name: /More/ }).click()
  await page.getByTestId('totw-size').getByRole('button', { name: /More/ }).click()

  // Club cap 2: a new pull with cap=2, and the team takes at most 2 a club from the top.
  const before = totwCalls(calls).length
  // 3 clubs cannot fill 8 at 2 each, so 2 is greyed out; 3 can.
  ck('a cap the clubs cannot fill is greyed out', await page.getByTestId('totw-cap-2').isDisabled())
  await page.getByTestId('totw-cap-3').click()
  await page.waitForFunction((n) => true, before)
  await page.waitForTimeout(400)
  const capCall = totwCalls(calls).slice(before).pop()
  ck('a club cap pulls the pool again with cap=3', capCall?.params.cap === '3', JSON.stringify(capCall?.params))
  await page.getByTestId('totw-team').waitFor()
  got = await teamNames(page)
  const perClub = {}
  for (const n of got) { const p = POOL.find(x => `Player ${x.last}` === n); perClub[p.clubId] = (perClub[p.clubId] || 0) + 1 }
  ck('no club has more than 3 with the cap', Object.values(perClub).every(n => n <= 3), JSON.stringify(perClub))

  // Layout, and everything saved with the round.
  await page.getByTestId('totw-layout-DL18').click()
  await page.waitForTimeout(1300)
  const saved = lastPatch(calls)?.data?.totw
  ck('the shape is saved with the round', saved && saved.mode === 'best' && saved.size === 8 && saved.cap === 3 && saved.layout === 'DL18', JSON.stringify(saved))
  if (SHOTS) await section.screenshot({ path: `${SHOTS}/totw-section.png` })

  // One grade picked: the pool is read for that grade only.
  const n0 = totwCalls(calls).length
  await page.getByTestId('grade-filter').getByRole('button', { name: 'A Grade' }).click()
  await page.waitForTimeout(500)
  const one = totwCalls(calls).slice(n0).pop()
  ck('one grade picked reads that grade only', one?.params.q === LINK_A, JSON.stringify(one?.params))
  await page.getByTestId('grade-filter').getByRole('button', { name: 'All grades' }).click()
  await page.getByTestId('totw-team').waitFor()
  const pageTeam = await teamNames(page)

  // Make post: the editor opens on DL18 with this team.
  await section.getByTestId('post-DL18').click()
  await page.waitForURL(/\/admin\/social-post\?/, { timeout: 15000 })
  postUrl = page.url()
  const q = new URL(postUrl).searchParams
  ck('Make post opens the chosen layout', q.get('template') === 'DL18')
  ck('the link carries both grades', q.get('totw') === `${LINK_A} ${LINK_B}`)
  ck('the link carries the shape and cap', q.get('totwMode') === 'best' && q.get('totwSize') === '8' && q.get('totwCap') === '3', q.toString())
  const n1 = calls.length
  await page.waitForFunction(() => document.body.innerText.includes('No'), null, { timeout: 25000 }).catch(() => {})
  await page.waitForTimeout(2500)
  const edCall = totwCalls(calls.slice(n1)).pop()
  ck('the editor pulls the same grades with the same cap', edCall?.params.q === `${LINK_A} ${LINK_B}` && edCall?.params.cap === '3', JSON.stringify(edCall?.params))
  const text = (await page.evaluate(() => document.body.innerText)).toUpperCase()
  ck('the editor shows every player the page picked', pageTeam.every(n => text.includes(n.replace('Player ', '').toUpperCase())), pageTeam.filter(n => !text.includes(n.replace('Player ', '').toUpperCase())).join(','))
  const extra = POOL.filter(p => !pageTeam.includes(`Player ${p.last}`)).map(p => p.last).filter(l => new RegExp(`\\b${l.toUpperCase()}\\b`).test(text))
  ck('the editor shows no player the page left out', extra.length === 0, extra.join(','))
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/totw-editor.png` })
  ck('no page errors', errors.length === 0, errors.join(' | '))
  await ctx.close()
}

async function firstOr(loc) { return (await loc.count()) ? loc.first().innerText() : '' }

// ── Make-up by position goes through on the link too ─────────────────────────
{
  const s2 = JSON.parse(JSON.stringify(ROUND))
  s2.data.totw = { mode: 'makeup', makeup: { WK: 1, BAT: 3, AR: 2, BOWL: 5, ANY: 0 }, cap: 0, layout: 'TW2' }
  const { ctx, page, calls, errors } = await open('/admin/performance', { width: 1400, height: 1000 }, s2)
  await page.getByTestId('totw-team').waitFor({ timeout: 25000 })
  ck('a saved shape is read back (bowling heavy lit)', (await page.getByTestId('totw-preset-bowling').getAttribute('aria-pressed')) === 'true')
  const pageTeam = await teamNames(page)
  await page.getByTestId('section-totw').getByTestId('post-TW2').click()
  await page.waitForURL(/\/admin\/social-post\?/, { timeout: 15000 })
  const q = new URL(page.url()).searchParams
  ck('the make-up rides on the link', q.get('totwMode') === 'makeup' && q.get('totwMakeup') === 'WK1.BAT3.AR2.BOWL5.ANY0', q.toString())
  await page.waitForTimeout(4000)
  const text = (await page.evaluate(() => document.body.innerText)).toUpperCase()
  ck('the editor opens on the make-up', /SET THE MAKE-UP/.test(text))
  ck('the editor shows the page\'s make-up team', pageTeam.every(n => text.includes(n.replace('Player ', '').toUpperCase())), pageTeam.filter(n => !text.includes(n.replace('Player ', '').toUpperCase())).join(','))
  ck('make-up run: no page errors', errors.length === 0, errors.join(' | '))
  await ctx.close()
}

// ── 390px ─────────────────────────────────────────────────────────────────────
{
  const s3 = JSON.parse(JSON.stringify(ROUND))
  const { ctx, page, errors } = await open('/admin/performance', { width: 390, height: 844 }, s3)
  await page.getByTestId('totw-team').waitFor({ timeout: 25000 })
  const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
  ck('390px: no sideways scroll', over <= 0, `overflow ${over}px`)
  if (SHOTS) await page.getByTestId('section-totw').screenshot({ path: `${SHOTS}/totw-phone.png` })
  ck('390px: no page errors', errors.length === 0, errors.join(' | '))
  await ctx.close()
}

await browser.close()
console.log(`\n${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
