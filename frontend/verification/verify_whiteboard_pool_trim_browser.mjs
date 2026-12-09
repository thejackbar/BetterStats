// Drives the REAL Selection Whiteboard in Chromium, twice: on the build before the trimmed pool (BEFORE_URL)
// and on the build with it (AFTER_URL), against the same stubbed API. The stub trims the pool only when the
// request carries `trim_old=true`, as the server does (the server itself is proved against a real Postgres
// in backend/verification/verify_whiteboard_pool_trim.py), so the old build is served the whole pool.
//
//   * the board asks each team once, with trim_old=true; the old build never sends it
//   * what is on screen is the same on both builds: the pool list and its "N of M", the juniors count, the
//     gender and squad controls, each team's players (including an old player in an XI and in a draft)
//   * an old player in one XI can be dragged to the other team: the other team's pool holds them
//   * a search finds a player the window hides. The first search asks each team again for everyone (no
//     trim_old, once each), shows "Looking through everyone…" while it waits, and what is on screen after
//     is what the old build shows; clearing the search leaves the board as it was
//   * 390px: no sideways overflow
//
//   npx vite preview --outDir <dist-before> --port 5198 &   npx vite preview --outDir <dist-after> --port 5199 &
//   BEFORE_URL=http://localhost:5198 AFTER_URL=http://localhost:5199 node verify_whiteboard_pool_trim_browser.mjs
//   CONTROL=1: both URLs the OLD build; the "asks with trim_old" checks must fail.
import { chromium } from 'playwright'
import { mkdirSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { dirname, join } from 'node:path'
import { stubBoard } from './boardStub.mjs'

const HERE = dirname(fileURLToPath(import.meta.url))
const BEFORE = process.env.BEFORE_URL || 'http://localhost:5198'
const AFTER = process.env.AFTER_URL || 'http://localhost:5199'
const SHOTS = process.env.SHOTS_DIR || join(HERE, 'shots')

let PASS = 0, FAIL = 0
const FAILURES = []
const ok = (label, cond, detail = '') => {
  if (cond) { PASS++; console.log(`  ok   ${label}`) }
  else { FAIL++; FAILURES.push(label); console.log(`  FAIL ${label}  ${detail}`) }
}
const same = (label, a, b) => ok(label, JSON.stringify(a) === JSON.stringify(b), `${JSON.stringify(a)} vs ${JSON.stringify(b)}`)

const ME = {
  id: 'u1', username: 'admin', role: 'club_admin', club_slug: 'applecross', organisation_id: 'o1',
  capabilities: ['*'], entitlements: { modules: ['select'], status: 'active' },
}
const DAY = '2099-04-18'
const F1 = '00000000-0000-4000-8000-0000000000f1'
const F2 = '00000000-0000-4000-8000-0000000000f2'
const pid = (n) => `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`
const iso = (daysAgo) => new Date(Date.now() - daysAgo * 86400000).toISOString().slice(0, 10)

// 1-3 and 48-55 recent; 4 old, in the 1st XI; 5 old, in the 2nd XI's draft; 6-45 old and nobody's pick (6 and 7 junior,
// every fourth a woman, evens in "Old Boys"); 46 old and inactive; 47 old, the one the search looks for.
const ALL = []
const add = (n, over) => ALL.push({
  id: pid(n), display_name: over.name, player_role: null, skill_positions: ['BAT'], squads: over.squads || [],
  squad_team_id: null, availability: 'AVAILABLE', availability_reason: null, last_played: over.last, dormancy_cleared_on: null,
  photo_url: null, batting_hand: null, bowling_action: null, bowling_type: null, is_opening_batsman: null,
  gender: over.gender || 'male', is_overseas: null, age: null, is_dormant: false, is_inactive: !!over.inactive,
  is_junior: !!over.junior, is_current: true, selected: false, clash: [], clash_detail: [], also_in: [],
  clash_blocks: false, squad_match: false, tier: 1, gender_ok: true, recent_ok: true, score: 50 - n, recent: [],
  rule_flags: [], rule_notes: [], rule_state: 'ok',
})
const L = { n1: 'Alan', n2: 'Brett', n3: 'Chloe', n4: 'Dennis', n5: 'Eddie' }
add(1, { name: 'Alan Recent', last: iso(10), squads: ['1st XI'] })
add(2, { name: 'Brett Recent', last: iso(20), squads: ['1st XI'] })
add(3, { name: 'Chloe Recent', last: iso(30), squads: ['2nd XI'], gender: 'female' })
add(4, { name: 'Dennis Longago', last: iso(365 * 6) })
add(5, { name: 'Eddie Longago', last: iso(365 * 6 + 9) })
for (let n = 6; n <= 45; n++) {
  add(n, {
    name: `Old${String(n).padStart(2, '0')} Vintage`, last: iso(365 * 5 + n * 20), gender: n % 4 === 0 ? 'female' : 'male',
    squads: n === 6 || n === 7 ? ['Year 4'] : n % 2 === 0 ? ['Old Boys'] : [], junior: n === 6 || n === 7,
  })
}
add(46, { name: 'Inactive Vintage', last: iso(365 * 7), inactive: true })
add(47, { name: 'Zed Vintage', last: iso(365 * 8) })
for (let n = 48; n <= 55; n++) add(n, { name: `Recent${n} Player`, last: iso(5 + n), squads: ['1st XI'], gender: n === 50 ? 'female' : 'male' })

const FX = [
  { id: F1, label: 'Rivals', opponent_name: 'Rivals', home_away: 'HOME', played_on: DAY, start_time: '1:00pm', round: 3, venue: 'Oval', team_name: 'Club 1st XI', team_sequence: 1, grade_name: 'A Grade' },
  { id: F2, label: 'Rovers', opponent_name: 'Rovers', home_away: 'AWAY', played_on: DAY, start_time: '1:00pm', round: 3, venue: 'Park', team_name: 'Club 2nd XI', team_sequence: 2, grade_name: 'B Grade' },
]
const CONFIRMED = { [F1]: [pid(1), pid(2), pid(4)], [F2]: [] }
const DRAFTS = { [F2]: { slots: [pid(5), null, null], captain_id: null, wicket_keeper_id: null, demotions: [] } }

// What the server does (selection_pool.assemble_selection with trim_years=3), in plain JS.
const keepAlways = (fid) => {
  const s = new Set()
  for (const f of FX) {
    ;(CONFIRMED[f.id] || []).forEach((p) => s.add(p))
    ;((DRAFTS[f.id] || {}).slots || []).forEach((p) => p && s.add(p))
  }
  return s
}
const poolFor = (fid, trim) => {
  if (!trim) return { pool: ALL }
  const edge = iso(365 * 3 + 3)
  const keep = keepAlways(fid)
  const kept = [], gone = []
  for (const p of ALL) (p.last_played && p.last_played < edge && !keep.has(p.id) ? gone : kept).push(p)
  const live = gone.filter((p) => !p.is_inactive)
  return {
    pool: kept,
    pool_trimmed: {
      years: 3, count: gone.length, ids: live.map((p) => p.id),
      genders: [...new Set(live.map((p) => p.gender))], squads: [...new Set(live.flatMap((p) => p.squads))].sort(),
      junior_ids: live.filter((p) => p.is_junior).map((p) => p.id),
    },
  }
}

const json = (r, body, status = 200) => r.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })

