// Better HQ > Reporting > Trial Summary, Calendar view, driven in Chromium with the API stubbed at the network.
//
//   npx vite build && npx vite preview --port 5204 &
//   node frontend/verification/verify_trial_calendar_browser.mjs [baseUrl]
//
// The ask: next to the list, a calendar of the clubs the chips and search leave, showing the day each trial
// started, the days it has run, the days it has left, every campaign and one-off BetterComms email with its
// recipients and name on hover, the setup steps done and the days the club used the admin. Month opens as a
// timeline so 20 overlapping trials still read on one screen. Control runs must REPORT, not crash.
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
const attrOf = async (l, a) => (await l.count() ? (await l.first().getAttribute(a)) || '' : '')

const NOW = '2026-12-16T04:00:00Z'                     // midday 16 Dec in Perth
const iso = (d) => d.toISOString().slice(0, 10)
const D = (m, d) => iso(new Date(Date.UTC(2026, m - 1, d)))
const add = (s, n) => iso(new Date(Date.parse(s + 'T00:00:00Z') + n * 86400000))

const listClub = (o) => ({
  slug: o.name.toLowerCase().replace(/ /g, '-'), trial_open_ended: false, trial_ended_at: null, ending_soon: false, signed_up_at: '2026-12-01T00:00:00Z',
  signed_up_from: 'registration', signup_channel: 'Self-serve', origin: null, admin_name: null, admin_email: null, contact_source: null,
  admin: { name: 'Sam Admin' }, members: 1, last_login_at: null, modules: [],
  activity: { views: 0, views_recent: 0, active_days: 0, active_days_recent: 0, active_people: 0, last_active_at: null, top_areas: [] },
  data: { players: 0, games: 0, last_sync_at: null, last_sync_status: null }, ...o,
})

// Four hand-made clubs (one archived), then seventeen more so twenty trials overlap in December.
const CLUBS = [
  listClub({ org_id: 'alpha', name: 'Alpha CC', status: 'on_trial', trial_ends_at: '2026-12-24T02:00:00Z', days_left: 8 }),
  listClub({ org_id: 'bravo', name: 'Bravo CC', status: 'trial_ended', trial_ended_at: '2026-12-04T02:00:00Z' }),
  listClub({ org_id: 'charlie', name: 'Charlie CC', status: 'paying', stripe: true }),
  listClub({ org_id: 'archived', name: 'Archived CC', status: 'archived', trial_ends_at: '2026-12-20T02:00:00Z', days_left: 4 }),
]
const CAL = {
  alpha: { signed_up_on: D(12, 10), trial: { start: D(12, 10), end: D(12, 24), start_from: 'trial_start', end_from: 'list', open_ended: false },
    days: {
      [D(12, 10)]: { emails: [{ kind: 'campaign', sequence_name: 'Trial journey', step: 0, step_name: 'Day 0: Welcome', template_name: 'Trial welcome, getting started', recipients: 2 }],
        steps: [], activity: { views: 12, people: 2, areas: ['selection', 'players'] } },
      [D(12, 11)]: { emails: [{ kind: 'one_off', name: 'December newsletter', subject: "What's new", recipients: 3 }],
        steps: [{ key: 'branding', title: 'Logo, colours and player names', how: 'ticked' }, { key: 'full_rebuild', title: 'Run your first full sync', how: 'found' }], activity: null },
    } },
  bravo: { signed_up_on: D(11, 20), trial: { start: D(11, 20), end: D(12, 4), open_ended: false },
    days: { [D(12, 5)]: { emails: [{ kind: 'campaign', step: 4, step_name: 'Trial ended', template_name: 'Your trial has finished', recipients: 1 }], steps: [], activity: null } } },
  charlie: { signed_up_on: D(11, 25), trial: { start: D(11, 25), end: D(12, 9), end_from: 'latest_module_trial', open_ended: false }, days: {} },
  archived: { signed_up_on: D(12, 6), trial: { start: D(12, 6), end: D(12, 20), open_ended: false }, days: {} },
}
for (let i = 0; i < 17; i++) {
  const id = `x${i}`
  const start = D(12, 1 + i)
  CLUBS.push(listClub({ org_id: id, name: `Extra ${String(i + 1).padStart(2, '0')} CC`, status: 'on_trial', trial_ends_at: add(start, 14) + 'T02:00:00Z', days_left: 1 }))
  CAL[id] = { signed_up_on: start, trial: { start, end: add(start, 14), open_ended: false }, days: {} }
}
const calendarFor = (start, end, readable = true) => ({
  tz: 'Australia/Perth', start, end, today: '2026-12-16', one_off_emails_readable: readable,
  clubs: Object.fromEntries(Object.entries(CAL).map(([k, v]) => [k, { ...v, days: Object.fromEntries(Object.entries(v.days).filter(([d]) => d >= start && d <= end)) }])),
})

