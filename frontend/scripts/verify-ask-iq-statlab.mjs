/**
 * Ask BetterIQ → "Send to StatLab", driven in a real browser.
 *
 * 1. Ask IQ: a stubbed /iq/ask answer carrying `statlab` shows a Send to
 *    StatLab button whose href is that link, opening in a new tab. An answer
 *    without it shows no button, and a link that is not a same-site StatLab
 *    path is never followed.
 * 2. StatLab: opening the link runs the report straight away. The exact
 *    request on the wire is asserted (table, sort, filter tree, match type,
 *    grade), the title IQ gave is the page title, and a derived link runs the
 *    derived route.
 *
 * The links are the ones `services/iq_statlab._link` builds (printed from the
 * shipped function). SCHEMA is the shipped `statlab.schema()` dumped to JSON:
 *   SECRET_KEY=x python -c "import json; from app.services import statlab as s; json.dump(s.schema(), open('/tmp/schema.json','w'))"
 *
 * Run against a served build:  SCHEMA=/tmp/schema.json node scripts/verify-ask-iq-statlab.mjs [baseUrl]
 */
import { chromium } from 'playwright'
import { readFileSync } from 'node:fs'

const BASE = process.argv[2] || 'http://localhost:5199'
const SCHEMA = JSON.parse(readFileSync(process.env.SCHEMA || '/tmp/claude-0/statlab_schema.json', 'utf8'))
const SHOTS = process.env.SHOTS || '/tmp/claude-0'
const pass = [], fail = []
const check = (label, got, want) => {
  const ok = JSON.stringify(got) === JSON.stringify(want)
  ;(ok ? pass : fail).push(label)
  console.log(`${ok ? 'ok  ' : 'FAIL'} ${label}: ${JSON.stringify(got)}${ok ? '' : ` (wanted ${JSON.stringify(want)})`}`)
}
const json = (route, body) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) })

const SPELL_LINK = '/our-club/statlab?target=spell_list&sort=maidens&dir=desc&ft=%7B%22type%22%3A%22group%22%2C%22op%22%3A%22AND%22%2C%22clauses%22%3A%5B%7B%22type%22%3A%22leaf%22%2C%22field%22%3A%22overs%22%2C%22op%22%3A%22gte%22%2C%22value%22%3A%223%22%7D%5D%7D&c_formats=one_day&c_grade_names=1st+Grade&c_plausible_only=1&run=1&title=Most+maidens+in+a+One+Day+game'
const DERIVED_LINK = '/our-club/statlab?target=player_career&dir=desc&c_formats=one_day&derived=most_wickets_in_match&run=1&title=Most+wickets+in+a+One+Day+match'

const asks = []
const statlabCalls = []
let nextAnswer = null

const browser = await chromium.launch(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {})
const context = await browser.newContext({ viewport: { width: 390, height: 900 } })
const errors = []

