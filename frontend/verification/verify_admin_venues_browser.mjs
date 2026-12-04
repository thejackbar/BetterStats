// Drives the REAL admin Venues screen (v9.170.8) in Chromium with the API stubbed at the network layer.
//
//   npx vite build && npx vite preview --port 5199 &
//   node frontend/verification/verify_admin_venues_browser.mjs [baseUrl]
//
// Asks, in tab order:
//   Games with no ground (opens first): home and away in their own columns; Add on a row opens a
//   ground box that lists the club's grounds, and Save sends that one game; Grade, Home, Away and
//   From/To year filters narrow the list (1st XI, Applecross at home, 2019 to 2020); "Select all
//   shown" ticks only what is shown, and one Save sends exactly those ids; each row links to its
//   game in a new tab; the whole history is asked for (limit=10000).
//   Games with a ground: only typed games; Change re-sends one game; Clear sends its id; ticking
//   offers "Clear their grounds" for several.
//   Spellings: every written spelling is a row; Merge sends both spellings and the busiest name;
//   one ticked offers Rename; Undo sends the merge id; search narrows.
// The menu has Venues and Opposition; no overflow at 390px on any tab.
import { existsSync } from 'node:fs'
import { chromium } from 'playwright'

const BASE = process.argv[2] || 'http://127.0.0.1:5199'
const EXECUTABLE = process.env.PW_CHROMIUM || '/opt/pw-browsers/chromium'
const SHOT = process.env.SHOT_DIR

let pass = 0, fail = 0
const ck = (name, cond, extra = '') => {
  if (cond) { pass++; console.log(`PASS ${name}`) }
  else { fail++; console.log(`FAIL ${name}${extra ? `  ${extra}` : ''}`) }
}

const VENUES = [
  { key: 'wanneroo oval', spelling: 'Wanneroo Oval', games: 14, name: 'Wanneroo Oval', merge_id: null },
  { key: 'wanneroo oval', spelling: 'WANNEROO  oval', games: 2, name: 'WANNEROO  oval', merge_id: null },
  { key: 'ray marshall park oval 1', spelling: 'Ray Marshall Park Oval 1', games: 6, name: 'Ray Marshall Park', merge_id: 7 },
  { key: 'kingsway reserve', spelling: 'Kingsway Reserve', games: 3, name: 'Kingsway Reserve', merge_id: null },
]
const HISTORY = [{ id: 7, merged_at: '2026-12-01T10:00:00Z', spelling: 'Ray Marshall Park Oval 1', name: 'Ray Marshall Park', undone: false }]
const G = (id, d, grade, home, away, venue = null) => ({ game_id: id, played_at: d, grade, home_team: home, away_team: away, season: d.slice(0, 4), fill_id: venue ? 1 : null, venue })
const GAMES = {
  games: [
    G('g-1', '2021-01-09', '1st Grade', 'Applecross', 'North Perth'),
    G('g-2', '2020-11-21', '1st Grade', 'Applecross', 'Wembley Districts'),
    G('g-3', '2020-02-01', '1st Grade', 'Bedford Morley', 'Applecross'),
    G('g-4', '2019-12-07', '1st Grade', 'Applecross', 'North Beach Carine'),
    G('g-5', '2019-11-30', '2nd Grade', 'Applecross', 'North Perth'),
    G('g-6', '2018-12-01', '1st Grade', 'Applecross', 'Rivals', 'Wanneroo Oval'),
    G('g-7', '2018-11-24', '2nd Grade', 'Applecross', 'Rivals', 'Kingsway Reserve'),
  ],
  no_venue_on_card: 7, typed: 2,
}
const wire = { merge: null, undo: null, fills: [], clears: [], gamesUrl: null }

