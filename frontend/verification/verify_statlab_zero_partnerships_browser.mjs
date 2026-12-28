// Drives the real StatLab screen in Chromium with the API stubbed at the network layer, schema from
// fixtures/statlab_schema.json (the shipped one).
//
//   npx vite preview --port 5199 &     (the production build)
//   node frontend/verification/verify_statlab_zero_partnerships_browser.mjs [baseUrl]
//
// Reported with a screenshot: Partnerships with "Runs exactly 0" still listed 254, 244 and so on, and the
// badge said "No filters". The value box showed a placeholder "0" that looked typed but was empty, so the
// filter was never sent. Also: the direction and limit read "Top 100" even when sorting lowest first.
// Checks:
//   * a picked metric with no number is flagged on screen and sends no filter;
//   * typing 0 sends runs eq "0" and the badge counts it;
//   * the direction buttons read Highest first / Lowest first, and the limit reads Bottom N when ascending;
//   * the "Partnerships of 0" quick start sends sort by date, newest first, 500 rows, runs eq 0;
//   * 390px: no sideways overflow with the builder open.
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
  { partnership_row_id: 1, wicket: 3, runs: 0, batter1_name: 'Hall, Harry', batter2_name: 'Payne, Pat', played_at: '2019-11-02',
    grade_name: '1st Grade', season_name: 'Summer 2019/20', opposition: 'Rivals CC' },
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
    if (/^\/statlab\/query/.test(p)) {
      calls.push(Object.fromEntries([...url.searchParams.entries()]))
      return json({ rows: ROWS, page: 1, has_more: false })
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

// Presence-safe, so a control run against the old build reports failures instead of dying.
const count = (loc) => loc.count()
const openBuilder = async (page) => {
  if (!(await count(page.getByText('Sort by', { exact: true })))) {
    const opener = page.getByRole('button', { name: /BUILD CUSTOM QUERY|CUSTOMISE QUERY/ })
    if (await count(opener)) await opener.first().click()
    await page.waitForTimeout(300)
  }
}
const run = async (page) => {
  await page.getByRole('button', { name: /Run query/ }).click()
  await page.waitForTimeout(400)
}
const badge = async (page) => (await page.getByRole('button', { name: /BUILD CUSTOM QUERY|CUSTOMISE QUERY/ }).first().innerText())

// ── a filter with no number ──────────────────────────────────────────────────
{
  const { page, errors, calls } = await open()
  await page.locator('[data-target="partnership_list"]').first().click()
  await page.waitForTimeout(400)
  await openBuilder(page)
  await page.getByRole('button', { name: '+ filter' }).first().click()
  await page.getByRole('button', { name: 'Choose metric' }).first().click()
  await page.getByPlaceholder('Search metrics…').fill('runs')
  await page.locator('button[title="Runs"]').first().click()
  await page.locator('select[title="Operator"]').first().selectOption('eq')
  const value = page.getByLabel('Filter value')
  ck('the value box is empty and does not pretend to hold 0',
    (await count(value)) === 1 && (await value.inputValue()) === '' && (await value.getAttribute('placeholder')) !== '0',
    `placeholder=${await page.locator('input[type="number"]').first().getAttribute('placeholder')}`)
  const note = page.getByTestId('empty-filter-note')
  ck('an empty filter is flagged on screen', (await count(note)) === 1 && /no number yet/.test(await note.innerText()))
  await run(page)
  let q = calls[calls.length - 1] || {}
  ck('and is left off the request', q.target === 'partnership_list' && !/"field":"runs"/.test(q.filter_tree || ''), JSON.stringify(q))
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/statlab_empty_filter.png` })

  await page.locator('input[type="number"]').first().fill('0')
  ck('typing 0 clears the note', (await count(note)) === 0)
  ck('the badge counts the filter', /1 filter active/.test(await badge(page)), await badge(page))
  await run(page)
  q = calls[calls.length - 1] || {}
  ck('typing 0 sends runs equal to "0"', /"field":"runs","op":"eq","value":"0"/.test(q.filter_tree || ''), q.filter_tree)

  // ── the wording ──────────────────────────────────────────────────────────────
  const dir = page.getByRole('group', { name: 'Sort direction' })
  const dirText = (await count(dir)) ? await dir.innerText() : ''
  ck('direction reads Highest first / Lowest first', /Highest first/.test(dirText) && /Lowest first/.test(dirText), dirText)
  const limit = page.getByLabel('Limit')
  const limitOpts = async () => (await count(limit)) ? limit.locator('option').allInnerTexts() : []
  ck('descending, the limit reads Top N', (await limitOpts()).includes('Top 100'), JSON.stringify(await limitOpts()))
  if (await count(dir)) await dir.getByRole('button', { name: /Lowest first/ }).click()
  ck('ascending, the limit reads Bottom N', (await limitOpts()).includes('Bottom 100'), JSON.stringify(await limitOpts()))
  await run(page)
  q = calls[calls.length - 1] || {}
  ck('Lowest first sends sort_dir=asc', q.sort_dir === 'asc', JSON.stringify(q))
  ck('no script errors', errors.length === 0, errors.join(' | '))
  await page.close()
}

// ── the quick start ──────────────────────────────────────────────────────────
{
  const { page, errors, calls } = await open()
  await page.locator('[data-target="partnership_list"]').first().click()
  await page.waitForTimeout(400)
  const quick = page.getByRole('button', { name: 'Partnerships of 0', exact: true })
  ck('Partnerships offers "Partnerships of 0"', (await count(quick)) > 0)
  if (await count(quick)) await quick.first().click()
  await page.waitForTimeout(500)
  const q = calls[calls.length - 1] || {}
  ck('it asks for partnerships by date, newest first, 500 rows',
    q.target === 'partnership_list' && q.sort_by === 'played_at' && q.sort_dir === 'desc' && q.limit === '500', JSON.stringify(q))
  ck('the results say how they are sorted', /Sorted by date, newest first\./.test(await page.locator('main').innerText()))
  ck('it asks for runs equal to 0', /"field":"runs","op":"eq","value":"0"/.test(q.filter_tree || ''), q.filter_tree)
  await openBuilder(page)
  const limit = page.getByLabel('Limit')
  ck('sorted by date, the limit reads First 500', (await count(limit)) && (await limit.locator('option:checked').innerText()) === 'First 500')
  const dirText = (await count(page.getByRole('group', { name: 'Sort direction' }))) ? await page.getByRole('group', { name: 'Sort direction' }).innerText() : ''
  ck('sorted by date, direction reads Newest first / Oldest first', /Newest first/.test(dirText) && /Oldest first/.test(dirText), dirText)
  ck('no script errors', errors.length === 0, errors.join(' | '))
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/statlab_zero_partnerships.png` })
  await page.close()
}

// ── 390px ────────────────────────────────────────────────────────────────────
{
  const { page } = await open(390)
  await page.locator('[data-target="partnership_list"]').first().click()
  await page.waitForTimeout(400)
  await openBuilder(page)
  await page.getByRole('button', { name: '+ filter' }).first().click()
  const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
  ck('390px: no sideways overflow with the builder and an empty filter open', over <= 0, `overflow ${over}px`)
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/statlab_zero_390.png`, fullPage: true })
  await page.close()
}

await browser.close()
console.log(`\n${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
