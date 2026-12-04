// Drives the REAL screens in Chromium with the API stubbed at the network layer: paying what you owe the
// club by card through the club's own merchant account.
//
//   A. The player's page (/avail/:token), Club admin section
//      * "Pay online" lists what is owing; unticking a line moves the total; the amount starts at all of it and
//        can be reduced to $1.00 or more (never over what is owed); a tap POSTs exactly {provider, keys, amount}
//        (amount only when the player changed it) and sends the browser to the payment page
//      * under $1 the buttons are off and the page says why; a refused call shows the server's sentence
//      * no offer from the server, no Pay online block (paired with the case where it shows)
//      * back from the payment page (?paid=stripe&payment=id): the page reads that payment back, says it
//        was received, reads what is owing again and cleans the address bar
//      * 390px: no sideways overflow
//   B. BetterSelect > Fines: the Fines master has NO card payment. The Paid modal is the manual one only,
//      whether or not the club has a merchant connected, and no card payment request is ever made
//   C. BetterAdmin > Payments: connect, finish setup, reconnect and location for the two merchants;
//      the exact request for each button; disconnect asks first; 390px
//
//   npx vite preview --port 5199 &    CHROMIUM_PATH=... node verify_online_player_payments_browser.mjs
import { chromium } from 'playwright'

const BASE = process.env.APP_URL || 'http://localhost:5199'
const SHOT = process.env.SHOT_DIR || '/tmp'
let PASS = 0, FAIL = 0
const check = (label, cond, detail = '') => {
  if (cond) { PASS++; console.log(`  ok   ${label}`) } else { FAIL++; console.log(`  FAIL ${label}  ${detail}`) }
}
const safe = async (label, fn) => { try { await fn() } catch (e) { check(`${label}: step could not run`, false, String(e.message).split('\n').slice(0, 4).join(' | ')) } }
const iso = (n) => { const d = new Date(); d.setDate(d.getDate() + n); return d.toISOString().slice(0, 10) }
const json = (r, body, status = 200) => r.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })
const overflow = (page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
const norm = (s) => s.replace(/\s+/g, ' ').trim()
const page_ = (url) => ({ status: 200, contentType: 'text/html', body: `<html><body data-stub="${url}">stub</body></html>` })

const CLUB = { name: 'Gisborne CC', logo_url: null, accent_color: null, primary_color: null }
const ME_PUBLIC = {
  club: CLUB, player: { id: 'p1', display_name: 'Sam Sledge' }, has_squad: true, squads: ['1st XI'], allow_maybe: true, week_names: {},
  dates: [{ date: iso(5), fixtures: [{ id: 'f1', opponent_name: 'Rovers', home_away: 'HOME', role: 'single', start_time: '13:00', venue: 'Main Oval', team_name: '1st XI', mine: true }] }],
  availability: { [iso(5)]: { status: 'AVAILABLE' } },
}
const FINES = [{ team_id: 't1', squad: '1st XI', fined: 27, paid: 7, owing: 20, pot: 35, weeks: [{ date: iso(-1), total: 20, items: [{ reason: 'Dropped catch', amount: 20 }] }], payments: [], how_to_pay: { account_name: 'Applecross Cricket Club', bsb: '066 102', account_number: '0090 4374' } }]
const OFFER = {
  providers: { stripe: true, square: true }, minimum: 1, total: 80,
  lines: [{ key: 'membership', kind: 'membership', label: 'Membership', amount: 60 }, { key: 'fines:t1', kind: 'fines', team_id: 't1', label: 'Fines: 1st XI', amount: 20 }],
}
const profileFor = (over = {}) => ({
  club: CLUB, player: { id: 'p1', display_name: 'Sam Sledge' }, squads: ['1st XI'], squads_visible: true,
  selected: [], training: { upcoming: [], attended_8_weeks: 0, last_attended: null }, season: null,
  fees: { on_record: true, season: 'Summer 26/27', total_outstanding: 60, membership_outstanding: 60, match_fee_outstanding: 0, total_paid: 40, credit: 0, payments: [], how_to_pay: { account_name: 'Applecross Cricket Club', bsb: '066 102', account_number: '0090 4374' } },
  fines: FINES, modules: ['fees', 'fines'], pay_online: OFFER, ...over,
})

async function playerPage(browser, { width = 390, profile, search = '', payStatus = [] } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height: 900 }, isMobile: width < 500, hasTouch: width < 500 })
  await ctx.addInitScript(() => { try { localStorage.setItem('bs.playerpage.open', JSON.stringify({ availability: true, admin: true })) } catch (e) { /* none */ } })
  const page = await ctx.newPage()
  page.setDefaultTimeout(8000)
  const errors = [], wire = [], hits = { profile: 0, status: 0 }
  const state = { profile, payRefuse: null, payStatus: [...payStatus] }
  page.on('pageerror', (e) => errors.push(e.message))
  await page.route('**/api/**', (r) => json(r, {}))
  await page.route(/\/api\/public\/availability\/tok\/me\/profile(\?.*)?$/, (r) => { hits.profile++; return json(r, state.profile) })
  await page.route(/\/api\/public\/availability\/tok\/me\/pay$/, (r) => {
    wire.push({ path: '/me/pay', body: JSON.parse(r.request().postData() || '{}') })
    if (state.payRefuse) return json(r, { detail: state.payRefuse }, 409)
    return json(r, { id: 'pay-1', url: `${BASE}/__stub/pay-page`, amount: 80, provider: 'stripe', status: 'open' })
  })
  await page.route(/\/api\/public\/availability\/tok\/me\/pay\/pay-1$/, (r) => {
    hits.status++
    const s = state.payStatus.length ? state.payStatus.shift() : 'paid'
    return json(r, { id: 'pay-1', status: s, amount: 80, provider: 'stripe', url: null })
  })
  await page.route(/\/api\/public\/availability\/tok\/me(\?.*)?$/, (r) => json(r, ME_PUBLIC))
  await page.route(/\/api\/public\/availability\/tok$/, (r) => json(r, { club: CLUB, require_pin: true, players: [{ id: 'p1', display_name: 'Sam Sledge', has_phone: true }] }))
  await page.route('**/__stub/**', (r) => r.fulfill(page_(r.request().url())))
  await page.goto(`${BASE}/avail/tok${search}`)
  await page.locator('[data-groups]').waitFor({ timeout: 20000 })
  return { ctx, page, wire, hits, errors, state }
}

