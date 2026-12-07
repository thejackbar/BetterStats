// The Leaderboard never shows a board for a sort that is no longer picked, and asks only for what changed.
//
// Reported (Applecross, Dec 2026): the page sat on "Most Runs" with the rows in high-score order
// for about ten seconds, then corrected itself. All three boards went out together on every change
// and the last reply to land was drawn, so a slow High Score reply that came back after the Most
// Runs one replaced it. A batting sort also re-asked for bowling and fielding.
//
// Drives the production build in Chromium with the API stubbed at the network layer. The High
// Score reply is held back so it lands AFTER Most Runs, the order that produced the report.
//
//   npx vite build && npx vite preview --port 5199 &
//   node verification/verify_leaderboard_stale_reply_browser.mjs [baseUrl]
//
// Control: build the previous commit's frontend and run the same file; it fails on the stale
// rows, on the extra bowling and fielding requests and on the doubled requests at load, and does
// not crash.
import { existsSync } from 'node:fs'
import { chromium } from 'playwright'

const BASE = process.argv[2] || 'http://127.0.0.1:5199'
const EXECUTABLE = process.env.PW_CHROMIUM || '/opt/pw-browsers/chromium'

let pass = 0, fail = 0
const ck = (name, cond, extra = '') => {
  if (cond) { pass++; console.log(`  ok   ${name}`) } else { fail++; console.log(`  FAIL ${name}${extra ? `  -- ${extra}` : ''}`) }
}

const CLUB = {
  id: 'org-1', name: 'Our Club', slug: 'our-club', short_name: 'OCC',
  is_active: true, primary_color: '#1b8f4d', accent_color: '#1b8f4d',
  theme_config: {}, font_config: {}, logo_url: null, modules: [],
}
const row = (id, name, runs, hs) => ({
  player_id: id, name, games: 20, innings: 20, total_runs: runs, average: 30, strike_rate: 70,
  high_score: hs, fifties: 1, hundreds: 0, total_fours: 0, total_sixes: 0, ducks: 0,
})
// Two boards that cannot be confused: the run scorer leads one, the big single innings the other.
const MOST_RUNS = [row('p-1', 'Runs, Lots', 9261, 120), row('p-2', 'Score, High', 1080, 189)]
const HIGH_SCORE = [row('p-2', 'Score, High', 1080, 189), row('p-1', 'Runs, Lots', 9261, 120)]

const browser = await chromium.launch(existsSync(EXECUTABLE) ? { executablePath: EXECUTABLE } : {})
const ctx = await browser.newContext({ viewport: { width: 1440, height: 1200 } })
const page = await ctx.newPage()
const errors = [], calls = []
page.on('pageerror', e => errors.push(String(e)))

await page.route('**/api/**', async (route) => {
  const url = new URL(route.request().url())
  const p = url.pathname.replace(/^\/api/, '')
  calls.push({ path: p, sort: url.searchParams.get('sort_by') })
  const json = (body) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) })
  if (/^\/auth\/me/.test(p)) return route.fulfill({ status: 401, body: '{}' })
  if (/^\/clubs\/our-club$/.test(p)) return json(CLUB)
  if (/\/seasons$/.test(p)) return json([{ id: 's-2025', name: 'Summer 2025/26', year: 2025 }])
  if (/grade-categories/.test(p)) return json({ available: [], default: [], available_formats: [] })
  if (/^\/leaderboard\/batting/.test(p)) {
    const sort = url.searchParams.get('sort_by')
    if (sort === 'high_score') {
      await new Promise(r => setTimeout(r, 2500))     // the slow reply, landing after Most Runs
      return json(HIGH_SCORE)
    }
    await new Promise(r => setTimeout(r, 300))
    return json(MOST_RUNS)
  }
  if (/^\/leaderboard\//.test(p)) return json([])
  if (/grades/.test(p)) return json([])
  return json({})
})

const firstName = () => page.evaluate(() => {
  const cells = [...document.querySelectorAll('table tbody tr')].map(tr => tr.innerText)
  return cells[0] || ''
})

await page.goto(`${BASE}/our-club/leaderboard`)
await page.getByText('Runs, Lots').first().waitFor({ timeout: 15000 })
const count = (path) => calls.filter(c => c.path === path).length

