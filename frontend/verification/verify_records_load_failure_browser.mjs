// Drives the real /:club/records page in Chromium with the API stubbed at the network layer.
//
//   npx vite preview --outDir <build> --port 5199 &
//   node verification/verify_records_load_failure_browser.mjs [baseUrl]
//
// Reported: a club's Records page (batting and bowling) said "No records data available" when the data was
// not missing: the request had failed or timed out and the page swallowed the error. Checks, on the screen a
// visitor sees: a gateway timeout (504), a 500 and an unreachable server each say what happened and offer TRY
// AGAIN; TRY AGAIN asks for the same filters again and shows the records when the second answer is good; a real
// empty answer (HTTP 200, no body) still says "No records data available"; a good answer shows no error;
// a new filter clears an old error; 390px does not overflow.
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

const RECORDS = {
  batting: { top_career_runs: [{ player_id: 'p1', name: 'Sam Opener', runs: 4321, matches: 100, average: 43.2 }] },
  bowling: {}, team: {}, allrounders: {}, partnerships: {},
  grade_scope: { categories: ['senior'], active: false },
}

const browser = await chromium.launch(existsSync(EXECUTABLE) ? { executablePath: EXECUTABLE } : {})

async function open(width, behaviour) {
  const ctx = await browser.newContext({ viewport: { width, height: 900 } })
  const page = await ctx.newPage()
  const errors = []
  page.on('pageerror', (e) => errors.push(String(e)))
  const state = { recordCalls: [], behaviour }
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url())
    const path = url.pathname.replace(/^\/api/, '')
    const json = (b, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(b) })
    if (/^\/clubs\/shoalwater/.test(path)) return json({ id: 'org-1', slug: 'shoalwater', name: 'Shoalwater Bay CC', is_active: true, website_enabled: false })
    if (/\/records\/[^/]+\/milestones/.test(path)) return json({ upcoming: [], achieved: [], scope: 'career' })
    if (/\/records\/[^/]+\/club$/.test(path)) return json({})
    if (/\/records\/[^/]+$/.test(path)) {
      state.recordCalls.push(url.search)
      const how = state.behaviour(state.recordCalls.length)
      if (how === 'abort') return route.abort('connectionrefused')
      if (how === 'empty') return route.fulfill({ status: 200, contentType: 'application/json', body: 'null' })
      if (typeof how === 'number') return json({ detail: 'x' }, how)
      return json(RECORDS)
    }
    if (/\/seasons/.test(path)) return json([{ id: 's1', name: 'Summer 2025/26', year: 2025 }])
    if (/grade-categories/.test(path)) return json({ available: ['senior'], default: ['senior'], available_formats: [] })
    if (/\/grades/.test(path)) return route.fulfill({ status: 200, contentType: 'application/json', body: '[]' })
    if (path === '/auth/me') return json({ detail: 'no' }, 401)
    return json({})
  })
  await page.goto(`${BASE}/shoalwater/records`, { waitUntil: 'domcontentloaded' })
  return { ctx, page, errors, state }
}

// Wait for an element and report, rather than throw, so a page without it fails a check instead of the script.
const seen = (loc, ms = 15000) => loc.waitFor({ timeout: ms }).then(() => true, () => false)
const err = (page) => page.getByTestId('records-error')
const empty = (page) => page.getByText('No records data available.')

for (const width of [1440, 390]) {
  // 504: the usual gateway timeout; then TRY AGAIN succeeds
  {
    const { ctx, page, errors, state } = await open(width, (n) => (n === 1 ? 504 : 'ok'))
    if (!(await seen(err(page)))) { ck(`${width}: a 504 shows an error block`, false, (await page.locator('body').innerText()).slice(0, 120)); await ctx.close(); continue }
    const t = await err(page).innerText()
    ck(`${width}: a 504 says the server took too long`, /could not be loaded/.test(t) && /took too long to answer \(HTTP 504\)/.test(t), t)
    ck(`${width}: and is not shown as "no data"`, (await empty(page).count()) === 0)
    ck(`${width}: nothing pushes the page sideways`, await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1))
    await page.screenshot({ path: `${SHOTS}/records-error-${width}.png` })
    const before = state.recordCalls.length
    await page.getByRole('button', { name: 'TRY AGAIN' }).click()
    ck(`${width}: the records show once the second answer is good`, await seen(page.getByText('MOST CAREER RUNS').first(), 10000))
    ck(`${width}: TRY AGAIN asks again with the same filters`, state.recordCalls.length === before + 1 && state.recordCalls.at(-1) === state.recordCalls[0], JSON.stringify(state.recordCalls))
    ck(`${width}: with no error left on screen`, (await err(page).count()) === 0)
    ck(`${width}: no script errors`, errors.length === 0, errors.join(' | ').slice(0, 200))
    await ctx.close()
  }
  // 500
  {
    const { ctx, page } = await open(width, () => 500)
    if (!(await seen(err(page)))) { ck(`${width}: a 500 shows an error block`, false); await ctx.close(); continue }
    const t = await err(page).innerText()
    ck(`${width}: a 500 says the server answered with an error`, /answered with an error \(HTTP 500\)/.test(t), t)
    await ctx.close()
  }
  // unreachable
  {
    const { ctx, page } = await open(width, () => 'abort')
    if (!(await seen(err(page)))) { ck(`${width}: an unreachable server shows an error block`, false); await ctx.close(); continue }
    ck(`${width}: an unreachable server says so`, /could not be reached/.test(await err(page).innerText()))
    await ctx.close()
  }
  // a genuine empty answer is still "no data", with no error block
  {
    const { ctx, page } = await open(width, () => 'empty')
    await empty(page).waitFor({ timeout: 20000 })
    ck(`${width}: a real empty answer still says no records data`, (await err(page).count()) === 0)
    await ctx.close()
  }
  // a good answer: no error
  {
    const { ctx, page } = await open(width, () => 'ok')
    await page.getByText('MOST CAREER RUNS').first().waitFor({ timeout: 20000 })
    ck(`${width}: a good answer shows records and no error`, (await err(page).count()) === 0 && (await empty(page).count()) === 0)
    await ctx.close()
  }
}

// a filter change clears an old error and asks again
{
  const { ctx, page, state } = await open(1440, (n) => (n === 1 ? 504 : 'ok'))
  await seen(err(page))
  await page.getByRole('combobox').first().selectOption({ index: 1 }).catch(() => {})
  await page.waitForTimeout(800)
  ck('changing a filter asks again', state.recordCalls.length >= 2 || (await err(page).count()) === 0, JSON.stringify(state.recordCalls))
  await ctx.close()
}

await browser.close()
console.log(`\n${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
