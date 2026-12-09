// Better HQ > Reporting > Trial Summary, driven in Chromium with the API stubbed at the network.
//
//   npx vite build && npx vite preview --port 5204 &
//   node frontend/verification/verify_trial_summary_browser.mjs [baseUrl]
//
// What a reader could be misled by, and so what is measured: a trial ending in two days must
// stand out and say how long is left; a club with no activity must say so, not show a blank;
// "Current" leaves archived clubs out while "All" brings them back; the Reporting hub links here.
// Control runs must REPORT, not crash: reads go through textOf()/has().
import { chromium } from 'playwright'

const BASE = process.argv[2] || process.env.APP_URL || 'http://127.0.0.1:5204'
const EXECUTABLE = process.env.PW_CHROMIUM || '/opt/pw-browsers/chromium'
const SHOTS = process.env.SHOT_DIR || null

let pass = 0, fail = 0
const ck = (name, cond, extra = '') => {
  if (cond) { pass++; console.log(`PASS ${name}`) } else { fail++; console.log(`FAIL ${name}${extra ? `  ${extra}` : ''}`) }
}
const textOf = async (l) => (await l.count() ? await l.first().innerText() : '')
const has = async (l) => (await l.count()) > 0
const clickIf = async (l) => { if (await l.count()) await l.first().click() }
const classOf = async (l) => (await l.count() ? (await l.first().getAttribute('class')) || '' : '')

const NOW = '2026-11-18T10:00:00Z'
const day = (n) => new Date(Date.parse(NOW) + n * 86400000).toISOString()
const base = (o) => ({
  slug: o.name.toLowerCase().replace(/ /g, '-'), trial_open_ended: false, trial_ended_at: null, ending_soon: false,
  signed_up_from: 'registration', signup_channel: 'Self-serve', origin: { channel: 'direct', label: 'Direct' },
  admin_name: null, admin_email: null, contact_source: null, members: 1, last_login_at: null,
  activity: { views: 0, views_recent: 0, active_days: 0, active_days_recent: 0, active_people: 0, last_active_at: null, top_areas: [] },
  data: { players: 0, games: 0, last_sync_at: null, last_sync_status: null }, modules: [], ...o,
})
const CLUBS = [
  base({ org_id: 'a', name: 'Soon CC', status: 'on_trial', trial_ends_at: day(2), days_left: 2, ending_soon: true, signed_up_at: day(-12),
    signup_channel: 'Self-serve, from a tracked link', origin: { channel: 'email', label: 'Email (our outreach)' },
    modules: [{ module: 'core', name: 'BetterStats', status: 'trial' }, { module: 'select', name: 'BetterSelect', status: 'trial' }],
    admin_name: 'Sam Admin', admin_email: 'sam@soon.example', contact_source: 'club_admin', members: 2, last_login_at: day(-1),
    activity: { views: 5, views_recent: 4, active_days: 3, active_days_recent: 2, active_people: 2, last_active_at: day(-1),
      top_areas: [{ area: 'selection', views: 3 }, { area: 'players', views: 1 }] },
    data: { players: 41, games: 12, last_sync_at: day(-11), last_sync_status: 'success' } }),
  base({ org_id: 'b', name: 'Later CC', status: 'on_trial', trial_ends_at: day(10), days_left: 10, signed_up_at: day(-4),
    signup_channel: 'Set up by us', signed_up_from: 'trial_start', origin: null,
    modules: [{ module: 'core', name: 'BetterStats', status: 'trial' }] }),
  base({ org_id: 'c', name: 'Lapsed CC', status: 'trial_ended', trial_ends_at: null, days_left: null, trial_ended_at: day(-16), signed_up_at: day(-30),
    modules: [{ module: 'core', name: 'BetterStats', status: 'trial_expired' }], last_login_at: day(-20) }),
  base({ org_id: 'd', name: 'Paying CC', status: 'paying', trial_ends_at: day(11), days_left: 11, signed_up_at: day(-60),
    modules: [{ module: 'core', name: 'BetterStats', status: 'subscribed' }, { module: 'iq', name: 'BetterIQ', status: 'trial' }] }),
  base({ org_id: 'e', name: 'Archived CC', status: 'archived', trial_ends_at: day(4), days_left: 4, signed_up_at: day(-10) }),
  base({ org_id: 'f', name: 'Quiet CC', status: 'on_trial', trial_ends_at: day(12), days_left: 12, signed_up_at: day(-2),
    admin_name: 'Quiet Secretary', admin_email: 'sec@quiet.example', contact_source: 'club_directory' }),
]

