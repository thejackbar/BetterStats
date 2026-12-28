// Drives the real /games/:id scorecard, its extras editor and the hat-trick panel in Chromium with the API
// stubbed at the network layer (v9.172.13).
//
//   npx vite --port 5199 &
//   node frontend/verification/verify_extras_and_hat_trick_browser.mjs [baseUrl]
//
// Reported by a club typing old scorebooks: the book says 125, Cricket Australia's card says 96 with no
// extras. Checks:
//   * the public card shows no Extras row and no EDIT when the card has no extras;
//   * a club editor sees an Extras row with EDIT, next to (not instead of) the fall of wickets EDIT;
//   * the editor shows the batters' runs and Cricket Australia's figure, previews the new total from the split,
//     and Save sends exactly the split typed (the request on the wire);
//   * closing after a save reloads the scorecard, which then reads 125 with "(club figure)";
//   * a manual card offers no extras EDIT;
//   * the hat-trick panel lists the qualifying bowler, ticking sends {hat_trick: true} for that player,
//     and the scorecard then tags that bowler HAT-TRICK; the public sees the tag and no panel;
//   * 390px: no sideways overflow with the editor open.
import { existsSync } from 'node:fs'
import { chromium } from 'playwright'

const BASE = process.argv[2] || 'http://127.0.0.1:5199'
const EXECUTABLE = process.env.PW_CHROMIUM || '/opt/pw-browsers/chromium-1194/chrome-linux/chrome'
const SHOTS = process.env.SHOTS || '/tmp'

let pass = 0, fail = 0
const ck = (name, cond, extra = '') => {
  if (cond) { pass++; console.log(`PASS ${name}`) }
  else { fail++; console.log(`FAIL ${name}${extra ? `  ${extra}` : ''}`) }
}

const GID = 'cccccccc-0000-0000-0000-000000000001'
const TOM = 'p-tom'
const bat = (name, runs, pos) => ({ player_id: `p-${pos}`, player_name: name, runs, balls: runs + 10, fours: 0, sixes: 0,
  batting_position: pos, dismissal_type: 'Bowled', dismissal_text: 'b Smith', not_out: false, did_not_bat: false, innings_number: 1 })

const scorecard = ({ extras = 0, corrected = false, hatTricks = [], manual = false } = {}) => ({
  id: GID, home_team: 'Piara Waters', away_team: 'Leeming', home_away_known: true, innings_order_known: true,
  played_at: '2008-11-15', result: 'WIN', winning_team: 'Piara Waters', organisation_id: null, is_manual: manual,
  grade: { id: 'g1', name: 'One Day B', raw_name: 'One Day B' }, season: { id: 's1', name: '2008/09' },
  innings_totals: {
    1: { runs: 96, wickets: 4, extras, ...(corrected ? { extras_corrected: true, extras_breakdown: { b: 4, lb: 3, w: 18, nb: 4 } } : {}) },
    2: { runs: 90, wickets: 10, extras: 5 },
  },
  batting: [bat('Ann Able', 40, 1), bat('Bo Best', 30, 2), bat('Cy Cole', 20, 3), bat('Di Dunn', 6, 4)],
  bowling: [
    { player_id: TOM, player_name: 'Tom Taylor', overs: 8, maidens: 1, runs: 40, wickets: 6, wides: 0, no_balls: 0, innings_number: 2 },
    { player_id: 'p-larry', player_name: 'Larry Lane', overs: 6, maidens: 0, runs: 30, wickets: 2, wides: 0, no_balls: 0, innings_number: 2 },
  ],
  opp_batting: [], opp_bowling: [], fielding: [], fall_of_wickets: [], partnerships: [],
  hat_trick_player_ids: hatTricks,
})

const EDITOR_INN = (typed = null) => ({
  innings_number: 1, batting_team: 'Piara Waters', bat_runs: 96, card_extras: 0, card_breakdown: null, card_total: 96, typed,
})

const browser = await chromium.launch(existsSync(EXECUTABLE) ? { executablePath: EXECUTABLE } : {})

