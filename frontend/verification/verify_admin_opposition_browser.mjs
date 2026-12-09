// Drives the REAL admin Opposition page (v9.170.8), in Chromium with
// the API stubbed at the network layer.
//
//   npx vite build && npx vite preview --port 5199 &
//   node frontend/verification/verify_admin_opposition_browser.mjs [baseUrl]
//
// Asks: the menu entry opens the Opposition tab; each opposition name is its own row; names that
// read as one club once team and grade words are dropped are suggested together, and "Tick these"
// ticks them; the merge bar names the club with a club id as the one kept and defaults to its
// name; Merge sends the ticked keys and the name; one ticked row offers Rename; Undo sends the
// row's key; Opposition is its own page and the Venues entry opens its ground tabs; no overflow at 390px.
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

const CURTIN = '5855d581-2fec-4715-875f-ee22f3983489'
const ROWS = [
  { key: CURTIN, name: 'Curtin Victoria Park', games: 8, last_played: '2025-10-11', iq_keys: [], shows_as: 'Curtin Victoria Park', merge_id: null, merged_into: null, kept: false },
  { key: 'Curtin Victoria Park CC 5th XI (OD3 Red)', name: 'Curtin Victoria Park CC 5th XI (OD3 Red)', games: 2, last_played: '2019-11-02', iq_keys: [], shows_as: 'Curtin Victoria Park CC 5th XI (OD3 Red)', merge_id: null, merged_into: null, kept: false },
  { key: 'Fremantle Mosman Park', name: 'Fremantle Mosman Park', games: 8, last_played: '2025-11-01', iq_keys: [], shows_as: 'Fremantle Mosman Park', merge_id: null, merged_into: null, kept: false },
  { key: 'SMCC', name: 'SMCC', games: 1, last_played: '2024-10-01', iq_keys: [], shows_as: 'SMCC', merge_id: 4, merged_into: 'SMCC', kept: true },
  { key: 'SMCC One Day 3s', name: 'SMCC One Day 3s', games: 1, last_played: '2024-10-08', iq_keys: [], shows_as: 'SMCC', merge_id: 5, merged_into: 'SMCC', kept: false },
  { key: 'Whitfords 5th XI - OD3', name: 'Whitfords 5th XI - OD3', games: 3, last_played: '2025-01-11', iq_keys: [], shows_as: 'Whitfords 5th XI - OD3', merge_id: null, merged_into: null, kept: false },
]
const HISTORY = [{ id: 5, merged_at: '2026-12-01T10:00:00Z', name: 'SMCC One Day 3s', shows_as: 'SMCC', undone: false }]
const wire = { merge: null, undo: null }

const browser = await chromium.launch(existsSync(EXECUTABLE) ? { executablePath: EXECUTABLE } : {})
const page = await browser.newPage({ viewport: { width: 1280, height: 900 }, deviceScaleFactor: SHOT ? 2 : 1 })
const errors = []
page.on('pageerror', e => errors.push(String(e)))
const json = (r, body) => r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) })
await page.route('**/api/**', r => json(r, {}))
await page.route('**/api/auth/me', r => json(r, { id: 'u1', username: 'admin', role: 'club_admin', club_slug: 'our-club', organisation_id: 'o1', capabilities: ['*'], entitlements: { modules: [], status: 'active' } }))
await page.route('**/api/admin/opposition', r => json(r, ROWS))
await page.route('**/api/admin/opposition-merges', r => json(r, HISTORY))
await page.route('**/api/admin/merge-opposition', r => { wire.merge = JSON.parse(r.request().postData() || '{}'); return json(r, { status: 'merged', name: wire.merge.name, kept: CURTIN, merged: [], followed: 0 }) })
await page.route('**/api/admin/undo-opposition-merge', r => { wire.undo = JSON.parse(r.request().postData() || '{}'); return json(r, { status: 'undone', undone: 2, whole_merge: true }) })
await page.route('**/api/admin/venues', r => json(r, [{ key: 'wanneroo oval', spelling: 'Wanneroo Oval', games: 4, name: 'Wanneroo Oval', merge_id: null }]))
await page.route('**/api/admin/venue-merges', r => json(r, []))
await page.route('**/api/admin/venues/games**', r => json(r, { games: [], no_venue_on_card: 0, typed: 0 }))

// Guarded so a control run against the previous build reports, not crashes.
const tryClick = async (loc) => { if (await loc.count()) await loc.first().click({ timeout: 3000 }).catch(() => {}) }
const row = key => page.locator(`[data-testid="opp-row"][data-key="${key}"]`)
const text = async loc => (await loc.count()) ? loc.first().innerText() : ''

