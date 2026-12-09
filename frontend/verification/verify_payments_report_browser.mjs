// Drives the REAL BetterAdmin > Payments report (/admin/clubhouse/payments/report) in Chromium with the API
// stubbed at the network layer.
//   * it opens on this month and asks for exactly that
//   * the rows show date, player and team, what was paid and its reference, tier, balance owing, amount, fee, net
//   * the periods (this week, this month, this season, a date range) each ask for exactly their period; a
//     custom range asks nothing until both dates are set
//   * the player name and the team filters send what was typed and picked (the name only after a pause)
//   * a card payment whose fee is pending says so and the totals say how many are left out of the net
//   * Export CSV downloads the rows with a formula-looking cell made safe
//   * a refused request shows the server's sentence; an empty period says so
//   * 390px: cards instead of the table, no sideways overflow
//
//   npx vite preview --port 5199 &    CHROMIUM_PATH=... node verify_payments_report_browser.mjs
import { chromium } from 'playwright'
import fs from 'node:fs'

const BASE = process.env.APP_URL || 'http://localhost:5199'
const SHOT = process.env.SHOT_DIR || '/tmp'
let PASS = 0, FAIL = 0
const check = (label, cond, detail = '') => {
  if (cond) { PASS++; console.log(`  ok   ${label}`) } else { FAIL++; console.log(`  FAIL ${label}  ${detail}`) }
}
const safe = async (label, fn) => { try { await fn() } catch (e) { check(`${label}: step could not run`, false, String(e.message).split('\n').slice(0, 4).join(' | ')) } }
const json = (r, body, status = 200) => r.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })
const overflow = (page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
const norm = (s) => s.replace(/\s+/g, ' ').trim()

const ME = { id: 'u-1', username: 'admin', email: 'a@b.c', role: 'club_admin', organisation_id: 'o1', club_slug: 'gisborne', capabilities: ['*'], entitlements: { modules: ['select', 'fees', 'comms', 'merch', 'crm', 'admin'], core_live: true, status: 'active' } }
const ROWS = [
  { id: 'card:1', category: 'fees_fines', category_label: 'Fees and fines', date: '2026-11-28', player_id: 'p1', player: 'Sam Sledge', teams: ['1st XI'], tier: 'Senior', reference: 'pi_3Qabc', description: 'Membership, Fines: 1st XI', method: 'Stripe', card: true, amount: 80, fee: 2.15, net: 77.85, fee_pending: false, balance_owing: 0 },
  { id: 'card:2', category: 'fees_fines', category_label: 'Fees and fines', date: '2026-11-27', player_id: 'p2', player: 'Bea Bowler', teams: ['1st XI', '3rd XI'], tier: 'Senior', reference: 'order_9z', description: 'Fines: 1st XI', method: 'Square', card: true, amount: 12, fee: null, net: null, fee_pending: true, balance_owing: 10 },
  { id: 'fee:3', category: 'fees_fines', category_label: 'Fees and fines', date: '2026-11-26', player_id: null, player: '=HYPERLINK("x")', teams: [], tier: null, reference: 'CBA 8812', description: 'Membership · cash at the bar', method: 'EFT', card: false, amount: 40, fee: 0, net: 40, fee_pending: false, balance_owing: 60 },
]
const TOTALS = { count: 3, gross: 132, fees: 2.15, net: 117.85, pending_count: 1, pending_amount: 12 }
const TEAMS = [{ id: 't1', name: '1st XI' }, { id: 't2', name: '3rd XI' }]
const period = (key, label) => ({ key, label, start: '2026-11-01', end: '2026-11-30' })

async function reportPage(browser, { width = 1280, rows = ROWS, totals = TOTALS, fail = null } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height: 900 }, isMobile: width < 500, hasTouch: width < 500, acceptDownloads: true })
  const page = await ctx.newPage()
  page.setDefaultTimeout(8000)
  const errors = [], calls = []
  page.on('pageerror', (e) => errors.push(e.message))
  await page.route('**/api/**', (r) => json(r, {}))
  await page.route('**/api/auth/me', (r) => json(r, ME))
  await page.route('**/api/club-admin/settings', (r) => json(r, { name: 'Gisborne CC', short_name: 'Gisborne' }))
  await page.route(/\/api\/club-admin\/payments\/report(\?.*)?$/, (r) => {
    const q = Object.fromEntries(new URL(r.request().url()).searchParams.entries())
    calls.push(q)
    if (fail) return json(r, { detail: fail }, 422)
    return json(r, { rows, totals, teams: TEAMS, truncated: false, period: period(q.period || 'this_month', q.period === 'this_week' ? 'This week' : 'This month') })
  })
  await page.goto(`${BASE}/admin/clubhouse/payments/report`, { waitUntil: 'domcontentloaded' })
  return { ctx, page, calls, errors }
}