const ME = { id: 'u-1', username: 'admin', email: 'a@b.c', role: 'club_admin', organisation_id: 'o1', club_slug: 'gisborne', capabilities: ['*'], entitlements: { modules: ['select', 'fees', 'comms', 'merch', 'crm', 'admin'], core_live: true, status: 'active' } }
const D1 = iso(-8), D2 = iso(-1)
const squadPayload = () => ({
  squad: { id: 't1', name: '1st XI' },
  settings: { enabled: true, max_per_session: 30, payid: 'pay@gisborne.org', payid_name: '', account_name: '', bsb: '063-000', account_number: '', reference_hint: '', other_instructions: '' },
  types: [{ id: 'ty1', name: 'Dropped catch', amount: 5 }], archived_types: [], dates: [D2, D1],
  players: [
    { player_id: 'p1', name: 'Sam Sledge', in_squad: true, by_date: { [D1]: 10, [D2]: 7 }, fined: 17, paid: 10, owing: 7 },
    { player_id: 'p3', name: 'Ian Idle', in_squad: true, by_date: {}, fined: 0, paid: 0, owing: 0 },
  ],
  candidates: [], totals: { fined: 17, paid: 10, owing: 7 },
})

async function finesPage(browser, { width = 1280 } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height: 900 }, isMobile: width < 500, hasTouch: width < 500 })
  const page = await ctx.newPage()
  page.setDefaultTimeout(8000)
  const errors = [], wire = [], hits = { status: 0, squad: 0 }
  const state = { statuses: ['open', 'open', 'paid'] }
  page.on('pageerror', (e) => errors.push(e.message))
  await page.route('**/api/**', (r) => json(r, {}))
  await page.route('**/api/auth/me', (r) => json(r, ME))
  await page.route('**/api/club-admin/settings', (r) => json(r, { name: 'Gisborne CC', short_name: 'Gisborne' }))
  await page.route(/\/api\/fines\/squads$/, (r) => json(r, { squads: [{ id: 't1', name: '1st XI', enabled: true, owing: 7 }] }))
  await page.route(/\/api\/fines\/squads\/t1$/, (r) => { hits.squad++; return json(r, squadPayload()) })
  await page.route(/\/api\/fines\/squads\/t1\/session(\?.*)?$/, (r) => json(r, { date: D2, week_start: D2, week_end: D2, fixtures: [], players: [], existing: {} }))
  await page.route(/\/api\/fines\/squads\/t1\/report(\?.*)?$/, (r) => json(r, {
    squad: { id: 't1', name: '1st XI' }, from: null, to: null,
    summary: [{ player_id: 'p1', name: 'Sam Sledge', count: 2, fined: 17, paid: 10, owing_now: 7 }], sessions: [], payments: [],
    totals: { count: 2, fined: 17, paid: 10, owing_now: 7 }, truncated: false }))
  // Any call to a /fines/online route would be a card payment for the Fines master. It must never happen.
  await page.route(/\/api\/fines\/(online|squads\/t1\/online)/, (r) => { wire.push({ path: 'fines-online' }); return json(r, {}, 404) })
  await page.goto(`${BASE}/admin/betterselect/fines`, { waitUntil: 'domcontentloaded' })
  return { ctx, page, wire, hits, errors, state }
}