await context.route('**/api/**', async route => {
  const url = new URL(route.request().url())
  const path = url.pathname.replace(/^.*\/api/, '')
  if (path === '/auth/me') return json(route, { id: 'u1', email: 'a@b.c', role: 'super_admin', club_id: 'o1', club_name: 'Our Club', capabilities: [], modules: ['iq'] })
  if (path === '/iq/ask') {
    asks.push(JSON.parse(route.request().postData() || '{}'))
    return json(route, nextAnswer)
  }
  if (path === '/clubs/our-club') return json(route, { id: 'o1', name: 'Our Club', slug: 'our-club', is_active: true })
  if (path === '/organisations/o1') return json(route, { id: 'o1', name: 'Our Club', slug: 'our-club' })
  if (path === '/organisations/o1/seasons') return json(route, [])
  if (path === '/organisations/o1/grades') return json(route, [{ name: '1st Grade', display_name: '1st Grade' }])
  if (path === '/organisations/o1/grade-categories') return json(route, { categories: ['senior'], default_categories: ['senior'], formats: ['one_day', 't20'] })
  if (path === '/statlab/schema') return json(route, SCHEMA)
  if (path === '/statlab/reports') return json(route, [])
  if (path === '/statlab/query' || path.startsWith('/statlab/derived/')) {
    statlabCalls.push({ path, params: [...url.searchParams.entries()] })
    // Without "figures that add up only" the table also lists a reported impossible spell.
    const flagged = url.searchParams.get('plausible_only') ? [] : [{ player_id: 'p2', player_name: 'Baetsen, Burt', game_id: 'g9', played_at: '2001-12-01', opposition: 'Curtin Victoria Park', overs: 7, maidens: 9, runs: 17, wickets: 1, economy: 2.43, figures_check: 'maidens_over_overs' }]
    const rows = path === '/statlab/query'
      ? [...flagged, { player_id: 'p1', player_name: 'Covered, Fully', game_id: 'g1', played_at: '2025-12-13', opposition: 'Rivals CC', overs: 8, maidens: 3, runs: 21, wickets: 1, economy: 2.6 }]
      : [{ player_id: 'p1', player_name: 'Covered, Fully', game_id: 'g1', wickets: 7 }]
    return json(route, { rows, has_more: false, page: 1, scope: { categories: ['senior'], excluded_categories: [], formats: ['one_day'] } })
  }
  if (path.startsWith('/iq/') && /(players|grades|seasons|opponents)/.test(path)) return json(route, [])
  return json(route, {})
})

// ── 1. Ask IQ shows the button ──────────────────────────────────────────────
const page = await context.newPage()
page.on('pageerror', e => errors.push(String(e)))
await page.goto(`${BASE}/admin/betteriq/ask`)
await page.waitForSelector('textarea', { timeout: 20000 })

nextAnswer = { available: true, answer: 'Fully Covered holds it with 3 maidens.', statlab: {
  url: SPELL_LINK, title: 'Most maidens in a One Day game',
  summary: ['sorted by maidens (highest first)', 'overs at least 3', 'match type: One Day', 'grade: 1st Grade'] } }
await page.fill('textarea', 'What is the most maidens bowled by a player in a One Day game?')
await page.keyboard.press('Enter')
await page.waitForSelector('text=Fully Covered holds it with 3 maidens.', { timeout: 10000 })
const btn = await page.$('[data-testid="send-to-statlab"]')
check('a Send to StatLab button shows under the answer', !!btn, true)
check('its text', btn ? (await btn.textContent()).trim() : null, 'Send to StatLab')
check('it links to the report IQ built', btn ? await btn.getAttribute('href') : null, SPELL_LINK)
check('it opens in a new tab so the conversation stays', btn ? await btn.getAttribute('target') : null, '_blank')
check('the filters are listed above it', await page.isVisible('text=match type: One Day'), true)
const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
check('no horizontal overflow at 390px', overflow <= 0, true)
await page.screenshot({ path: `${SHOTS}/ask-iq-statlab-390.png`, fullPage: true })

nextAnswer = { available: true, answer: 'Plain answer, no report.' }
await page.fill('textarea', 'Are we better at home?')
await page.keyboard.press('Enter')
await page.waitForSelector('text=Plain answer, no report.', { timeout: 10000 })
check('an answer without a report adds no button', (await page.$$('[data-testid="send-to-statlab"]')).length, 1)
check('the follow-up history carries no link text', JSON.stringify(asks[1]?.history || []).includes('statlab'), false)

nextAnswer = { available: true, answer: 'Odd link.', statlab: { url: 'https://evil.example/our-club/statlab?x=1', title: 'x' } }
await page.fill('textarea', 'test')
await page.keyboard.press('Enter')
await page.waitForSelector('text=Odd link.', { timeout: 10000 })
check('a link off this site is never followed', (await page.$$('[data-testid="send-to-statlab"]')).length, 1)

