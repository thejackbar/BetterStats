// Better HQ > CRM > Revenues, driven in Chromium with the API stubbed at the network.
//
//   npx vite build && npx vite preview --port 5204 &
//   node frontend/verification/verify_revenues_browser.mjs [baseUrl]
//
// The people allowed see the tile and the page. Any other super admin sees no tile, is sent back to
// the hub if they type the address, and no request for the figures ever leaves the browser.
// Control runs must REPORT, not crash: reads go through textOf()/has().
import { chromium } from 'playwright'

const BASE = process.argv[2] || process.env.APP_URL || 'http://127.0.0.1:5204'
const SHOTS = process.env.SHOT_DIR || null
let pass = 0, fail = 0
const ck = (name, cond, extra = '') => {
  if (cond) { pass++; console.log(`PASS ${name}`) } else { fail++; console.log(`FAIL ${name}${extra ? `  ${extra}` : ''}`) }
}
const textOf = async (l) => (await l.count() ? (await l.first().innerText()).replace(/\s+/g, ' ') : '')
const has = async (l) => (await l.count()) > 0
const clickIf = async (l) => { if (await l.count()) await l.first().click() }

const mod = (key, name, by_period, total_cents, clubs, price, hand_clubs = 0) => ({
  key, name, by_period, total_cents, clubs, arr_cents: clubs * price * 100, mrr_cents: Math.round(clubs * price * 100 / 12),
  hand_clubs, hand_arr_cents: hand_clubs * price * 100,
})
const pay = (id, date, ex_cents, reason, modules, o = {}) => ({
  id, date, ex_cents, inc_cents: Math.round(ex_cents * 1.1), estimated: false, reason, coupon: null, method: 'Card', modules, ...o,
})
const club = (o) => ({ by_period: {}, total_cents: 0, total_inc_cents: 0, arr_cents: 0, hand_arr_cents: 0, past_due: false, renews: null, modules: [], payments: [], unpaid: [], ...o })
const PAYLOAD = (basis) => {
  const [p1, p2] = basis === 'fy' ? ['2025-26', '2026-27'] : ['off-2026', '2026-27']
  return {
    basis, current_period: p2,
    periods: [
      { key: p1, label: basis === 'fy' ? p1 : 'May to Aug 2026', payments: 1, clubs: 1, ex_cents: 50000, inc_cents: 55000 },
      { key: p2, label: p2, payments: 2, clubs: 2, ex_cents: 49899, inc_cents: 54889 },
    ],
    all_time: { payments: 3, clubs: 2, ex_cents: 99899, inc_cents: 109889, estimated_payments: 1 },
    recurring: { arr_cents: 109600, mrr_cents: 9133, clubs: 2, past_due_arr_cents: 39900, direct_arr_cents: 0, direct_clubs: 0, hand_arr_cents: 39900, hand_clubs: 1 },
    methods: [{ key: 'bank_transfer', label: 'Bank transfer (EFT)' }, { key: 'cash', label: 'Cash' }],
    prices: [{ key: 'core', name: 'BetterStats', cents: 39900 }, { key: 'socials', name: 'BetterSocials', cents: 14900 }],
    all_clubs: [{ id: 'b', name: 'Bravo St Francis de Sales Cricket Club', held: ['core'] }, { id: 'c', name: 'Hand Cricket Club', held: ['core'] }, { id: 't', name: 'Trial Cricket Club', held: [] }],
    modules: [
      mod('core', 'BetterStats', { [p1]: 36405, [p2]: 39900 }, 76305, 2, 399, 1),
      mod('select', 'BetterSelect', {}, 0, 0, 149),
      mod('socials', 'BetterSocials', { [p1]: 13595 }, 13595, 1, 149),
      mod('admin', 'BetterAdmin', { [p2]: 9999 }, 9999, 1, 149),
      mod('iq', 'BetterIQ', {}, 0, 0, 249),
      mod('fantasy', 'BetterFantasyCricket', {}, 0, 0, 49),
    ],
    clubs: [
      club({ org_id: 'a', name: 'Alpha Cricket Club', by_period: { [p1]: 50000, [p2]: 9999 }, total_cents: 59999, total_inc_cents: 65999, arr_cents: 69700, renews: '2027-03-01',
        modules: [
          { key: 'core', name: 'BetterStats', by_period: { [p1]: 36405 }, total_cents: 36405, arr_cents: 39900, held: 'billed' },
          { key: 'socials', name: 'BetterSocials', by_period: { [p1]: 13595 }, total_cents: 13595, arr_cents: 14900, held: 'billed' },
          { key: 'admin', name: 'BetterAdmin', by_period: { [p2]: 9999 }, total_cents: 9999, arr_cents: 14900, held: 'billed' },
        ],
        payments: [pay('p2', '2026-08-01', 9999, 'Module added', ['BetterAdmin']), pay('p1', '2026-06-01', 50000, 'First payment', ['BetterStats', 'BetterSocials'], { coupon: 'TENOFF' })] }),
      club({ org_id: 'b', name: 'Bravo St Francis de Sales Cricket Club', by_period: { [p2]: 39900 }, total_cents: 39900, total_inc_cents: 43890, arr_cents: 39900, past_due: true, renews: '2027-09-01',
        modules: [{ key: 'core', name: 'BetterStats', by_period: { [p2]: 39900 }, total_cents: 39900, arr_cents: 39900, held: 'billed' }],
        payments: [pay('p3', '2026-09-05', 39900, 'First payment', ['BetterStats'], { method: 'Invoice' })], unpaid: [{ date: '2026-10-20', inc_cents: 16352 }] }),
      club({ org_id: 'c', name: 'Hand Cricket Club', hand_arr_cents: 39900, past_due_by_hand: true,
        modules: [{ key: 'core', name: 'BetterStats', by_period: {}, total_cents: 0, arr_cents: 39900, held: 'hand' }] }),
    ],
  }
}