async function open(browser, base, viewport) {
  const ctx = await browser.newContext({ viewport })
  const page = await ctx.newPage()
  const wire = { selection: [], puts: [] }
  const errors = []
  page.on('pageerror', (e) => errors.push(e.message))
  await page.route('**/api/**', (r) => json(r, {}))
  await page.route('**/api/auth/me', (r) => json(r, ME))
  await page.route(/\/api\/availability\/config(\?.*)?$/, (r) => json(r, { played_years: { selection: 3, availability: 0 } }))
  await page.route(/\/api\/selection\/overview(\?.*)?$/, (r) => json(r, {
    default_team_size: 11,
    fixtures: FX.map((f) => ({ ...f, lineup: CONFIRMED[f.id].map((p, i) => ({ player_id: p, display_name: 'x', batting_order: i + 1, skill_positions: [], availability: 'AVAILABLE' })), has_draft: !!DRAFTS[f.id] })),
  }))
  await page.route(/\/api\/selection\/selected-players/, (r) => json(r, { player_ids: [] }))
  await page.route(/\/api\/selection\/([0-9a-f-]{36})\/draft(\?.*)?$/, async (r) => {
    const fid = r.request().url().match(/selection\/([0-9a-f-]{36})\/draft/)[1]
    if (r.request().method() === 'PUT') { wire.puts.push({ fid, ...JSON.parse(r.request().postData()) }); return json(r, { status: 'ok', version: 2 }) }
    return json(r, DRAFTS[fid] ? { draft: DRAFTS[fid], version: 1, updated_at: new Date().toISOString(), updated_by: 'Jordan Admin' } : { draft: null, version: 0 })
  })
  await page.route(/\/api\/selection\/([0-9a-f-]{36})(\?.*)?$/, async (r) => {
    const url = r.request().url()
    const fid = url.match(/selection\/([0-9a-f-]{36})/)[1]
    if (r.request().method() !== 'GET') return json(r, { status: 'ok' })
    const trim = /[?&]trim_old=true/.test(url)
    wire.selection.push({ fid, trim })
    // A pool for everyone is the slow one: give the page time to show that it is looking.
    if (!trim) await new Promise((res) => setTimeout(res, 500))
    const f = FX.find((x) => x.id === fid)
    return json(r, {
      fixture: { ...f, end_on: null, home_team: 'Club', away_team: f.opponent_name, team_id: `t-${fid}`, grade_id: `g-${fid}` },
      lineup: CONFIRMED[fid].map((p, i) => ({ player_id: p, batting_order: i + 1, is_captain: false, is_wicket_keeper: false })),
      ...poolFor(fid, trim), default_team_size: 11, rules: { active: false, applied: [], team: [] }, flags: {},
    })
  })
  await stubBoard(page)   // the day is asked as one board request
  await page.goto(`${base}/admin/betterselect/whiteboard`, { waitUntil: 'domcontentloaded' })
  const loaded = await page.locator('[data-draft-table]').waitFor({ timeout: 20000 }).then(() => true).catch(() => false)
  await page.waitForTimeout(700)
  return { ctx, page, wire, errors, loaded }
}