await page.goto(`${BASE}/admin/venues`)
await page.waitForTimeout(1500)
const menu = page.getByRole('link', { name: /^Opposition/ })
ck('the menu lists Opposition', await menu.count() > 0)
await tryClick(menu)
await page.locator('[data-testid="opp-row"]').first().waitFor({ timeout: 8000 }).catch(() => {})
ck('the menu entry opens the Opposition page', /\/admin\/opposition$/.test(new URL(page.url()).pathname) && await page.locator('[data-testid="opp-row"]').count() === 6, page.url())
ck('a merged name shows what it reads as', /SMCC/.test(await text(row('SMCC One Day 3s'))) && /MERGED/.test(await text(row('SMCC One Day 3s'))))
ck('the club the others merged into reads as Kept', /KEPT/.test(await text(row('SMCC'))))
ck('an unmerged name reads "As named"', /As named/.test(await text(row('Whitfords 5th XI - OD3'))))

const sugg = page.locator('[data-testid="opp-suggestion"]')
ck('Curtin\'s two names are suggested as one club', await sugg.count() === 1 && /Curtin Victoria Park, Curtin Victoria Park CC 5th XI \(OD3 Red\)/.test(await text(sugg)), await text(page.getByTestId('opp-suggestions')))
ck('names already merged into one club are not suggested again', !/SMCC/.test(await text(page.getByTestId('opp-suggestions'))))
if (SHOT) await page.screenshot({ path: `${SHOT}/admin_opposition.png` })

await tryClick(sugg.getByRole('button', { name: 'Tick these' }))
await page.waitForTimeout(200)
ck('"Tick these" ticks both names', /Merge 2 names as/.test(await text(page.getByTestId('opp-merge-bar'))))
ck('the name defaults to the club with a club id', await page.getByTestId('opp-merge-name').inputValue().catch(() => '') === 'Curtin Victoria Park')
ck('the bar says which club is kept and why', /Kept as Curtin Victoria Park, the one Cricket Australia knows as a club/.test(await text(page.getByTestId('opp-kept-note'))))
if (SHOT) await page.screenshot({ path: `${SHOT}/admin_opposition_merge.png` })
await tryClick(page.getByTestId('opp-merge-go'))
await page.waitForTimeout(400)
ck('Merge sends both keys and the name', JSON.stringify(wire.merge) === JSON.stringify({ keys: [CURTIN, 'Curtin Victoria Park CC 5th XI (OD3 Red)'], name: 'Curtin Victoria Park' }), JSON.stringify(wire.merge))

await tryClick(row('Whitfords 5th XI - OD3').locator('input[type=checkbox]'))
ck('one ticked row offers Rename', /Rename Whitfords 5th XI - OD3 as/.test(await text(page.getByTestId('opp-merge-bar'))))
await page.getByTestId('opp-merge-name').fill('Whitfords').catch(() => {})
await tryClick(page.getByTestId('opp-merge-go'))
await page.waitForTimeout(400)
ck('Rename sends the one key and the typed name', JSON.stringify(wire.merge) === JSON.stringify({ keys: ['Whitfords 5th XI - OD3'], name: 'Whitfords' }), JSON.stringify(wire.merge))

await tryClick(row('SMCC').getByRole('button', { name: 'Undo' }))
await page.waitForTimeout(400)
ck('Undo sends the row\'s key', wire.undo?.key === 'SMCC', JSON.stringify(wire.undo))
ck('history lists the merge', /SMCC One Day 3s → SMCC/.test(await text(page.getByTestId('opp-history'))))

await page.getByTestId('opp-search').locator('input').fill('frem').catch(async () => page.getByTestId('opp-search').fill('frem').catch(() => {}))
await page.waitForTimeout(200)
ck('search narrows the list', await page.locator('[data-testid="opp-row"]').count() === 1)

await page.setViewportSize({ width: 390, height: 900 })
await page.waitForTimeout(400)
let overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
ck('no horizontal overflow at 390px (Opposition)', overflow <= 0, String(overflow))
if (SHOT) await page.screenshot({ path: `${SHOT}/admin_opposition_390.png` })
await page.setViewportSize({ width: 1280, height: 900 })

ck('the Opposition page has no venue tabs', await page.getByRole('button', { name: 'Games with no ground' }).count() === 0)
await tryClick(page.getByRole('link', { name: /^Venues/ }))
await page.waitForTimeout(800)
ck('the Venues menu entry opens Games with no ground', /\/admin\/venues$/.test(new URL(page.url()).pathname) && /Every game on the site has a ground/.test(await page.locator('main').innerText().catch(() => '')), page.url())
ck('no page errors', errors.length === 0, errors.join(' | '))

console.log(`\n${pass} passed, ${fail} failed`)
await browser.close()
process.exit(fail ? 1 : 0)