const browser = await chromium.launch(existsSync(EXECUTABLE) ? { executablePath: EXECUTABLE } : {})
const page = await browser.newPage({ viewport: { width: 1280, height: 900 }, deviceScaleFactor: SHOT ? 2 : 1 })
const errors = []
page.on('pageerror', e => errors.push(String(e)))
const json = (r, body) => r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) })
await page.route('**/api/**', r => json(r, {}))
await page.route('**/api/auth/me', r => json(r, { id: 'u1', username: 'admin', role: 'club_admin', club_slug: 'our-club', organisation_id: 'o1', capabilities: ['*'], entitlements: { modules: [], status: 'active' } }))
await page.route('**/api/admin/venues', r => json(r, VENUES))
await page.route('**/api/admin/venue-merges', r => json(r, HISTORY))
await page.route('**/api/admin/venues/games**', r => { wire.gamesUrl = r.request().url(); return json(r, GAMES) })
await page.route('**/api/admin/merge-venues', r => { wire.merge = JSON.parse(r.request().postData() || '{}'); return json(r, { status: 'ok', name: wire.merge.name, merged: [], followed: 0 }) })
await page.route('**/api/admin/undo-venue-merge', r => { wire.undo = JSON.parse(r.request().postData() || '{}'); return json(r, { status: 'ok' }) })
await page.route('**/api/admin/venues/fill', r => { const b = JSON.parse(r.request().postData() || '{}'); wire.fills.push(b); return json(r, { status: 'ok', venue: b.venue, saved: b.game_ids?.length || 0, skipped_card_has_venue: [] }) })
await page.route('**/api/admin/venues/clear', r => { wire.clears.push(JSON.parse(r.request().postData() || '{}').game_id); return json(r, { status: 'ok' }) })

// Guarded so a control run against the previous build reports, not crashes.
const tryClick = async (loc) => { if (await loc.count()) await loc.first().click({ timeout: 3000 }).catch(() => {}) }
const tab = name => tryClick(page.getByRole('button', { name, exact: true }).or(page.getByRole('tab', { name, exact: true })))
const text = async loc => (await loc.count()) ? loc.first().innerText().catch(() => '') : ''
const rows = () => page.locator('[data-testid="nogame-row"]')
const shownIds = async () => rows().evaluateAll(els => els.map(e => e.dataset.gameId))
const choose = async (testid, value) => { const l = page.getByTestId(testid); if (await l.count()) await l.selectOption(value, { timeout: 3000 }).catch(() => {}) }
const lastFill = () => wire.fills[wire.fills.length - 1] || null

await page.goto(`${BASE}/admin/venues`)
await rows().first().waitFor({ timeout: 15000 }).catch(() => {})

// ── Games with no ground ────────────────────────────────────────────────
ck('the menu lists Venues and Opposition', await page.getByRole('link', { name: /^Venues/ }).count() > 0 && await page.getByRole('link', { name: /^Opposition/ }).count() > 0)
const tabOrder = await page.locator('main').getByRole('button').evaluateAll(els => els.map(e => e.innerText.trim()).filter(t => /^(Games with|Spellings)/.test(t)))
ck('the tabs run: no ground, with a ground, spellings', JSON.stringify(tabOrder) === JSON.stringify(['Games with no ground', 'Games with a ground', 'Spellings']), JSON.stringify(tabOrder))
ck('the page opens on Games with no ground, only the untyped games', JSON.stringify(await shownIds()) === JSON.stringify(['g-1', 'g-2', 'g-3', 'g-4', 'g-5']), JSON.stringify(await shownIds()))
ck('the whole history is asked for (limit=10000)', /limit=10000/.test(wire.gamesUrl || ''), wire.gamesUrl)
ck('the counts say 5 games have no ground yet', /5 games have no ground yet/.test(await text(page.getByTestId('nogame-counts'))), await text(page.getByTestId('nogame-counts')))
const head = await text(page.locator('[data-testid="nogame-table"] thead'))
ck('home and away have their own columns', /HOME/.test(head) && /AWAY/.test(head) && !/MATCH/.test(head), head)
const r3 = page.locator('[data-testid="nogame-row"][data-game-id="g-3"]')
ck('...with the home side and away side apart', /Bedford Morley\s+Applecross/.test(await text(r3)), await text(r3))
const link = r3.getByTestId('game-link')
ck('each row links to its game in a new tab', (await link.count()) === 1 && (await link.getAttribute('href')) === '/games/g-3' && (await link.getAttribute('target')) === '_blank')
if (SHOT) await page.screenshot({ path: `${SHOT}/admin_venues_missing.png` })

