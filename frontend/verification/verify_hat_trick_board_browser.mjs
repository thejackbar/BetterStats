// Drives the real StatLab hat-trick board and the /games/:id scorecard in Chromium with the API stubbed at the
// network layer (the StatLab schema is the SHIPPED one, fixtures/statlab_schema.json).
//
//   npx vite --port 5199 &
//   node frontend/verification/verify_hat_trick_board_browser.mjs [baseUrl]
//
// Reported by a club after the hat-trick tick shipped:
//   * StatLab > Bowling > Hat tricks showed each season as a long id. It reads the season's name, and each
//     hat-trick linked to a match opens that match's scorecard.
//   * A third tick "would not record": the match was against another club on BetterCricket that synced it
//     first, so the admin's scorecard was read from that club's side. A signed-in member whose link names no
//     club now asks for the card from their own club's side (?org=<their club>); a link's ?org still wins,
//     and the public sends none.
import { existsSync, readFileSync } from 'node:fs'
import { chromium } from 'playwright'

const BASE = process.argv[2] || 'http://127.0.0.1:5199'
const EXECUTABLE = process.env.PW_CHROMIUM || '/opt/pw-browsers/chromium-1194/chrome-linux/chrome'
const SCHEMA = JSON.parse(readFileSync(new URL('./fixtures/statlab_schema.json', import.meta.url)))
const SHOTS = process.env.SHOTS || '/tmp'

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
const G1 = 'aaaaaaaa-0000-0000-0000-000000000001'
const G2 = 'aaaaaaaa-0000-0000-0000-000000000002'
const ROWS = [
  { player_id: 'p-1', player_name: 'Campbell, Lee', hat_tricks: 2, seasons: '2012/13, 2013/14',
    matches: '3 Nov 2012, 11 Jan 2014',
    match_links: [{ game_id: G1, label: '3 Nov 2012' }, { game_id: G2, label: '11 Jan 2014' }] },
  // Typed in Awards with no match: no link, the cell says so plainly.
  { player_id: 'p-2', player_name: 'Scott, Matthew', hat_tricks: 1, seasons: '2009/10', matches: null, match_links: [] },
]
const SCORECARD = (id) => ({
  id, home_team: 'Leeming Spartan', away_team: 'Our Club', home_away_known: true, innings_order_known: true,
  played_at: '2014-01-11', result: 'WIN', winning_team: 'Our Club', organisation_id: null, is_manual: false,
  grade: { id: 'g1', name: "One Day 'D'", raw_name: "One Day 'D'" }, season: { id: 's1', name: '2013/14' },
  innings_totals: { 1: { runs: 139, wickets: 10, extras: 0 }, 2: { runs: 160, wickets: 8, extras: 0 } },
  batting: [{ player_id: 'p-9', player_name: 'Ann Able', runs: 40, balls: 50, fours: 0, sixes: 0, batting_position: 1,
    dismissal_type: 'Bowled', not_out: false, did_not_bat: false, innings_number: 1 }],
  bowling: [], opp_batting: [], opp_bowling: [], fielding: [], fall_of_wickets: [], partnerships: [],
  hat_trick_player_ids: [],
})

const browser = await chromium.launch(existsSync(EXECUTABLE) ? { executablePath: EXECUTABLE } : {})

async function context({ admin = false, width = 1440 } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height: 1000 } })
  const page = await ctx.newPage()
  const seen = { scorecards: [], derived: [], errors: [] }
  page.on('pageerror', e => seen.errors.push(String(e)))
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url())
    const p = url.pathname.replace(/^\/api/, '')
    const json = (body) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) })
    if (/^\/auth\/me/.test(p)) {
      return admin
        ? json({ id: 'u1', username: 'scorer', display_name: 'Scorer', role: 'club_admin', club_slug: 'our-club',
                 club_id: 'org-1', entitlements: { modules: [], status: 'active' } })
        : route.fulfill({ status: 401, body: '{}' })
    }
    if (/^\/clubs\/our-club$/.test(p)) return json(CLUB)
    if (/^\/statlab\/schema/.test(p)) return json(SCHEMA)
    if (/^\/statlab\/reports/.test(p)) return json([])
    if (/^\/statlab\/derived\//.test(p)) {
      seen.derived.push(p.split('/').pop())
      return json({ rows: ROWS, page: 1, has_more: false })
    }
    const sc = p.match(/^\/games\/([^/]+)\/scorecard$/)
    if (sc) {
      seen.scorecards.push({ id: sc[1], org: url.searchParams.get('org') })
      return json(SCORECARD(sc[1]))
    }
    if (/\/seasons$/.test(p)) return json([{ id: 's-1', name: '2013/14', year: 2013 }])
    if (/grade-categories/.test(p)) return json({ available: ['senior'], default: ['senior'], available_formats: [] })
    if (/^\/players$|families|grades/.test(p)) return json([])
    return json({})
  })
  return { ctx, page, seen }
}