const browser = await chromium.launch({ executablePath: process.env.PW_CHROMIUM || '/opt/pw-browsers/chromium' })
async function open(path, { width = 1400, allowed = true, broken = false, scale = 1, duplicate = false } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height: 1500 }, deviceScaleFactor: scale })
  const page = await ctx.newPage()
  const errors = [], wire = [], sent = []
  page.on('pageerror', (e) => errors.push(String(e)))
  await page.route('**/api/**', async (route) => {
    const u = new URL(route.request().url())
    const p = u.pathname.replace(/^\/api/, '')
    wire.push(route.request().method() + ' ' + p + u.search)
    const json = (b, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(b) })
    if (/\/auth\/me/.test(p)) return json({ id: 'u', username: allowed ? 'jack' : 'sam', display_name: 'U', role: 'super_admin', can_view_revenues: allowed, entitlements: { modules: [], status: 'active' } })
    if (/revenues\/payments/.test(p)) {
      sent.push({ path: p, body: route.request().postDataJSON() })
      if (duplicate && sent.length === 1) return json({ detail: 'A payment of that amount on that day is already recorded for this club' }, 409)
      return json({ id: 'x', set_active: ['core'] })
    }
    if (/super\/revenues/.test(p)) return broken ? json({ detail: 'You do not have access to Revenues' }, 403) : json(PAYLOAD(u.searchParams.get('basis')))
    return json([])
  })
  await page.goto(BASE + path, { waitUntil: 'domcontentloaded' })
  await page.locator('h1').first().waitFor({ state: 'visible', timeout: 15000 }).catch(() => {})
  await page.waitForTimeout(800)
  return { page, ctx, errors, sent, asked: () => wire.filter((w) => /revenues/.test(w)) }
}
const tile = (page) => page.locator('main a[href="/admin/super/crm/revenues"], a.pb-card[href="/admin/super/crm/revenues"]')