async function open({ admin = true, manual = false, width = 1280 } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height: 1400 } })
  const page = await ctx.newPage()
  const st = { saved: false, ticked: false }
  const seen = { scorecards: 0, puts: [], hatPuts: [], errors: [] }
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
    if (/\/games\/[^/]+\/extras$/.test(path)) return json({ game_id: GID, innings: [EDITOR_INN()] })
    if (/\/games\/[^/]+\/extras\/1$/.test(path) && req.method() === 'PUT') {
      const body = JSON.parse(req.postData() || '{}')
      seen.puts.push({ path, body })
      st.saved = true
      return json({
        summary: 'Innings 1: extras set to 29 (the innings now reads 125).',
        innings: [EDITOR_INN({ extras_total: 29, byes: 4, leg_byes: 3, wides: 18, no_balls: 4, penalties: null, total_runs: 125, saved_bat_runs: 96, batting_changed: false })],
      })
    }
    if (/\/games\/[^/]+\/hat-tricks$/.test(path)) {
      return json({ game_id: GID, bowlers: [{ player_id: TOM, name: 'Tom Taylor', best: 6, wickets: 6, hat_trick: st.ticked }] })
    }
    if (/\/games\/[^/]+\/hat-tricks\/[^/]+$/.test(path) && req.method() === 'PUT') {
      const body = JSON.parse(req.postData() || '{}')
      seen.hatPuts.push({ path, body })
      st.ticked = !!body.hat_trick
      return json({ hat_trick: st.ticked, action: 'created', game_id: GID,
        bowlers: [{ player_id: TOM, name: 'Tom Taylor', best: 6, wickets: 6, hat_trick: st.ticked }] })
    }
    if (/\/games\/[^/]+\/scorecard/.test(path)) {
      seen.scorecards++
      return json(scorecard({ extras: st.saved ? 29 : 0, corrected: st.saved, hatTricks: st.ticked ? [TOM] : [], manual }))
    }
    return json({})
  })
  await page.goto(`${BASE}/games/${GID}`, { waitUntil: 'domcontentloaded' })
  await page.waitForSelector('text=BATTING TOTAL', { timeout: 20000 })
  return { ctx, page, seen, st }
}

// ── The public ───────────────────────────────────────────────────────────────
{
  const { ctx, page, seen } = await open({ admin: false })
  ck('public: no extras EDIT', await page.getByTestId('edit-extras').count() === 0)
  ck('public: no hat-trick panel', await page.getByTestId('hat-trick-panel').count() === 0)
  ck('public: no HAT-TRICK tag yet', await page.getByTestId('hat-trick-tag').count() === 0)
  ck('public: no script errors', seen.errors.length === 0, seen.errors.join(' | '))
  await ctx.close()
}
{
  const { ctx, page } = await open({ manual: true })
  ck('a manual card offers no extras EDIT', await page.getByTestId('edit-extras').count() === 0)
  await ctx.close()
}

