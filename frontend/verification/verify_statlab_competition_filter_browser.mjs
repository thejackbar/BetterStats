// Drives the real StatLab screen in Chromium with the API stubbed at the network layer.
// The schema is the SHIPPED one (fixtures/statlab_schema.json).
//
//   npx vite build && npx vite preview --port 5199 &      (serve the production build)
//   node frontend/verification/verify_statlab_competition_filter_browser.mjs [baseUrl]
//
// The ask: a multi-select Competition filter in StatLab's Context, between Season and Grade, drawn
// only when the club has more than one competition, WITHOUT leaning on the club's "Show the
// Competition filter on public pages" setting (it is OFF in this stub throughout), and without
// disturbing the AND / OR filter tree or any other Context filter. Checks the control and its
// order, the exact request on the wire (nothing sent until something is ticked), the chip, that
// it rides beside a filter tree and the other pickers untouched, that the reports which sum season
// totals (which belong to no grade) neither offer it nor keep a pick, a stale id, and 390px.
//
// CONTROL: against the previous build every check about the control, the request and the chip
// fails (there is no control); the checks that the old behaviour is intact still pass.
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
const TWO_COMPS = [
  { id: 'c-a', name: 'Premier League', grade_count: 3 },
  { id: 'c-b', name: 'Twenty20 Cup', grade_count: 1 },
]
let comps = TWO_COMPS
const ROWS = [{ player_id: 'p-1', player_name: 'Smith, Jack', runs: 104, matches: 12, innings_row_id: 1,
  played_at: '2019-11-02', grade_name: '1st Grade', season_name: 'Summer 2019/20', opposition: 'Rivals CC' }]

const executable = existsSync(EXECUTABLE) ? EXECUTABLE : null
const browser = await chromium.launch(executable ? { executablePath: executable } : {})
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } })
const errors = []
page.on('pageerror', e => errors.push(String(e)))
const calls = []
const scopeFor = (u) => {
  const c = u.searchParams.get('competitions')
  return { active: !!c, competition_active: !!c, competitions: c ? c.split(',') : null,
    competition_names: [], excluded_categories: [], format_active: false }
}
await page.route('**/api/**', async (route) => {
  const url = new URL(route.request().url())
  const p = url.pathname.replace(/^\/api/, '')
  const json = (body) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) })
  if (/^\/auth\/me/.test(p)) return route.fulfill({ status: 401, body: '{}' })
  if (/^\/clubs\/our-club$/.test(p)) return json(CLUB)
  if (/^\/statlab\/schema/.test(p)) return json(SCHEMA)
  if (/^\/statlab\/reports/.test(p)) return json([])
  if (/^\/statlab\/(query|derived)/.test(p)) {
    calls.push({ path: p, ...Object.fromEntries([...url.searchParams.entries()]),
      _all: Object.fromEntries([...new Set([...url.searchParams.keys()])].map(k => [k, url.searchParams.getAll(k)])) })
    return json({ rows: ROWS, page: 1, has_more: false, scope: scopeFor(url) })
  }
  if (/^\/players$/.test(p)) return json([])
  if (/\/seasons$/.test(p)) return json([{ id: 's-1', name: 'Summer 2025/26', year: 2025 }])
  // The club's setting is OFF here, on purpose: StatLab must not depend on it.
  if (/grade-categories/.test(p)) return json({
    available: ['senior', 'junior'], default: ['senior'], available_formats: ['one_day', 't20'],
    available_competitions: comps, show_competition_filters: false })
  if (/families/.test(p)) return json([])
  if (/\/grades$/.test(p)) return json([{ name: '1st Grade' }, { name: 'T20 Cup' }])
  return json({})
})

const count = (loc) => loc.count()
// Presence-safe, so a control run against the build that has no control reports which checks
// fail instead of dying on the first missing element.
const safeText = async (loc) => ((await count(loc)) ? loc.first().innerText() : '')
const safeClick = async (loc) => { if (await count(loc)) await loc.first().click() }
const lastCall = () => calls[calls.length - 1] || {}
const ctxBox = () => page.getByText('Context', { exact: true }).locator('xpath=following-sibling::div[1]')
const field = (label) => ctxBox().getByText(label, { exact: true }).locator('xpath=..')
const picker = (label) => field(label).locator('button').first()
const tab = (key) => page.locator(`[data-target="${key}"]`).first()
const main = async () => page.locator('main').innerText()
const run = async () => { await page.getByRole('button', { name: /Run query/ }).click(); await page.waitForTimeout(450) }
const openBuilder = async () => {
  if (!(await count(page.getByText('CUSTOMISE QUERY', { exact: true })))) {
    await page.getByText('+ BUILD CUSTOM QUERY', { exact: true }).click()
    await page.waitForTimeout(300)
  }
}
const tick = async (name) => {
  const box = page.locator('label', { hasText: name }).locator('input')
  if (await count(box)) await box.first().check()
  await page.waitForTimeout(150)
}
const open = async (qs) => {
  await page.goto(`${BASE}/our-club/statlab${qs}`)
  await page.getByText('PLAYER CAREER', { exact: true }).first().waitFor({ timeout: 20000 })
  await page.waitForTimeout(500)
}

