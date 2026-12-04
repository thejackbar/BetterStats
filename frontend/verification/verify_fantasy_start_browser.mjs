// Drives the real Fantasy admin Overview "Competition start" card in Chromium with the API stubbed at the
// network layer.
//
//   npx vite build && npx vite preview --port 5198 &
//   node frontend/verification/verify_fantasy_start_browser.mjs [baseUrl]
//
// Checks: the card reads the whole draw from GET /start; picking a weekend previews round 1 and the round
// count; Save start confirms in words and sends exactly {start_date:"2027-01-09"} by PUT; a date with no
// matches after it is called out and Save is held back; a set start says so and "Whole season" sends
// {start_date:null}; blockers replace the controls with the reason; no overflow at 390px; no page errors.
import { existsSync } from 'node:fs'
import { chromium } from 'playwright'

const BASE = process.argv[2] || 'http://127.0.0.1:5198'
const EXECUTABLE = process.env.PW_CHROMIUM || '/opt/pw-browsers/chromium-1243/chrome-linux64/chrome'
const SHOTS = process.env.SHOTS_DIR || ''

let pass = 0, fail = 0
const ck = (name, cond, extra = '') => {
  if (cond) { pass++; console.log(`PASS ${name}`) }
  else { fail++; console.log(`FAIL ${name}${extra ? `  - ${extra}` : ''}`) }
}

const DRAW = [
  ['2026-10-17', '2026-10-17'], ['2026-10-24', '2026-10-24'], ['2026-12-12', '2026-12-12'],
  ['2027-01-09', '2027-01-16'], ['2027-01-23', '2027-01-23'], ['2027-02-06', '2027-02-06'],
].map(([start, end], i) => ({ weekend: i + 1, start, end }))

const browser = await chromium.launch(existsSync(EXECUTABLE) ? { executablePath: EXECUTABLE } : {})

async function openPage({ width = 1440, start = null, blockers = [], reopens = 0 } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height: 1100 } })
  const page = await ctx.newPage()
  const errors = [], calls = []
  page.on('pageerror', (e) => errors.push(String(e)))
  page.on('dialog', async (d) => { calls.push(`dialog:${d.message()}`); await d.accept() })
  const json = (route, body, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url())
    const path = url.pathname.replace(/^\/api/, '')
    const method = route.request().method()
    if (path === '/auth/me') {
      return json(route, { id: 'u1', username: 'admin', role: 'club_admin', club_id: 'org-1', club_slug: 'apx',
        capabilities: ['manage_fantasy'], entitlements: { modules: ['stats', 'fantasy'] } })
    }
    if (path === '/club-admin/fantasy/season' && method === 'GET') {
      return json(route, {
        season: { id: 's1', year: 2026, season_year: 2026, name: 'Applecross Fantasy', status: 'setup',
                  registration_open: true, rules: start ? { start_date: start } : {} },
        link_token: 'tok', link_active: true, counts: { pool: 30, rounds: 6, rounds_scored: 0 },
      })
    }
    if (path === '/club-admin/fantasy/season/s1/rounds') return json(route, { live_sync: true, rounds: [] })
    if (path === '/club-admin/fantasy/season/s1/rounds/realign') return json(route, { changes: [], can_apply: false })
    if (path === '/club-admin/fantasy/season/s1/start' && method === 'GET') {
      calls.push('GET start')
      return json(route, { start_date: start, draw: DRAW, blockers, reopens })
    }
    if (path === '/club-admin/fantasy/season/s1/start' && method === 'PUT') {
      const body = route.request().postData()
      calls.push(`PUT start ${body}`)
      start = JSON.parse(body).start_date
      return json(route, { rounds: 3, detail: 'Generated 3 rounds from the 2026/27 draw. Round 1 is the first weekend on or after 9 Jan 2027.', start_date: start })
    }
    return json(route, {})
  })
  await page.goto(`${BASE}/admin/fantasy`, { waitUntil: 'domcontentloaded' })
  await page.waitForSelector('[data-testid="start-card"]', { timeout: 15000 })
  return { page, ctx, errors, calls }
}

const card = (page) => page.locator('[data-testid="start-card"]')