const browser = await chromium.launch({ executablePath: EXECUTABLE })

async function open(path, { width = 1500, fail: failLoad = false, clubs = CLUBS } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height: 1400 } })
  const page = await ctx.newPage()
  const errors = [], wire = []
  page.on('pageerror', (e) => errors.push(String(e)))
  await page.route('**/api/**', async (route) => {
    const u = new URL(route.request().url())
    const p = u.pathname.replace(/^\/api/, '')
    wire.push(route.request().method() + ' ' + p + u.search)
    const json = (b, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(b) })
    if (/\/auth\/me/.test(p)) return json({ id: 'boss', username: 'boss', display_name: 'Boss', role: 'super_admin', entitlements: { modules: [], status: 'active' } })
    if (/super\/trial-summary/.test(p)) {
      return failLoad ? json({ detail: 'boom' }, 500)
        : json({ clubs, generated_at: NOW, recent_days: 7, ending_soon_days: 3 })
    }
    return json([])
  })
  await page.goto(BASE + path, { waitUntil: 'domcontentloaded' })
  await page.locator('h1').first().waitFor({ state: 'visible', timeout: 15000 }).catch(() => {})
  await page.waitForTimeout(1200)
  return { page, ctx, errors, wire }
}

{
  const { page, ctx, errors, wire } = await open('/admin/super/trial-summary')
  ck('the page asks for the trial summary once, as a GET', wire.filter((w) => /^GET \/club-admin\/super\/trial-summary$/.test(w)).length === 1,
     wire.filter((w) => /trial/.test(w)).join(' | '))
  ck('the heading is Trial Summary', /trial summary/i.test(await textOf(page.locator('h1'))))
  const rows = page.locator('[data-testid="trial-row"]')
  ck('Current lists every club but the archived one', (await rows.count()) === 5, String(await rows.count()))
  ck('the Current chip counts 5', (await textOf(page.locator('[data-testid="trial-chip-count-active"]'))).trim() === '5')
  const soon = await textOf(rows.filter({ hasText: 'Soon CC' }))
  const nameOrder = async () => (await rows.allInnerTexts()).map((t) => ['Quiet', 'Paying', 'Later', 'Soon', 'Lapsed'].find((n) => t.includes(n)) || '?').join()
  ck('the page opens on Trial ends, latest date first', await nameOrder() === 'Quiet,Paying,Later,Soon,Lapsed', await nameOrder())
  ck('...and the Trial ends heading says so', (await page.locator('[data-testid="trial-sort-trial_end"]').getAttribute('data-sort-dir').catch(() => '')) === 'desc')
  ck('a trial ending in two days says how long is left', /2 days left/i.test(soon), soon)
  ck('and stands out', /amber/.test(await classOf(rows.filter({ hasText: 'Soon CC' }))))
  ck('it names what is on trial', /BetterStats/.test(soon) && /BetterSelect/.test(soon))
  ck('the activity line reads plainly', /active 3 days/i.test(soon) && /2 in the last 7/i.test(soon) && /5 page views/i.test(soon) && /2 people/i.test(soon), soon)
  ck('and says what they used most', /mostly selection, players/i.test(soon), soon)
  ck('how they signed up and where from', /from a tracked link/i.test(soon) && /email \(our outreach\)/i.test(soon), soon)
  ck('the contact is shown with an email link', await has(rows.filter({ hasText: 'Soon CC' }).locator('a[href="mailto:sam@soon.example"]')))
  ck('players, games and the last sync are shown', /41 players · 12 games · synced/i.test(soon), soon)
  const later = await textOf(rows.filter({ hasText: 'Later CC' }))
  ck('a club with no activity says so rather than going blank', /has not used the admin yet/i.test(later), later)
  ck('a club we set up says so', /set up by us/i.test(later))
  ck('a later trial is not highlighted', (await rows.count()) > 0 && !/amber/.test(await classOf(rows.filter({ hasText: 'Later CC' }))))
  const lapsed = await textOf(rows.filter({ hasText: 'Lapsed CC' }))
  ck('a lapsed trial says when it ended', /trial ended/i.test(lapsed) && /ended 16 days ago/i.test(lapsed), lapsed)
  ck('a signed-in-only club says when it last signed in', /signed in 20 days ago/i.test(lapsed), lapsed)
  ck('a paying club shows the add-on trial still running', /paying/i.test(await textOf(rows.filter({ hasText: 'Paying CC' }))) && /on an add-on trial/i.test(await textOf(rows.filter({ hasText: 'Paying CC' }))))
  ck('a Club Directory contact says where it came from', /from the club directory/i.test(await textOf(rows.filter({ hasText: 'Quiet CC' }))))

  await clickIf(page.locator('[data-testid="trial-chip-ending_soon"]'))
  ck('Ending soon shows only the club ending in two days', (await rows.count()) === 1 && (await textOf(rows.first())).includes('Soon CC'), String(await rows.count()))
  await clickIf(page.locator('[data-testid="trial-chip-all"]'))
  ck('All brings the archived club back', (await rows.count()) === 6 && await has(rows.filter({ hasText: 'Archived CC' })))
  await clickIf(page.locator('[data-testid="trial-chip-active"]'))
  await clickIf(page.locator('[data-testid="trial-sort-trial_end"]'))
  ck('clicking Trial ends flips it to earliest date first', await nameOrder() === 'Lapsed,Soon,Later,Paying,Quiet', await nameOrder())
  if (await page.locator('[data-testid="trial-search"]').count()) await page.locator('[data-testid="trial-search"]').fill('quiet')
  ck('the search narrows by club name', (await rows.count()) === 1)
  ck('no page errors', errors.length === 0, errors.join(' | '))
  await clickIf(page.locator('[data-testid="trial-chip-active"]'))
  if (await page.locator('[data-testid="trial-search"]').count()) await page.locator('[data-testid="trial-search"]').fill('')
  const table = page.locator('[data-testid="trial-table"]')
  const clipped = await table.count() ? await table.evaluate((el) => el.scrollWidth - el.clientWidth) : -1
  ck('at 1500px every column fits without scrolling the table', clipped >= 0 && clipped <= 1, String(clipped))
  if (SHOTS) {
    await page.locator('[data-testid="trial-search"]').fill('')
    await page.screenshot({ path: `${SHOTS}/trial-summary-1500.png`, fullPage: false })
  }
  await ctx.close()
}

