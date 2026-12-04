// Drives the real StatLab screen in Chromium with the API stubbed at the network layer (the schema
// is the SHIPPED one, fixtures/statlab_schema.json) for venue records (v9.170.5).
//
//   npx vite preview --port 5199 &      (after `npx vite build`)
//   node frontend/verification/verify_statlab_venue_browser.mjs [baseUrl]
//
// Asks: a "Record by venue" report under Match that leads with the ground, counts VENUES and
// keeps "Venue not recorded"; a Venue filter that lists the club's grounds (picker-values
// kind=venue) and sends `venue` on the wire for the derived report and for a table; a chip that
// names it; a player picker on the venue report; a VENUE column on the match list; no overflow
// at 390px.
import { existsSync, readFileSync } from 'node:fs'
import { chromium } from 'playwright'

const BASE = process.argv[2] || 'http://127.0.0.1:5199'
const EXECUTABLE = process.env.PW_CHROMIUM || '/opt/pw-browsers/chromium'
const SCHEMA = JSON.parse(readFileSync(new URL('./fixtures/statlab_schema.json', import.meta.url)))
const SHOT = process.env.SHOT_DIR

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
const PLAYERS = [{ id: 'p-1', name: 'Batter, Ben', display_name: 'Batter, Ben' }]
const VENUES = ['Wanneroo Oval', 'Ray Marshall Park Oval 1', 'Ray Marshall Park Oval 2']
const VENUE_ROWS = [
  { venue: 'Wanneroo Oval', matches: 4, wins: 2, losses: 1, draws: 0, unknown: 1, win_pct: '66.7', first_game: '2025-10-04', last_game: '2025-10-25', venue_unknown: false },
  { venue: 'Ray Marshall Park Oval 1', matches: 1, wins: 1, losses: 0, draws: 0, unknown: 0, win_pct: '100.0', first_game: '2025-11-01', last_game: '2025-11-01', venue_unknown: false },
  { venue: 'Venue not recorded', matches: 1, wins: 1, losses: 0, draws: 0, unknown: 0, win_pct: '100.0', first_game: '2025-11-15', last_game: '2025-11-15', venue_unknown: true },
]
const MATCH_ROWS = [
  { game_id: 'g-1', played_at: '2025-11-01', grade_name: '1st Grade', season_name: 'Summer 2025/26', opposition: 'Rivals 1st XI', venue: 'Ray Marshall Park Oval 1', result: 'won', team_runs: 250, team_wickets: 6, opp_runs: 180, opp_wickets: 10, margin_runs: 70, match_runs: 430 },
]
const CAREER_ROWS = [
  { player_id: 'p-1', player_name: 'Batter, Ben', matches: 2, batting_innings: 2, runs: 150, batting_average: '75.00' },
]

const browser = await chromium.launch(existsSync(EXECUTABLE) ? { executablePath: EXECUTABLE } : {})
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 }, deviceScaleFactor: SHOT ? 2 : 1 })
const errors = []
page.on('pageerror', e => errors.push(String(e)))
const calls = []
await page.route('**/api/**', async (route) => {
  const url = new URL(route.request().url())
  const p = url.pathname.replace(/^\/api/, '')
  const params = Object.fromEntries([...url.searchParams.entries()])
  const json = (body) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) })
  if (/^\/auth\/me/.test(p)) return route.fulfill({ status: 401, body: '{}' })
  if (/^\/clubs\/our-club$/.test(p)) return json(CLUB)
  if (/^\/statlab\/schema/.test(p)) return json(SCHEMA)
  if (/^\/statlab\/reports/.test(p)) return json([])
  if (/^\/statlab\/picker-values/.test(p)) {
    calls.push({ ...params, _t: 'picker' })
    const q = (params.search || '').toLowerCase()
    return json(params.kind === 'venue' ? VENUES.filter(v => v.toLowerCase().includes(q)).map(value => ({ value })) : [])
  }
  if (/^\/statlab\/derived\//.test(p)) {
    const name = p.split('/').pop()
    calls.push({ ...params, _t: 'derived', name })
    return json({ rows: name === 'record_by_venue' ? VENUE_ROWS : [], page: 1, has_more: false })
  }
  if (/^\/statlab\/query/.test(p)) {
    calls.push({ ...params, _t: 'query' })
    return json({ rows: params.target === 'match_list' ? MATCH_ROWS : CAREER_ROWS, page: 1, has_more: false })
  }
  if (/^\/players$/.test(p)) return json(PLAYERS)
  if (/\/seasons$/.test(p)) return json([{ id: 's-1', name: 'Summer 2025/26', year: 2025 }])
  if (/grade-categories/.test(p)) return json({ available: ['senior'], default: ['senior'], available_formats: [] })
  if (/families/.test(p)) return json([])
  if (/grades/.test(p)) return json([])
  return json({})
})

const main = () => page.locator('main').innerText()
const lastOf = (kind) => [...calls].reverse().find(c => c._t === kind) || {}

