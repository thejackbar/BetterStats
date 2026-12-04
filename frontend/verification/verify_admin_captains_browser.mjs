// Drives the REAL admin Captains screen (v9.170.7) in Chromium with the API stubbed at the network layer.
//
//   npx vite build && npx vite preview --port 5199 &
//   node frontend/verification/verify_admin_captains_browser.mjs [baseUrl]
//
// Asks: the menu has a Captains entry; each game with no captain is a row with home and away in
// their own columns and a link to the game; games already picked are hidden by default; the grade,
// home and away filters narrow the rows; Add opens a picker of that game's players with the team
// sheet's captain first and preselected, and Save sends the game and player; "Use <name>" sends the
// suggestion straight away; Clear sends the game id; no overflow at 390px.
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

const ANNA = { id: 'p-anna', name: 'Anna Allrounder' }
const BEN = { id: 'p-ben', name: 'Ben Batter' }
const CARL = { id: 'p-carl', name: 'Carl Keeper' }
const DATA = {
  games: [
    { game_id: 'g-1', source: 'api', played_at: '2019-11-02', home_team: 'Applecross 1st XI', away_team: 'Rivals 1st XI', grade: '1st Grade', season: '2019/20', fill_id: null, captain: null, suggested: { ...BEN, from: 'team_sheet' }, players: [ANNA, BEN, CARL] },
    { game_id: 'g-2', source: 'api', played_at: '2019-11-09', home_team: 'Others 1st XI', away_team: 'Applecross 1st XI', grade: '1st Grade', season: '2019/20', fill_id: null, captain: null, suggested: null, players: [ANNA, BEN] },
    { game_id: 'g-3', source: 'manual', played_at: '2018-12-01', home_team: 'Applecross 2nd XI', away_team: 'Rivals 2nd XI', grade: '2nd Grade', season: '2018/19', fill_id: null, captain: null, suggested: null, players: [CARL] },
    { game_id: 'g-4', source: 'api', played_at: '2018-11-01', home_team: 'Applecross 1st XI', away_team: 'Third 1st XI', grade: '1st Grade', season: '2018/19', fill_id: 9, captain: ANNA, suggested: null, players: [ANNA] },
  ],
  missing: 4, typed: 1, no_players: 2,
}
const wire = { set: [], clear: null }

const browser = await chromium.launch(existsSync(EXECUTABLE) ? { executablePath: EXECUTABLE } : {})
const page = await browser.newPage({ viewport: { width: 1280, height: 900 }, deviceScaleFactor: SHOT ? 2 : 1 })
const errors = []
page.on('pageerror', e => errors.push(String(e)))
const json = (r, body) => r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) })
await page.route('**/api/**', r => json(r, {}))
await page.route('**/api/auth/me', r => json(r, { id: 'u1', username: 'admin', role: 'club_admin', club_slug: 'our-club', organisation_id: 'o1', capabilities: ['*'], entitlements: { modules: [], status: 'active' } }))
await page.route('**/api/admin/captains/games**', r => json(r, DATA))
await page.route('**/api/admin/captains/set', r => {
  const b = JSON.parse(r.request().postData() || '{}'); wire.set.push(b)
  const p = [ANNA, BEN, CARL].find(x => x.id === b.player_id)
  return json(r, { status: 'saved', game_id: b.game_id, captain: p, source: 'api' })
})
await page.route('**/api/admin/captains/clear', r => { wire.clear = JSON.parse(r.request().postData() || '{}'); return json(r, { status: 'cleared' }) })

const tryClick = async (loc) => { if (await loc.count()) await loc.first().click({ timeout: 3000 }).catch(() => {}) }
const row = id => page.locator(`[data-testid="captain-row"][data-game-id="${id}"]`)
const rows = () => page.locator('[data-testid="captain-row"]').count()

await page.goto(`${BASE}/admin/captains`)
await page.locator('[data-testid="captain-row"]').first().waitFor({ timeout: 15000 }).catch(() => {})

