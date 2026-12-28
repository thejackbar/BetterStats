// Drives the real /games/:id scorecard and its how-out editor in Chromium with the API stubbed at the
// network layer.
//
//   npx vite preview --port 5199 &     (the production build)
//   node frontend/verification/verify_dismissal_editor_browser.mjs [baseUrl]
//
// Reported by Piara Waters: on older synced cards a batter's how-out is blank though the catches are
// recorded, and they have it in their scorebook. Checks:
//   * the public sees no "Edit how out", and neither does a hand-entered card;
//   * a club editor sees it under the innings, at desktop and at 390px (where the dismissal column is hidden);
//   * the editor lists the blank line first, marked "Blank on the card";
//   * Caught shows fielder and bowler, previews "c †O1 b O3" with the keeper ticked, and Save sends exactly
//     {method, fielder_name, bowler_name, caught_behind} for innings 1, batter 2 (the request on the wire);
//   * Bowled hides the fielder and sends fielder_name null;
//   * closing after a save reloads the scorecard, which shows the typed line marked "(club)";
//   * 390px: no sideways overflow with the editor and a row open.
import { existsSync } from 'node:fs'
import { chromium } from 'playwright'

const BASE = process.argv[2] || 'http://127.0.0.1:5199'
const EXECUTABLE = process.env.PW_CHROMIUM || '/opt/pw-browsers/chromium'
const SHOTS = process.env.SHOTS || '/tmp'

let pass = 0, fail = 0
const ck = (name, cond, extra = '') => {
  if (cond) { pass++; console.log(`PASS ${name}`) }
  else { fail++; console.log(`FAIL ${name}${extra ? `  ${extra}` : ''}`) }
}

const GID = 'dddddddd-0000-0000-0000-000000000001'
const bat = (name, runs, pos, dismissal, extra = {}) => ({ player_id: `p-${pos}`, player_name: name, runs, balls: runs + 3,
  fours: 0, sixes: 0, batting_position: pos, dismissal_type: dismissal, not_out: false, did_not_bat: false,
  innings_number: 1, ...extra })

const scorecard = ({ saved = false, manual = false } = {}) => ({
  id: GID, home_team: 'Piara Waters', away_team: 'Leeming', home_away_known: true, innings_order_known: true,
  played_at: '2012-11-17', result: 'WIN', winning_team: 'Piara Waters', organisation_id: null, is_manual: manual,
  grade: { id: 'g1', name: 'One Day B', raw_name: 'One Day B' }, season: { id: 's1', name: '2012/13' },
  innings_totals: { 1: { runs: 52, wickets: 3, extras: 0 }, 2: { runs: 50, wickets: 10, extras: 2 } },
  batting: [
    bat('Pat Payne', 40, 1, 'c O1 b O2'),
    bat('Harry Hall', 0, 2, saved ? 'c †O1 b O3' : null, saved ? { caught_behind: true, dismissal_corrected: true } : {}),
    bat('Ben Bivens', 12, 3, null),
  ],
  bowling: [], opp_batting: [], opp_bowling: [], fielding: [], fall_of_wickets: [], partnerships: [],
  hat_trick_player_ids: [],
})

const METHODS = [
  { key: 'c', label: 'Caught', fielder: true, bowler: true },
  { key: 'c&b', label: 'Caught and bowled', fielder: false, bowler: true },
  { key: 'b', label: 'Bowled', fielder: false, bowler: true },
  { key: 'lbw', label: 'LBW', fielder: false, bowler: true },
  { key: 'st', label: 'Stumped', fielder: true, bowler: true },
  { key: 'run out', label: 'Run out', fielder: true, bowler: false },
]
const editorBody = (typed = {}) => ({
  game_id: GID, methods: METHODS,
  innings: [{
    innings_number: 1, batting_team: 'Piara Waters', names: ['O1', 'O2', 'O3'],
    batters: [
      { batting_position: 1, name: 'P Payne', player_id: 'p-1', runs: 40, balls: 43, card_text: 'c: O1 b: O2', card_blank: false, typed: null },
      { batting_position: 2, name: 'H Hall', player_id: 'p-2', runs: 0, balls: 3, card_text: null, card_blank: true, typed: typed[2] || null },
      { batting_position: 3, name: 'B Bivens', player_id: 'p-3', runs: 12, balls: 15, card_text: null, card_blank: true, typed: typed[3] || null },
    ],
  }],
})

