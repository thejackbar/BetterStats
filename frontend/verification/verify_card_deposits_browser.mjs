// Drives the REAL BetterAdmin screens in Chromium with the API stubbed at the network layer: card deposits.
//   A. Card deposits (/admin/clubhouse/payments/deposits)
//      * opens on this month and asks for exactly that; the processor filter and periods ask for theirs
//      * each deposit: arrival date, processor and reference, status, player payments, card payments, fees,
//        what reached the bank, and whether its lines add up
//      * opening a deposit lists each player payment (who, what for, gross less fee, net) and anything else in it
//        ("Not from BetterCricket"), with totals that tie to the bank; a deposit that does not tie says by how much
//      * a manual Stripe payout says it cannot be itemised; a Square connection without the permission says to reconnect
//      * the first visit for a club reads the deposits once by itself; Refresh reads again
//      * 390px: cards, and the detail drawer fits
//   B. Payments report: the Deposit column (deposited, in transit, awaiting), linking to the deposit
//
//   npx vite preview --port 5199 &    CHROMIUM_PATH=... node verify_card_deposits_browser.mjs
import { chromium } from 'playwright'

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

const ME = { id: 'u-1', username: 'admin', email: 'a@b.c', role: 'club_admin', organisation_id: 'o1', club_slug: 'applecross', capabilities: ['*'], entitlements: { modules: ['select', 'fees', 'comms', 'merch', 'crm', 'admin'], core_live: true, status: 'active' } }
const DEPOSITS = [
  { id: 'd2', provider: 'stripe', reference: 'po_2', status: 'in_transit', arrival_date: '2026-12-05', amount: 58.5, currency: 'AUD', lines_status: 'complete', charges: 60, fees: 1.3, refunds: -0.2, other: 0, net: 58.5, bc_payments: 1, by_category: { Events: 1 }, other_charges: 0, lines: 2, ties: true },
  { id: 'd3', provider: 'stripe', reference: 'po_manual', status: 'paid', arrival_date: '2026-12-01', amount: 20, currency: 'AUD', lines_status: 'unavailable', charges: 0, fees: 0, refunds: 0, other: 0, net: 0, bc_payments: 0, by_category: {}, other_charges: 0, lines: 0, ties: null },
  { id: 'd1', provider: 'stripe', reference: 'po_1', status: 'paid', arrival_date: '2026-11-27', amount: 104.41, currency: 'AUD', lines_status: 'complete', charges: 107, fees: 2.59, refunds: 0, other: 0, net: 104.41, bc_payments: 1, by_category: { 'Fees and fines': 1 }, other_charges: 1, lines: 2, ties: true },
]
const LIST = (over = {}) => ({
  deposits: DEPOSITS, totals: { count: 3, amount: 182.91, charges: 167, fees: 3.89 },
  awaiting: { count: 2, amount: 50, by_category: { 'Fees and fines': { count: 1, amount: 15 }, Merchandise: { count: 1, amount: 35 } } },
  connections: { stripe: { connected: true, last_read: '2026-12-07T21:00:00Z' }, square: { connected: true, can_read: true, last_read: '2026-12-07T21:00:00Z' }, never_read: false },
  period: { key: 'this_month', label: 'This month', start: '2026-12-01', end: '2026-12-31' }, ...over,
})
const DETAIL = {
  d1: { id: 'd1', provider: 'stripe', reference: 'po_1', status: 'paid', arrival_date: '2026-11-27', amount: 104.41, lines_status: 'complete', charges: 107, fees: 2.59, refunds: 0, other: 0, net: 104.41, ties: true, difference: 0,
    lines: [
      { id: 'l1', kind: 'charge', kind_label: 'Card payment', gross: 80, fee: 1.59, net: 78.41, reference: 'pi_sam', ours: true, category: 'Fees and fines', payer: 'Sam Sledge', player_id: 'p1', what: 'Membership, Fines: 1st XI', description: null },
      { id: 'l2', kind: 'charge', kind_label: 'Card payment', gross: 27, fee: 1, net: 26, reference: 'pi_raffle', ours: false, category: null, payer: null, player_id: null, what: null, description: 'Raffle tickets' },
    ] },
  d2: { id: 'd2', provider: 'stripe', reference: 'po_2', status: 'in_transit', arrival_date: '2026-12-05', amount: 58.5, lines_status: 'complete', charges: 60, fees: 1.3, refunds: -0.2, other: 0, net: 58.7, ties: false, difference: -0.2,
    lines: [{ id: 'l3', kind: 'charge', kind_label: 'Card payment', gross: 60, fee: 1.3, net: 58.7, reference: 'pi_ivy', ours: true, category: 'Events', payer: 'Ivy Visitor', player_id: null, what: 'Event: Presentation night', description: null }] },
  d3: { id: 'd3', provider: 'stripe', reference: 'po_manual', status: 'paid', arrival_date: '2026-12-01', amount: 20, lines_status: 'unavailable', charges: 0, fees: 0, refunds: 0, other: 0, net: 0, ties: null, difference: null, lines: [] },
}