ck('the menu lists Captains', await page.getByRole('link', { name: /^Captains/ }).count() > 0)
ck('the counts say how many games have no captain', /4 games have no captain on the scorecard/.test(await page.getByTestId('captain-counts').innerText().catch(() => '')))
ck('games already picked are hidden by default', await rows() === 3)
ck('home and away are separate columns', (await row('g-2').locator('td').nth(2).innerText().catch(() => '')) === 'Others 1st XI' && (await row('g-2').locator('td').nth(3).innerText().catch(() => '')) === 'Applecross 1st XI')
ck('each row links to its game', await row('g-1').getByTestId('captain-game-link').getAttribute('href').catch(() => null) === '/games/g-1')
ck('games with nobody to pick are explained', /2 more games have none of your players/.test(await page.getByTestId('captain-no-players').innerText().catch(() => '')))
if (SHOT) await page.screenshot({ path: `${SHOT}/admin_captains.png` })

await page.getByTestId('captain-grade').selectOption('1st Grade').catch(() => {})
ck('the grade filter narrows the rows', await rows() === 2)
await page.getByTestId('captain-home').selectOption('Applecross 1st XI').catch(() => {})
ck('the home team filter narrows further', await rows() === 1 && await row('g-1').count() === 1)
await page.getByTestId('captain-home').selectOption('').catch(() => {})
await page.getByTestId('captain-away').selectOption('Applecross 1st XI').catch(() => {})
ck('the away team filter narrows the rows', await rows() === 1 && await row('g-2').count() === 1)
await page.getByTestId('captain-away').selectOption('').catch(() => {})
await page.getByTestId('captain-grade').selectOption('').catch(() => {})

await tryClick(row('g-1').getByTestId('captain-add'))
const opts = await row('g-1').getByTestId('captain-pick').locator('option').allInnerTexts().catch(() => [])
ck('Add offers the game\'s players, team sheet captain first', JSON.stringify(opts) === JSON.stringify(['Pick the captain', 'Ben Batter (team sheet)', 'Anna Allrounder', 'Carl Keeper']), JSON.stringify(opts))
ck('...with the team sheet captain preselected', await row('g-1').getByTestId('captain-pick').inputValue().catch(() => '') === 'p-ben')
await row('g-1').getByTestId('captain-pick').selectOption('p-anna').catch(() => {})
if (SHOT) await page.screenshot({ path: `${SHOT}/admin_captains_pick.png` })
await tryClick(row('g-1').getByTestId('captain-save'))
await page.waitForTimeout(400)
ck('Save sends the game and the picked player', JSON.stringify(wire.set[0]) === JSON.stringify({ game_id: 'g-1', player_id: 'p-anna' }), JSON.stringify(wire.set))

await tryClick(row('g-1').getByTestId('captain-use-sheet'))
await page.waitForTimeout(400)
ck('"Use Ben Batter" sends the suggestion straight away', JSON.stringify(wire.set[1]) === JSON.stringify({ game_id: 'g-1', player_id: 'p-ben' }), JSON.stringify(wire.set))

await tryClick(page.getByText('Hide games with a captain picked'))
await page.waitForTimeout(200)
ck('unticking shows picked games with their captain', await rows() === 4 && /Anna Allrounder/.test(await row('g-4').innerText().catch(() => '')) && /TYPED/.test(await row('g-4').innerText().catch(() => '')))
await tryClick(row('g-4').getByTestId('captain-clear'))
await page.waitForTimeout(300)
ck('Clear sends the game id', wire.clear?.game_id === 'g-4', JSON.stringify(wire.clear))

await page.setViewportSize({ width: 390, height: 900 })
await page.waitForTimeout(400)
const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
ck('no horizontal overflow at 390px', overflow <= 0, String(overflow))
if (SHOT) await page.screenshot({ path: `${SHOT}/admin_captains_390.png` })
ck('no page errors', errors.length === 0, errors.join(' | '))

console.log(`\n${pass} passed, ${fail} failed`)
await browser.close()
process.exit(fail ? 1 : 0)