// ── StatLab: the board ──────────────────────────────────────────────────────
{
  const { ctx, page, seen } = await context()
  await page.goto(`${BASE}/our-club/statlab`)
  const group = page.getByText('BOWLING', { exact: true }).first()
  await group.waitFor({ timeout: 20000 })
  await group.click()
  await page.getByText('Hat tricks', { exact: true }).first().click()
  await page.locator('table', { hasText: 'Campbell, Lee' }).first().waitFor({ timeout: 10000 })
  ck('the board runs the hat-trick report', seen.derived.includes('hat_tricks'), JSON.stringify(seen.derived))
  const table = await page.locator('table').first().innerText()
  ck('the header has a MATCHES column', table.includes('MATCHES'))
  ck('seasons read as names', table.includes('2012/13, 2013/14') && table.includes('2009/10'))
  ck('no id shows where a season should be', !/[0-9a-f]{8}-[0-9a-f]{4}-/.test(table), table.slice(0, 300))
  const links = page.getByTestId('statlab-match-link')
  ck('one link per linked hat-trick', await links.count() === 2)
  const second = await links.count() > 1
  ck('each link reads as the match date', second && (await links.nth(1).innerText()).trim() === '11 Jan 2014')
  ck('each link points at its scorecard', second && await links.nth(1).getAttribute('href') === `/games/${G2}`)
  const scottRow = await page.locator('tr', { hasText: 'Scott, Matthew' }).innerText()
  ck('a typed hat-trick with no match shows a dash, not a link', scottRow.includes('—'), scottRow)
  await page.locator('table').first().screenshot({ path: `${SHOTS}/hat_trick_board.png` })
  if (await links.count() > 1) {
    await links.nth(1).click()
    await page.waitForURL(`**/games/${G2}`, { timeout: 10000 }).catch(() => {})
  }
  ck('clicking a link opens that scorecard', page.url().endsWith(`/games/${G2}`), page.url())
  ck('no script errors', seen.errors.length === 0, seen.errors.join(' | '))
  await ctx.close()
}

// ── StatLab at 390px ────────────────────────────────────────────────────────
{
  const { ctx, page } = await context({ width: 390 })
  await page.goto(`${BASE}/our-club/statlab`)
  const group = page.getByText('BOWLING', { exact: true }).first()
  await group.waitFor({ timeout: 20000 })
  await group.click()
  await page.getByText('Hat tricks', { exact: true }).first().click()
  await page.locator('table', { hasText: 'Campbell, Lee' }).first().waitFor({ timeout: 10000 })
  const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
  ck('390px: the page does not scroll sideways (the table scrolls inside its box)', over <= 0, `overflow ${over}px`)
  await ctx.close()
}

// ── The scorecard: whose side it is read from ───────────────────────────────
{
  const { ctx, page, seen } = await context({ admin: true })
  await page.goto(`${BASE}/games/${G2}`, { waitUntil: 'domcontentloaded' })
  await page.waitForSelector('text=BATTING TOTAL', { timeout: 20000 })
  await page.waitForTimeout(500)
  const lastReq = seen.scorecards[seen.scorecards.length - 1] || {}
  ck('a signed-in admin with no club in the link asks for their own club\'s side',
    lastReq.org === 'org-1', JSON.stringify(seen.scorecards))
  ck('no script errors', seen.errors.length === 0, seen.errors.join(' | '))
  await ctx.close()
}
{
  const { ctx, page, seen } = await context({ admin: true })
  await page.goto(`${BASE}/games/${G2}?org=leeming`, { waitUntil: 'domcontentloaded' })
  await page.waitForSelector('text=BATTING TOTAL', { timeout: 20000 })
  await page.waitForTimeout(500)
  ck('a club named in the link still wins', seen.scorecards.length > 0 && seen.scorecards.every(r => r.org === 'leeming'),
    JSON.stringify(seen.scorecards))
  await ctx.close()
}
{
  const { ctx, page, seen } = await context()
  await page.goto(`${BASE}/games/${G2}`, { waitUntil: 'domcontentloaded' })
  await page.waitForSelector('text=BATTING TOTAL', { timeout: 20000 })
  await page.waitForTimeout(500)
  ck('the public sends no club', seen.scorecards.length > 0 && seen.scorecards.every(r => r.org === null),
    JSON.stringify(seen.scorecards))
  await ctx.close()
}

await browser.close()
console.log(`\n${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