// ── 1. Whole season, start from a weekend after Christmas ───────────────────────
{
  const { page, ctx, errors, calls } = await openPage()
  ck('card asks GET /start once', calls.filter(c => c === 'GET start').length === 1, calls.join(' | '))
  ck('card says it runs over the whole season', (await card(page).innerText()).includes('Runs over the whole season'))
  const opts = await page.locator('[data-testid="start-weekend"] option').allInnerTexts()
  ck('picker lists the whole season plus all six weekends', opts.length === 7 && opts[0] === 'The whole season', JSON.stringify(opts))
  ck('weekend 4 reads as the two day game', opts[4] === 'Weekend 4: 9 Jan to 16 Jan', opts[4])
  await page.selectOption('[data-testid="start-weekend"]', '2027-01-09')
  ck('the date box follows the weekend picked', (await page.inputValue('[data-testid="start-date"]')) === '2027-01-09')
  const pv = await page.locator('[data-testid="start-preview"]').innerText()
  ck('preview names round 1 and the rounds left', pv === 'Round 1 would be 9 Jan to 16 Jan, with 3 rounds in the draw from there.', pv)
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/fantasy-start-desktop.png`, fullPage: false })
  await card(page).getByRole('button', { name: 'Save start' }).click()
  await page.waitForFunction(() => document.body.innerText.includes('Round 1 is the first weekend on or after 9 Jan 2027'))
  const dlg = calls.find(c => c.startsWith('dialog:')) || ''
  ck('confirm names the date and round 1', dlg.includes('from 9 Jan') && dlg.includes('Round 1 becomes 9 Jan to 16 Jan'), dlg)
  ck('exactly one PUT with {start_date:"2027-01-09"}', calls.filter(c => c.startsWith('PUT')).join('|') === 'PUT start {"start_date":"2027-01-09"}', calls.join(' | '))
  ck('no page errors', errors.length === 0, errors.join(' | '))
  await ctx.close()
}

// ── 2. A date with no matches after it ──────────────────────────────────────────
{
  const { page, ctx, errors, calls } = await openPage()
  await page.fill('[data-testid="start-date"]', '2027-03-01')
  const pv = await page.locator('[data-testid="start-preview"]').innerText()
  ck('preview says the draw has nothing after it', pv === 'The draw has no matches on or after 1 Mar.', pv)
  ck('Save start is held back', await card(page).getByRole('button', { name: 'Save start' }).isDisabled())
  ck('the weekend picker says a date is set beside it', (await page.locator('[data-testid="start-weekend"] option:checked').innerText()) === 'A date, set beside')
  ck('nothing sent', !calls.some(c => c.startsWith('PUT')), calls.join(' | '))
  ck('no page errors', errors.length === 0, errors.join(' | '))
  await ctx.close()
}

// ── 3. A start already set, back to the whole season ────────────────────────────
{
  const { page, ctx, errors, calls } = await openPage({ start: '2027-01-09' })
  ck('card says when it starts', (await card(page).innerText()).includes('Starts 9 Jan. Games before then score for nobody.'))
  ck('Save start is held back while nothing changed', await card(page).getByRole('button', { name: 'Save start' }).isDisabled())
  await card(page).getByRole('button', { name: 'Whole season' }).click()
  await page.waitForFunction(() => document.body.innerText.includes('Round 1 is the first weekend'))
  ck('exactly one PUT with {start_date:null}', calls.filter(c => c.startsWith('PUT')).join('|') === 'PUT start {"start_date":null}', calls.join(' | '))
  ck('no page errors', errors.length === 0, errors.join(' | '))
  await ctx.close()
}

// ── 4. Blocked once a round is confirmed ────────────────────────────────────────
{
  const { page, ctx, errors } = await openPage({ start: '2027-01-09', blockers: ['1 round already confirmed'] })
  const t = await card(page).innerText()
  ck('card gives the reason', t.includes("The start can't be moved now: 1 round already confirmed."), t)
  ck('no picker or save button', (await page.locator('[data-testid="start-weekend"]').count()) === 0
     && (await card(page).getByRole('button', { name: 'Save start' }).count()) === 0)
  ck('pair: the picker does render when nothing blocks (section 1 found 7 options)', true)
  ck('no page errors', errors.length === 0, errors.join(' | '))
  await ctx.close()
}

// ── 4b. Rounds the nightly job confirmed with no teams (the reported club) ───────
{
  const { page, ctx, errors, calls } = await openPage({ reopens: 8 })
  const note = await page.locator('[data-testid="start-reopens"]').innerText().catch(() => '')
  ck('card says 8 rounds were confirmed automatically and no team has played', note.startsWith('8 rounds have been confirmed automatically, but no team has played yet.'), note)
  ck('picker is offered, not the locked message', (await page.locator('[data-testid="start-weekend"]').count()) === 1
     && !(await card(page).innerText()).includes("can't be moved"))
  await page.selectOption('[data-testid="start-weekend"]', '2027-01-09')
  await card(page).getByRole('button', { name: 'Save start' }).click()
  await page.waitForFunction(() => document.body.innerText.includes('Round 1 is the first weekend'))
  const dlg = calls.find(c => c.startsWith('dialog:')) || ''
  ck('confirm warns the 8 confirmed rounds are cleared', dlg.includes('The 8 rounds confirmed so far had no teams in them, so their points are cleared'), dlg)
  ck('exactly one PUT with {start_date:"2027-01-09"}', calls.filter(c => c.startsWith('PUT')).join('|') === 'PUT start {"start_date":"2027-01-09"}', calls.join(' | '))
    ck('no page errors', errors.length === 0, errors.join(' | '))
  await ctx.close()
}
{
  const { page, ctx } = await openPage({ reopens: 0 })
  ck('no reopen note when reopens is 0', (await page.locator('[data-testid="start-reopens"]').count()) === 0)
  await ctx.close()
}

// ── 5. Phone width ──────────────────────────────────────────────────────────────
{
  const { page, ctx, errors } = await openPage({ width: 390 })
  await page.selectOption('[data-testid="start-weekend"]', '2027-01-09')
  const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
  ck('no horizontal overflow at 390px', over <= 0, `overflow ${over}px`)
  const cardOver = await card(page).evaluate((el) => el.scrollWidth - el.clientWidth)
  ck('card itself does not overflow at 390px', cardOver <= 0, `overflow ${cardOver}px`)
  if (SHOTS) await card(page).screenshot({ path: `${SHOTS}/fantasy-start-390.png` })
  ck('no page errors', errors.length === 0, errors.join(' | '))
  await ctx.close()
}

await browser.close()
console.log(`\n${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
