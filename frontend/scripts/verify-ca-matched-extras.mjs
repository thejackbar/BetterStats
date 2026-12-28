/**
 * Games to check after the per-grade change, and the did-not-play dialog's catch note, in a real browser.
 *
 * The API is stubbed at the network layer; the real AdminManualEntries screen renders. Checks: a row the
 * per-grade test found shows the grade's totals (ours against CA's), a season-only row keeps its season
 * line, the dialog for a fielding-only row opens on Substitute fielder and says the catch stays, and
 * picking 12th man says the catch comes off. Also the 390px width for overflow.
 *
 * Run against a served build:  node scripts/verify-ca-matched-extras.mjs [baseUrl] [shotDir]
 */
import { chromium } from 'playwright'

const BASE = process.argv[2] || 'http://localhost:4173'
const SHOTS = process.argv[3] || null
const pass = [], fail = []
const check = (label, got, want) => {
  const ok = JSON.stringify(got) === JSON.stringify(want)
  ;(ok ? pass : fail).push(label)
  console.log(`${ok ? 'ok  ' : 'FAIL'} ${label}: ${JSON.stringify(got)}${ok ? '' : ` (wanted ${JSON.stringify(want)})`}`)
}
const json = (route, body) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) })

const REASONS = [
  { key: 'twelfth_man', label: '12th man' }, { key: 'thirteenth_man', label: '13th man' },
  { key: 'late_withdrawal', label: 'Late withdrawal' }, { key: 'sub_fielder', label: 'Substitute fielder' },
  { key: 'other', label: 'Did not play' },
]
const ROWS = [
  { game_id: 'g1', player_id: 'p1', player_name: 'Fletcher, Tristram', status: 'fielded', can_mark: true,
    home_team: 'Applecross', away_team: 'North Perth', played_at: '2013-01-19', grade_name: '3rd Grade',
    season_name: 'Summer 2012/13', our_grade_total: 2, ca_grade_total: 1, gap_grade_name: '3rd Grade' },
  { game_id: 'g2', player_id: 'p2', player_name: 'Marsh, Roy', status: 'named', can_mark: true,
    home_team: 'East Fremantle', away_team: 'Piara Waters', played_at: '2015-03-07', grade_name: '5th Grade',
    season_name: 'Summer 2014/15', our_season_total: 19, ca_season_total: 18 },
]

const browser = await chromium.launch(process.env.PW_CHROMIUM ? { executablePath: process.env.PW_CHROMIUM } : {})
const errors = []
const seen = []

async function open(width) {
  const page = await browser.newPage({ viewport: { width, height: 1000 } })
  page.on('pageerror', e => errors.push(String(e)))
  await page.route('**/api/**', async route => {
    const url = route.request().url()
    seen.push(`${route.request().method()} ${new URL(url).pathname}`)
    if (url.includes('/auth/me')) return json(route, {
      id: 'u1', username: 'admin', role: 'club_admin', club_slug: 'applecross',
      entitlements: { modules: ['select', 'socials', 'admin', 'iq'], status: 'active' },
      capabilities: ['*'], organisation: { id: 'o1', name: 'Applecross', slug: 'applecross' },
    })
    if (url.includes('/game-exclusions/suggestions')) return json(route, { items: ROWS, truncated: false, reasons: REASONS })
    if (url.includes('/game-exclusions/sheets')) return json(route, { items: [], truncated: false })
    if (url.includes('/not-played/adjustments') || url.includes('/adjustments')) return json(route, { adjustments: [] })
    if (url.includes('/players')) return json(route, [])
    if (url.includes('/seasons') || url.includes('/grades')) return json(route, [])
    return json(route, {})
  })
  await page.addInitScript(() => { localStorage.setItem('bs_token', 't'); localStorage.setItem('token', 't') })
  await page.goto(`${BASE}/admin/manual-entries#check`)
  await page.waitForSelector('[data-testid="games-to-check"] [data-testid="game-row"]', { timeout: 20000 })
  return page
}

const page = await open(1400)
const rows = page.locator('[data-testid="games-to-check"] [data-testid="game-row"]')
check('both rows are listed', await rows.count(), 2)
const totals = page.locator('[data-testid="grade-totals"]')
check('one row carries the grade totals', await totals.count(), 1)
check('the grade line reads ours against CA for that grade',
  (await totals.first().innerText()).replace(/\s+/g, ' ').trim(),
  '3rd Grade, Summer 2012/13: we count 2, Cricket Australia counts 1.')
check('the season-only row keeps its season line',
  (await page.getByText('Summer 2014/15: we count 19, Cricket Australia counts 18.').count()) > 0, true)
check('the list explains the app marks the settled ones itself',
  (await page.getByText(/the app marks the game itself after a sync/).count()) > 0, true)
check('the request on the wire', seen.filter(s => s.includes('suggestions')).slice(0, 1), ['GET /api/club-admin/game-exclusions/suggestions'])
if (SHOTS) await page.screenshot({ path: `${SHOTS}/games-to-check-1400.png`, fullPage: false })

// The fielding-only row: open its dialog.
await rows.first().locator('[data-testid="mark-not-played"]').click()
await page.waitForSelector('[data-testid="not-played-dialog"]')
const note = page.locator('[data-testid="sub-fielder-note"]')
check('the dialog opens on Substitute fielder for a fielding-only row',
  await page.locator('input[name="reason"]:checked').getAttribute('value'), 'sub_fielder')
check('and says the catch stays', /stays on their fielding figures/.test(await note.innerText()), true)
await page.getByLabel('12th man').check()
check('picking 12th man says the catch comes off', /comes off their fielding figures along with the game/.test(await note.innerText()), true)
await page.getByLabel('Substitute fielder').check()
check('back to Substitute fielder, the catch stays again', /stays on their fielding figures/.test(await note.innerText()), true)
if (SHOTS) await page.screenshot({ path: `${SHOTS}/dialog-1400.png` })

const small = await open(390)
const over = await small.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
check('no sideways overflow at 390px', over <= 0, true)
if (SHOTS) await small.screenshot({ path: `${SHOTS}/games-to-check-390.png`, fullPage: true })

check('no page errors', errors, [])
await browser.close()
console.log(`\n${pass.length} passed, ${fail.length} failed`)
process.exit(fail.length ? 1 : 0)
