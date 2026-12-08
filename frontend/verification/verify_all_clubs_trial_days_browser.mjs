// BetterAdmin -> All Clubs: the trial badge and the "today" filters use the same Perth calendar as
// the rest of the app, against the REAL screen with the API stubbed at the network layer.
//
// The browser is put in Pacific/Auckland (13 hours ahead of Perth) and "now" is pinned to
// 2026-12-08 14:00Z, which is 22:00 on the 8th in Perth and 03:00 on the 9th in Auckland, so the
// two calendars disagree about what "today" is.
//
//   * "Trial Nd" shows the server's trial_days_left (13), not hours rounded up (14);
//   * "Ending soon" still follows the hours left (2.5 days out is in, 3.2 days out is not);
//   * Newly registered = Today picks the club created on the Perth 8th, and not the one that is
//     the 9th in Auckland; the created column prints the Perth date;
//   * no page errors.
//
//   node verify_all_clubs_trial_days_browser.mjs                (preview server on :4199)
import { chromium } from 'playwright'

const BASE = process.argv[2] || process.env.APP_URL || 'http://localhost:4199'
const PASS = [], FAIL = []
const check = (name, cond, detail = '') => {
  ;(cond ? PASS : FAIL).push(name)
  console.log(`${cond ? '  ok  ' : ' FAIL '} ${name}${!cond && detail ? '  | ' + detail : ''}`)
}

const NOW = Date.parse('2026-12-08T14:00:00Z')
const iso = (ms) => new Date(ms).toISOString()
const DAY = 86400000
const club = (id, name, extra = {}) => ({
  id, name, slug: id, is_active: true, subscription_status: 'active', state: 'WA', created_at: iso(NOW - 40 * DAY),
  module_subscriptions: [], modules: [], seasons_count: 0, players_count: 0, grades_count: 0, ...extra,
})
const trial = (endsMs, daysLeft) => ([{ module: 'core', name: 'BetterStats', status: 'trial', is_trial_expired: false,
  trial_started_at: iso(endsMs - 14 * DAY), trial_ends_at: iso(endsMs), trial_days_left: daysLeft, renewal_date: null }])
const CLUBS = [
  // Ends in 13d 1h: hours rounded up read 14, the Perth calendar reads 13.
  club('yday', 'Yesterday Signup CC', { module_subscriptions: trial(NOW + 13 * DAY + 3600000, 13), created_at: '2026-12-08T03:00:00Z' }),
  // Ends in 2.5 days: inside the 3-day window.
  club('soon', 'Ending Soon CC', { module_subscriptions: trial(NOW + 2.5 * DAY, 3), created_at: iso(NOW - 30 * DAY) }),
  // Ends in 3.2 days: outside it.
  club('later', 'Not Yet CC', { module_subscriptions: trial(NOW + 3.2 * DAY, 4), created_at: '2026-12-08T16:00:00Z' }),
]

const run = async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH || undefined })
  const ctx = await browser.newContext({ viewport: { width: 1400, height: 1000 }, timezoneId: 'Pacific/Auckland' })
  await ctx.addInitScript((fixed) => {
    localStorage.setItem('token', 'stub')
    localStorage.setItem('bs_clubhouse_intro_mode_boss', JSON.stringify('never'))
    const Real = Date
    class Fake extends Real {
      constructor(...a) { if (a.length === 0) super(fixed); else super(...a) }
      static now() { return fixed }
    }
    // eslint-disable-next-line no-global-assign
    Date = Fake
  }, NOW)
  const page = await ctx.newPage()
  const errors = []
  page.on('pageerror', (e) => errors.push(String(e)))
  await page.route('**/api/**', async (route) => {
    const url = route.request().url()
    const json = (b) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(b) })
    if (url.includes('/auth/me')) return json({
      id: 'boss', username: 'boss', display_name: 'Boss', role: 'super_admin', club_slug: 'bettercricket',
      can_switch_clubs: true, is_marketing_org: true, entitlements: { modules: ['fees', 'comms', 'merch', 'crm', 'admin'], status: 'active' },
    })
    if (/\/club-admin\/super\/clubs(\?|$)/.test(url)) return json(CLUBS)
    if (/\/notifications\/(count|summary)/.test(url)) return json({ unseen_count: 0, items: [] })
    return json({})
  })
  await page.goto(BASE + '/admin/super/clubs', { waitUntil: 'domcontentloaded' })
  await page.waitForSelector('text=Yesterday Signup CC', { timeout: 8000 }).catch(() => {})
  await page.waitForTimeout(500)
  const text = () => page.evaluate(() => document.body.innerText)
  const rowText = (name) => page.evaluate((n) => {
    const a = [...document.querySelectorAll('a')].find((x) => x.textContent.trim() === n)
    return a ? a.closest('.grid')?.parentElement?.innerText || '' : ''
  }, name)

  let t = await text()
  const y = await rowText('Yesterday Signup CC')
  check('the badge shows the server Perth count (13), not hours rounded up (14)', /Trial 13d × 1/i.test(y) && !/Trial 14d/i.test(y), y.slice(0, 200))
  check('the created column prints the Perth date', /8\/12\/2026/.test(y), y.slice(0, 300))
  check('Ending soon counts the club 2.5 days out and not the one 3.2 days out', /Ending soon \(1\)/i.test(t), (t.match(/Ending soon \(\d+\)/i) || [])[0])

  // Newly registered = Today
  await page.selectOption('xpath=//label[normalize-space()="Newly registered"]/following-sibling::select', 'today')
  await page.waitForTimeout(500)
  t = await text()
  check('Today is the Perth date: the club created on the Perth 8th is listed', /Yesterday Signup CC/.test(t))
  check('and the club that is only "today" in Auckland is not', !/Not Yet CC/.test(t), t.slice(0, 200))
  check('no page errors', errors.length === 0, errors.join(' | '))

  await browser.close()
  console.log(`\n${PASS.length} passed, ${FAIL.length} failed`)
  process.exit(FAIL.length ? 1 : 0)
}
run()
