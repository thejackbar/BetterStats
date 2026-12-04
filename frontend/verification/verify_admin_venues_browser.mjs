// Drives the REAL admin Venues screen (v9.170.6) in Chromium with the API stubbed at the network layer.
//
//   npx vite build && npx vite preview --port 5199 &
//   node frontend/verification/verify_admin_venues_browser.mjs [baseUrl]
//
// Asks: every written spelling is its own row; ticking two offers Merge with the busiest one's
// name, and the request carries both spellings and the typed name; ticking one offers Rename; Undo
// sends the merge id; the "Games with no ground" tab lists the games, hides ones already typed,
// and Save sends the ticked game ids with the typed ground; Clear sends the game id; the menu has
// a Venues entry; no overflow at 390px.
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

let VENUES = [
  { key: 'wanneroo oval', spelling: 'Wanneroo Oval', games: 14, name: 'Wanneroo Oval', merge_id: null },
  { key: 'wanneroo oval', spelling: 'WANNEROO  oval', games: 2, name: 'WANNEROO  oval', merge_id: null },
  { key: 'ray marshall park oval 1', spelling: 'Ray Marshall Park Oval 1', games: 6, name: 'Ray Marshall Park', merge_id: 7 },
  { key: 'kingsway reserve', spelling: 'Kingsway Reserve', games: 3, name: 'Kingsway Reserve', merge_id: null },
]
const HISTORY = [{ id: 7, merged_at: '2026-12-01T10:00:00Z', spelling: 'Ray Marshall Park Oval 1', name: 'Ray Marshall Park', undone: false }]
const GAMES = {
  games: [
    { game_id: 'g-1', played_at: '2019-11-02', home_team: 'Our Club 1st XI', away_team: 'Rivals 1st XI', grade: '1st Grade', season: '2019/20', fill_id: null, venue: null },
    { game_id: 'g-2', played_at: '2019-11-09', home_team: 'Others 1st XI', away_team: 'Our Club 1st XI', grade: '1st Grade', season: '2019/20', fill_id: null, venue: null },
    { game_id: 'g-3', played_at: '2018-12-01', home_team: 'Our Club 2nd XI', away_team: 'Rivals 2nd XI', grade: '2nd Grade', season: '2018/19', fill_id: 4, venue: 'Wanneroo Oval' },
  ],
  no_venue_on_card: 3, typed: 1,
}
const wire = { merge: null, undo: null, fill: null, clear: null }

const browser = await chromium.launch(existsSync(EXECUTABLE) ? { executablePath: EXECUTABLE } : {})
const page = await browser.newPage({ viewport: { width: 1280, height: 900 }, deviceScaleFactor: SHOT ? 2 : 1 })
const errors = []
page.on('pageerror', e => errors.push(String(e)))
const json = (r, body) => r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) })
await page.route('**/api/**', r => json(r, {}))
await page.route('**/api/auth/me', r => json(r, { id: 'u1', username: 'admin', role: 'club_admin', club_slug: 'our-club', organisation_id: 'o1', capabilities: ['*'], entitlements: { modules: [], status: 'active' } }))
await page.route('**/api/admin/venues', r => json(r, VENUES))
await page.route('**/api/admin/venue-merges', r => json(r, HISTORY))
await page.route('**/api/admin/venues/games**', r => json(r, GAMES))
await page.route('**/api/admin/merge-venues', r => { wire.merge = JSON.parse(r.request().postData() || '{}'); return json(r, { status: 'ok', name: wire.merge.name, merged: [], followed: 0 }) })
await page.route('**/api/admin/undo-venue-merge', r => { wire.undo = JSON.parse(r.request().postData() || '{}'); return json(r, { status: 'ok' }) })
await page.route('**/api/admin/venues/fill', r => { wire.fill = JSON.parse(r.request().postData() || '{}'); return json(r, { status: 'ok', venue: wire.fill.venue, saved: wire.fill.game_ids?.length || 0, skipped_card_has_venue: [] }) })
await page.route('**/api/admin/venues/clear', r => { wire.clear = JSON.parse(r.request().postData() || '{}'); return json(r, { status: 'ok' }) })

// Guarded so a control run against the previous build reports, not crashes.
const tryClick = async (loc) => { if (await loc.count()) await loc.first().click({ timeout: 3000 }).catch(() => {}) }
const tick = async (spelling) => tryClick(page.locator(`[data-testid="venue-row"][data-spelling="${spelling}"] input[type=checkbox]`))

await page.goto(`${BASE}/admin/venues`)
await page.locator('[data-testid="venue-row"]').first().waitFor({ timeout: 15000 }).catch(() => {})

// ── spellings ───────────────────────────────────────────────────────────
ck('each written spelling is its own row', await page.locator('[data-testid="venue-row"]').count() === 4)
const rmp = page.locator('[data-testid="venue-row"][data-spelling="Ray Marshall Park Oval 1"]')
ck('a merged spelling shows its new name and Undo', (await rmp.count()) === 1 && /Ray Marshall Park\b/.test(await rmp.innerText()) && /Undo/.test(await rmp.innerText()))
ck('an unmerged spelling reads "As spelt"', /As spelt/.test(await page.locator('[data-testid="venue-row"][data-spelling="Kingsway Reserve"]').innerText().catch(() => '')))
ck('the menu lists Venues', await page.getByRole('link', { name: /^Venues/ }).count() > 0)
if (SHOT) await page.screenshot({ path: `${SHOT}/admin_venues.png` })

