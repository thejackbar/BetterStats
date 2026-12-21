// Drives the real StatLab screen in Chromium with the API stubbed at the network layer, schema from
// fixtures/statlab_schema.json (the shipped one, which now lists family_partnerships).
//
//   npx vite preview --port 5199 &     (the production build)
//   node frontend/verification/verify_statlab_family_partnerships_browser.mjs [baseUrl]
//
// "Partnerships by family members" is a new report at the end of the Families group. Checks:
//   * the Families group lists it, after the seven presets;
//   * picking it asks /statlab/derived/family_partnerships for this club;
//   * the table reads each stand as a pair ("A & B") with FAMILY, RUNS, WKT, VS, GRADE and DATE columns,
//     and says PAIRS rather than PLAYERS;
//   * no script errors; 390px has no sideways overflow.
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
const ROWS = [
  { player_a_id: 'p-1', player_a_name: 'Smith, Tom', player_b_id: 'p-2', player_b_name: 'Smith, Jack',
    family_name: 'Smith', runs: 142, balls: 180, wicket_number: 3, batter1_runs: 80, batter2_runs: 58,
    game_id: 'g-1', played_at: '2024-01-13', grade_name: '1st Grade', season_name: 'Summer 2023/24',
    opposition: 'Rivals CC', partnership_row_id: 9 },
  { player_a_id: 'p-3', player_a_name: 'Nguyen, An', player_b_id: 'p-4', player_b_name: 'Nguyen, Bao',
    family_name: 'Nguyen', runs: 67, balls: 90, wicket_number: 1, batter1_runs: 30, batter2_runs: 35,
    game_id: 'g-2', played_at: '2023-11-04', grade_name: '3rd Grade', season_name: 'Summer 2023/24',
    opposition: 'Rivals CC', partnership_row_id: 4 },
]

const browser = await chromium.launch(existsSync(EXECUTABLE) ? { executablePath: EXECUTABLE } : {})

async function open(width = 1440) {
  const page = await browser.newPage({ viewport: { width, height: 1000 } })
  const errors = []
  const calls = []
  page.on('pageerror', e => errors.push(String(e)))
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url())
    const p = url.pathname.replace(/^\/api/, '')
    const json = (body) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) })
    if (/^\/auth\/me/.test(p)) return route.fulfill({ status: 401, body: '{}' })
    if (/^\/clubs\/our-club$/.test(p)) return json(CLUB)
    if (/^\/statlab\/schema/.test(p)) return json(SCHEMA)
    if (/^\/statlab\/reports/.test(p)) return json([])
    if (/^\/statlab\/(query|derived)/.test(p)) {
      calls.push({ path: p, ...Object.fromEntries([...url.searchParams.entries()]) })
      return json({ rows: /derived\/family_partnerships/.test(p) ? ROWS : [], page: 1, has_more: false })
    }
    if (/^\/players$/.test(p)) return json([])
    if (/\/seasons$/.test(p)) return json([{ id: 's-1', name: 'Summer 2025/26', year: 2025 }])
    if (/grade-categories/.test(p)) return json({ available: ['senior'], default: ['senior'], available_formats: [] })
    if (/families|grades/.test(p)) return json([])
    return json({})
  })
  await page.goto(`${BASE}/our-club/statlab`)
  await page.getByText('PLAYER CAREER', { exact: true }).first().waitFor({ timeout: 20000 })
  return { page, errors, calls }
}

const count = (loc) => loc.count()
const LABEL = 'Partnerships by family members'

async function pick(page) {
  const item = page.getByText(LABEL, { exact: true })
  if (!(await count(item)) || !(await item.first().isVisible())) {
    const head = page.getByRole('button', { name: /^FAMILIES/ })
    if (await count(head)) await head.first().click()
    await page.waitForTimeout(300)
  }
  if (await count(item)) await item.first().click()
  await page.waitForTimeout(600)
}

{
  const { page, errors, calls } = await open()
  const head = page.getByRole('button', { name: /^FAMILIES/ })
  if (await count(head)) await head.first().click()
  await page.waitForTimeout(300)
  const items = await page.locator('text=/by family \\(career\\)|by season$|Partnerships by family members/').allInnerTexts()
  ck('the Families group lists the new report', items.includes(LABEL), JSON.stringify(items))
  ck('... after the seven presets', items.indexOf(LABEL) === items.length - 1 && items.length >= 8, JSON.stringify(items))
  await pick(page)
  const q = calls.filter(c => /derived/.test(c.path)).pop() || {}
  ck('it asks for the family partnerships report for this club',
    q.path === '/statlab/derived/family_partnerships' && q.org_id === 'org-1', JSON.stringify(q))
  const table = page.locator('table').first()
  const heads = (await count(table)) ? (await table.locator('thead th').allInnerTexts()).map(s => s.trim()) : []
  ck('columns: PAIR, FAMILY, RUNS, WKT, VS, GRADE, DATE',
    ['PAIR', 'FAMILY', 'RUNS', 'WKT', 'VS', 'GRADE', 'DATE'].every(h => heads.includes(h)), JSON.stringify(heads))
  const body = (await count(table)) ? await table.locator('tbody').innerText() : ''
  ck('each stand reads as a pair', /Smith, Tom/.test(body) && /Smith, Jack/.test(body) && /&/.test(body), body.slice(0, 200))
  ck('the family and the runs show', /\bSmith\b/.test(body) && /142/.test(body) && /Nguyen/.test(body), body.slice(0, 200))
  ck('the count says pairs', /PAIRS/.test(await page.locator('main').innerText()))
  ck('no script errors', errors.length === 0, errors.join(' | '))
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/statlab_family_partnerships.png` })
  await page.close()
}

{
  const { page, errors } = await open(390)
  await pick(page)
  const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
  ck('390px: no sideways overflow', over <= 0, `overflow ${over}px`)
  ck('390px: no script errors', errors.length === 0, errors.join(' | '))
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/statlab_family_partnerships_390.png`, fullPage: true })
  await page.close()
}

await browser.close()
console.log(`\n${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