const paymentsStatus = (over = {}) => ({
  stripe: { configured: true, connected: false, details_submitted: false, charges_enabled: false, payouts_enabled: false },
  square: { configured: true, connected: false, environment: 'production', merchant_id: null, location_id: null, location_name: null, needs_location: false, needs_reconnect: false, can_take_payments: false },
  ready: { stripe: false, square: false, available: false }, open_links: {}, ...over,
})

async function paymentsPage(browser, { status, width = 1280, search = '' }) {
  const ctx = await browser.newContext({ viewport: { width, height: 900 }, isMobile: width < 500, hasTouch: width < 500 })
  const page = await ctx.newPage()
  page.setDefaultTimeout(8000)
  const errors = [], wire = []
  const state = { status }
  page.on('pageerror', (e) => errors.push(e.message))
  page.on('dialog', (d) => { wire.push({ dialog: d.message() }); d.accept() })
  await page.route('**/api/**', (r) => json(r, {}))
  await page.route('**/api/auth/me', (r) => json(r, ME))
  await page.route('**/api/club-admin/settings', (r) => json(r, { name: 'Gisborne CC', short_name: 'Gisborne' }))
  await page.route(/\/api\/club-admin\/payments\/status$/, (r) => json(r, state.status))
  await page.route(/\/api\/club-admin\/payments\/(stripe|square)\/[a-z-]+$/, (r) => {
    const u = new URL(r.request().url())
    const path = u.pathname.replace('/api/club-admin/payments/', '')
    wire.push({ path, method: r.request().method(), body: r.request().postData() ? JSON.parse(r.request().postData()) : null })
    if (path === 'stripe/connect') return json(r, { url: `${BASE}/__stub/stripe-onboarding` })
    if (path === 'stripe/dashboard-link') return json(r, { url: `${BASE}/__stub/stripe-dashboard` })
    return json(r, state.status)
  })
  await page.route(/\/api\/club-admin\/payments\/square\/locations$/, (r) => json(r, { locations: [{ id: 'L1', name: 'Clubrooms', status: 'ACTIVE' }, { id: 'L2', name: 'Canteen', status: 'ACTIVE' }] }))
  await page.route(/\/api\/club-admin\/payments\/square\/connect-url$/, (r) => { wire.push({ path: 'square/connect-url', method: 'GET' }); return json(r, { url: `${BASE}/__stub/square-authorise` }) })
  await page.route('**/__stub/**', (r) => r.fulfill(page_(r.request().url())))
  await page.goto(`${BASE}/admin/clubhouse/payments${search}`, { waitUntil: 'domcontentloaded' })
  return { ctx, page, wire, errors, state }
}