const browser = await chromium.launch({ executablePath: EXECUTABLE })

async function open(path, { width = 1500, readable = true, calFail = false } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height: 1300 } })
  const page = await ctx.newPage()
  await page.clock.setFixedTime(new Date(NOW))
  const errors = [], wire = []
  page.on('pageerror', (e) => errors.push(String(e)))
  await page.route('**/api/**', async (route) => {
    const u = new URL(route.request().url())
    const p = u.pathname.replace(/^\/api/, '')
    wire.push(route.request().method() + ' ' + p + u.search)
    const json = (b, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(b) })
    if (/\/auth\/me/.test(p)) return json({ id: 'boss', username: 'boss', display_name: 'Boss', role: 'super_admin', entitlements: { modules: [], status: 'active' } })
    if (/super\/trial-summary\/calendar$/.test(p)) {
      return calFail ? json({ detail: 'Pick at most 62 days at a time.' }, 400)
        : json(calendarFor(u.searchParams.get('start'), u.searchParams.get('end'), readable))
    }
    if (/super\/trial-summary$/.test(p)) return json({ clubs: CLUBS, generated_at: NOW, recent_days: 7, ending_soon_days: 3 })
    return json([])
  })
  await page.goto(BASE + path, { waitUntil: 'domcontentloaded' })
  await page.locator('h1').first().waitFor({ state: 'visible', timeout: 15000 }).catch(() => {})
  await page.waitForTimeout(1000)
  return { page, ctx, errors, wire }
}
const calls = (wire) => wire.filter((w) => /trial-summary\/calendar/.test(w))
const settle = async (page) => {
  await page.locator('[data-testid="cal-timeline"], [data-testid="cal-grid"], [data-testid="cal-week"], [data-testid="cal-day"], [data-testid="cal-empty"]')
    .first().waitFor({ state: 'visible', timeout: 8000 }).catch(() => {})
}
const hoverDay = async (page, org, day) => {
  const bar = page.locator(`[data-testid="cal-bar"][data-org="${org}"][data-day="${day}"]`)
  if (!(await bar.count())) return ''
  await bar.first().hover()
  await page.waitForTimeout(150)
  return textOf(page.locator('[data-testid="cal-hint"]'))
}

