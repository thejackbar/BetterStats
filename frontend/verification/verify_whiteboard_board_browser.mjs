// Drives the REAL Selection Whiteboard in Chromium on two builds, against the REAL /selection routes:
//   BEFORE_URL  the build that asks the server once per team (GET /selection/{id}?trim_old=true)
//   AFTER_URL   the build that asks once per day (GET /selection/board?ids=...&trim_old=true)
// The API is served by `backend/verification/verify_whiteboard_board.py serve PORT` (the routers' own bodies over
// a seeded Postgres: fees, rules, nets, a two-day game, clashes, drafts, juniors, old players), and each build's
// requests are passed straight to it. Only the sign-in and unrelated endpoints are stubbed.
//
//   * the wire: after sends one board request per day load (every team of that day, trimmed) and no per-team
//     selection requests; before sends one per team. A first search on after sends ONE untrimmed board request.
//   * the screen: for each day, and after a search and after clearing it, both builds show the same pool list,
//     "N of M", juniors count, gender and squad controls, and each team's players with their tags
//   * 390px: no sideways overflow
//
//   BEFORE_URL=http://localhost:5198 AFTER_URL=http://localhost:5199 API=http://127.0.0.1:8765 node verify_whiteboard_board_browser.mjs
//   CONTROL=1: both URLs the OLD build; the "one board request" checks must fail.
import { chromium } from 'playwright'
import { mkdirSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, join } from 'node:path'

const HERE = dirname(fileURLToPath(import.meta.url))
const BEFORE = process.env.BEFORE_URL || 'http://localhost:5198'
const AFTER = process.env.AFTER_URL || 'http://localhost:5199'
const API = process.env.API || 'http://127.0.0.1:8765'
const SHOTS = process.env.SHOTS_DIR || join(HERE, 'shots')

let PASS = 0, FAIL = 0
const FAILURES = []
const ok = (label, cond, detail = '') => {
  if (cond) { PASS++; console.log(`  ok   ${label}`) }
  else { FAIL++; FAILURES.push(label); console.log(`  FAIL ${label}  ${detail}`) }
}
const same = (label, a, b) => ok(label, JSON.stringify(a) === JSON.stringify(b), `${JSON.stringify(a).slice(0, 200)} vs ${JSON.stringify(b).slice(0, 200)}`)

const ME = {
  id: 'u1', username: 'admin', role: 'club_admin', club_slug: 'board-cc', organisation_id: 'o1',
  capabilities: ['*'], entitlements: { modules: ['select'], status: 'active' },
}
const json = (r, body, status = 200) => r.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })

async function open(browser, base, viewport) {
  const ctx = await browser.newContext({ viewport })
  const page = await ctx.newPage()
  const wire = []
  const errors = []
  page.on('pageerror', (e) => errors.push(e.message))
  await page.route('**/api/**', (r) => json(r, {}))
  await page.route('**/api/auth/me', (r) => json(r, ME))
  await page.route(/\/api\/availability\/config(\?.*)?$/, (r) => json(r, { played_years: { selection: 3, availability: 0 } }))
  await page.route('**/api/selection/**', async (r) => {
    const req = r.request()
    const u = new URL(req.url())
    wire.push({ method: req.method(), path: u.pathname.replace(/^\/api/, ''), q: u.search })
    const res = await fetch(`${API}${u.pathname}${u.search}`, { method: req.method(), headers: { 'content-type': 'application/json' }, body: req.method() === 'GET' ? undefined : req.postData() })
    await r.fulfill({ status: res.status, contentType: 'application/json', body: await res.text() })
  })
  await page.goto(`${base}/admin/betterselect/whiteboard`, { waitUntil: 'domcontentloaded' })
  const loaded = await page.locator('[data-draft-table]').waitFor({ timeout: 25000 }).then(() => true).catch(() => false)
  await page.waitForTimeout(1200)
  return { ctx, page, wire, errors, loaded }
}

const UUID = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/
const kinds = (wire) => ({
  board: wire.filter((w) => w.path === '/selection/board').map((w) => ({ n: (new URLSearchParams(w.q).get('ids') || '').split(',').length, trim: new URLSearchParams(w.q).get('trim_old') === 'true' })),
  single: wire.filter((w) => new RegExp(`^/selection/${UUID.source}$`).test(w.path)).map((w) => ({ trim: new URLSearchParams(w.q).get('trim_old') === 'true' })),
  draft: wire.filter((w) => w.method === 'GET' && /\/draft$/.test(w.path)).length,
})