const browser = await chromium.launch(existsSync(EXECUTABLE) ? { executablePath: EXECUTABLE } : {})

async function open({ admin = true, manual = false, width = 1280 } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height: 1400 } })
  const page = await ctx.newPage()
  const st = { typed: {} }
  const seen = { scorecards: 0, puts: [], errors: [] }
  page.on('pageerror', (e) => seen.errors.push(String(e)))
  await page.route('**/api/**', async (route) => {
    const req = route.request()
    const path = new URL(req.url()).pathname.replace(/^\/api/, '')
    const json = (b, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(b) })
    if (/^\/auth\/me/.test(path)) {
      return admin
        ? json({ id: 'u1', username: 'scorer', display_name: 'Scorer', role: 'club_admin', club_slug: 'piara', club_id: 'org1', entitlements: { modules: ['admin'], status: 'active' } })
        : route.fulfill({ status: 401, body: '{}' })
    }
    if (/\/games\/[^/]+\/dismissals$/.test(path)) return json(editorBody(st.typed))
    const m = path.match(/\/games\/[^/]+\/dismissals\/(\d+)\/(\d+)$/)
    if (m && req.method() === 'PUT') {
      const body = JSON.parse(req.postData() || '{}')
      seen.puts.push({ path, body })
      const line = body.method === 'c' ? 'c †O1 b O3' : 'b O2'
      st.typed[Number(m[2])] = { ...body, line }
      return json({ summary: `Innings 1: now reads "${line}" (the card had nothing).`, ...editorBody(st.typed) })
    }
    if (/\/games\/[^/]+\/scorecard/.test(path)) {
      seen.scorecards++
      return json(scorecard({ saved: !!st.typed[2], manual }))
    }
    return json({})
  })
  await page.goto(`${BASE}/games/${GID}`, { waitUntil: 'domcontentloaded' })
  await page.waitForSelector('text=BATTING TOTAL', { timeout: 20000 })
  return { ctx, page, seen, st }
}

const count = (loc) => loc.count()

// ── who sees it ──────────────────────────────────────────────────────────────
{
  const { ctx, page, seen } = await open({ admin: false })
  ck('public: no Edit how out', await count(page.getByTestId('edit-dismissals')) === 0)
  ck('public: no script errors', seen.errors.length === 0, seen.errors.join(' | '))
  await ctx.close()
}
{
  const { ctx, page } = await open({ manual: true })
  ck('a hand-entered card offers no Edit how out', await count(page.getByTestId('edit-dismissals')) === 0)
  await ctx.close()
}

// ── the editor ───────────────────────────────────────────────────────────────
{
  const { ctx, page, seen } = await open()
  const offered = await count(page.getByTestId('edit-dismissals')) === 1
  ck('an editor sees one Edit how out', offered)
  if (offered) await editorFlow(page, seen)
  await ctx.close()
}