// Add on one row.
const r1 = page.locator('[data-testid="nogame-row"][data-game-id="g-1"]')
await tryClick(r1.getByTestId('ground-add'))
const box = r1.getByTestId('ground-input')
ck('Add opens a ground box on that row', await box.count() === 1)
ck('the box lists the club\'s grounds by their shown name', await page.locator('#known-venues option[value="Ray Marshall Park"]').count() === 1
  && (await box.count()) === 1 && (await box.getAttribute('list')) === 'known-venues')
if (await box.count()) await box.fill('Wanneroo Oval')
if (SHOT) await page.screenshot({ path: `${SHOT}/admin_venues_add.png` })
await tryClick(r1.getByTestId('ground-save'))
await page.waitForTimeout(400)
ck('Save sends just that game and the ground', JSON.stringify(lastFill()) === JSON.stringify({ game_ids: ['g-1'], venue: 'Wanneroo Oval' }), JSON.stringify(lastFill()))

// Filters: 1st XI, Applecross at home, 2019 to 2020.
await choose('filter-grade', '1st Grade')
await page.waitForTimeout(150)
ck('the grade filter keeps 1st Grade only', JSON.stringify(await shownIds()) === JSON.stringify(['g-1', 'g-2', 'g-3', 'g-4']), JSON.stringify(await shownIds()))
await choose('filter-home', 'Applecross')
await page.waitForTimeout(150)
ck('the home filter keeps games Applecross hosted', JSON.stringify(await shownIds()) === JSON.stringify(['g-1', 'g-2', 'g-4']), JSON.stringify(await shownIds()))
await choose('filter-from', '2019'); await choose('filter-to', '2020')
await page.waitForTimeout(150)
ck('the year range keeps 2019 to 2020', JSON.stringify(await shownIds()) === JSON.stringify(['g-2', 'g-4']), JSON.stringify(await shownIds()))
ck('the list says how many are shown', /2 games shown/.test(await text(page.getByTestId('nogame-shown'))))
await tryClick(page.getByTestId('select-all'))
ck('"Select all shown" ticks just those two', /Ground for 2 games/.test(await text(page.getByTestId('fill-bar'))))
if (await page.getByTestId('fill-venue').count()) await page.getByTestId('fill-venue').fill('Applecross Oval')
if (SHOT) await page.screenshot({ path: `${SHOT}/admin_venues_filtered.png` })
await tryClick(page.getByTestId('fill-go'))
await page.waitForTimeout(400)
ck('one Save sends exactly the filtered games', JSON.stringify(lastFill()) === JSON.stringify({ game_ids: ['g-2', 'g-4'], venue: 'Applecross Oval' }), JSON.stringify(lastFill()))
await choose('filter-away', 'North Perth')
await page.waitForTimeout(150)
ck('the away filter narrows too (none in that window)', await page.getByTestId('filter-away').count() === 1 && await rows().count() === 0 && /No game matches those filters/.test(await page.locator('main').innerText().catch(() => '')))
await tryClick(page.getByRole('button', { name: 'Clear filters' }))
await page.waitForTimeout(150)
ck('Clear filters brings every untyped game back', await rows().count() === 5)

await page.setViewportSize({ width: 390, height: 900 })
await page.waitForTimeout(300)
let overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
ck('no horizontal overflow at 390px (no ground)', overflow <= 0, String(overflow))
if (SHOT) await page.screenshot({ path: `${SHOT}/admin_venues_390_missing.png` })
await page.setViewportSize({ width: 1280, height: 900 })