const run = async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH || undefined, args: ['--no-sandbox'] })

  // ── A. the player's page ──
  await safe('A. offer', async () => {
    console.log('\n── A. The player\'s page: Pay online ──')
    const { ctx, page, wire, errors } = await playerPage(browser, { profile: profileFor() })
    const block = page.locator('[data-pay-online]')
    await block.waitFor()
    const text = norm(await block.innerText())
    check('it lists what is owing, with the amounts', /Membership \$60\.00/.test(text) && /Fines: 1st XI \$20\.00/.test(text), text)
    check('and the total owing', /Total owing \$80\.00/.test(text), text)
    const amt = page.locator('[data-pay-amount]')
    check('the amount to pay now starts at the whole of what is owing', (await amt.inputValue()) === '80.00', await amt.inputValue())
    check('with both merchants on, one button each', (await page.locator('[data-pay-provider]').count()) === 2)
    check('the button carries the total', /Pay \$80\.00 by card/.test(await page.locator('[data-pay-provider="stripe"]').innerText()) && /Pay \$80\.00 with Square/.test(await page.locator('[data-pay-provider="square"]').innerText()), await page.locator('[data-pay-buttons]').innerText())
    await page.locator('[data-pay-line="fines:t1"] input').uncheck()
    check('unticking fines moves the total to 60.00 and the amount follows it', /Total owing \$60\.00/.test(norm(await page.locator('[data-pay-total]').innerText())) && (await amt.inputValue()) === '60.00', await amt.inputValue())
    await amt.fill('0.50')
    check('under $1.00 the buttons are off and it says why', (await page.locator('[data-pay-provider="stripe"]').isDisabled()) && /start at \$1\.00/.test(await page.locator('[data-pay-problem]').innerText()))
    await amt.fill('75')
    check('more than is owed is refused on the page, with the figure', (await page.locator('[data-pay-provider="stripe"]').isDisabled()) && /more than the \$60\.00 you owe/.test(await page.locator('[data-pay-problem]').innerText()), await page.locator('[data-pay-problem]').innerText())
    await amt.fill('abc')
    check('letters are not accepted into the box, and an emptied box is not the full amount', (await amt.inputValue()) === '' && (await page.locator('[data-pay-provider="stripe"]').isDisabled()) && /Enter an amount/.test(await page.locator('[data-pay-problem]').innerText()), await amt.inputValue())
    await amt.fill('25')
    check('25.00 is accepted and the button says so', !(await page.locator('[data-pay-provider="stripe"]').isDisabled()) && /Pay \$25\.00 by card/.test(await page.locator('[data-pay-provider="stripe"]').innerText()), await page.locator('[data-pay-provider="stripe"]').innerText())
    check('and it says what will still be owing', /still owe \$35\.00/.test(await page.locator('[data-pay-online]').innerText()))
    await page.locator('[data-pay-full]').click()
    check('Pay it all puts the full amount back', (await amt.inputValue()) === '60.00')
    await amt.fill('25')
    check('390px: no sideways overflow', (await overflow(page)) <= 0, String(await overflow(page)))
    await page.screenshot({ path: `${SHOT}/pay-online-390.png`, fullPage: true })
    await page.locator('[data-pay-provider="stripe"]').click()
    await page.waitForURL('**/__stub/pay-page')
    check('the tap sends the provider, the ticked keys and the amount the player chose', JSON.stringify(wire[0]?.body) === JSON.stringify({ provider: 'stripe', keys: ['membership'], amount: 25 }), JSON.stringify(wire));
    check('and the browser is sent to the payment page', page.url().endsWith('/__stub/pay-page'), page.url())
    check('no script errors', errors.length === 0, errors.join('; '))
    await ctx.close()
  })

  await safe('A. how to pay: two options', async () => {
    console.log('\n── A. How to pay: pay online, or manual bank transfer ──')
    const { ctx, page, errors } = await playerPage(browser, { profile: profileFor() })
    await page.locator('[data-pay-online]').waitFor()
    const sec = norm(await page.locator('[data-pay-online]').locator('xpath=ancestor::section[1]').innerText())
    check('one section called How to pay, with Pay online by card first', /^HOW TO PAY/i.test(sec) && /Pay online by card/.test(sec), sec.slice(0, 160))
    check('the manual transfer is a closed row with a caret, and says what it is', (await page.locator('[data-manual-toggle]').getAttribute('aria-expanded')) === 'false' && /Pay by manual bank transfer/.test(await page.locator('[data-manual-toggle]').innerText()))
    check('the bank details are NOT shown by default', !(await page.locator('[data-manual-panel]').isVisible()) && !(await page.getByText('0090 4374').first().isVisible().catch(() => false)))
    check('and the fees and fines modules no longer carry their own bank boxes', (await page.locator('[data-fees-how-to-pay]:visible, [data-how-to-pay]:visible').count()) === 0)
    await page.locator('[data-manual-toggle]').click()
    check('the caret opens it', (await page.locator('[data-manual-toggle]').getAttribute('aria-expanded')) === 'true' && (await page.locator('[data-manual-panel]').isVisible()))
    const panel = norm(await page.locator('[data-manual-panel]').innerText())
    check('it shows the bank details with Copy, named for what they pay (fees, and each squad\'s fines)', /Applecross Cricket Club/.test(panel) && /066 102/.test(panel) && /0090 4374/.test(panel) && /Fines: 1st XI/i.test(panel) && /Fees/i.test(panel) && /Copy/.test(panel), panel)
    await page.locator('[data-manual-toggle]').click()
    check('and the caret closes it again', !(await page.locator('[data-manual-panel]').isVisible()))
    check('no script errors', errors.length === 0, errors.join('; '))
    await ctx.close()
  })

  await safe('A. buttons far enough apart on a phone', async () => {
    const { ctx, page } = await playerPage(browser, { width: 390, profile: profileFor() })
    await page.locator('[data-pay-online]').waitFor()
    const a = await page.locator('[data-pay-provider="stripe"]').boundingBox()
    const b = await page.locator('[data-pay-provider="square"]').boundingBox()
    const gap = b.y - (a.y + a.height)
    check('two buttons: one under the other, each at least 48px tall and nearly the full width', a.height >= 48 && b.height >= 48 && a.width >= 280 && b.width >= 280 && Math.abs(a.x - b.x) < 2, JSON.stringify({ a, b }))
    check('with at least 36px clear between them (so a thumb cannot hit the wrong one)', gap >= 36, String(gap))
    check('and an "or" between them', /\bor\b/.test(norm(await page.locator('[data-pay-buttons]').innerText())))
    check('390px: no sideways overflow', (await overflow(page)) <= 0, String(await overflow(page)))
    await page.locator('[data-pay-online]').screenshot({ path: `${SHOT}/how-to-pay-390.png` })
    await ctx.close()
  })

  await safe('A. one thing owing: no tick box', async () => {
    const one = { ...OFFER, total: 60, lines: [{ key: 'match_day', kind: 'match_day', label: 'Match fees', amount: 60 }] }
    const { ctx, page } = await playerPage(browser, { profile: profileFor({ pay_online: one, fines: [], modules: ['fees'] }) })
    await page.locator('[data-pay-online]').waitFor()
    check('a single line has no tick box, and is named once with its figure', (await page.locator('[data-pay-line] input').count()) === 0 && /Match fees\s*\$60\.00/.test(norm(await page.locator('[data-pay-total]').innerText())))
    check('and says nothing about what is paid first', !/membership first/i.test(norm(await page.locator('[data-pay-online]').innerText())))
    await page.locator('[data-pay-amount]').fill('25')
    check('lowering the amount still works: what you will still owe, without the ordering sentence', /still owe \$35\.00/.test(await page.locator('[data-pay-online]').innerText()) && !/membership first/i.test(await page.locator('[data-pay-online]').innerText()))
    await ctx.close()
  })

  await safe('A. untouched amount', async () => {
    const { ctx, page, wire } = await playerPage(browser, { profile: profileFor() })
    await page.locator('[data-pay-provider="stripe"]').click()
    await page.waitForURL('**/__stub/pay-page')
    check('an amount the player did not touch is never sent, so the server pays what it says is owing', JSON.stringify(wire[0]?.body) === JSON.stringify({ provider: 'stripe', keys: ['membership', 'fines:t1'] }), JSON.stringify(wire))
    await ctx.close()
  })

  await safe('A. single merchant, small, refused', async () => {
    const one = { ...OFFER, providers: { stripe: false, square: true }, total: 0.5, lines: [{ key: 'fines:t1', kind: 'fines', team_id: 't1', label: 'Fines: 1st XI', amount: 0.5 }] }
    const { ctx, page, wire, state } = await playerPage(browser, { profile: profileFor({ pay_online: one }) })
    await page.locator('[data-pay-online]').waitFor()
    check('one merchant: one button, plainly "by card"', (await page.locator('[data-pay-provider]').count()) === 1 && /by card/.test(await page.locator('[data-pay-provider="square"]').innerText()))
    check('under $1 the button is off and the page says why', (await page.locator('[data-pay-provider="square"]').isDisabled()) && /start at \$1\.00/.test(await page.locator('[data-pay-online]').innerText()))
    check('and nothing was sent', wire.length === 0)
    await ctx.close()

    const r = await playerPage(browser, { profile: profileFor() })
    r.state.payRefuse = 'Card payment through Stripe isn\'t set up for this club.'
    await r.page.locator('[data-pay-provider="stripe"]').click()
    await r.page.locator('[data-pay-error]').waitFor()
    const errText = await r.page.locator('[data-pay-error]').innerText()
    check('a refused call shows the server\'s sentence and stays on the page', /isn.t set up for this club/.test(errText) && r.page.url().includes('/playerdash/tok'), `${errText} | ${r.page.url()}`)
    await r.ctx.close()
  })

  await safe('A. absent', async () => {
    const { ctx, page } = await playerPage(browser, { profile: profileFor({ pay_online: null }) })
    await page.locator('[data-fines-squad]').first().waitFor()
    check('the fines are shown (so the page did load) but there is no Pay online block', (await page.locator('[data-fines-squad]').count()) > 0 && (await page.locator('[data-pay-online]').count()) === 0)
    check('without card payment the bank details stay on show where they always were (no caret)', (await page.locator('[data-fees-how-to-pay]:visible').count()) === 1 && (await page.locator('[data-how-to-pay]:visible').count()) === 1 && (await page.locator('[data-manual-toggle]').count()) === 0)
    await ctx.close()
  })

  await safe('A. return', async () => {
    const { ctx, page, hits } = await playerPage(browser, { profile: profileFor(), search: '?paid=stripe&payment=pay-1', payStatus: ['open', 'paid'] })
    await page.locator('[data-details-notice]').filter({ hasText: 'Payment received' }).waitFor({ timeout: 15000 })
    check('it read the payment back until it settled (twice)', hits.status === 2, String(hits.status))
    check('and read what is owing again', hits.profile >= 2, String(hits.profile))
    check('the address bar is clean', !page.url().includes('payment='), page.url())
    await ctx.close()
  })

  // ── B. the Fines screen ──
  await safe('B. fines has no card payment', async () => {
    console.log('\n── B. BetterSelect > Fines: no card payment for the Fines master ──')
    const { ctx, page, wire, errors } = await finesPage(browser, {})
    await page.locator('[data-fines-tab="tracker"]').click()
    await page.locator('[data-fines-player="p1"]').getByRole('button', { name: 'Paid' }).locator('visible=true').click()
    await page.getByRole('dialog').waitFor()
    await page.waitForTimeout(500)
    check('the Paid modal is the manual one: amount, date, how, note, Record payment', (await page.getByRole('button', { name: 'Record payment' }).count()) === 1 && (await page.getByLabel('Amount').count()) >= 1)
    const text = norm(await page.getByRole('dialog').innerText())
    check('there is no card payment, QR code, Stripe or Square in it', !/card payment|take payment|stripe|square|qr/i.test(text) && (await page.locator('[data-card-payment], [data-card-qr]').count()) === 0, text)
    check('and no card payment request was made', wire.length === 0)
    check('no script errors', errors.length === 0, errors.join('; '))
    await ctx.close()
  })

  // ── C. BetterAdmin > Payments ──
  await safe('C. payments screen', async () => {
    console.log('\n── C. BetterAdmin > Payments ──')
    const fresh = await paymentsPage(browser, { status: paymentsStatus() })
    await fresh.page.locator('[data-merchant="stripe"]').waitFor()
    const t = norm(await fresh.page.locator('[data-payments]').innerText())
    check('nothing connected says so, for both', /Stripe\s*NOT CONNECTED/i.test(t) && /Square\s*NOT CONNECTED/i.test(t) && /No merchant connected/i.test(norm(await fresh.page.locator('body').innerText())), t.slice(0, 300))
    const notes = norm(await fresh.page.locator('[data-payments-notes]').innerText())
    check('the screen says fees may apply under the club\'s own agreement with Stripe or Square, and says nothing about BetterCricket fees',
      /Fees may apply under the club's own agreement with Stripe or Square, and are deducted from the payments they process for you\./.test(notes) && !/no fee|may introduce|per transaction|fee per payment/i.test(notes), notes)
    check('and explains that Stripe\'s page mentions BetterSports, the brand name behind BetterCricket, while the payments go to the club\'s account', /its page mentions BetterSports, which is the brand name behind BetterCricket/.test(notes) && /go to your account, not to BetterSports/.test(notes), notes)
    check('each panel mentions the processor\'s own fees', /fees Stripe charges under the club's own agreement/.test(t) && /fees Square charges under the club's own agreement/.test(t), t.slice(0, 600))
    check('the Stripe panel says it is the club\'s own account: you log in and approve', /own Stripe account/i.test(t) && /log in to Stripe/i.test(t), t.slice(0, 400))
    await fresh.page.getByRole('button', { name: 'Connect Stripe' }).click()
    await fresh.page.waitForURL('**/__stub/stripe-onboarding')
    check('Connect Stripe asks the server and goes to Stripe', fresh.wire.some((w) => w.path === 'stripe/connect' && w.method === 'POST'), JSON.stringify(fresh.wire))
    await fresh.ctx.close()

    const sq = await paymentsPage(browser, { status: paymentsStatus() })
    await sq.page.getByRole('button', { name: 'Connect Square' }).click()
    await sq.page.waitForURL('**/__stub/square-authorise')
    check('Connect Square asks for the authorise link and goes there', sq.wire.some((w) => w.path === 'square/connect-url'), JSON.stringify(sq.wire))
    await sq.ctx.close()

    const half = await paymentsPage(browser, { status: paymentsStatus({
      stripe: { configured: true, connected: true, details_submitted: false, charges_enabled: false, payouts_enabled: false },
      square: { configured: true, connected: true, environment: 'production', location_id: null, location_name: null, needs_location: true, needs_reconnect: false, can_take_payments: false } }) })
    await half.page.locator('[data-merchant="square"]').waitFor()
    const ht = norm(await half.page.locator('[data-payments]').innerText())
    check('Stripe linked but unfinished says Finish setup and points at the club\'s own Stripe dashboard', /Finish setup/i.test(ht) && /Open your Stripe dashboard/.test(ht) && (await half.page.getByRole('button', { name: 'Open Stripe dashboard' }).count()) === 1, ht.slice(0, 300))
    check('Square without a location says so', /Pick a location/i.test(ht))
    await half.page.getByLabel('Square location').selectOption('L2')
    await half.page.waitForTimeout(300)
    check('choosing a location sends it, with its name', half.wire.some((w) => w.path === 'square/location' && JSON.stringify(w.body) === JSON.stringify({ location_id: 'L2', location_name: 'Canteen' })), JSON.stringify(half.wire))
    await half.ctx.close()

    const old = await paymentsPage(browser, { status: paymentsStatus({ square: { configured: true, connected: true, environment: 'production', location_id: 'L1', location_name: 'Clubrooms', needs_location: false, needs_reconnect: true, can_take_payments: false } }) })
    await old.page.locator('[data-merchant="square"]').waitFor()
    check('a Square connection from before card payments says Reconnect and offers it', /Reconnect/.test(norm(await old.page.locator('[data-merchant="square"]').innerText())) && (await old.page.getByRole('button', { name: 'Reconnect Square' }).count()) === 1)
    await old.ctx.close()

    const ready = await paymentsPage(browser, { status: paymentsStatus({
      stripe: { configured: true, connected: true, details_submitted: true, charges_enabled: true, payouts_enabled: true },
      square: { configured: true, connected: true, environment: 'production', location_id: 'L1', location_name: 'Clubrooms', needs_location: false, needs_reconnect: false, can_take_payments: true },
      ready: { stripe: true, square: true, available: true }, open_links: { stripe: 2 } }), width: 390 })
    await ready.page.locator('[data-merchant="stripe"]').waitFor()
    const rt = norm(await ready.page.locator('body').innerText())
    check('both ready: the header says what is taking payments', /Taking card payments: Stripe and Square/i.test(rt), rt.slice(0, 300))
    check('390px: no sideways overflow', (await overflow(ready.page)) <= 0, String(await overflow(ready.page)))
    await ready.page.screenshot({ path: `${SHOT}/payments-390.png`, fullPage: true })
    await ready.page.locator('[data-merchant="stripe"]').getByRole('button', { name: 'Disconnect' }).click()
    await ready.page.waitForTimeout(300)
    const dlg = ready.wire.find((w) => w.dialog)
    check('disconnecting asks first, and warns about the links still waiting', !!dlg && /Disconnect Stripe/.test(dlg.dialog) && /2 card payment links are still waiting/.test(dlg.dialog), JSON.stringify(dlg))
    check('and then calls disconnect', ready.wire.some((w) => w.path === 'stripe/disconnect' && w.method === 'POST'), JSON.stringify(ready.wire))
    await ready.ctx.close()

    const back = await paymentsPage(browser, { status: paymentsStatus(), search: '?stripe=return' })
    await back.page.locator('[data-merchant="stripe"]').waitFor()
    await back.page.waitForTimeout(300)
    check('back from Stripe\'s setup it re-reads the account state', back.wire.some((w) => w.path === 'stripe/refresh' && w.method === 'POST'), JSON.stringify(back.wire))
    await back.ctx.close()
  })

  await safe('C. stripe refused', async () => {
    const bad = await paymentsPage(browser, { status: paymentsStatus(), search: '?stripe_error=The%20user%20cancelled%20the%20Stripe%20Connect%20process.' })
    await bad.page.getByText('Stripe did not link your account: The user cancelled the Stripe Connect process.').waitFor()
    check('Stripe refusing the login comes back as a message on the screen, and the address bar is cleaned', !bad.page.url().includes('stripe_error'), bad.page.url())
    await bad.ctx.close()
    const gone = await paymentsPage(browser, { status: paymentsStatus({ stripe: { configured: false, connected: false, details_submitted: false, charges_enabled: false, payouts_enabled: false } }) })
    await gone.page.locator('[data-merchant="stripe"]').waitFor()
    check('with Stripe login not set up on the platform there is no Connect Stripe button', (await gone.page.getByRole('button', { name: 'Connect Stripe' }).count()) === 0 && /Unavailable/i.test(norm(await gone.page.locator('[data-merchant="stripe"]').innerText())))
    await gone.ctx.close()
  })

  await browser.close()
  console.log(`\n${PASS} passed, ${FAIL} failed`)
  process.exit(FAIL ? 1 : 0)
}
run().catch((e) => { console.error(e); process.exit(1) })