// ── the control, and where it sits ───────────────────────────────────────
await open('')
await openBuilder()
const labels = await safeText(ctxBox())
const order = ['Season', 'Competition', 'Grade', 'Grade type', 'Match type'].map(l => labels.search(new RegExp(`(^|\\n)${l}(\\n|$)`, 'i')))
ck('Player career offers a Competition control with two competitions, setting OFF', (await count(field('Competition'))) === 1)
ck('it sits between Season and Grade (Season, Competition, Grade, Grade type, Match type)',
  order.every(i => i >= 0) && order.every((v, i) => i === 0 || v > order[i - 1]), JSON.stringify(order))
ck('it reads "All competitions" until something is ticked', /All competitions/.test(await safeText(field('Competition'))))
const before = calls.length
await run()
ck('nothing ticked: no competitions on the wire', calls.length > before && !('competitions' in lastCall()), JSON.stringify(lastCall()))
ck('nothing ticked: nothing in the URL', !new URL(page.url()).searchParams.has('c_competitions'), page.url())

// ── pick one, then both ──────────────────────────────────────────────────
await safeClick(picker('Competition'))
await page.waitForTimeout(200)
const optionNames = await page.locator('label:has(input[type=checkbox]) span').allInnerTexts()
ck('it lists both competitions, by name', optionNames.includes('Premier League') && optionNames.includes('Twenty20 Cup'), JSON.stringify(optionNames))
await tick('Premier League')
await page.keyboard.press('Escape')
await run()
ck('ticking Premier League sends competitions=c-a', lastCall().competitions === 'c-a', JSON.stringify(lastCall()))
ck('a chip names it', /Competition: Premier League/i.test(await main()))
ck('the pick rides in the URL', new URL(page.url()).searchParams.get('c_competitions') === 'c-a', page.url())
ck('a single pick on the career table says what history it leaves out',
  /not filed under a competition/.test(await main()))
await safeClick(picker('Competition'))
await tick('Twenty20 Cup')
await page.keyboard.press('Escape')
await run()
ck('ticking both sends competitions=c-a,c-b', lastCall().competitions === 'c-a,c-b', JSON.stringify(lastCall()))
ck('with every competition ticked the history note goes (it is all counted)', !/not filed under a competition/.test(await main()))
ck('the chip names both', /Competitions: Premier League, Twenty20 Cup/i.test(await main()))

// ── the chip takes it off ────────────────────────────────────────────────
await safeClick(page.getByRole('button', { name: /Competitions: Premier League, Twenty20 Cup/i }))
await page.waitForTimeout(450)
ck('removing the chip sends no competitions', !('competitions' in lastCall()), JSON.stringify(lastCall()))
ck('and the control reads "All competitions" again', /All competitions/.test(await safeText(field('Competition'))))

// ── beside the AND / OR tree and the other pickers, nothing disturbed ────
const tree = { type: 'group', op: 'OR', clauses: [
  { type: 'leaf', field: 'runs', op: 'gte', value: '90' },
  { type: 'group', op: 'AND', clauses: [
    { type: 'leaf', field: 'runs', op: 'lte', value: '4' },
    { type: 'leaf', field: 'balls', op: 'gte', value: '1' }] }] }
const strip = (t) => JSON.stringify(t, (k, v) => (k === 'id' ? undefined : v))
await open(`?target=innings_list&ft=${encodeURIComponent(JSON.stringify(tree))}&c_competitions=c-b&c_season_ids=s-1&c_grade_names=T20+Cup`)
await openBuilder()
await run()
let q = lastCall()
ck('innings list with a tree: competitions, season and grade all sent together',
  q.competitions === 'c-b' && q._all.season_ids?.[0] === 's-1' && q._all.grade_names?.[0] === 'T20 Cup', JSON.stringify(q._all))