// Sorting. Clicking Club, Signed up, Trial ends or Activity sorts by that column; a second click on the
// same heading reverses it. The page opens on Trial ends, latest date first. Each column sorts by what it
// SHOWS: Trial ends is the end date of a running trial or the date an ended one ended, in one run. It once
// ordered running trials only and left every ended trial in sign-up order, so a trial that ended 3 days
// ago sat below one that ended 27 days ago. Server order is newest sign-up first, as the real API sends.
{
  const act = (active_days, views) => ({ views, views_recent: 0, active_days, active_days_recent: 0, active_people: 1, last_active_at: null, top_areas: [] })
  const SORT_CLUBS = [
    base({ org_id: 's1', name: 'Ballajura CC', status: 'on_trial', trial_ends_at: day(11), days_left: 11, signed_up_at: day(-1) }),
    base({ org_id: 's2', name: 'Terrigal CC', status: 'on_trial', trial_ends_at: day(10), days_left: 10, signed_up_at: day(-2) }),
    base({ org_id: 's3', name: 'Bannockburn CC', status: 'paying', trial_ends_at: day(2), days_left: 2, ending_soon: true, signed_up_at: day(-3) }),
    base({ org_id: 's4', name: 'Open CC', status: 'on_trial', trial_ends_at: null, trial_open_ended: true, signed_up_at: day(-4) }),
    base({ org_id: 's5', name: 'Harman CC', status: 'trial_ended', trial_ended_at: day(-27), signed_up_at: '2026-10-08T09:00:00Z', activity: act(1, 9) }),
    base({ org_id: 's6', name: 'Brisbane CC', status: 'trial_ended', trial_ended_at: day(-3), signed_up_at: '2026-10-08T08:00:00Z', activity: act(1, 4) }),
    base({ org_id: 's7', name: 'Quairading CC', status: 'trial_ended', trial_ended_at: day(0), signed_up_at: '2026-10-07T08:00:00Z' }),
    base({ org_id: 's8', name: 'Steady CC', status: 'paying', trial_ends_at: null, signed_up_at: '2026-09-01T08:00:00Z' }),
  ]
  const { page, ctx, errors } = await open('/admin/super/trial-summary', { clubs: SORT_CLUBS })
  const rows = page.locator('[data-testid="trial-row"]')
  const names = ['Ballajura', 'Terrigal', 'Bannockburn', 'Open', 'Harman', 'Brisbane', 'Quairading', 'Steady']
  const order = async () => (await rows.allInnerTexts()).map((t) => names.find((n) => t.includes(n)) || '?').join()
  const head = (k) => page.locator(`[data-testid="trial-sort-${k}"]`)
  const dirOf = async (k) => (await head(k).count() ? await head(k).getAttribute('data-sort-dir') : 'MISSING')
  const ariaOf = async (k) => (await head(k).count() ? await head(k).locator('xpath=ancestor::th').getAttribute('aria-sort') : 'MISSING')
  const click = async (k) => { await clickIf(head(k)) }

  // Trial ends, the default
  ck('opens on Trial ends, latest date first (running and ended trials in one run, no-date clubs last)',
     await order() === 'Ballajura,Terrigal,Bannockburn,Quairading,Brisbane,Harman,Open,Steady', await order())
  ck('Brisbane (ended 3 days ago) is above Harman (ended 27), whatever order they signed up in',
     (await order()).indexOf('Brisbane') > -1 && (await order()).indexOf('Brisbane') < (await order()).indexOf('Harman'), await order())
  ck('an add-on trial on a paying club is sorted on its end date, not left unsorted', (await order()).indexOf('Bannockburn') < (await order()).indexOf('Quairading') && (await order()).indexOf('Terrigal') < (await order()).indexOf('Bannockburn'), await order())
  ck('the Trial ends heading says descending, the others say nothing',
     await dirOf('trial_end') === 'desc' && await ariaOf('trial_end') === 'descending' && await dirOf('club') === '' && await ariaOf('club') === 'none', `${await dirOf('trial_end')}/${await ariaOf('trial_end')}/${await dirOf('club')}`)
  ck('the old Sort dropdown is gone', (await page.locator('[data-testid="trial-sort"]').count()) === 0)
  await click('trial_end')
  ck('a second click on Trial ends reverses it: earliest date first, no-date clubs STILL last',
     await order() === 'Harman,Brisbane,Quairading,Bannockburn,Terrigal,Ballajura,Open,Steady' && await dirOf('trial_end') === 'asc' && await ariaOf('trial_end') === 'ascending', await order())
  await click('trial_end')
  ck('a third click is descending again', await order() === 'Ballajura,Terrigal,Bannockburn,Quairading,Brisbane,Harman,Open,Steady' && await dirOf('trial_end') === 'desc', await order())

  // Club
  await click('club')
  ck('Club: first click is A to Z', await order() === 'Ballajura,Bannockburn,Brisbane,Harman,Open,Quairading,Steady,Terrigal' && await dirOf('club') === 'asc', await order())
  ck('...and Trial ends no longer claims the sort', await dirOf('trial_end') === '' && await ariaOf('trial_end') === 'none')
  await click('club')
  ck('Club: second click is Z to A', await order() === 'Terrigal,Steady,Quairading,Open,Harman,Brisbane,Bannockburn,Ballajura' && await dirOf('club') === 'desc', await order())

  // Signed up
  await click('signed_up')
  ck('Signed up: first click is oldest first', await order() === 'Steady,Quairading,Brisbane,Harman,Open,Bannockburn,Terrigal,Ballajura' && await dirOf('signed_up') === 'asc', await order())
  await click('signed_up')
  ck('Signed up: second click is newest first', await order() === 'Ballajura,Terrigal,Bannockburn,Open,Harman,Brisbane,Quairading,Steady' && await dirOf('signed_up') === 'desc', await order())

  // Activity (kept from the old dropdown's "Least active first")
  await click('activity')
  ck('Activity: first click is least active first, level clubs by page views then name',
     await order() === 'Ballajura,Bannockburn,Open,Quairading,Steady,Terrigal,Brisbane,Harman', await order())
  await click('activity')
  ck('Activity: second click is most active first (Harman 9 views above Brisbane 4)',
     await order() === 'Harman,Brisbane,Ballajura,Bannockburn,Open,Quairading,Steady,Terrigal', await order())

  // The sort survives a filter and a search
  await click('club')
  await clickIf(page.locator('[data-testid="trial-chip-trial_ended"]'))
  ck('the sort holds when a chip narrows the list (ended trials, A to Z)', await order() === 'Brisbane,Harman,Quairading', await order())
  await page.locator('[data-testid="trial-search"]').fill('an')
  ck('...and when a search narrows it (Brisbane and Harman contain "an", Quairading does not)', await order() === 'Brisbane,Harman', await order())
  ck('no page errors', errors.length === 0, errors.join(' | '))
  await ctx.close()
}
// The Club column (admin, committee role, how many admins, where), Signed up (registered more than once)
// and Activity (history, setup, player contacts). Reads only what the API now sends; the older fixture above
// carries none of these keys and must still render, so no field here may be assumed present.
{
  const adm = (o) => ({ name: null, email: null, count: 1, role: null, committee_listed: false, on_committee: null, ...o })
  const NEW = [
    base({ org_id: 'n1', name: 'Roles CC', status: 'on_trial', trial_ends_at: day(6), days_left: 6, signed_up_at: day(-90), town: 'Applecross', state: 'WA',
      admin_name: 'Jane Smith', admin_email: 'jane@roles.example', contact_source: 'club_admin',
      admin: adm({ name: 'Jane Smith', email: 'jane@roles.example', count: 2, role: 'President', committee_listed: true, on_committee: true }),
      registrations: { count: 2, first_at: day(-90), latest_at: day(-20), at: [day(-90), day(-20)] },
      history: { seasons: 3, synced: 2, manual: 1 }, setup: { done: 2, total: 14 },
      data: { players: 4, games: 0, players_with_email: 2, players_with_mobile: 1, emails_imported: 2, last_sync_at: null, last_sync_status: null } }),
    base({ org_id: 'n2', name: 'Offlist CC', status: 'on_trial', trial_ends_at: day(5), days_left: 5, signed_up_at: day(-30), town: 'Fremantle', state: 'WA',
      admin_name: 'Sam Lee', admin_email: 'sam@offlist.example', contact_source: 'club_admin',
      admin: adm({ name: 'Sam Lee', email: 'sam@offlist.example', committee_listed: true, on_committee: false }),
      registrations: { count: 1, first_at: day(-30), latest_at: day(-30), at: [day(-30)] },
      history: { seasons: 1, synced: 1, manual: 0 }, setup: { done: 0, total: 8 },
      data: { players: 10, games: 0, players_with_email: 0, players_with_mobile: 0, emails_imported: 0, last_sync_at: null, last_sync_status: null } }),
    base({ org_id: 'n3', name: 'Nocommittee CC', status: 'on_trial', trial_ends_at: day(4), days_left: 4, signed_up_at: day(-20), state: 'VIC',
      admin_name: 'Nina Park', admin_email: 'nina@nc.example', contact_source: 'club_admin',
      admin: adm({ name: 'Nina Park', email: 'nina@nc.example' }),
      registrations: { count: 1, first_at: day(-20), latest_at: day(-20), at: [day(-20)] },
      history: { seasons: 0, synced: 0, manual: 0 }, setup: { done: 0, total: 0 },
      data: { players: 0, games: 0, players_with_email: 3, players_with_mobile: 0, emails_imported: 0, last_sync_at: null, last_sync_status: null } }),
    base({ org_id: 'n4', name: 'Noadmin CC', status: 'on_trial', trial_ends_at: day(3), days_left: 3, signed_up_at: day(-10),
      admin: adm({ count: 0 }), registrations: { count: 0, first_at: null, latest_at: null, at: [] },
      history: { seasons: 1, synced: 0, manual: 1 }, setup: { done: 1, total: 1 },
      data: { players: 1, games: 0, players_with_email: 0, players_with_mobile: 0, emails_imported: 0, last_sync_at: null, last_sync_status: null } }),
  ]
  const { page, ctx, errors } = await open('/admin/super/trial-summary', { clubs: NEW })
  const row = (n) => page.locator('[data-testid="trial-row"]').filter({ hasText: n })
  const t = async (n) => textOf(row(n))

  const roles = await t('Roles CC')
  ck('Club: the town and state are shown', /Applecross, WA/.test(roles), roles)
  ck('Club: the admin is shown by first and last name', /Jane Smith/.test(roles), roles)
  ck('Club: a publicly listed role is shown, in the role colour', /President/.test(await textOf(row('Roles CC').locator('[data-testid="trial-admin-role"]'))) && /emerald/.test(await classOf(row('Roles CC').locator('[data-testid="trial-admin-role"]'))))
  ck('Club: how many club admin users the club has', /2 club admin users/.test(await textOf(row('Roles CC').locator('[data-testid="trial-admin-count"]'))), roles)
  ck('Club: the email is still a mailto link', await has(row('Roles CC').locator('a[href="mailto:jane@roles.example"]')))
  const off = await t('Offlist CC')
  ck('Club: an admin not on the listed committee is flagged as possibly not a committee member', /possibly not a committee member/i.test(off) && /amber/.test(await classOf(row('Offlist CC').locator('[data-testid="trial-admin-role"]'))), off)
  ck('Club: ...and there is no role invented for them', !/President|Secretary|Treasurer/.test(off), off)
  ck('Club: one admin reads "1 club admin user"', /\b1 club admin user\b(?!s)/.test(off), off)
  const nc = await t('Nocommittee CC')
  ck('Club: no listed committee says there is nothing to check against, not "not on it"', /no committee listed to check/i.test(nc) && !/possibly not a committee/i.test(nc), nc)
  ck('Club: a state alone is shown', /\bVIC\b/.test(await textOf(row('Nocommittee CC').locator('[data-testid="trial-place"]'))))
  const na = await t('Noadmin CC')
  ck('Club: a club with no admin user says so', /no club admin users yet/i.test(na) && /amber/.test(await classOf(row('Noadmin CC').locator('[data-testid="trial-admin-count"]'))), na)
  ck('Club: a club with no address shows no place line', (await row('Noadmin CC').locator('[data-testid="trial-place"]').count()) === 0)

  ck('Signed up: a club that registered twice says so', /registered 2 times/i.test(await textOf(row('Roles CC').locator('[data-testid="trial-repeat"]'))))
  const fmt = (iso) => page.evaluate((v) => new Date(v).toLocaleDateString('en-AU', { day: 'numeric', month: 'short', year: 'numeric' }), iso)
  const repeatText = await textOf(row('Roles CC').locator('[data-testid="trial-repeat"]'))
  ck('...with the latest registration date', repeatText.includes(`latest ${await fmt(day(-20))}`), repeatText)
  const repeatEl = row('Roles CC').locator('[data-testid="trial-repeat"]')
  const repeatTitle = (await repeatEl.count() ? await repeatEl.first().getAttribute('title') : '') || ''
  ck('...and every date on hover', repeatTitle.includes(await fmt(day(-90))) && repeatTitle.includes(await fmt(day(-20))), repeatTitle)
  ck('...but a club that registered once shows no flag', (await row('Offlist CC').locator('[data-testid="trial-repeat"]').count()) === 0)
  ck('...and the amber flag stands out', /amber/.test(await classOf(row('Roles CC').locator('[data-testid="trial-repeat"] span'))))
  ck('the Registered again chip counts the one club', (await textOf(page.locator('[data-testid="trial-chip-count-repeat"]'))).trim() === '1')
  await clickIf(page.locator('[data-testid="trial-chip-repeat"]'))
  ck('...and lists only it', (await page.locator('[data-testid="trial-row"]').count()) === 1 && /Roles CC/.test(await textOf(page.locator('[data-testid="trial-row"]'))))
  await clickIf(page.locator('[data-testid="trial-chip-active"]'))

  ck('Activity: seasons of history, split by where they came from',
     /3 seasons of history: 2 from PlayHQ, 1 entered or imported/.test(await textOf(row('Roles CC').locator('[data-testid="trial-history"]'))))
  ck('Activity: one season reads "1 season"', /^1 season of history: 1 from PlayHQ, 0 entered or imported/.test(await textOf(row('Offlist CC').locator('[data-testid="trial-history"]'))))
  ck('Activity: no history says so', /no season history yet/i.test(await textOf(row('Nocommittee CC').locator('[data-testid="trial-history"]'))))
  ck('Activity: setup steps done over the total', /Setup: 2 of 14 steps done/.test(await textOf(row('Roles CC').locator('[data-testid="trial-setup"]'))))
  ck('Activity: one step reads "1 step"', /Setup: 1 of 1 step done/.test(await textOf(row('Noadmin CC').locator('[data-testid="trial-setup"]'))))
  ck('Activity: a club with no setup steps shows no setup line', (await row('Nocommittee CC').locator('[data-testid="trial-setup"]').count()) === 0)
  ck('Activity: player emails and mobiles are counted, with the Comms import',
     /Player contacts: 2 emails · 1 mobile · 2 imported to Comms/.test(await textOf(row('Roles CC').locator('[data-testid="trial-contacts"]'))), await textOf(row('Roles CC').locator('[data-testid="trial-contacts"]')))
  ck('Activity: none loaded says so', /no player emails or mobiles loaded/i.test(await textOf(row('Offlist CC').locator('[data-testid="trial-contacts"]'))))
  ck('Activity: emails with no mobiles shows both counts', /3 emails · 0 mobiles/.test(await textOf(row('Nocommittee CC').locator('[data-testid="trial-contacts"]'))))
  const table = page.locator('[data-testid="trial-table"]')
  const clipped = await table.count() ? await table.evaluate((el) => el.scrollWidth - el.clientWidth) : -1
  ck('the wider cells still fit at 1500px without scrolling the table', clipped >= 0 && clipped <= 1, String(clipped))
  ck('no page errors', errors.length === 0, errors.join(' | '))
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/trial-summary-details-1500.png`, fullPage: false })
  await ctx.close()
}
{
  const { page, ctx } = await open('/admin/super/trial-summary', { width: 390 })
  const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
  ck('no horizontal page scroll at 390px (the table scrolls inside its card)', over <= 1 && await has(page.locator('[data-testid="trial-table"]')), String(over))
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/trial-summary-390.png`, fullPage: false })
  await ctx.close()
}
{
  const { page, ctx } = await open('/admin/super/trial-summary', { fail: true })
  ck('a failed load is shown, not swallowed', /could not load|boom/i.test(await textOf(page.locator('main, body'))))
  await ctx.close()
}
{
  const { page, ctx } = await open('/admin/super/hub/reporting')
  const link = page.locator('a[href="/admin/super/trial-summary"]')
  ck('the Reporting hub links to Trial Summary', await has(link) && /trial summary/i.test(await textOf(link)), await textOf(page.locator('main, body')))
  await ctx.close()
}

await browser.close()
console.log(`\n${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