// ── Games with a ground ─────────────────────────────────────────────────
await tab('Games with a ground')
await page.waitForTimeout(400)
ck('Games with a ground lists only the typed games', JSON.stringify(await shownIds()) === JSON.stringify(['g-6', 'g-7']), JSON.stringify(await shownIds()))
const r6 = page.locator('[data-testid="nogame-row"][data-game-id="g-6"]')
ck('a typed game shows its ground marked Typed', /Wanneroo Oval/.test(await text(r6)) && /TYPED/.test(await text(r6)))
await tryClick(r6.getByRole('button', { name: 'Change' }))
if (await r6.getByTestId('ground-input').count()) await r6.getByTestId('ground-input').fill('Kingsway Reserve')
await tryClick(r6.getByTestId('ground-save'))
await page.waitForTimeout(400)
ck('Change re-sends that game with the new ground', JSON.stringify(lastFill()) === JSON.stringify({ game_ids: ['g-6'], venue: 'Kingsway Reserve' }), JSON.stringify(lastFill()))
await tryClick(page.locator('[data-testid="nogame-row"][data-game-id="g-7"]').getByRole('button', { name: 'Clear' }))
await page.waitForTimeout(300)
ck('Clear sends the game id', wire.clears.at(-1) === 'g-7', JSON.stringify(wire.clears))
await tryClick(page.getByTestId('select-all'))
ck('ticking typed games offers "Clear their grounds"', await page.getByTestId('clear-ticked').count() === 1)
await tryClick(page.getByTestId('clear-ticked'))
await page.waitForTimeout(400)
ck('...which clears each ticked game', JSON.stringify(wire.clears.slice(-2)) === JSON.stringify(['g-6', 'g-7']), JSON.stringify(wire.clears))
if (SHOT) await page.screenshot({ path: `${SHOT}/admin_venues_typed.png` })

// ── Spellings ───────────────────────────────────────────────────────────
await tab('Spellings')
await page.locator('[data-testid="venue-row"]').first().waitFor({ timeout: 5000 }).catch(() => {})
const tick = async (spelling) => tryClick(page.locator(`[data-testid="venue-row"][data-spelling="${spelling}"] input[type=checkbox]`))
ck('each written spelling is its own row', await page.locator('[data-testid="venue-row"]').count() === 4)
const rmp = page.locator('[data-testid="venue-row"][data-spelling="Ray Marshall Park Oval 1"]')
ck('a merged spelling shows its new name and Undo', /Ray Marshall Park\b/.test(await text(rmp)) && /Undo/.test(await text(rmp)))
await tick('Wanneroo Oval'); await tick('WANNEROO  oval')
ck('ticking two offers Merge with the busiest name', /Merge 2 venues as/.test(await text(page.getByTestId('merge-bar'))) && await page.getByTestId('merge-name').inputValue().catch(() => '') === 'Wanneroo Oval')
await tryClick(page.getByTestId('merge-go'))
await page.waitForTimeout(400)
ck('merge sends both spellings and the name', JSON.stringify(wire.merge) === JSON.stringify({ spellings: ['Wanneroo Oval', 'WANNEROO  oval'], name: 'Wanneroo Oval' }), JSON.stringify(wire.merge))
await tick('Kingsway Reserve')
ck('ticking one offers Rename', /Rename Kingsway Reserve as/.test(await text(page.getByTestId('merge-bar'))))
await tryClick(rmp.getByRole('button', { name: 'Undo' }))
await page.waitForTimeout(400)
ck('Undo sends the merge id', wire.undo?.merge_id === 7, JSON.stringify(wire.undo))
const search = page.getByTestId('venue-search')
if (await search.count()) await (await search.locator('input').count() ? search.locator('input') : search).fill('king')
await page.waitForTimeout(200)
ck('search narrows the list', await page.locator('[data-testid="venue-row"]').count() === 1)

for (const t of ['Games with a ground', 'Spellings']) {
  await tab(t)
  await page.setViewportSize({ width: 390, height: 900 })
  await page.waitForTimeout(300)
  overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
  ck(`no horizontal overflow at 390px (${t})`, overflow <= 0, String(overflow))
  await page.setViewportSize({ width: 1280, height: 900 })
}
ck('no page errors', errors.length === 0, errors.join(' | '))

console.log(`\n${pass} passed, ${fail} failed`)
await browser.close()
process.exit(fail ? 1 : 0)