// ── 2. StatLab runs the report on arrival ───────────────────────────────────
const lab = await context.newPage()
lab.on('pageerror', e => errors.push(String(e)))
await lab.goto(`${BASE}${SPELL_LINK}`)
// Waits report rather than throw, so a page that never runs the report (the
// control build) fails the checks below instead of crashing the script.
await lab.waitForSelector('text=Bowling spells', { timeout: 20000 })
await lab.waitForFunction(() => document.body.innerText.includes('Covered'), null, { timeout: 8000 }).catch(() => {})
check('the title IQ gave is the page title', await lab.getByText('Most maidens in a One Day game', { exact: true }).first().isVisible().catch(() => false), true)
const call = statlabCalls.find(c => c.path === '/statlab/query')
const p = Object.fromEntries(call?.params || [])
check('the report runs straight away on arrival', !!call, true)
check('the request is the spell table sorted by maidens, highest first',
  [p.target, p.sort_by, p.sort_dir], ['spell_list', 'maidens', 'desc'])
check('with the One Day match type and the grade', [p.formats, p.grade_names], ['one_day', '1st Grade'])
check('and the overs floor as the filter tree', JSON.parse(p.filter_tree || 'null'),
  { type: 'group', op: 'AND', clauses: [{ type: 'leaf', field: 'overs', op: 'gte', value: '3' }] })
check('and only figures that add up', p.plausible_only, 'true')
check('which the page says as a chip', await lab.getByText('Figures that add up only').first().isVisible().catch(() => false), true)
check('no row on it carries a warning', (await lab.$$('[data-testid="figures-flag"]')).length, 0)
check('it ran once', statlabCalls.filter(c => c.path === '/statlab/query').length, 1)
check('the row is on screen', await lab.isVisible('text=Covered'), true)
check('the arrival keys are cleared from the address bar', /[?&](run|title)=/.test(lab.url()), false)
const labOverflow = await lab.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
check('StatLab has no horizontal overflow at 390px', labOverflow <= 0, true)
await lab.screenshot({ path: `${SHOTS}/statlab-from-iq-390.png`, fullPage: false })

// The same table with the switch off lists the impossible spell, labelled.
const labRaw = await context.newPage()
labRaw.on('pageerror', e => errors.push(String(e)))
await labRaw.goto(`${BASE}${SPELL_LINK.split('&c_plausible_only=1').join('')}`)
await labRaw.waitForFunction(() => document.body.innerText.includes('Baetsen'), null, { timeout: 15000 }).catch(() => {})
const flagText = await labRaw.$eval('[data-testid="figures-flag"]', el => el.textContent.trim()).catch(() => null)
check('with it off, the impossible spell shows with what is wrong', flagText, "Doesn't add up: more maidens than overs")
await labRaw.screenshot({ path: `${SHOTS}/statlab-flagged-390.png`, fullPage: false })

const lab2 = await context.newPage()
lab2.on('pageerror', e => errors.push(String(e)))
await lab2.goto(`${BASE}${DERIVED_LINK}`)
await lab2.waitForFunction(() => document.body.innerText.includes('Most wickets in a match'), null, { timeout: 20000 }).catch(() => {})
const dcall = statlabCalls.find(c => c.path.startsWith('/statlab/derived/'))
check('a derived link runs the derived report', dcall?.path, '/statlab/derived/most_wickets_in_match')
check('with its match type', Object.fromEntries(dcall?.params || []).formats, 'one_day')

const plainLab = await context.newPage()
const before = statlabCalls.length
await plainLab.goto(`${BASE}/our-club/statlab?target=spell_list&sort=maidens&dir=desc`)
await plainLab.waitForSelector('text=Bowling spells', { timeout: 20000 })
await plainLab.waitForTimeout(800)
check('a plain StatLab address still waits for a pick (it could have run)', statlabCalls.length - before, 0)

check('no page errors', errors, [])
await browser.close()
console.log(`\n${pass.length} passed, ${fail.length} failed`)
process.exit(fail.length ? 1 : 0)
