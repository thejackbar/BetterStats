// Drives the real StatLab screen in Chromium with the API stubbed at the
// network layer. The schema is the SHIPPED one, dumped into
// fixtures/statlab_schema.json by
// `python -c "import json; from app.services import statlab; print(json.dumps(statlab.schema(), default=str))"`.
//
//   npx vite --port 5199 &       (or serve the production build)
//   node frontend/verification/verify_statlab_per_player_browser.mjs [baseUrl]
//
// The ask: each player's first 1st Grade hundred. The innings and spell lists
// sort by Date, and a "Per player" control caps each player's rows. Checks the
// request on the wire, that the control only shows where the backend reads it,
// that a table without it drops the setting, and 390px.
import { existsSync, readFileSync } from 'node:fs'
import { chromium } from 'playwright'

const BASE = process.argv[2] || 'http://127.0.0.1:5199'
const SHOTS = process.env.SHOTS || null
const EXECUTABLE = process.env.PW_CHROMIUM || '/opt/pw-browsers/chromium'
const SCHEMA = JSON.parse(readFileSync(new URL('./fixtures/statlab_schema.json', import.meta.url)))

let pass = 0, fail = 0
const ck = (name, cond, extra = '') => {
  if (cond) { pass++; console.log(`PASS ${name}`) }
  else { fail++; console.log(`FAIL ${name}${extra ? `  ${extra}` : ''}`) }
}

const CLUB = {
  id: 'org-1', name: 'Our Club', slug: 'our-club', short_name: 'OCC',
  is_active: true, primary_color: '#1b8f4d', accent_color: '#1b8f4d',
  theme_config: {}, font_config: {}, logo_url: null, modules: [],
}
const INNINGS = [
  { innings_row_id: 1, player_id: 'p-1', player_name: 'Smith, Jack', played_at: '2019-11-02', runs: 104, balls: 150,
    grade_name: '1st Grade', season_name: 'Summer 2019/20', opposition: 'Rivals CC', innings_number: 1 },
  { innings_row_id: 2, player_id: 'p-2', player_name: 'Jones, Tom', played_at: '2021-01-16', runs: 131, balls: 160,
    grade_name: '1st Grade', season_name: 'Summer 2020/21', opposition: 'Valley CC', innings_number: 1 },
]

const executable = existsSync(EXECUTABLE) ? EXECUTABLE : null
const browser = await chromium.launch(executable ? { executablePath: executable } : {})
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } })
const errors = []
page.on('pageerror', e => errors.push(String(e)))
const calls = []
await page.route('**/api/**', async (route) => {
  const url = new URL(route.request().url())
  const p = url.pathname.replace(/^\/api/, '')
  const json = (body) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) })
  if (/^\/auth\/me/.test(p)) return route.fulfill({ status: 401, body: '{}' })
  if (/^\/clubs\/our-club$/.test(p)) return json(CLUB)
  if (/^\/statlab\/schema/.test(p)) return json(SCHEMA)
  if (/^\/statlab\/reports/.test(p)) return json([])
  if (/^\/statlab\/query/.test(p)) {
    calls.push(Object.fromEntries([...url.searchParams.entries()]))
    return json({ rows: INNINGS, page: 1, has_more: false })
  }
  if (/^\/players$/.test(p)) return json([])
  if (/\/seasons$/.test(p)) return json([{ id: 's-1', name: 'Summer 2025/26', year: 2025 }])
  if (/grade-categories/.test(p)) return json({ available: ['senior'], default: ['senior'], available_formats: [] })
  if (/families/.test(p)) return json([])
  if (/grades/.test(p)) return json([])
  return json({})
})

// Presence-safe reads, so a control run against the old build reports which
// checks fail rather than dying on the first missing element.
const count = (loc) => loc.count()
const lastCall = () => calls[calls.length - 1] || {}
const perPlayer = page.getByLabel('Rows per player')
const sortSelect = page.locator('select').filter({ has: page.locator('option[value="runs"]') }).first()
const optionValues = async (loc) => (await count(loc)) ? loc.locator('option').evaluateAll(os => os.map(o => o.value)) : []
const tab = (key) => page.locator(`[data-target="${key}"]`).first()
const main = async () => page.locator('main').innerText()

await page.goto(`${BASE}/our-club/statlab`)
await page.getByText('PLAYER CAREER', { exact: true }).first().waitFor({ timeout: 20000 })