const sent = (() => { try { return JSON.parse(q.filter_tree) } catch { return null } })()
ck('the OR / nested AND tree arrives exactly as built', sent && strip(sent) === strip(tree), q.filter_tree)
ck('the control shows the pick from the link', /Twenty20 Cup/.test(await safeText(field('Competition'))))
ck('no history note on a list of innings (it has no season totals)', !/not filed under a competition/.test(await main()))
// Change only the competition: the tree and the other pickers stay put.
await safeClick(picker('Competition'))
await tick('Premier League')
await page.keyboard.press('Escape')
await run()
q = lastCall()
const sent2 = (() => { try { return JSON.parse(q.filter_tree) } catch { return null } })()
ck('changing the competition leaves the tree byte-identical', sent2 && strip(sent2) === strip(tree))
ck('and leaves Season and Grade as they were', q._all.season_ids?.[0] === 's-1' && q._all.grade_names?.[0] === 'T20 Cup'
  && (q.competitions || '').split(',').sort().join() === 'c-a,c-b', JSON.stringify(q._all))

// ── reports that sum season totals neither offer it nor keep it ──────────
await tab('player_career').click()
await page.waitForTimeout(300)
await tab('family_career').click()
await page.waitForTimeout(500)
q = lastCall()
ck('Family career: no Competition control', (await count(field('Competition'))) === 0)
ck('Family career: the pick is dropped from the request, not left scoping it', q.target === 'family_career' && !('competitions' in q), JSON.stringify(q))
ck('Family career: no chip names it', !/Competition/i.test(await page.locator('main').innerText().then(t => t.replace(/Competition filters?/gi, ''))))
await tab('family_season').click()
await page.waitForTimeout(400)
ck('Family by season: no Competition control', (await count(field('Competition'))) === 0)
await tab('family_grade').click()
await page.waitForTimeout(400)
ck('Family by grade (which can answer it): the control is back', (await count(field('Competition'))) === 1)
await tab('player_grade').click()
await page.waitForTimeout(400)
ck('Player by grade: the control is offered', (await count(field('Competition'))) === 1)

// An old link that names a competition on a report that cannot answer it says so.
await open('?target=family_career&c_competitions=c-a')
await openBuilder()
await run()
q = lastCall()
const note = /sums season totals, which belong to no grade/.test(await main())
console.log(`  (old link on Family career: ${'competitions' in q ? 'reached the request' : 'dropped before the request'}; note ${note ? 'shown' : 'not shown'})`)
ck('an old link on Family career: dropped from the request, or the table says why it is empty',
  !('competitions' in q) || note, JSON.stringify(q))

// ── a derived report that reads season totals ────────────────────────────
await open('?derived=most_minutes_in_season&run=1&c_competitions=c-a')
await page.waitForTimeout(600)
await openBuilder()
ck('Most batting minutes in a season: no Competition control', (await count(field('Competition'))) === 0)
const dq = calls.filter(c => c.path.startsWith('/statlab/derived/most_minutes_in_season')).pop() || {}
ck('and no competition reaches it, or the page says why it is empty',
  !('competitions' in dq) || /sums season totals, which belong to no grade/.test(await main()), JSON.stringify(dq))

// ── a competition the club no longer has ─────────────────────────────────
await open('?c_competitions=gone-id')
await openBuilder()
ck('a stale id is named, not shown as an id', /no longer listed/i.test(await main()) && !/gone-id/.test(await main()))
await safeClick(picker('Competition'))
await page.waitForTimeout(200)
ck('and it can be unticked in the picker', (await count(page.locator('label', { hasText: 'no longer listed' }).locator('input:checked'))) === 1)
await page.keyboard.press('Escape')

// ── a club with one competition is not offered it ────────────────────────
comps = [TWO_COMPS[0]]
await open('')
await openBuilder()
ck('one competition: no Competition control (it would do nothing)', (await count(field('Competition'))) === 0)
comps = []
await open('')
await openBuilder()
ck('no competitions at all: no control', (await count(field('Competition'))) === 0)
comps = TWO_COMPS

// ── layout ───────────────────────────────────────────────────────────────
await open('?c_competitions=c-a')
await openBuilder()
if (SHOTS) await page.screenshot({ path: `${SHOTS}/statlab_competition_1440.png`, fullPage: false })
await page.setViewportSize({ width: 390, height: 900 })
await page.waitForTimeout(400)
const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
ck('no horizontal overflow at 390px', overflow <= 0, String(overflow))
if (SHOTS && await count(picker('Competition'))) {
  await picker('Competition').first().scrollIntoViewIfNeeded()
  await page.screenshot({ path: `${SHOTS}/statlab_competition_390.png`, fullPage: false })
}
ck('no page errors', errors.length === 0, errors.join(' | '))

await browser.close()
console.log(`\n${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