{
  const { page, ctx } = await open('/admin/super/hub/crm')
  ck('the CRM hub has a Revenues tile for someone allowed', /revenues/i.test(await textOf(tile(page))))
  await clickIf(tile(page))
  await page.waitForTimeout(800)
  ck('and it opens the page', /revenues/i.test(await textOf(page.locator('h1'))) && page.url().endsWith('/admin/super/crm/revenues'), page.url())
  await ctx.close()
}
{
  const { page, ctx, asked } = await open('/admin/super/hub/crm', { allowed: false })
  ck('another super admin gets the CRM hub', /all clubs/i.test(await textOf(page.locator('a.pb-card[href="/admin/super/clubs"]'))))
  ck('with no Revenues link anywhere on it', !(await has(page.locator('a[href="/admin/super/crm/revenues"]'))))
  await page.goto(BASE + '/admin/super/crm/revenues', { waitUntil: 'domcontentloaded' })
  await page.waitForTimeout(1200)
  ck('typing the address sends them back to the hub', page.url().endsWith('/admin/super/hub/crm'), page.url())
  ck('and the figures were never asked for', asked().length === 0, asked().join())
  await ctx.close()
}
{
  const { page, ctx, errors, asked } = await open('/admin/super/crm/revenues', { scale: 2 })
  const t = (id) => textOf(page.locator(`[data-testid="${id}"]`))
  ck('it asks once, for tax years', asked().join() === 'GET /club-admin/super/revenues?basis=fy', asked().join())
  ck('all time total', /\$998\.99/.test(await t('card-all-time')) && /\$1,098\.89 with GST, 3 payments from 2 clubs/.test(await t('card-all-time')), await t('card-all-time'))
  ck('this tax year', /tax year 2026-27/i.test(await t('card-current')) && /\$498\.99/.test(await t('card-current')), await t('card-current'))
  ck('ARR and what is past due', /\$1,096/.test(await t('card-arr')) && /2 paying clubs, \$399 past due/.test(await t('card-arr')), await t('card-arr'))
  ck('MRR', /\$91\.33/.test(await t('card-mrr')), await t('card-mrr'))
  ck('by year has both years and an all time row', /2025-26 1 1 \$500 \$550/.test(await t('by-year')) && /All time 3 2 \$998\.99/.test(await t('by-year')), await t('by-year'))
  ck('by module shows each year, all time, clubs, ARR and MRR', /BetterStats \$364\.05 \$399 \$763\.05 2 \$798 \$66\.50 1 club, \$399/.test(await t('module-core')), await t('module-core'))
  const rows = page.locator('[data-testid="revenue-club"]')
  ck('three clubs', (await rows.count()) === 3)
  ck('an unpaid invoice is called out', /\$163\.52 unpaid since 20 Oct 2026 · past due/.test(await textOf(rows.nth(1))), await textOf(rows.nth(1)))
  ck('a hand-set club says no payment is recorded', /no payment recorded · marked Past due by hand/.test(await textOf(rows.nth(2))) && /\$399 set by hand/.test(await textOf(rows.nth(2))), await textOf(rows.nth(2)))
  ck('modules are closed to begin with', !(await has(page.locator('[data-testid="revenue-club-module"]'))))
  await clickIf(rows.nth(0).locator('button'))
  const mods = page.locator('[data-testid="revenue-club-module"]')
  ck('opening a club lists its modules by year', (await mods.count()) === 3 && /BetterStats \$364\.05 – \$364\.05/.test(await textOf(mods.first())), await textOf(mods.first()))
  ck('and its payments', /1 June? 2026 · \$500 \(\$550 with GST\) · First payment · BetterStats, BetterSocials · Card · code TENOFF/.test(await textOf(page.locator('[data-testid="revenue-payment"]').nth(1))),
     await textOf(page.locator('[data-testid="revenue-payment"]').nth(1)))
  ck('GST worked out is owned up to', /1 early payment has no before-GST figure/.test(await t('estimated-note')))
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/revenues-1400.png`, fullPage: true })
  await clickIf(page.locator('[data-testid="basis-season"]'))
  await page.waitForTimeout(500)
  ck('Season asks for seasons', asked().at(-1) === 'GET /club-admin/super/revenues?basis=season', asked().join())
  ck('and shows May to August on its own', /May to Aug 2026/.test(await t('by-year')) && /2026-27 season/i.test(await t('card-current')), await t('card-current'))
  ck('no page errors', errors.length === 0, errors.join(' | '))
  await ctx.close()
}
{
  const { page, ctx } = await open('/admin/super/crm/revenues', { width: 390 })
  const over = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  ck('no sideways page scroll at 390px', (await has(page.locator('[data-testid="by-club"]'))) && over <= 0, String(over))
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/revenues-390.png` })
  await ctx.close()
}
{
  const { page, ctx } = await open('/admin/super/crm/revenues', { broken: true })
  ck('a refusal from the server is shown', /do not have access to Revenues/.test(await textOf(page.locator('body'))))
  await ctx.close()
}
{
  const { page, ctx, errors, sent, asked } = await open('/admin/super/crm/revenues', { scale: 2, duplicate: true })
  const form = page.locator('[data-testid="payment-form"]')
  const save = form.locator('button[type="submit"]')
  await clickIf(page.locator('[data-testid="revenue-club"]').nth(2).locator('button'))
  await clickIf(page.getByRole('button', { name: 'Record a payment' }).nth(1))
  ck('recording from a club opens the form on that club', await has(form) && (await page.locator('#pay-club').inputValue().catch(() => '')) === 'c')
  if (await has(form)) {
    ck('with the modules it holds ticked', (await form.locator('fieldset input:checked').count()) === 1)
    ck('it cannot be saved without an amount', await save.isDisabled())
    await page.fill('#pay-amount', '$438.90')
    await page.fill('#pay-date', '2026-08-10')
    ck('the cover date follows the payment by a year', (await page.locator('#pay-until').inputValue()) === '2027-08-10')
    ck('GST is worked out as it is typed', /\$399\.00 before/.test(await textOf(form)))
    await page.fill('#pay-ref', 'EFT 114')
    if (SHOTS) await form.screenshot({ path: `${SHOTS}/record-payment.png` })
    await save.click()
    await page.waitForTimeout(400)
    ck('a repeat is questioned', /already recorded for this club/.test(await textOf(form)))
    await clickIf(form.getByRole('button', { name: 'Record it anyway' }))
    await page.waitForTimeout(600)
    const want = { organisation_id: 'c', paid_on: '2026-08-10', amount_cents: 43890, gst_included: true, method: 'bank_transfer', modules: ['core'], covers_until: '2027-08-10', reference: 'EFT 114', note: null, set_active: true }
    ck('exactly what was typed is sent', JSON.stringify(sent[0]?.body) === JSON.stringify({ ...want, allow_duplicate: false }), JSON.stringify(sent[0]))
    ck('and sent again only when told to', sent.length === 2 && JSON.stringify(sent[1].body) === JSON.stringify({ ...want, allow_duplicate: true }), JSON.stringify(sent))
    ck('then the form closes and the figures are read again', !(await has(form)) && asked().filter((w) => w.startsWith('GET')).length === 2, asked().join())
    await page.click('[data-testid="record-payment"]')
    await page.selectOption('#pay-club', 'b')
    ck('a club with an unpaid Stripe invoice is warned about', /unpaid Stripe invoice for \$163\.52/.test(await textOf(form)))
  }
  ck('no page errors from the form', errors.length === 0, errors.join(' | '))
  await ctx.close()
}
{
  const { page, ctx } = await open('/admin/super/crm/revenues', { width: 390 })
  await clickIf(page.locator('[data-testid="record-payment"]'))
  const box = await page.locator('[data-testid="payment-form"]').boundingBox().catch(() => null)
  ck('the form fits a phone', !!box && box.x >= 0 && box.x + box.width <= 390 && (await page.evaluate(() => document.documentElement.scrollWidth)) <= 390, JSON.stringify(box))
  await ctx.close()
}
await browser.close()
console.log(`\n${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