// ── the quick start answers the question in one click ────────────────────
await tab('innings_list').click()
await page.waitForTimeout(400)
const quick = page.getByRole('button', { name: 'First hundred for each player' })
ck('Innings list offers "First hundred for each player"', (await count(quick)) > 0)
if (await count(quick)) await quick.first().click()
await page.waitForTimeout(500)
let q = lastCall()
ck('it asks for innings sorted by date, oldest first',
  q.target === 'innings_list' && q.sort_by === 'played_at' && q.sort_dir === 'asc', JSON.stringify(q))
ck('it asks for one row per player', q.per_player === '1', JSON.stringify(q))
ck('it asks for runs of 100 or more', /"field":"runs","op":"gte","value":"100"/.test(q.filter_tree || ''), q.filter_tree)
ck('a chip says one per player', /ONE PER PLAYER/i.test(await main()))
const headers = await page.locator('table thead th').allInnerTexts()
ck('the date column is shown once, not repeated as the sort column',
  headers.filter(h => /^date/i.test(h.trim())).length === 1, JSON.stringify(headers))
ck('the setting rides in the URL so the link reopens it', new URL(page.url()).searchParams.get('c_per_player') === '1', page.url())

// ── the controls read it back ────────────────────────────────────────────
// Open the query builder unless a quick start already opened it.
if (!(await count(page.getByText('Sort by', { exact: true })))) {
  const opener = page.getByRole('button', { name: /BUILD CUSTOM QUERY|CUSTOMISE QUERY/ })
  if (await count(opener)) await opener.first().click()
  await page.waitForTimeout(300)
}
ck('Sort by offers Date on the innings list', (await optionValues(sortSelect)).includes('played_at'),
  JSON.stringify(await optionValues(sortSelect)))
ck('Sort by shows Date picked', (await count(sortSelect)) && (await sortSelect.inputValue()) === 'played_at')
ck('the Per player control is shown', (await count(perPlayer)) === 1)
ck('it reads "1 each"', (await count(perPlayer)) && (await perPlayer.inputValue()) === '1')

// ── changing the cap goes on the wire; "All rows" takes it off ───────────
if (await count(perPlayer)) await perPlayer.selectOption('3')
await page.getByRole('button', { name: /Run query/ }).click()
await page.waitForTimeout(400)
ck('picking "3 each" sends per_player=3', lastCall().per_player === '3', JSON.stringify(lastCall()))
if (await count(perPlayer)) await perPlayer.selectOption('')
await page.getByRole('button', { name: /Run query/ }).click()
await page.waitForTimeout(400)
ck('"All rows" sends no per_player at all', !('per_player' in lastCall()), JSON.stringify(lastCall()))
ck('and leaves nothing in the URL', !new URL(page.url()).searchParams.has('c_per_player'), page.url())

// ── only where the backend reads it ──────────────────────────────────────
if (await count(perPlayer)) await perPlayer.selectOption('1')
await tab('player_career').click()
await page.waitForTimeout(500)
q = lastCall()
ck('Player career has no Per player control', (await count(perPlayer)) === 0)
ck('and switching to it drops the cap from the query', q.target === 'player_career' && !('per_player' in q), JSON.stringify(q))
ck('Player career Sort by does not offer Date', !(await optionValues(sortSelect)).includes('played_at'))
await tab('player_season').click()
await page.waitForTimeout(400)
ck('Player season shows the control', (await count(perPlayer)) === 1)
await tab('spell_list').click()
await page.waitForTimeout(400)
ck('Bowling spells shows the control', (await count(perPlayer)) === 1)
ck('Bowling spells can sort by Date', (await optionValues(sortSelect)).includes('played_at'))
await tab('team_innings_list').click()
await page.waitForTimeout(400)
ck('Team innings has no Per player control', (await count(perPlayer)) === 0)

// ── layout ───────────────────────────────────────────────────────────────
await tab('innings_list').click()
await page.waitForTimeout(400)
if (SHOTS) await page.screenshot({ path: `${SHOTS}/statlab_per_player_1440.png`, fullPage: false })
await page.setViewportSize({ width: 390, height: 900 })
await page.waitForTimeout(400)
const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
ck('no horizontal overflow at 390px', overflow <= 0, String(overflow))
if (SHOTS && await count(perPlayer)) {
  await perPlayer.scrollIntoViewIfNeeded()
  await page.screenshot({ path: `${SHOTS}/statlab_per_player_390.png`, fullPage: false })
}
ck('no page errors', errors.length === 0, errors.join(' | '))

await browser.close()
console.log(`\n${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