async function editorFlow(page, seen) {
  await page.getByTestId('edit-dismissals').click()
  await page.waitForSelector('[data-testid="dismissals-innings-1"]')
  const rows = page.getByTestId('dismissals-innings-1').locator('li')
  const first = await rows.first().innerText()
  ck('a blank line is listed first, marked blank', first.includes('H Hall') && first.includes('Blank on the card'), first)
  ck('the summary counts the blanks', (await page.getByTestId('dismissals-innings-1').innerText()).includes('2 of 3 dismissals have no how-out'))
  ck('the card\'s own line is shown for Payne', (await page.getByTestId('dismissal-row-1-1').innerText()).includes('c: O1 b: O2'))

  const hall = page.getByTestId('dismissal-row-1-2')
  await hall.getByTestId('dismissal-edit').click()
  ck('Save is off until a method is picked', await hall.getByRole('button', { name: 'SAVE' }).isDisabled())
  await hall.getByLabel('How out').selectOption('c')
  ck('Caught asks for a fielder and a bowler', await count(hall.getByLabel('Fielder')) === 1 && await count(hall.getByLabel('Bowler')) === 1)
  await hall.getByLabel('Fielder').fill('O1')
  await hall.getByLabel('Bowler').fill('O3')
  await hall.getByText('Caught by the keeper').click()
  ck('the preview reads "c †O1 b O3"', (await hall.innerText()).includes('Will read c †O1 b O3'), await hall.innerText())
  await page.screenshot({ path: `${SHOTS}/dismissal_editor_desktop.png` })
  await hall.getByRole('button', { name: 'SAVE' }).click()
  await page.waitForSelector('[data-testid="dismissal-note"]')
  ck('exactly one PUT, to innings 1 batter 2', seen.puts.length === 1 && seen.puts[0].path === `/games/${GID}/dismissals/1/2`,
    JSON.stringify(seen.puts.map(p => p.path)))
  const want = { method: 'c', fielder_name: 'O1', bowler_name: 'O3', caught_behind: true }
  const got = seen.puts[0]?.body || {}
  ck('the request carries exactly what was typed',
    Object.keys(want).every(k => got[k] === want[k]) && Object.keys(got).length === 4, JSON.stringify(got))
  const hallAfter = await page.getByTestId('dismissal-row-1-2').innerText()
  ck('the row now shows the typed line, marked (club)', hallAfter.includes('c †O1 b O3') && hallAfter.includes('(club)'), hallAfter)

  const biv = page.getByTestId('dismissal-row-1-3')
  await biv.getByTestId('dismissal-edit').click()
  await biv.getByLabel('How out').selectOption('b')
  ck('Bowled asks for no fielder', await count(biv.getByLabel('Fielder')) === 0 && await count(biv.getByLabel('Bowler')) === 1)
  await biv.getByLabel('Bowler').fill('O2')
  await biv.getByRole('button', { name: 'SAVE' }).click()
  await page.waitForFunction(() => document.querySelectorAll('[data-testid^="dismissal-row-"] button[data-testid="dismissal-edit"]').length === 3)
  const got2 = seen.puts[1]?.body || {}
  ck('Bowled sends the bowler and a null fielder', got2.method === 'b' && got2.bowler_name === 'O2' && got2.fielder_name === null
    && got2.caught_behind === null, JSON.stringify(got2))

  const before = seen.scorecards
  await page.getByRole('button', { name: 'DONE' }).click()
  await page.waitForFunction(() => !document.querySelector('[data-testid="dismissal-editor"]'))
  await page.waitForSelector('text=(club)')
  ck('closing after a save reloads the scorecard', seen.scorecards > before, `${before} -> ${seen.scorecards}`)
  const hallRow = await page.locator('tr', { hasText: 'Hall' }).first().innerText()
  ck('the scorecard shows Hall\'s typed line, marked (club)', hallRow.includes('c †O1 b O3') && hallRow.includes('(club)'), hallRow)
  ck('no script errors', seen.errors.length === 0, seen.errors.join(' | '))
}

// ── 390px ────────────────────────────────────────────────────────────────────
{
  const { ctx, page } = await open({ width: 390 })
  const reachable = await count(page.getByTestId('edit-dismissals')) === 1 && await page.getByTestId('edit-dismissals').isVisible()
  ck('390px: Edit how out is reachable (the dismissal column is hidden here)', reachable)
  if (reachable) {
  await page.getByTestId('edit-dismissals').click()
  await page.waitForSelector('[data-testid="dismissals-innings-1"]')
  await page.getByTestId('dismissal-row-1-2').getByTestId('dismissal-edit').click()
  await page.getByTestId('dismissal-row-1-2').getByLabel('How out').selectOption('c')
  const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
  ck('390px: no sideways overflow with the editor and a row open', over <= 0, `overflow ${over}px`)
  const box = await page.getByTestId('dismissal-editor').boundingBox()
  ck('390px: the editor fits the screen', box && box.x >= 0 && box.x + box.width <= 390, JSON.stringify(box))
  await page.screenshot({ path: `${SHOTS}/dismissal_editor_390.png` })
  }
  await ctx.close()
}

await browser.close()
console.log(`\n${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