await tick('Wanneroo Oval'); await tick('WANNEROO  oval')
ck('ticking two offers Merge', /Merge 2 venues as/.test(await page.getByTestId('merge-bar').innerText().catch(() => '')))
ck('the name defaults to the busiest spelling', await page.getByTestId('merge-name').inputValue().catch(() => '') === 'Wanneroo Oval')
await tryClick(page.getByTestId('merge-go'))
await page.waitForTimeout(400)
ck('merge sends both spellings and the name', JSON.stringify(wire.merge) === JSON.stringify({ spellings: ['Wanneroo Oval', 'WANNEROO  oval'], name: 'Wanneroo Oval' }), JSON.stringify(wire.merge))

await tick('Kingsway Reserve')
ck('ticking one offers Rename', /Rename Kingsway Reserve as/.test(await page.getByTestId('merge-bar').innerText().catch(() => '')))
await page.getByTestId('merge-name').fill('Kingsway Reserve Oval 2').catch(() => {})
await tryClick(page.getByTestId('merge-go'))
await page.waitForTimeout(400)
ck('rename sends the one spelling and the typed name', JSON.stringify(wire.merge) === JSON.stringify({ spellings: ['Kingsway Reserve'], name: 'Kingsway Reserve Oval 2' }), JSON.stringify(wire.merge))

await tryClick(rmp.getByRole('button', { name: 'Undo' }))
await page.waitForTimeout(400)
ck('Undo sends the merge id', wire.undo?.merge_id === 7, JSON.stringify(wire.undo))
ck('history lists the merge', /Ray Marshall Park Oval 1 → Ray Marshall Park/.test(await page.getByTestId('venue-history').innerText().catch(() => '')))

await page.getByTestId('venue-search').locator('input').fill('king').catch(async () => page.getByTestId('venue-search').fill('king').catch(() => {}))
await page.waitForTimeout(200)
ck('search narrows the list', await page.locator('[data-testid="venue-row"]').count() === 1)

// ── games with no ground ────────────────────────────────────────────────
await tryClick(page.getByRole('button', { name: 'Games with no ground' }).or(page.getByRole('tab', { name: 'Games with no ground' })))
await page.locator('[data-testid="nogame-row"]').first().waitFor({ timeout: 5000 }).catch(() => {})
ck('the counts say how many games have no ground', /3 games have no ground on the scorecard\. 1 has a\s+ground typed in/.test(await page.getByTestId('nogame-counts').innerText().catch(() => '')))
ck('games already typed are hidden by default', await page.locator('[data-testid="nogame-row"]').count() === 2)
await tryClick(page.getByText('Hide games with a ground typed in'))
await page.waitForTimeout(200)
ck('...and show when unticked, with Clear', await page.locator('[data-testid="nogame-row"]').count() === 3 && /TYPED/.test(await page.locator('[data-testid="nogame-row"][data-game-id="g-3"]').innerText().catch(() => '')))
await tryClick(page.locator('[data-testid="nogame-row"][data-game-id="g-3"]').getByRole('button', { name: 'Clear' }))
await page.waitForTimeout(300)
ck('Clear sends the game id', wire.clear?.game_id === 'g-3', JSON.stringify(wire.clear))

await tryClick(page.locator('[data-testid="nogame-row"][data-game-id="g-1"] input[type=checkbox]'))
await tryClick(page.locator('[data-testid="nogame-row"][data-game-id="g-2"] input[type=checkbox]'))
ck('ticking games offers a ground box', /Ground for 2 games/.test(await page.getByTestId('fill-bar').innerText().catch(() => '')))
ck('the box suggests the club\'s grounds by their shown name', await page.locator('#known-venues option[value="Ray Marshall Park"]').count() === 1)
await page.getByTestId('fill-venue').fill('Wanneroo Oval').catch(() => {})
if (SHOT) await page.screenshot({ path: `${SHOT}/admin_venues_missing.png` })
await tryClick(page.getByTestId('fill-go'))
await page.waitForTimeout(400)
ck('Save sends the ticked games and the ground', JSON.stringify(wire.fill) === JSON.stringify({ game_ids: ['g-1', 'g-2'], venue: 'Wanneroo Oval' }), JSON.stringify(wire.fill))

// ── layout ──────────────────────────────────────────────────────────────
for (const tab of ['Games with no ground', 'Spellings']) {
  await tryClick(page.getByRole('button', { name: tab }).or(page.getByRole('tab', { name: tab })))
  await page.setViewportSize({ width: 390, height: 900 })
  await page.waitForTimeout(400)
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
  ck(`no horizontal overflow at 390px (${tab})`, overflow <= 0, String(overflow))
  if (SHOT) await page.screenshot({ path: `${SHOT}/admin_venues_390_${tab.split(' ')[0].toLowerCase()}.png` })
  await page.setViewportSize({ width: 1280, height: 900 })
}
ck('no page errors', errors.length === 0, errors.join(' | '))

console.log(`\n${pass} passed, ${fail} failed`)
await browser.close()
process.exit(fail ? 1 : 0)