const snapshot = async (page) => page.evaluate(() => {
  const txt = (el) => (el ? el.innerText.replace(/\s+/g, ' ').trim() : null)
  const card = (el) => el.innerText.replace(/\s+/g, ' ').trim()
  return {
    poolCount: txt(document.querySelector('[data-pool-count]')),
    poolNames: [...document.querySelectorAll('[data-pool-col] [data-player-card]')].map(card),
    juniors: txt([...document.querySelectorAll('[data-pool-col] label')].find((l) => /Show juniors/.test(l.innerText))),
    gender: !!document.querySelector('[data-pool-col] select[aria-label="Gender"]'),
    squads: [...document.querySelectorAll('[data-pool-col] select[aria-label="Squad"] option')].map((o) => o.textContent.trim()),
    teams: [...document.querySelectorAll('[data-team-col]')].map((c) => [c.innerText.replace(/\s+/g, ' ').trim().slice(0, 160), [...c.querySelectorAll('[data-player-card]')].map(card)]),
    twoDay: [...document.querySelectorAll('[data-two-day-header]')].map(txt),
  }
})

const run = async () => {
  mkdirSync(SHOTS, { recursive: true })
  const browser = await chromium.launch(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {})
  const view = { width: 1440, height: 900 }

  console.log('\n# the board opens on both builds')
  const before = await open(browser, BEFORE, view)
  const after = await open(browser, AFTER, view)
  ok('before: the whiteboard opens', before.loaded)
  ok('after: the whiteboard opens', after.loaded)
  ok('no page errors', before.errors.length === 0 && after.errors.length === 0, [...before.errors, ...after.errors].join(' | '))

  const dayTabs = await after.page.locator('[role="tab"][data-day]').evaluateAll((els) => els.map((e) => e.getAttribute('data-day')))
  console.log(`  days: ${dayTabs.join(', ')}`)
  ok('the club has two days to compare', dayTabs.length >= 2, dayTabs.join(','))

  console.log('\n# what is asked of the server (first day)')
  const kb = kinds(before.wire), ka = kinds(after.wire)
  const teamsFirst = (await snapshot(after.page)).teams.length
  console.log(`  first day shows ${teamsFirst} teams; before sent ${kb.single.length} per-team requests, after sent ${ka.board.length} board request(s)`)
  same('after: one board request, every team of the day, trimmed', ka.board, [{ n: teamsFirst, trim: true }])
  same('after: no per-team selection requests', ka.single, [])
  same('before: one trimmed request per team', kb.single, Array.from({ length: teamsFirst }, () => ({ trim: true })))
  same('before: no board request', kb.board, [])
  same('both: each team\'s draft is still its own request', [ka.draft, kb.draft], [teamsFirst, teamsFirst])

  console.log('\n# the same board on screen (first day)')
  const sb = await snapshot(before.page), sa = await snapshot(after.page)
  console.log(`  pool header: before "${sb.poolCount}", after "${sa.poolCount}"; ${sb.poolNames.length} cards both`)
  ok('the pool is not empty (the check can fail)', sb.poolNames.length > 20)
  ok('teams show players (the check can fail)', sb.teams.every(([, names]) => names.length > 0), JSON.stringify(sb.teams.map((t) => t[1].length)))
  same('pool list: same players, same order, same tags', sa.poolNames, sb.poolNames)
  same('pool header "N of M"', sa.poolCount, sb.poolCount)
  same('juniors count', sa.juniors, sb.juniors)
  ok('juniors control is drawn (the check can fail)', !!sb.juniors, String(sb.juniors))
  same('gender control', sa.gender, sb.gender)
  same('squad list', sa.squads, sb.squads)
  same('each team shows the same players and tags', sa.teams, sb.teams)
  same('two-day line', sa.twoDay, sb.twoDay)
  ok('the two-day game says so (the check can fail)', sb.twoDay.length > 0, JSON.stringify(sb.twoDay))
  await after.page.screenshot({ path: join(SHOTS, 'board_after_day1_1440.png') })

  console.log('\n# the second day')
  const askedA = after.wire.length, askedB = before.wire.length
  await before.page.locator(`[role="tab"][data-day="${dayTabs[1]}"]`).click()
  await after.page.locator(`[role="tab"][data-day="${dayTabs[1]}"]`).click()
  await after.page.waitForTimeout(1800); await before.page.waitForTimeout(1800)
  const d2a = kinds(after.wire.slice(askedA)), d2b = kinds(before.wire.slice(askedB))
  const teams2 = (await snapshot(after.page)).teams.length
  same('after: one board request for that day', d2a.board, [{ n: teams2, trim: true }])
  same('after: no per-team selection requests', d2a.single, [])
  same('before: one per team', d2b.single, Array.from({ length: teams2 }, () => ({ trim: true })))
  const s2b = await snapshot(before.page), s2a = await snapshot(after.page)
  ok('the day changed (the check can fail)', s2a.teams.length !== sa.teams.length || JSON.stringify(s2a.teams) !== JSON.stringify(sa.teams))
  same('pool list', s2a.poolNames, s2b.poolNames)
  same('pool header', s2a.poolCount, s2b.poolCount)
  same('each team', s2a.teams, s2b.teams)
  await after.page.screenshot({ path: join(SHOTS, 'board_after_day2_1440.png') })

  console.log('\n# back to the first day, then a search for someone the window hides')
  await before.page.locator(`[role="tab"][data-day="${dayTabs[0]}"]`).click()
  await after.page.locator(`[role="tab"][data-day="${dayTabs[0]}"]`).click()
  await after.page.waitForTimeout(1800); await before.page.waitForTimeout(1800)
  const preB = await snapshot(before.page), preA = await snapshot(after.page)
  same('the first day looks the same again', preA.teams, preB.teams)
  ok('O33 is not in the list before the search (the check can fail)', !preB.poolNames.some((n) => /O33/.test(n)) && !preA.poolNames.some((n) => /O33/.test(n)))
  const box = (page) => page.locator('input[aria-label="Find a player"]')
  const markA = after.wire.length, markB = before.wire.length
  await box(before.page).fill('o33'); await box(after.page).fill('o33')
  const hit = (page) => page.locator('[data-pool-col] [data-player-card]', { hasText: 'O33' })
  ok('before: O33 (not played for four years) is found', await hit(before.page).first().waitFor({ timeout: 15000 }).then(() => true).catch(() => false))
  ok('after: O33 is found', await hit(after.page).first().waitFor({ timeout: 15000 }).then(() => true).catch(() => false))
  await after.page.waitForTimeout(800); await before.page.waitForTimeout(800)
  const sk = kinds(after.wire.slice(markA)), sbk = kinds(before.wire.slice(markB))
  same('after: ONE untrimmed board request for the teams that were trimmed', sk.board, [{ n: teamsFirst, trim: false }])
  same('after: no per-team requests', sk.single, [])
  same('before: one untrimmed request per team', sbk.single, Array.from({ length: teamsFirst }, () => ({ trim: false })))
  const fb = await snapshot(before.page), fa = await snapshot(after.page)
  same('search results: same players and tags', fa.poolNames, fb.poolNames)
  same('teams unchanged by the search', fa.teams, fb.teams)
  await box(after.page).fill('r1'); await box(before.page).fill('r1'); await after.page.waitForTimeout(500)
  same('a second search does not ask again', kinds(after.wire.slice(markA)).board.length, 1)
  same('...and shows the same players', (await snapshot(after.page)).poolNames, (await snapshot(before.page)).poolNames)
  await box(before.page).fill(''); await box(after.page).fill(''); await after.page.waitForTimeout(500)
  const cb = await snapshot(before.page), ca = await snapshot(after.page)
  same('cleared: pool list', ca.poolNames, cb.poolNames)
  same('cleared: "N of M"', ca.poolCount, cb.poolCount)
  same('cleared: juniors', ca.juniors, cb.juniors)
  same('cleared: squads', ca.squads, cb.squads)
  same('cleared: teams', ca.teams, cb.teams)

  console.log('\n# 390px')
  const phone = await open(browser, AFTER, { width: 390, height: 800 })
  ok('opens at 390px', phone.loaded)
  ok('no sideways overflow', await phone.page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1))
  await phone.page.screenshot({ path: join(SHOTS, 'board_390.png') })

  await browser.close()
  console.log(`\n${PASS} passed, ${FAIL} failed`)
  FAILURES.forEach((f) => console.log('  FAIL:', f))
  process.exit(FAIL ? 1 : 0)
}
run().catch((e) => { console.error(e); process.exit(2) })