const snapshot = async (page) => page.evaluate(() => {
  const txt = (el) => (el ? el.innerText.replace(/\s+/g, ' ').trim() : null)
  const first = (el) => el.innerText.replace(/\s+/g, ' ').trim()   // the whole card: initials, name, tags
  return {
    poolCount: txt(document.querySelector('[data-pool-count]')),
    poolNames: [...document.querySelectorAll('[data-pool-col] [data-player-card]')].map(first),
    juniors: txt([...document.querySelectorAll('[data-pool-col] label')].find((l) => /Show juniors/.test(l.innerText))),
    gender: !!document.querySelector('[data-pool-col] select[aria-label="Gender"]'),
    squads: [...document.querySelectorAll('[data-pool-col] select[aria-label="Squad"] option')].map((o) => o.textContent.trim()),
    teams: [...document.querySelectorAll('[data-team-col]')].map((c) => [c.getAttribute('data-team-col'), [...c.querySelectorAll('[data-player-card]')].map(first)]),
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

  console.log('\n# what is asked of the server')
  const key = (w) => w.selection.map((x) => `${x.fid.slice(-2)}:${x.trim}`).sort()
  same('after: each team asked once, trimmed', key(after.wire), [`f1:true`, `f2:true`])
  same('before: each team asked once, whole pool', key(before.wire), [`f1:false`, `f2:false`])

  console.log('\n# the same board on screen')
  const sb = await snapshot(before.page), sa = await snapshot(after.page)
  console.log(`  pool header: before "${sb.poolCount}", after "${sa.poolCount}"; ${sb.poolNames.length} cards both`)
  ok('the pool is not empty (the check can fail)', sb.poolNames.length > 0)
  same('pool list: same players, same order', sa.poolNames, sb.poolNames)
  same('pool header "N of M"', sa.poolCount, sb.poolCount)
  same('juniors count', sa.juniors, sb.juniors)
  ok('juniors control is drawn (the check can fail)', !!sb.juniors, String(sb.juniors))
  same('gender control', sa.gender, sb.gender)
  ok('gender control is drawn (the check can fail)', sb.gender)
  same('squad list', sa.squads, sb.squads)
  ok('squad list includes a squad only old players are in', sb.squads.some((s) => /Old Boys/.test(s)), JSON.stringify(sb.squads))
  same('each team shows the same players', sa.teams, sb.teams)
  ok('the 1st XI shows the old player picked in it', sa.teams[0][1].some((n) => /Dennis/.test(n)))
  ok('the 2nd XI shows the old player from its draft', sa.teams[1][1].some((n) => /Eddie/.test(n)), JSON.stringify(sa.teams[1]))
  ok('nobody the window hides is listed', !sa.poolNames.some((n) => /Vintage/.test(n)))
  await after.page.screenshot({ path: join(SHOTS, 'pool_trim_after_1440.png') })

  console.log('\n# an old player in one XI can go to the other team')
  const centre = async (loc) => { const b = await loc.boundingBox(); return b ? { x: b.x + b.width / 2, y: b.y + b.height / 2 } : null }
  const dragTo = async (page, from, to) => {
    const a = await centre(from), b = await centre(to)
    if (!a || !b) return false
    await page.mouse.move(a.x, a.y); await page.mouse.down()
    await page.mouse.move(a.x + 12, a.y + 6, { steps: 3 }); await page.mouse.move(b.x, b.y, { steps: 10 })
    await page.mouse.up(); await page.waitForTimeout(250)
    return true
  }
  for (const [name, o] of [['before', before], ['after', after]]) {
    const from = o.page.locator(`[data-team-col="${F1}"] [data-player-card="${pid(4)}"]`)
    const to = o.page.locator(`[data-team-col="${F2}"] [data-slot-row="4"]`)
    ok(`${name}: drag Dennis (old, 1st XI) onto the 2nd XI`, await dragTo(o.page, from, to))
    ok(`${name}: the 2nd XI has him`, (await o.page.locator(`[data-team-col="${F2}"] [data-player-card="${pid(4)}"]`).count()) === 1)
    ok(`${name}: the 1st XI no longer does`, (await o.page.locator(`[data-team-col="${F1}"] [data-player-card="${pid(4)}"]`).count()) === 0)
  }
  same('both builds end up with the same teams', (await snapshot(after.page)).teams, (await snapshot(before.page)).teams)

  console.log('\n# a search finds a player the window hides')
  const box = (page) => page.locator('input[aria-label="Find a player"]')
  const wasAsked = after.wire.selection.length
  await box(before.page).fill('zed'); await box(after.page).fill('zed')
  ok('after: it says it is looking through everyone', await after.page.locator('[data-searching-all]').waitFor({ timeout: 3000 }).then(() => true).catch(() => false))
  await after.page.screenshot({ path: join(SHOTS, 'pool_trim_searching_1440.png') })
  const zed = (page) => page.locator(`[data-pool-col] [data-player-card="${pid(47)}"]`)
  ok('before: Zed is found', await zed(before.page).waitFor({ timeout: 8000 }).then(() => true).catch(() => false))
  ok('after: Zed is found', await zed(after.page).waitFor({ timeout: 8000 }).then(() => true).catch(() => false))
  await after.page.waitForTimeout(300)
  ok('after: the hint goes once everyone is in', (await after.page.locator('[data-searching-all]').count()) === 0)
  const asked = after.wire.selection.slice(wasAsked)
  same('after: each team asked once more, for everyone', asked.map((x) => `${x.fid.slice(-2)}:${x.trim}`).sort(), ['f1:false', 'f2:false'])
  same('before: nothing more asked', before.wire.selection.length, 2)
  same('search results: same players', await after.page.evaluate(() => [...document.querySelectorAll('[data-pool-col] [data-player-card]')].map((e) => e.innerText.replace(/\s+/g, ' ').trim())),
    await before.page.evaluate(() => [...document.querySelectorAll('[data-pool-col] [data-player-card]')].map((e) => e.innerText.replace(/\s+/g, ' ').trim())))
  await box(after.page).fill('vin'); await after.page.waitForTimeout(300)
  same('a second search does not ask again', after.wire.selection.length, wasAsked + 2)
  await box(before.page).fill(''); await box(after.page).fill(''); await after.page.waitForTimeout(300)
  const cb = await snapshot(before.page), ca = await snapshot(after.page)
  same('cleared: pool list is the same as before the search', ca.poolNames, cb.poolNames)
  same('cleared: "N of M" is the same', ca.poolCount, cb.poolCount)
  same('cleared: juniors count is the same', ca.juniors, cb.juniors)
  same('cleared: squads are the same', ca.squads, cb.squads)

  console.log('\n# 390px')
  const phone = await open(browser, AFTER, { width: 390, height: 800 })
  ok('opens at 390px', phone.loaded)
  ok('no sideways overflow', await phone.page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1))
  await phone.page.locator('input[aria-label="Find a player"]').fill('zed')
  await phone.page.waitForTimeout(150)
  ok('still none with the hint showing', await phone.page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1))
  await phone.page.screenshot({ path: join(SHOTS, 'pool_trim_390.png') })

  await browser.close()
  console.log(`\n${PASS} passed, ${FAIL} failed`)
  FAILURES.forEach((f) => console.log('  FAIL:', f))
  process.exit(FAIL ? 1 : 0)
}
run().catch((e) => { console.error(e); process.exit(2) })