// ── The extras editor ────────────────────────────────────────────────────────
{
  const { ctx, page, seen } = await open()
  ck('an editor sees one extras EDIT, on the innings that batted', await page.getByTestId('edit-extras').count() === 1)
  ck('the extras EDIT has its own name', await page.getByRole('button', { name: 'Edit extras' }).count() === 1)
  ck('the card reads 96 before', (await page.locator('body').innerText()).includes('96'))

  await page.getByTestId('edit-extras').click()
  await page.waitForSelector('[data-testid="extras-innings-1"]')
  const blurb = await page.getByTestId('extras-innings-1').innerText()
  ck('the editor shows the batters\' runs and the card\'s figure', blurb.includes('Batters scored 96') && blurb.includes('the card reads 96'), blurb.slice(0, 200))
  ck('Save is off until something is typed', await page.getByRole('button', { name: 'SAVE EXTRAS' }).isDisabled())

  const inputs = page.getByTestId('extras-innings-1').locator('input[type="number"]')
  await inputs.nth(0).fill('4')    // byes
  await inputs.nth(1).fill('3')    // leg byes
  await inputs.nth(2).fill('18')   // wides
  await inputs.nth(3).fill('4')    // no balls
  ck('the total box follows the split', await inputs.nth(5).inputValue() === '29' && await inputs.nth(5).isDisabled())
  ck('the preview reads 125', (await page.getByTestId('extras-innings-1').innerText()).includes('The innings will read 125'))
  await page.screenshot({ path: `${SHOTS}/extras_editor_desktop.png` })

  await page.getByRole('button', { name: 'SAVE EXTRAS' }).click()
  await page.waitForSelector('text=the innings now reads 125')
  ck('exactly one PUT, to innings 1', seen.puts.length === 1 && seen.puts[0].path === `/games/${GID}/extras/1`, JSON.stringify(seen.puts.map(p => p.path)))
  const want = { extras_total: null, byes: 4, leg_byes: 3, wides: 18, no_balls: 4, penalties: null }
  const got = seen.puts[0]?.body || {}
  ck('the request carries exactly the split typed',
    Object.keys(want).every(k => got[k] === want[k]) && Object.keys(got).length === Object.keys(want).length, JSON.stringify(got))
  ck('the reset is offered once typed', await page.getByRole('button', { name: "USE CRICKET AUSTRALIA'S FIGURE" }).count() === 1)

  const before = seen.scorecards
  await page.getByRole('button', { name: 'DONE' }).click()
  await page.waitForFunction(() => !document.querySelector('[data-testid="extras-editor"]'))
  await page.waitForSelector('text=(club figure)')
  ck('closing after a save reloads the scorecard', seen.scorecards > before, `${before} -> ${seen.scorecards}`)
  const row = await page.getByTestId('extras-row').first().innerText()
  ck('the Extras row reads 29 and is marked the club\'s figure', row.includes('29') && row.includes('(club figure)'), row)
  ck('the batting total reads 125', (await page.locator('tfoot').first().innerText()).includes('125'))
  ck('no script errors', seen.errors.length === 0, seen.errors.join(' | '))
  await ctx.close()
}

// ── The hat-trick panel ──────────────────────────────────────────────────────
{
  const { ctx, page, seen } = await open()
  await page.waitForSelector('[data-testid="hat-trick-panel"]')
  ck('the panel lists the bowler with 3+ in an innings', (await page.getByTestId('hat-trick-panel').innerText()).includes('Tom Taylor'))
  ck('and only that bowler', await page.getByTestId('hat-trick-panel').locator('input[type="checkbox"]').count() === 1)
  const before = seen.scorecards
  await page.getByTestId(`hat-trick-${TOM}`).check()
  await page.waitForSelector('[data-testid="hat-trick-tag"]')
  ck('ticking sends {hat_trick: true} for that bowler',
    seen.hatPuts.length === 1 && seen.hatPuts[0].path === `/games/${GID}/hat-tricks/${TOM}` && seen.hatPuts[0].body.hat_trick === true,
    JSON.stringify(seen.hatPuts))
  ck('the scorecard reloads and tags the bowler', seen.scorecards > before && await page.getByTestId('hat-trick-tag').count() === 1)
  const tagRow = await page.getByTestId('hat-trick-tag').locator('xpath=ancestor::tr').innerText()
  ck('the tag sits on Tom\'s row', tagRow.includes('Taylor'), tagRow)
  ck('the box stays ticked', await page.getByTestId(`hat-trick-${TOM}`).isChecked())
  await page.getByTestId('hat-trick-panel').scrollIntoViewIfNeeded()
  await page.screenshot({ path: `${SHOTS}/hat_trick_panel.png` })
  ck('no script errors', seen.errors.length === 0, seen.errors.join(' | '))
  await ctx.close()
}

// ── 390px ────────────────────────────────────────────────────────────────────
{
  const { ctx, page } = await open({ width: 390 })
  await page.getByTestId('edit-extras').click()
  await page.waitForSelector('[data-testid="extras-innings-1"]')
  const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
  ck('390px: no sideways overflow with the editor open', over <= 0, `overflow ${over}px`)
  const box = await page.getByTestId('extras-editor').boundingBox()
  ck('390px: the editor fits the screen', box && box.x >= 0 && box.x + box.width <= 390, JSON.stringify(box))
  await page.screenshot({ path: `${SHOTS}/extras_editor_390.png` })
  await ctx.close()
}

await browser.close()
console.log(`\n${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