console.log('\n-- on load, one request per board --')
ck('batting asked once', count('/leaderboard/batting') === 1, String(count('/leaderboard/batting')))
ck('bowling asked once', count('/leaderboard/bowling') === 1, String(count('/leaderboard/bowling')))
ck('fielding asked once', count('/leaderboard/fielding') === 1, String(count('/leaderboard/fielding')))

console.log('\n-- High Score, then Most Runs before the High Score reply is back --')
calls.length = 0
await page.getByRole('button', { name: 'HIGH SCORE', exact: true }).first().click()
await page.waitForTimeout(200)
await page.getByRole('button', { name: 'MOST RUNS', exact: true }).first().click()
await page.waitForTimeout(4000)                         // well past the slow reply
ck('both sorts went to the server', calls.some(c => c.sort === 'high_score') && calls.some(c => c.sort === 'total_runs'),
   JSON.stringify(calls))
const top = await firstName()
ck('Most Runs is showing the Most Runs board after the late High Score reply', top.includes('Runs, Lots'), top)
ck('a batting sort did not re-ask for bowling', count('/leaderboard/bowling') === 0, String(count('/leaderboard/bowling')))
ck('a batting sort did not re-ask for fielding', count('/leaderboard/fielding') === 0, String(count('/leaderboard/fielding')))
ck('no page errors', errors.length === 0, errors.join(' | '))

await page.setViewportSize({ width: 390, height: 900 })
await page.waitForTimeout(300)
const overflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth + 1)
ck('no sideways scroll at 390px', !overflow)

// A club with the Competition filter switched on: "All" sends every competition id, and those are
// known only once the club's filter options come back. Asking before that sent each board, and the
// record book, twice on load, the first time without the ids.
console.log('\n-- Competition filter on: one request per board on load, with the ids --')
const ctx2 = await browser.newContext({ viewport: { width: 1440, height: 1200 } })
const p2 = await ctx2.newPage()
const calls2 = []
await p2.route('**/api/**', async (route) => {
  const url = new URL(route.request().url())
  const p = url.pathname.replace(/^\/api/, '')
  calls2.push({ path: p, competitions: url.searchParams.get('competitions') })
  const json = (body) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) })
  if (/^\/auth\/me/.test(p)) return route.fulfill({ status: 401, body: '{}' })
  if (/^\/clubs\/our-club$/.test(p)) return json(CLUB)
  if (/\/seasons$/.test(p)) return json([{ id: 's-2025', name: 'Summer 2025/26', year: 2025 }])
  if (/grade-categories/.test(p)) {
    await new Promise(r => setTimeout(r, 400))        // the options arrive after the page has mounted
    return json({ available: [], default: [], available_formats: [], show_competition_filters: true,
                  available_competitions: [{ id: 11, name: 'WACA' }, { id: 12, name: 'Sunday' }] })
  }
  if (/^\/leaderboard\/batting/.test(p)) return json(MOST_RUNS)
  if (/^\/leaderboard\//.test(p)) return json([])
  if (/^\/records\/.*\/milestones/.test(p)) return json({})
  if (/^\/records\/[^/]+$/.test(p)) return json({ scope: { active: false, available: [], available_formats: [] }, batting: {}, bowling: {}, partnerships: {}, team: {}, allrounders: {} })
  if (/grades/.test(p)) return json([])
  return json({})
})
await p2.goto(`${BASE}/our-club/leaderboard`)
await p2.getByText('Runs, Lots').first().waitFor({ timeout: 15000 })
await p2.waitForTimeout(1200)
const bat2 = calls2.filter(c => c.path === '/leaderboard/batting')
ck('Leaderboard: batting asked once on load', bat2.length === 1, JSON.stringify(bat2))
ck('  ... with both competition ids', bat2.every(c => c.competitions === '11,12'), JSON.stringify(bat2))
calls2.length = 0
await p2.goto(`${BASE}/our-club/records`)
await p2.waitForTimeout(2500)
const rec2 = calls2.filter(c => /^\/records\/[^/]+$/.test(c.path) && !c.path.endsWith('/grades'))
ck('Records: the record book asked once on load', rec2.length === 1, JSON.stringify(rec2))
ck('  ... with both competition ids', rec2.length > 0 && rec2.every(c => c.competitions === '11,12'), JSON.stringify(rec2))
await ctx2.close()

await browser.close()
console.log(`\n${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