await page.goto(`${BASE}/our-club/statlab`)
const group = page.getByText('MATCH', { exact: true }).first()
await group.waitFor({ timeout: 20000 })
await group.click()
const item = page.getByText('Record by venue', { exact: true }).first()
ck('the Match group lists "Record by venue"', await item.count() === 1)

// Clicks are guarded so a control run against the previous build reports, not crashes.
const tryClick = async (loc) => { if (await loc.count()) await loc.first().click({ timeout: 3000 }).catch(() => {}) }

// ── the report ──────────────────────────────────────────────────────────
await tryClick(item)
await page.getByText('Wanneroo Oval', { exact: true }).first().waitFor({ timeout: 10000 }).catch(() => {})
ck('runs record_by_venue straight away', lastOf('derived').name === 'record_by_venue', JSON.stringify(lastOf('derived')))
let t = await main()
if (process.env.DUMP) console.log(t)
ck('the table leads with a VENUE column', /\bVENUE\b/.test(t))
ck('no PLAYER column on a venue report', !/\bPLAYER\b/.test(t.split('VENUE')[1] || ''))
const head = (await page.locator('thead').count()) ? await page.locator('thead').first().innerText() : ''
ck('the venue is not repeated as a figure column', (head.match(/\bVENUE\b/g) || []).length === 1, head)
ck('the count says venues', /3 VENUES/.test(t), t.slice(0, 160))
ck('W, L, D, Unknown and Win % are shown', /66\.70/.test(t) && /\bW\b/.test(t) && /\bL\b/.test(t) && /\?/.test(t))
ck('"Venue not recorded" is listed', /Venue not recorded/.test(t))
if (SHOT) await page.screenshot({ path: `${SHOT}/record_by_venue.png` })

// ── the Venue filter ────────────────────────────────────────────────────
await tryClick(page.getByText('+ BUILD CUSTOM QUERY', { exact: true }))
await page.waitForTimeout(300)
const venueBox = page.getByTestId('statlab-venue-filter')
ck('a Venue filter is offered', await venueBox.count() === 1)
ck('a player picker is offered on the venue report', await page.getByTestId('statlab-player-picker').count() === 1)
ck('...and says it narrows to the games they played', /Only the matches this player played in/.test(await main()))
ck('no player attribute filters on a venue report', !/PLAYER ATTRIBUTES/.test(await main()))
if (await venueBox.count()) await venueBox.getByRole('textbox').fill('ray')
await page.waitForTimeout(600)
const picker = lastOf('picker')
ck('typing asks for the club\'s grounds (kind=venue, search=ray)', picker.kind === 'venue' && picker.search === 'ray', JSON.stringify(picker))
const opt = page.getByRole('button', { name: 'Ray Marshall Park Oval 1' })
ck('the picker lists matching grounds', await opt.count() === 1 && await page.getByRole('button', { name: 'Wanneroo Oval' }).count() === 0)
await tryClick(opt)
await tryClick(page.getByRole('button', { name: /Run query/ }))
await page.waitForTimeout(500)
ck('the venue goes on the wire for the report', lastOf('derived').name === 'record_by_venue' && lastOf('derived').venue === 'Ray Marshall Park Oval 1', JSON.stringify(lastOf('derived')))
ck('a chip names the venue', /At: Ray Marshall Park Oval 1/.test(await main()))
if (SHOT) await page.screenshot({ path: `${SHOT}/venue_filter.png` })

// ── a table: player career at the venue ─────────────────────────────────
const careerTab = page.locator('[data-target="player_career"]').first()
if (await careerTab.count()) await careerTab.click()
await page.waitForTimeout(300)
const vb = page.getByTestId('statlab-venue-filter').getByRole('textbox')
if (await vb.count()) { await vb.fill('Ray Marshall'); await page.keyboard.press('Escape') }
await tryClick(page.getByRole('button', { name: /Run query/ }))
await page.waitForTimeout(600)
const q = lastOf('query')
ck('a table sends venue on the wire too', q.venue === 'Ray Marshall', JSON.stringify(q))
ck('...on the table picked, not the derived report', q.target === 'player_career', JSON.stringify(q))

// ── the match list shows each game's ground ─────────────────────────────
await tryClick(page.getByText('Highest match totals', { exact: true }))
await page.waitForTimeout(600)
ck('the match list is run', lastOf('query').target === 'match_list', JSON.stringify(lastOf('query')))
t = await main()
ck('the match list has a VENUE column with the ground', /\bVENUE\b/.test(t) && /Ray Marshall Park Oval 1/.test(t))

// ── layout ──────────────────────────────────────────────────────────────
await tryClick(page.getByText('Record by venue', { exact: true }))
await page.waitForTimeout(400)
await page.setViewportSize({ width: 390, height: 900 })
await page.waitForTimeout(400)
const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
ck('no horizontal overflow at 390px', overflow <= 0, String(overflow))
if (SHOT) await page.screenshot({ path: `${SHOT}/mobile.png` })
ck('no page errors', errors.length === 0, errors.join(' | '))

console.log(`\n${pass} passed, ${fail} failed`)
await browser.close()
process.exit(fail ? 1 : 0)