async function depositsPage(browser, { width = 1280, list = LIST(), search = '' } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height: 900 }, isMobile: width < 500, hasTouch: width < 500 })
  const page = await ctx.newPage()
  page.setDefaultTimeout(8000)
  const errors = [], calls = [], refreshes = []
  const state = { list }
  page.on('pageerror', (e) => errors.push(e.message))
  await page.route('**/api/**', (r) => json(r, {}))
  await page.route('**/api/auth/me', (r) => json(r, ME))
  await page.route('**/api/club-admin/settings', (r) => json(r, { name: 'Applecross CC', short_name: 'Applecross' }))
  await page.route(/\/api\/club-admin\/payments\/deposits(\?.*)?$/, (r) => {
    calls.push(Object.fromEntries(new URL(r.request().url()).searchParams.entries()))
    return json(r, state.list)
  })
  await page.route(/\/api\/club-admin\/payments\/deposits\/refresh$/, (r) => { refreshes.push(r.request().method()); return json(r, { result: { stripe: { payouts: 3, read: 1 }, square: null } }) })
  await page.route(/\/api\/club-admin\/payments\/deposits\/(d\d)$/, (r) => json(r, DETAIL[new URL(r.request().url()).pathname.split('/').pop()]))
  await page.goto(`${BASE}/admin/clubhouse/payments/deposits${search}`, { waitUntil: 'domcontentloaded' })
  return { ctx, page, calls, refreshes, errors, state }
}