{
  const { page, ctx, errors, wire } = await open('/admin/super/trial-summary')
  ck('the page still opens on the list', await has(page.locator('[data-testid="trial-table"]')) && !(await has(page.locator('[data-testid="trial-calendar"]'))))
  ck('...and asks for no calendar until it is opened', calls(wire).length === 0, calls(wire).join(' | '))
  ck('there is a Calendar switch', await has(page.locator('[data-testid="trial-view-calendar"]')))
  await clickIf(page.locator('[data-testid="trial-view-calendar"]'))
  await settle(page)
  ck('Calendar puts view=calendar in the address', /view=calendar/.test(page.url()), page.url())
  ck('the month asks for whole weeks around December as a GET, once',
     calls(wire).length === 1 && calls(wire)[0] === 'GET /club-admin/super/trial-summary/calendar?start=2026-11-30&end=2027-01-03', calls(wire).join(' | '))
  ck('the month opens as a timeline', await has(page.locator('[data-testid="cal-timeline"]')) && (await attrOf(page.locator('[data-testid="cal-layout-timeline"]'), 'aria-pressed')) === 'true')
  ck('the title names the month', /december 2026/i.test(await textOf(page.locator('[data-testid="cal-title"]'))))
  const rows = page.locator('[data-testid="cal-row"]')
  ck('twenty overlapping trials, one row each (Current leaves the archived club out)', (await rows.count()) === 20, String(await rows.count()))
  const height = await page.locator('[data-testid="cal-timeline"]').evaluate((el) => el.getBoundingClientRect().height).catch(() => -1)
  ck('...and they fit in one screen', height > 0 && height < 650, String(height))
  ck('the rows follow the list order (Trial ends, latest first)', /Extra 17 CC/.test(await textOf(rows.first())), await textOf(rows.first()))
  const kind = (org, d) => attrOf(page.locator(`[data-testid="cal-bar"][data-org="${org}"][data-day="${d}"]`), 'data-kind')
  ck('a day before the trial has no bar', (await kind('alpha', D(12, 9))) === '')
  ck('the trial start is a day so far', (await kind('alpha', D(12, 10))) === 'past')
  ck('today is a day so far', (await kind('alpha', D(12, 16))) === 'past')
  ck('tomorrow to the end are days still to run', (await kind('alpha', D(12, 17))) === 'left' && (await kind('alpha', D(12, 24))) === 'left')
  ck('nothing after the end', (await kind('alpha', D(12, 25))) === '')
  ck('an ended trial still shows its "trial ended" email the day after', (await kind('bravo', D(12, 5))) === 'after')
  ck('a paying club shows its trial', (await kind('charlie', D(12, 9))) === 'past')
  const alphaRow = await textOf(rows.filter({ hasText: 'Alpha CC' }))
  ck('the row says where the trial stands', /day 7 of 14 · 8 days left/i.test(alphaRow), alphaRow)
  ck('a trial that starts tomorrow says when, not "day 0"', /starts thu,? 17 dec · 14 days/i.test(await textOf(rows.filter({ hasText: 'Extra 17 CC' }))),
     await textOf(rows.filter({ hasText: 'Extra 17 CC' })))
  ck('the ended club says so', /trial ended .*4 dec, not converted/i.test(await textOf(rows.filter({ hasText: 'Bravo CC' }))))

  const h10 = await hoverDay(page, 'alpha', D(12, 10))
  ck('hover: a campaign step by its shorter name, with recipients and the template',
     /campaign step: day 0: welcome/i.test(h10) && /2 recipients/i.test(h10) && /template "trial welcome, getting started"/i.test(h10), h10)
  ck('hover: the trial start', /trial started/i.test(h10), h10)
  ck('hover: that day\'s admin use', /12 page views by 2 people · selection, players/i.test(h10), h10)
  const faded = await page.locator('[data-testid="cal-row"]:not([data-org="alpha"]).opacity-20').count()
  ck('hovering a club picks it out (every other row fades)', faded === 19, String(faded))
  const h11 = await hoverDay(page, 'alpha', D(12, 11))
  ck('hover: a one-off BetterComms email by name with recipients', /bettercomms email: december newsletter/i.test(h11) && /3 recipients/i.test(h11), h11)
  ck('hover: the setup steps done, and which one was found done', /logo, colours and player names/i.test(h11) && /run your first full sync \(found done/i.test(h11), h11)
  ck('hover: a day nobody used the admin says so', /nobody at the club used the admin/i.test(h11), h11)
  const dots = await page.locator(`[data-testid="cal-bar"][data-org="alpha"][data-day="${D(12, 11)}"] [data-testid="cal-dots"] > span`).count()
  ck('the timeline marks the day with a dot each for the email and the steps', dots === 2, String(dots))
  const spill = await page.evaluate(() => [...document.querySelectorAll('[data-testid="cal-timeline"] [data-testid="cal-dots"]')]
    .filter((m) => { const c = m.closest('[data-testid="cal-bar"]').getBoundingClientRect(), r = m.getBoundingClientRect(); return r.left < c.left - 0.5 || r.right > c.right + 0.5 }).length)
  ck('...and no day\'s marks spill into the next day', spill === 0, String(spill))
  ck('a day with admin use is underlined, a day without is not',
     await has(page.locator(`[data-testid="cal-bar"][data-org="alpha"][data-day="${D(12, 10)}"] [data-testid="cal-activity"]`))
     && !(await has(page.locator(`[data-testid="cal-bar"][data-org="alpha"][data-day="${D(12, 11)}"] [data-testid="cal-activity"]`))))
  ck('the legend explains the marks', /campaign step email/i.test(await textOf(page.locator('[data-testid="cal-legend"]')))
     && /one-off bettercomms email/i.test(await textOf(page.locator('[data-testid="cal-legend"]'))))

  if (SHOTS) {
    await page.mouse.move(5, 5)
    await page.screenshot({ path: `${SHOTS}/trial-calendar-timeline.png`, fullPage: true })
  }

  await page.locator('[data-testid="trial-search"]').fill('alpha')
  await page.waitForTimeout(200)
  ck('the search narrows the calendar too', (await rows.count()) === 1, String(await rows.count()))
  await page.locator('[data-testid="trial-search"]').fill('')
  await clickIf(page.locator('[data-testid="trial-chip-all"]'))
  await page.waitForTimeout(200)
  ck('All brings the archived club into the calendar', await has(rows.filter({ hasText: 'Archived CC' })))
  await clickIf(page.locator('[data-testid="trial-chip-active"]'))

  await clickIf(page.locator('[data-testid="cal-layout-grid"]'))
  await settle(page)
  ck('Grid draws the month as weeks', await has(page.locator('[data-testid="cal-grid"]')) && /layout=grid/.test(page.url()), page.url())
  ck('...without asking again for the same days', calls(wire).length === 1, calls(wire).join(' | '))
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/trial-calendar-grid.png`, fullPage: true })

  await clickIf(page.locator('[data-testid="cal-view-week"]'))
  await settle(page)
  ck('Week asks for Monday to Sunday', calls(wire).at(-1) === 'GET /club-admin/super/trial-summary/calendar?start=2026-12-14&end=2026-12-20', calls(wire).at(-1))
  ck('...and is titled by its days', /mon,? 14 dec to sun,? 20 dec 2026/i.test(await textOf(page.locator('[data-testid="cal-title"]'))), await textOf(page.locator('[data-testid="cal-title"]')))
  await clickIf(page.locator('[data-testid="cal-prev"]'))
  await settle(page)
  ck('the previous week reads 7 to 13 Dec', calls(wire).at(-1) === 'GET /club-admin/super/trial-summary/calendar?start=2026-12-07&end=2026-12-13', calls(wire).at(-1))
  const wk = await textOf(page.locator('[data-testid="cal-week"]'))
  if (SHOTS) { await page.mouse.move(5, 5); await page.screenshot({ path: `${SHOTS}/trial-calendar-week.png`, fullPage: true }) }
  ck('the week writes each event out', /day 0: welcome · 2/i.test(wk) && /december newsletter · 3/i.test(wk) && /logo, colours and player names/i.test(wk), wk.slice(0, 300))

  await clickIf(page.locator('[data-testid="cal-view-day"]'))
  await settle(page)
  ck('Day opens on the date the week was showing (9 Dec)', calls(wire).at(-1) === 'GET /club-admin/super/trial-summary/calendar?start=2026-12-09&end=2026-12-09', calls(wire).at(-1))
  await clickIf(page.locator('[data-testid="cal-next"]'))
  await settle(page)
  await clickIf(page.locator('[data-testid="cal-next"]'))
  await settle(page)
  ck('...and steps a day at a time', calls(wire).at(-1) === 'GET /club-admin/super/trial-summary/calendar?start=2026-12-11&end=2026-12-11', calls(wire).at(-1))
  const dayText = await textOf(page.locator('[data-testid="cal-day"]'))
  ck('Day lists the emails, steps and clubs for that date', /december newsletter · 3 recipients/i.test(dayText) && /run your first full sync \(found done\)/i.test(dayText), dayText.slice(0, 300))
  await clickIf(page.locator('[data-testid="cal-today"]'))
  await settle(page)
  ck('Today returns to today', calls(wire).at(-1) === 'GET /club-admin/super/trial-summary/calendar?start=2026-12-16&end=2026-12-16', calls(wire).at(-1))

  await clickIf(page.locator('[data-testid="cal-view-month"]'))
  await settle(page)
  await clickIf(page.locator('[data-testid="cal-prev"]'))
  await settle(page)
  ck('the previous month reads November\'s weeks', calls(wire).at(-1) === 'GET /club-admin/super/trial-summary/calendar?start=2026-10-26&end=2026-12-06', calls(wire).at(-1))
  ck('...as a grid still (the layout stays chosen)', await has(page.locator('[data-testid="cal-grid"]')))
  await clickIf(page.locator('[data-testid="cal-layout-timeline"]'))
  await clickIf(page.locator('[data-testid="cal-next"]'))
  await settle(page)

  await clickIf(page.locator('[data-testid="cal-row"][data-org="alpha"] [data-testid="cal-name"]'))
  await page.waitForTimeout(400)
  ck('clicking a club\'s name opens its row in the list', await has(page.locator('[data-testid="trial-table"]'))
     && (await attrOf(page.locator('#trial-row-alpha'), 'data-focused')) === 'true' && !/view=calendar/.test(page.url()), page.url())
  ck('no page errors', errors.length === 0, errors.join(' | '))
  await ctx.close()
}

{
  const { page, ctx } = await open('/admin/super/trial-summary?view=calendar&cal=week&date=2026-12-16')
  await settle(page)
  ck('a link opens the same view and week', await has(page.locator('[data-testid="cal-week"]')) && /14 dec/i.test(await textOf(page.locator('[data-testid="cal-title"]'))))
  await ctx.close()
}

{
  const { page, ctx } = await open('/admin/super/trial-summary?view=calendar', { readable: false })
  await settle(page)
  ck('with no outreach org, the calendar says one-off emails cannot be shown',
     /one-off emails cannot be shown/i.test(await textOf(page.locator('[data-testid="trial-calendar"]'))))
  await ctx.close()
}

{
  const { page, ctx } = await open('/admin/super/trial-summary?view=calendar', { calFail: true })
  await page.waitForTimeout(600)
  ck('a failed calendar load says why', /62 days/i.test(await textOf(page.locator('[data-testid="trial-calendar"]'))))
  await ctx.close()
}

{
  const { page, ctx, errors } = await open('/admin/super/trial-summary?view=calendar', { width: 390 })
  await settle(page)
  const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
  ck('at 390px the page does not scroll sideways (the timeline scrolls in its own box)', over <= 1, String(over))
  ck('...and the timeline is there to scroll', await has(page.locator('[data-testid="cal-timeline"]')))
  await page.locator('[data-testid="cal-timeline"]').evaluate((el) => { el.scrollLeft = 400 }).catch(() => {})
  const nameLeft = await page.locator('[data-testid="cal-row"]').first().evaluate((el) => el.getBoundingClientRect().left
    - el.closest('[data-testid="cal-timeline"]').getBoundingClientRect().left).catch(() => -99)
  ck('...with the club names held in place as the days scroll', Math.abs(nameLeft) <= 2, String(nameLeft))
  ck('no page errors at 390px', errors.length === 0, errors.join(' | '))
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/trial-calendar-390.png`, fullPage: true })
  await ctx.close()
}

await browser.close()
console.log(`\n${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