const run = async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH || undefined, args: ['--no-sandbox'] })

  await safe('desktop', async () => {
    console.log('\n── The payments report, desktop ──')
    const { ctx, page, calls, errors } = await reportPage(browser)
    await page.locator('[data-report-table]').waitFor()
    check('it opens on this month and asks for exactly that', calls.length === 1 && JSON.stringify(calls[0]) === JSON.stringify({ period: 'this_month' }), JSON.stringify(calls))
    const t = norm(await page.locator('[data-report-table]').innerText())
    check('a row shows the date, player, team, what it was and its reference', /28 Nov 2026/.test(t) && /Sam Sledge/.test(t) && /1st XI/.test(t) && /Stripe · Membership, Fines: 1st XI/.test(t) && /pi_3Qabc/.test(t), t.slice(0, 300))
    check('the membership tier, the balance owing and the amount are there', /Senior/.test(t) && /\$60\.00/.test(t) && /\$80\.00/.test(t), t.slice(0, 400))
    check('the merchant fee and the net are there for a card payment', /\$2\.15/.test(t) && /\$77\.85/.test(t), t.slice(0, 400))
    check('a fee not posted yet reads pending, not $0.00', (await page.locator('[data-payment-row="card:2"]').locator('xpath=ancestor::div[contains(@class,"grid")][1]').innerText()).toLowerCase().includes('pending'))
    const tot = norm(await page.locator('[data-report-totals]').innerText())
    check('totals: payments, received, merchant fees, net to the club', /3\s*PAYMENTS/i.test(tot) && /\$132\.00/.test(tot) && /\$2\.15/.test(tot) && /\$117\.85/.test(tot), tot)
    check('and the pending count is explained', /1 card payment \(\$12\.00\) still waiting for the processor to post the fee/.test(norm(await page.locator('[data-fees-pending]').innerText())))
    check('three rows, no card list on desktop', (await page.locator('[data-report-table] [data-payment-row]').count()) === 3 && (await page.locator('[data-report-cards]').isHidden()))

    await page.getByRole('button', { name: 'This week' }).click()
    await page.waitForTimeout(250)
    check('This week asks for exactly this week', JSON.stringify(calls.at(-1)) === JSON.stringify({ period: 'this_week' }), JSON.stringify(calls.at(-1)))
    await page.getByRole('button', { name: 'This season' }).click()
    await page.waitForTimeout(250)
    check('This season asks for this season', calls.at(-1).period === 'this_season', JSON.stringify(calls.at(-1)))
    const before = calls.length
    await page.getByRole('button', { name: 'Date range' }).click()
    await page.waitForTimeout(250)
    check('a date range asks for nothing until both dates are set, and says so', calls.length === before && /Pick both dates/.test(await page.locator('[data-custom-range]').innerText()))
    await page.getByLabel('From date').fill('2026-10-01')
    await page.waitForTimeout(250)
    check('one date is still nothing', calls.length === before)
    await page.getByLabel('To date').fill('2026-10-31')
    await page.waitForTimeout(300)
    check('both dates: the request carries the range', JSON.stringify(calls.at(-1)) === JSON.stringify({ period: 'custom', start: '2026-10-01', end: '2026-10-31' }), JSON.stringify(calls.at(-1)))

    const n = calls.length
    await page.locator('[data-filter-name]').pressSequentially('sam', { delay: 40 })
    await page.waitForTimeout(700)
    check('the name filter sends what was typed, once, after a pause', calls.length === n + 1 && calls.at(-1).q === 'sam', `${calls.length - n} ${JSON.stringify(calls.at(-1))}`)
    await page.locator('[data-filter-team]').selectOption('t1')
    await page.waitForTimeout(300)
    check('the team filter sends the team', calls.at(-1).team_id === 't1' && calls.at(-1).q === 'sam', JSON.stringify(calls.at(-1)))
    await page.getByLabel('Card payments only').check()
    await page.waitForTimeout(300)
    check('card payments only sends card_only', calls.at(-1).card_only === 'true', JSON.stringify(calls.at(-1)))
    check('every filter together in one request', JSON.stringify(calls.at(-1)) === JSON.stringify({ period: 'custom', start: '2026-10-01', end: '2026-10-31', q: 'sam', team_id: 't1', card_only: 'true' }), JSON.stringify(calls.at(-1)))
    check('the team picker offers the club\'s teams', (await page.locator('[data-filter-team] option').allInnerTexts()).join('|') === 'All teams|1st XI|3rd XI')

    const [dl] = await Promise.all([page.waitForEvent('download'), page.locator('[data-export-csv]').click()])
    const csv = fs.readFileSync(await dl.path(), 'utf8')
    check('Export CSV names the period and has a header row', /^\ufeff"?Payments report/.test(csv) && /Date,Type,Paid by,Teams,Description,Reference,Method,Membership tier,Balance owing now,Amount,Merchant fee,Net received/.test(csv), JSON.stringify(csv.slice(0, 500)))
    check('a card row has its amount, fee and net', /2026-11-28,Fees and fines,Sam Sledge,1st XI,"Membership, Fines: 1st XI",pi_3Qabc,Stripe,Senior,0\.00,80\.00,2\.15,77\.85/.test(csv), csv)
    check('a pending fee exports as pending, not zero', /order_9z,Square,Senior,10\.00,12\.00,pending,pending/.test(csv), csv)
    check('a cell that starts with = is quoted as text so a spreadsheet will not run it', /,'=HYPERLINK/.test(csv) || /'=HYPERLINK/.test(csv), csv)
    check('the file name carries the dates', /payments-2026-11-01-to-2026-11-30\.csv/.test(dl.suggestedFilename()), dl.suggestedFilename())
    check('no script errors', errors.length === 0, errors.join('; '))
    await ctx.close()
  })

  await safe('empty and refused', async () => {
    const empty = await reportPage(browser, { rows: [], totals: { count: 0, gross: 0, fees: 0, net: 0, pending_count: 0, pending_amount: 0 } })
    await empty.page.getByText('No payments in this period').waitFor()
    check('an empty period says so, and there is nothing to export', (await empty.page.locator('[data-export-csv]').count()) === 0)
    await empty.ctx.close()
    const bad = await reportPage(browser, { fail: 'Pick up to three years at a time.' })
    await bad.page.getByText('Pick up to three years at a time.').waitFor()
    check('a refused request shows the server\'s sentence', true)
    await bad.ctx.close()
  })

  await safe('phone', async () => {
    console.log('\n── The payments report, 390px ──')
    const { ctx, page } = await reportPage(browser, { width: 390 })
    await page.locator('[data-report-cards]').waitFor()
    check('a phone gets a card per payment, not the wide table', (await page.locator('[data-report-cards] [data-payment-row]').count()) === 3 && (await page.locator('[data-report-table]').isHidden()))
    const card = norm(await page.locator('[data-report-cards] [data-payment-row="card:2"]').innerText())
    check('a card shows the player, teams, method, reference, tier, fee and what they owe', /Bea Bowler/.test(card) && /1st XI, 3rd XI/.test(card) && /Square/.test(card) && /order_9z/.test(card) && /Tier: Senior/.test(card) && /Fee: pending/.test(card) && /Owes now: \$10\.00/.test(card), card)
    check('390px: no sideways overflow', (await overflow(page)) <= 0, String(await overflow(page)))
    await page.screenshot({ path: `${SHOT}/payments-report-390.png`, fullPage: true })
    await ctx.close()
    const wide = await reportPage(browser, { width: 1280 })
    await wide.page.locator('[data-report-table]').waitFor()
    await wide.page.screenshot({ path: `${SHOT}/payments-report-1280.png`, fullPage: true })
    await wide.ctx.close()
  })

  await browser.close()
  console.log(`\n${PASS} passed, ${FAIL} failed`)
  process.exit(FAIL ? 1 : 0)
}
run().catch((e) => { console.error(e); process.exit(1) })