const run = async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH || undefined, args: ['--no-sandbox'] })

  await safe('A. list', async () => {
    console.log('\n── A. Card deposits ──')
    const { ctx, page, calls, refreshes, errors } = await depositsPage(browser)
    await page.locator('[data-deposits-table]').waitFor()
    check('it opens on this month and asks for exactly that', JSON.stringify(calls[0]) === JSON.stringify({ period: 'this_month' }), JSON.stringify(calls))
    check('a club already read is not read again by itself', refreshes.length === 0)
    const t = norm(await page.locator('[data-deposits-table]').innerText())
    check('each deposit shows its date, processor, reference, status and what reached the bank', /27 Nov 2026/.test(t) && /po_1/.test(t) && /\$104\.41/.test(t) && /IN TRANSIT/i.test(t), t.slice(0, 300))
    check('payments carried and other charges, card payments and fees', /1 \+ 1 other/.test(t) && /\$107\.00/.test(t) && /\$2\.59/.test(t), t.slice(0, 500))
    check('each deposit says what its BetterCricket payments were for, whoever paid', /Fees and fines 1/.test(t) && /Events 1/.test(t), t.slice(0, 500))
    check('a deposit whose lines add up says so; a manual payout says it is not itemised', (await page.locator('[data-deposits-table] [data-tie="yes"]').count()) === 2 && /Not itemised/.test(t), t)
    const st = norm(await page.locator('[data-deposit-stats]').innerText())
    check('totals: deposits, paid into the bank, card payments, fees', /3\s*DEPOSITS/i.test(st) && /\$182\.91/.test(st) && /\$167\.00/.test(st) && /\$3\.89/.test(st), st)
    const aw = norm(await page.locator('[data-awaiting]').innerText())
    check('card payments not paid out yet are counted, by what they were for', /2 card payments \(\$50\.00\) not paid out in a deposit yet \(Fees and fines 1, Merchandise 1\)\./.test(aw), aw)
    check('it says when the processors were last read', /Last read from the processors/.test(await page.locator('[data-last-read]').innerText()))

    await page.locator('[data-deposits-table] [data-deposit-row="po_1"]').click()
    await page.locator('[data-deposit-detail] [data-line="pi_sam"]').waitFor()
    check('opening a deposit puts it in the address so it can be shared', /deposit=d1/.test(page.url()), page.url())
    const det = norm(await page.locator('[data-deposit-detail]').innerText())
    check('the payment names who paid, its category, what it paid, gross less fee, and net', /Sam Sledge Fees and fines/.test(det) && /Card payment · Membership, Fines: 1st XI/.test(det) && /\$80\.00 less \$1\.59/.test(det) && /\$78\.41/.test(det), det.slice(0, 500))
    check('anything else in it is labelled Not from BetterCricket, with the processor\'s description', /Not from BetterCricket/.test(det) && /Raffle tickets/.test(det), det)
    check('totals in the drawer tie to the bank', /Lines add up to \$104\.41/.test(det) && /Paid into the bank \$104\.41/.test(det) && !/differ from the deposit/.test(det), det)
    await page.getByRole('button', { name: 'Close' }).click()
    check('Close puts the list back', (await page.locator('[data-deposit-detail]').count()) === 0 && !/deposit=/.test(page.url()))

    await page.locator('[data-deposits-table] [data-deposit-row="po_2"]').click()
    await page.locator('[data-deposit-detail] [data-line="pi_ivy"]').waitFor()
    const det2 = norm(await page.locator('[data-deposit-detail]').innerText())
    check('a deposit that does not add up says by how much', /differ from the deposit by -\$0\.20/.test(det2))
    check('an event ticket bought by someone outside the club names the guest and the event', /Ivy Visitor Events/.test(det2) && /Card payment · Event: Presentation night/.test(det2) && !/Not from BetterCricket/.test(det2), det2)
    await page.getByRole('button', { name: 'Close' }).click()
    await page.locator('[data-deposits-table] [data-deposit-row="po_manual"]').click()
    await page.locator('[data-deposit-detail]').getByText('does not list what this deposit contained').waitFor()
    check('a manual Stripe payout explains why it cannot be itemised', true)
    await page.getByRole('button', { name: 'Close' }).click()

    await page.getByRole('button', { name: 'Square', exact: true }).click()
    await page.waitForTimeout(300)
    check('the processor filter asks for its deposits', calls.at(-1).provider === 'square', JSON.stringify(calls.at(-1)))
    await page.getByRole('button', { name: 'Last month' }).click()
    await page.waitForTimeout(300)
    check('a period asks for that period, keeping the filter', JSON.stringify(calls.at(-1)) === JSON.stringify({ period: 'last_month', provider: 'square' }), JSON.stringify(calls.at(-1)))
    await page.locator('[data-refresh]').click()
    await page.waitForTimeout(400)
    check('Refresh reads the deposits again (POST) and reloads the list', refreshes.length === 1 && refreshes[0] === 'POST' && calls.length >= 4, JSON.stringify({ refreshes, n: calls.length }))
    check('no script errors', errors.length === 0, errors.join('; '))
    await ctx.close()
  })

  await safe('A. first visit, reconnect, deep link', async () => {
    const first = await depositsPage(browser, { list: LIST({ deposits: [], totals: { count: 0, amount: 0, charges: 0, fees: 0 }, connections: { stripe: { connected: true, last_read: null }, square: { connected: true, can_read: false, last_read: null }, never_read: true } }) })
    await first.page.getByText('No deposits arrived in this period').waitFor()
    await first.page.waitForTimeout(500)
    check('the first visit for a club reads its deposits once by itself', first.refreshes.length === 1, String(first.refreshes.length))
    check('a Square connection without the permission is told to reconnect', /Reconnect Square/.test(await first.page.locator('[data-square-reconnect]').innerText()))
    await first.ctx.close()

    const deep = await depositsPage(browser, { search: '?deposit=d1' })
    await deep.page.locator('[data-deposit-detail] [data-line="pi_sam"]').waitFor()
    check('a link with ?deposit= opens that deposit straight away', true)
    await deep.ctx.close()
  })

  await safe('A. phone', async () => {
    const { ctx, page } = await depositsPage(browser, { width: 390 })
    await page.locator('[data-deposits-cards]').waitFor()
    check('a phone gets a card per deposit, not the wide table', (await page.locator('[data-deposits-cards] [data-deposit-row]').count()) === 3 && (await page.locator('[data-deposits-table]').isHidden()))
    check('390px: no sideways overflow', (await overflow(page)) <= 0, String(await overflow(page)))
    await page.screenshot({ path: `${SHOT}/deposits-390.png`, fullPage: true })
    await page.locator('[data-deposits-cards] [data-deposit-row="po_1"]').click()
    await page.locator('[data-deposit-detail] [data-line="pi_sam"]').waitFor()
    const box = await page.locator('[data-deposit-detail]').boundingBox()
    check('the deposit drawer fits the phone', box && box.width <= 390 && (await overflow(page)) <= 0, JSON.stringify(box))
    await page.waitForTimeout(600) // the drawer slides in
    await page.screenshot({ path: `${SHOT}/deposit-detail-390.png` })
    await ctx.close()
    const wide = await depositsPage(browser)
    await wide.page.locator('[data-deposits-table]').waitFor()
    await wide.page.screenshot({ path: `${SHOT}/deposits-1280.png`, fullPage: true })
    await wide.page.locator('[data-deposits-table] [data-deposit-row="po_1"]').click()
    await wide.page.locator('[data-deposit-detail] [data-line="pi_sam"]').waitFor()
    await wide.page.waitForTimeout(600)
    await wide.page.screenshot({ path: `${SHOT}/deposit-detail-1280.png` })
    await wide.ctx.close()
  })

  await safe('B. payments report deposit column', async () => {
    console.log('\n── B. Payments report: Deposit column ──')
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 } })
    const page = await ctx.newPage()
    page.setDefaultTimeout(8000)
    const rows = [
      { id: 'card:1', date: '2026-11-23', player_id: 'p1', player: 'Sam Sledge', teams: ['1st XI'], tier: 'Senior', reference: 'pi_sam', description: 'Membership', method: 'Stripe', card: true, amount: 80, fee: 1.59, net: 78.41, fee_pending: false, balance_owing: 0, is_player: true, category: 'fees_fines', category_label: 'Fees and fines',
        deposit_status: 'deposited', deposits: [{ id: 'd1', provider: 'stripe', reference: 'po_1', status: 'paid', kind: 'charge', arrival_date: '2026-11-27' }] },
      { id: 'card:2', date: '2026-12-02', player_id: 'p2', player: 'Bea Bowler', teams: [], tier: null, reference: 'pi_bea', description: 'Match fees', method: 'Stripe', card: true, amount: 60, fee: 1.3, net: 58.7, fee_pending: false, balance_owing: 0, is_player: true, category: 'fees_fines', category_label: 'Fees and fines',
        deposit_status: 'in_transit', deposits: [{ id: 'd2', provider: 'stripe', reference: 'po_2', status: 'in_transit', kind: 'charge', arrival_date: '2026-12-05' }] },
      { id: 'card:3', date: '2026-12-07', player_id: 'p2', player: 'Bea Bowler', teams: [], tier: null, reference: 'pi_new', description: 'Fines', method: 'Stripe', card: true, amount: 15, fee: null, net: null, fee_pending: true, balance_owing: 0, is_player: true, category: 'fees_fines', category_label: 'Fees and fines', deposit_status: 'awaiting', deposits: [] },
      { id: 'fee:4', date: '2026-12-01', player_id: 'p1', player: 'Sam Sledge', teams: [], tier: 'Senior', reference: '', description: 'Membership', method: 'Cash', card: false, amount: 20, fee: 0, net: 20, fee_pending: false, balance_owing: 0, is_player: true, category: 'fees_fines', category_label: 'Fees and fines', deposit_status: null, deposits: [] },
      // A shop customer the club has no player or member record for: no teams, no tier, no balance.
      { id: 'merch:5', date: '2026-12-03', player_id: null, player: 'Gail Guest', teams: [], tier: null, reference: 'pi_merch', description: 'Merch shop order', method: 'Stripe', card: true, amount: 35, fee: null, net: null, fee_pending: true, balance_owing: null, is_player: false, category: 'merch', category_label: 'Merchandise', deposit_status: 'awaiting', deposits: [] },
    ]
    const CATS = [{ key: 'fees_fines', label: 'Fees and fines' }, { key: 'events', label: 'Events' }, { key: 'merch', label: 'Merchandise' }, { key: 'teamwear', label: 'Teamwear' }]
    const reportCalls = []
    await page.route('**/api/**', (r) => json(r, {}))
    await page.route('**/api/auth/me', (r) => json(r, ME))
    await page.route(/\/api\/club-admin\/payments\/report(\?.*)?$/, (r) => { reportCalls.push(Object.fromEntries(new URL(r.request().url()).searchParams.entries())); return json(r, { rows, totals: { count: 5, gross: 210, fees: 2.89, net: 157.11, pending_count: 2, pending_amount: 50 }, teams: [], categories: CATS, truncated: false, period: { key: 'this_month', label: 'This month', start: '2026-12-01', end: '2026-12-31' } }) })
    await page.route(/\/api\/club-admin\/payments\/deposits(\?.*)?$/, (r) => json(r, LIST()))
    await page.route(/\/api\/club-admin\/payments\/deposits\/(d\d)$/, (r) => json(r, DETAIL[new URL(r.request().url()).pathname.split('/').pop()]))
    await page.goto(`${BASE}/admin/clubhouse/payments/report`, { waitUntil: 'domcontentloaded' })
    await page.locator('[data-report-table]').waitFor()
    const status = async (n) => page.locator('[data-report-table] [data-deposit-status]').nth(n)
    check('Sam\'s payment shows the date of the deposit that carried it', /27 Nov 2026/.test(await (await status(0)).innerText()) && (await (await status(0)).getAttribute('data-deposit-status')) === 'deposited')
    check('Bea\'s shows its deposit is still on its way', /Arrives 5 Dec 2026/.test(await (await status(1)).innerText()))
    check('a payment not yet paid out says Awaiting deposit', /Awaiting deposit/.test(await (await status(2)).innerText()))
    check('a cash payment has no deposit', (await page.locator('[data-report-table] [data-deposit-status]').count()) === 4)
    const table = norm(await page.locator('[data-report-table]').innerText())
    check('the payer column is headed Paid by, not Player', /paid by/i.test(table) && !/\bplayer\b/i.test(table.slice(0, 80)), table.slice(0, 120))
    const gail = norm(await page.locator('[data-report-table] [data-payment-row="merch:5"]').locator('xpath=ancestor::*[@role="row" or contains(@class,"grid")][1]').innerText())
    check('a shop customer with no player record is listed, labelled Merchandise, with no tier or balance', /Gail Guest/.test(gail) && /Merchandise/.test(gail) && /- - \$35\.00/.test(gail), gail)
    check('each row says what it was for', (await page.locator('[data-report-table] [data-row-category]').count()) === 5)
    const evBtn = page.locator('[data-filter-category]').getByRole('button', { name: 'Events' })
    if (await evBtn.count()) {
      await evBtn.click()
      await page.waitForTimeout(300)
      check('the category filter asks for exactly that category', reportCalls.at(-1).category === 'events' && reportCalls.at(-1).period === 'this_month', JSON.stringify(reportCalls.at(-1)))
      await page.locator('[data-filter-category]').getByRole('button', { name: 'Everything' }).click()
      await page.waitForTimeout(300)
      check('Everything drops the category again', !('category' in reportCalls.at(-1)), JSON.stringify(reportCalls.at(-1)))
    } else {
      check('there is a filter for what the payment was for', false, 'no category filter on the screen')
    }
    const [dl] = await Promise.all([page.waitForEvent('download', { timeout: 4000 }).catch(() => null), page.locator('[data-export-csv]').click()])
    check('Export CSV downloads a file with a guest (no balance) in the rows', !!dl)
    const fs = await import('node:fs')
    const csv = dl ? fs.readFileSync(await dl.path(), 'utf8') : ''
    check('the CSV carries the deposit and its reference', /Deposit,Deposit reference/.test(csv) && /Deposited 27 Nov 2026,po_1/.test(csv) && /Awaiting deposit/.test(csv), csv.slice(0, 600))
    check('the CSV has a Type column and a Paid by column; a guest\'s balance is left blank', /Date,Type,Paid by,Teams/.test(csv) && /2026-12-03,Merchandise,Gail Guest,,Merch shop order,pi_merch,Stripe,,,35\.00,pending,pending,Awaiting deposit,/.test(csv), csv.slice(0, 900))
    await (await status(0)).locator('a').click()
    await page.locator('[data-deposit-detail] [data-line="pi_sam"]').waitFor()
    check('clicking the deposit date opens that deposit', /\/admin\/clubhouse\/payments\/deposits\?deposit=d1/.test(page.url()), page.url())
    await ctx.close()

    const phone = await browser.newContext({ viewport: { width: 390, height: 900 }, isMobile: true, hasTouch: true })
    const pp = await phone.newPage()
    pp.setDefaultTimeout(8000)
    await pp.route('**/api/**', (r) => json(r, {}))
    await pp.route('**/api/auth/me', (r) => json(r, ME))
    await pp.route(/\/api\/club-admin\/payments\/report(\?.*)?$/, (r) => json(r, { rows, totals: { count: 5, gross: 210, fees: 2.89, net: 157.11, pending_count: 2, pending_amount: 50 }, teams: [], categories: CATS, truncated: false, period: { key: 'this_month', label: 'This month', start: '2026-12-01', end: '2026-12-31' } }))
    await pp.goto(`${BASE}/admin/clubhouse/payments/report`, { waitUntil: 'domcontentloaded' })
    await pp.locator('[data-report-cards]').waitFor()
    const card = norm(await pp.locator('[data-report-cards] [data-payment-row="merch:5"]').innerText())
    check('390px: the guest\'s card names the category and leaves out tier and balance', /Merchandise/.test(card) && !/Owes now/.test(card) && !/Tier:/.test(card), card)
    check('390px: the report with the category filter does not overflow', (await overflow(pp)) <= 0, String(await overflow(pp)))
    await pp.screenshot({ path: `${SHOT}/payments-report-categories-390.png`, fullPage: true })
    await phone.close()
  })

  await browser.close()
  console.log(`\n${PASS} passed, ${FAIL} failed`)
  process.exit(FAIL ? 1 : 0)
}
run().catch((e) => { console.error(e); process.exit(1) })
