// Drives the real All Clubs screen (Super Admin bulk rebuild) and the club Sync screen (per-club rebuild) in
// Chromium, with the API stubbed at the network layer.
//
//   npx vite preview --outDir <build> --port 5199 &
//   node verification/verify_public_cache_rebuild_browser.mjs [baseUrl]
//
// Asked for: a Super Admin rebuilds the kept public-page answers for a selection of clubs (all in the list,
// current trials, expired trials, archived, subscribed to BetterStats, other groups) and can search for clubs.
// Each check reads what the screen shows and the exact request that goes over the wire.
import { chromium } from 'playwright'

const BASE = process.argv[2] || 'http://127.0.0.1:5199'
const EXECUTABLE = process.env.PW_CHROMIUM || '/opt/pw-browsers/chromium-1194/chrome-linux/chrome'
const SHOTS = process.env.SHOTS || '/tmp'

let pass = 0, fail = 0
const ck = (name, cond, extra = '') => {
  if (cond) { pass++; console.log(`PASS ${name}`) }
  else { fail++; console.log(`FAIL ${name}${extra ? `  ${extra}` : ''}`) }
}

const iso = (offsetDays) => new Date(Date.now() + offsetDays * 86400000).toISOString()
const sub = (module, status, extra = {}) => ({
  module, name: module, status, is_trial_expired: false, trial_started_at: null, trial_ends_at: null, renewal_date: null, ...extra,
})
const club = (id, name, extra = {}) => ({
  id, slug: id, name, short_name: null, archived_at: null, modules: [], module_subscriptions: [], created_at: iso(-90),
  last_full_sync_at: iso(-1), last_active_at: iso(-100), public_pages_built_at: null, engagement_actions: {}, ...extra,
})
const hoursAgo = (h) => new Date(Date.now() - h * 3600000).toISOString()

const CLUBS = [
  club('alpha', 'Alpha CC', { module_subscriptions: [sub('core', 'active')], public_pages_built_at: hoursAgo(1), last_active_at: iso(-2) }),
  club('bravo', 'Bravo CC', { module_subscriptions: [sub('core', 'trial', { trial_ends_at: iso(10) })] }),
  club('charlie', 'Charlie CC', { module_subscriptions: [sub('core', 'trial', { trial_ends_at: iso(2) })], public_pages_built_at: hoursAgo(200) }),
  club('delta', 'Delta CC', { module_subscriptions: [sub('core', 'trial', { is_trial_expired: true, trial_ends_at: iso(-5) })], public_pages_built_at: hoursAgo(190) }),
  club('foxtrot', 'Foxtrot Wanderers', { module_subscriptions: [sub('core', 'active'), sub('select', 'active')], public_pages_built_at: hoursAgo(210), last_active_at: iso(-10),
    fixture_spread: { midweek: 6, midweek_weeks: 4, friday: 0, weekend: 9, window_days: 42, needs_midweek_sync: true } }),
  club('golf', 'Golf CC', { fixture_spread: { midweek: 1, midweek_weeks: 1, friday: 0, weekend: 9, window_days: 42, needs_midweek_sync: false } }),
]
const ARCHIVED = [club('echo', 'Echo CC (old)', { archived_at: iso(-200), module_subscriptions: [sub('core', 'active')], public_pages_built_at: hoursAgo(500) })]

function makeState() {
  return { calls: [], bulk: { running: false, cancel: false, total: 0, done: 0, current: null, started_at: null, finished_at: null, results: [] }, polls: 0 }
}

async function stubSuper(page, state) {
  await page.route(/\/api\//, async (route) => {
    const req = route.request()
    const url = new URL(req.url())
    const p = url.pathname.replace(/^\/api/, '')
    const method = req.method()
    const body = req.postData() ? JSON.parse(req.postData()) : null
    state.calls.push({ method, p, q: url.search, body })
    const json = (b, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(b) })
    if (p === '/auth/me') {
      return json({ id: 'su', username: 'root', display_name: 'Root', role: 'super_admin', club_id: 'alpha', club_slug: 'alpha',
        is_primary_admin: true, can_switch_clubs: true, entitlements: { modules: ['select'], status: 'active', billing_modules: [] }, capabilities: [] })
    }
    if (p === '/club-admin/super/clubs') {
      return json(url.searchParams.get('include_archived') === 'true' ? [...CLUBS, ...ARCHIVED] : CLUBS)
    }
    if (p === '/club-admin/super/general-settings') return json({ default_trial_days: 14 })
    if (p === '/club-admin/super/public-caches/bulk-status') {
      state.polls++
      if (state.bulk.running && state.polls > 2) {
        state.bulk = { ...state.bulk, running: false, done: state.bulk.total, current: null, finished_at: Date.now() / 1000,
          results: [{ org_id: 'bravo', seconds: 3.2, failures: 2 }] }
      } else if (state.bulk.running && !state.frozen) {
        state.bulk = { ...state.bulk, done: Math.min(state.bulk.done + 1, state.bulk.total - 1), current: state.bulk.ids[state.bulk.done] }
      }
      return json(state.bulk)
    }
    if (p === '/club-admin/super/public-caches/rebuild' && method === 'POST') {
      state.bulk = { running: true, cancel: false, total: body.club_ids.length, done: 0, current: body.club_ids[0], ids: body.club_ids,
        started_at: Date.now() / 1000, finished_at: null, results: [] }
      state.polls = 0
      return json({ started: true, queued: body.club_ids.length, skipped: 0, bulk: state.bulk }, 202)
    }
    if (p === '/club-admin/super/public-caches/bulk-cancel') return json({ cancelled: true, bulk: state.bulk }, 202)
    if (p === '/club-admin/super/public-caches/schedules' && method === 'GET') return json({ items: state.schedules || [] })
    if (p === '/club-admin/super/public-caches/schedules' && method === 'POST') {
      if (state.scheduleError) return json({ detail: state.scheduleError }, 422)
      const row = { id: 'new1', run_at: body.run_at, label: body.label, status: 'pending', clubs: body.club_ids.length, total: body.club_ids.length,
        done: 0, failed_clubs: 0, note: null, skipped: 0 }
      state.schedules = [row, ...(state.schedules || [])]
      return json(row, 201)
    }
    const cancelMatch = p.match(/^\/club-admin\/super\/public-caches\/schedules\/([^/]+)\/cancel$/)
    if (cancelMatch && method === 'POST') {
      state.schedules = (state.schedules || []).map((r) => (r.id === cancelMatch[1] ? { ...r, status: 'cancelled' } : r))
      return json({ id: cancelMatch[1], status: 'cancelled' })
    }
    return json([], 200)
  })
}

const noOverflow = (page) => page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1)
const names = (page) => page.getByTestId('rebuild-club-list').locator('label span.truncate').allInnerTexts()
const chipText = (page, label) => page.getByRole('button', { name: new RegExp(`^${label}`) })
const rebuildBtn = (page) => page.getByRole('button', { name: /^REBUILD \d+ CLUBS?$|^STARTING/ })

const browser = await chromium.launch({ executablePath: EXECUTABLE })

// ── All Clubs ──────────────────────────────────────────────────────────────
for (const width of [1440, 390]) {
  const ctx = await browser.newContext({ viewport: { width, height: 1000 } })
  const page = await ctx.newPage()
  const errors = []
  page.on('pageerror', (e) => errors.push(e.message))
  const state = makeState()
  await stubSuper(page, state)
  let dialogs = []
  page.on('dialog', async (d) => { dialogs.push(d.message()); await d.accept() })
  await page.goto(`${BASE}/admin/super/clubs`)
  await page.getByRole('button', { name: 'REBUILD PUBLIC PAGES' }).waitFor({ timeout: 20000 })
  ck(`${width}: the panel is closed until asked for`, (await page.getByTestId('public-cache-rebuild').count()) === 0)
  await page.getByRole('button', { name: 'REBUILD PUBLIC PAGES' }).click()
  await page.getByTestId('public-cache-rebuild').waitFor()

  // groups
  ck(`${width}: default group lists every club in the list`, (await names(page)).length === 6, JSON.stringify(await names(page)))
  ck(`${width}: button counts them`, (await rebuildBtn(page).innerText()) === 'REBUILD 6 CLUBS')

  await chipText(page, 'Current trials').click()
  ck(`${width}: current trials = Bravo and Charlie (not Delta, expired)`,
    JSON.stringify((await names(page)).sort()) === JSON.stringify(['Bravo CC', 'Charlie CC']), JSON.stringify(await names(page)))
  await chipText(page, 'Trials ending soon').click()
  ck(`${width}: ending soon = Charlie only`, JSON.stringify(await names(page)) === JSON.stringify(['Charlie CC']))
  await chipText(page, 'Expired trials').click()
  ck(`${width}: expired = Delta only`, JSON.stringify(await names(page)) === JSON.stringify(['Delta CC']))
  await chipText(page, 'Subscribed to BetterStats').click()
  ck(`${width}: subscribed = Alpha and Foxtrot (active core)`,
    JSON.stringify((await names(page)).sort()) === JSON.stringify(['Alpha CC', 'Foxtrot Wanderers']), JSON.stringify(await names(page)))
  await chipText(page, 'Never built').click()
  ck(`${width}: never built = Bravo and Golf`,
    JSON.stringify((await names(page)).sort()) === JSON.stringify(['Bravo CC', 'Golf CC']), JSON.stringify(await names(page)))
  await chipText(page, 'Not built in the last week').click()
  ck(`${width}: not built in a week = everyone but Alpha`,
    JSON.stringify((await names(page)).sort()) === JSON.stringify(['Bravo CC', 'Charlie CC', 'Delta CC', 'Foxtrot Wanderers', 'Golf CC']), JSON.stringify(await names(page)))
  await chipText(page, 'Regular mid-week games').click()
  ck(`${width}: regular mid-week games = Foxtrot only (Golf had one), with the badge`,
    JSON.stringify(await names(page)) === JSON.stringify(['Foxtrot Wanderers'])
    && (await page.getByTestId('rebuild-club-list').getByText('Mid-week', { exact: true }).count()) === 1, JSON.stringify(await names(page)))
  ck(`${width}: no sideways scroll with the badge showing`, await noOverflow(page))
  await page.getByTestId('public-cache-rebuild').screenshot({ path: `${SHOTS}/midweek-${width}.png` })
  await chipText(page, 'Admin active in the last 30 days').click()
  ck(`${width}: recently active = Alpha and Foxtrot`,
    JSON.stringify((await names(page)).sort()) === JSON.stringify(['Alpha CC', 'Foxtrot Wanderers']), JSON.stringify(await names(page)))

  // archived: asks the server for archived clubs, and lists them
  const before = state.calls.filter((c) => c.p === '/club-admin/super/clubs' && c.q.includes('include_archived=true')).length
  await chipText(page, 'Archived clubs').click()
  await page.getByTestId('rebuild-club-list').getByText('Echo CC (old)').waitFor({ timeout: 8000 })
  const after = state.calls.filter((c) => c.p === '/club-admin/super/clubs' && c.q.includes('include_archived=true')).length
  ck(`${width}: archived group fetches archived clubs`, after === before + 1, `${before} -> ${after}`)
  ck(`${width}: archived = Echo only`, JSON.stringify(await names(page)) === JSON.stringify(['Echo CC (old)']))
  ck(`${width}: archived club is labelled`, (await page.getByTestId('rebuild-club-list').getByText('Archived', { exact: true }).count()) === 1)

  // search + untick, then the exact request
  await chipText(page, 'All clubs in the list').click()
  ck(`${width}: with archived loaded, all = 7`, (await names(page)).length === 7, JSON.stringify(await names(page)))
  await page.getByLabel('Search clubs to rebuild').fill('cc')
  ck(`${width}: search "cc" keeps the CC clubs`, (await names(page)).length === 6, JSON.stringify(await names(page)))
  await page.getByLabel('Search clubs to rebuild').fill('wander')
  ck(`${width}: search finds a club by part of its name`, JSON.stringify(await names(page)) === JSON.stringify(['Foxtrot Wanderers']))
  await page.getByLabel('Search clubs to rebuild').fill('golf')
  ck(`${width}: search matches the web address too`, JSON.stringify(await names(page)) === JSON.stringify(['Golf CC']))
  await page.getByLabel('Search clubs to rebuild').fill('zzzz')
  ck(`${width}: no match says so and disables the button`,
    (await page.getByText('No clubs match.').count()) === 1 && await rebuildBtn(page).isDisabled())
  await page.getByLabel('Search clubs to rebuild').fill('')

  await chipText(page, 'Current trials').click()
  await page.getByTestId('rebuild-club-list').getByText('Charlie CC').click()   // untick Charlie
  ck(`${width}: unticking one drops the count`, (await rebuildBtn(page).innerText()) === 'REBUILD 1 CLUB')
  // a group change forgets the unticks
  await chipText(page, 'Expired trials').click()
  await chipText(page, 'Current trials').click()
  ck(`${width}: changing group resets the ticks`, (await rebuildBtn(page).innerText()) === 'REBUILD 2 CLUBS')
  await page.getByTestId('rebuild-club-list').getByText('Charlie CC').click()

  state.calls.length = 0
  await rebuildBtn(page).click()
  await page.getByTestId('rebuild-progress').waitFor({ timeout: 8000 })
  const post = state.calls.find((c) => c.method === 'POST' && c.p === '/club-admin/super/public-caches/rebuild')
  ck(`${width}: confirm shown with the count`, dialogs.length === 1 && /1 club\?/.test(dialogs[0]), dialogs[0])
  ck(`${width}: the request carries exactly the ticked clubs`, !!post && JSON.stringify(post.body) === JSON.stringify({ club_ids: ['bravo'] }), JSON.stringify(post?.body))
  ck(`${width}: progress is shown`, /Building 1 of 1: Bravo CC/.test(await page.getByTestId('rebuild-progress').innerText()),
    await page.getByTestId('rebuild-progress').innerText())
  await page.getByText(/^Finished 1 of 1 club/).waitFor({ timeout: 15000 })
  ck(`${width}: finish says how many`, true)
  ck(`${width}: a club with failed pages is named`, /did not build for: Bravo CC/.test(await page.getByTestId('rebuild-progress').innerText()))
  const reloaded = state.calls.filter((c) => c.p === '/club-admin/super/clubs').length
  ck(`${width}: the club list reloads when the run ends`, reloaded >= 1, `${reloaded}`)

  ck(`${width}: nothing pushes the page sideways`, await noOverflow(page))
  ck(`${width}: no script errors`, errors.length === 0, errors.join(' | ').slice(0, 200))
  await page.screenshot({ path: `${SHOTS}/rebuild-allclubs-${width}.png`, fullPage: false })
  await ctx.close()
}


// ── Scheduling a rebuild (All Clubs) ──────────────────────────────────────────
// Browser clock and zone are fixed so "next 2am" is exact: Brisbane (no daylight saving), 10pm on 3 Dec 2026.
const row = (id, status, extra = {}) => ({ id, run_at: new Date('2026-12-04T16:00:00Z').toISOString(), label: 'Current trials', status,
  clubs: 3, total: 3, done: 0, failed_clubs: 0, note: null, ...extra })
for (const width of [1440, 390]) {
  const ctx = await browser.newContext({ viewport: { width, height: 1000 }, timezoneId: 'Australia/Brisbane', locale: 'en-AU' })
  const page = await ctx.newPage()
  await page.clock.install({ time: new Date('2026-12-03T22:00:00+10:00') })
  const errors = []
  page.on('pageerror', (e) => errors.push(e.message))
  const state = makeState()
  state.schedules = [
    row('p1', 'pending'),
    row('r1', 'running', { total: 5, done: 2, clubs: 5, label: 'All clubs in the list' }),
    row('d1', 'done', { done: 3, failed_clubs: 1 }),
    row('i1', 'interrupted', { done: 1, note: 'The server restarted during this run. The clubs already built stay built; schedule it again for the rest.' }),
    row('s1', 'skipped', { total: 3, note: 'Missed: the server was not running at the scheduled time, and it was too late to run without rebuilding at a busy time. Schedule it again.' }),
    row('c1', 'cancelled'),
  ]
  await stubSuper(page, state)
  await page.goto(`${BASE}/admin/super/clubs`)
  await page.getByRole('button', { name: 'REBUILD PUBLIC PAGES' }).click()
  await page.getByTestId('rebuild-schedule').waitFor()
  const at = page.getByLabel('Rebuild at')
  ck(`${width}: schedule defaults to the next 2am`, (await at.inputValue()) === '2026-12-04T02:00', await at.inputValue())
  ck(`${width}: the zone is named so the time is not a guess`, /times are Australia\/Brisbane/.test(await page.getByTestId('rebuild-schedule').innerText()))
  ck(`${width}: the schedule button counts the ticked clubs`, (await page.getByRole('button', { name: /^SCHEDULE \d+ CLUBS?$/ }).innerText()) === 'SCHEDULE 6 CLUBS')

  // list rendering
  const list = page.getByTestId('schedule-list')
  await list.waitFor()
  const items = await list.locator('li').allInnerTexts()
  ck(`${width}: every schedule is listed`, items.length === 6, String(items.length))
  const byId = (needle) => items.find((t) => t.includes(needle)) || ''
  ck(`${width}: waiting shows as Waiting with a Cancel`, /Waiting/.test(items[0]) && /Cancel/.test(items[0]), items[0])
  ck(`${width}: running shows its progress`, /Running 2\/5/.test(byId('All clubs in the list')), byId('All clubs in the list'))
  ck(`${width}: done shows built/total and the failed count`, /Done 3\/3/.test(items[2]) && /1 with failed pages/.test(items[2]), items[2])
  ck(`${width}: a cut-short run says why`, /Cut short/.test(items[3]) && /restarted during this run/.test(items[3]), items[3])
  ck(`${width}: a missed run says why`, /Missed/.test(items[4]) && /Schedule it again/.test(items[4]), items[4])
  ck(`${width}: cancelled shows as Cancelled`, /Cancelled/.test(items[5]), items[5])
  ck(`${width}: only the waiting one can be cancelled`, (await list.getByRole('button', { name: 'Cancel' }).count()) === 1)

  // choose clubs, then the exact request
  await chipText(page, 'Current trials').click()
  await page.getByTestId('rebuild-club-list').getByText('Charlie CC').click()    // untick Charlie
  ck(`${width}: schedule button follows the ticks`, (await page.getByRole('button', { name: /^SCHEDULE \d+ CLUBS?$/ }).innerText()) === 'SCHEDULE 1 CLUB')

  await at.fill('2026-12-03T22:00')
  state.calls.length = 0
  await page.getByRole('button', { name: /^SCHEDULE 1 CLUB$/ }).click()
  await page.waitForTimeout(200)
  ck(`${width}: a time under a minute away is refused on screen`, /at least a minute from now/.test(await page.getByTestId('rebuild-schedule').innerText()))
  ck(`${width}: and sends nothing`, !state.calls.some((c) => c.method === 'POST' && c.p.endsWith('/schedules')))
  await at.fill('')
  await page.getByRole('button', { name: /^SCHEDULE 1 CLUB$/ }).click()
  await page.waitForTimeout(200)
  ck(`${width}: an empty time is refused on screen`, /Pick a date and time/.test(await page.getByTestId('rebuild-schedule').innerText()))
  await at.fill('2026-12-05T09:30')
  await page.getByRole('button', { name: 'Next 2am' }).click()
  ck(`${width}: Next 2am puts the default back`, (await at.inputValue()) === '2026-12-04T02:00', await at.inputValue())

  state.scheduleError = 'Choose at least one club.'
  await page.getByRole('button', { name: /^SCHEDULE 1 CLUB$/ }).click()
  await page.getByText('Choose at least one club.').waitFor({ timeout: 5000 })
  ck(`${width}: a refusal from the server is shown`, true)
  state.scheduleError = null

  state.calls.length = 0
  await page.getByRole('button', { name: /^SCHEDULE 1 CLUB$/ }).click()
  await page.getByText(/^Scheduled 1 club for /).waitFor({ timeout: 5000 })
  const post = state.calls.find((c) => c.method === 'POST' && c.p === '/club-admin/super/public-caches/schedules')
  ck(`${width}: the request carries the ticked clubs, 2am Brisbane as UTC, and what was chosen`,
    !!post && JSON.stringify(post.body) === JSON.stringify({ club_ids: ['bravo'], run_at: '2026-12-03T16:00:00.000Z', label: 'Current trials, 1 unticked' }),
    JSON.stringify(post?.body))
  ck(`${width}: no confirm box and no rebuild started by scheduling`, !state.calls.some((c) => c.p.endsWith('/public-caches/rebuild')))
  await page.waitForTimeout(200)
  ck(`${width}: the list is reloaded and shows the new one first`,
    state.calls.some((c) => c.method === 'GET' && c.p.endsWith('/schedules')) && /Current trials, 1 unticked/.test((await list.locator('li').first().innerText())),
    await list.locator('li').first().innerText())

  // cancel
  state.calls.length = 0
  await list.locator('li').first().getByRole('button', { name: 'Cancel' }).click()
  await page.getByText('Schedule cancelled.').waitFor({ timeout: 5000 })
  const cx = state.calls.find((c) => c.method === 'POST' && /\/schedules\/new1\/cancel$/.test(c.p))
  ck(`${width}: cancel posts to that schedule`, !!cx, JSON.stringify(state.calls.map((c) => c.method + c.p)))
  await page.waitForTimeout(200)
  ck(`${width}: and the row now reads Cancelled`, /Cancelled/.test(await list.locator('li').first().innerText()))
  ck(`${width}: the other waiting row can still be cancelled`, (await list.getByRole('button', { name: 'Cancel' }).count()) === 1)

  ck(`${width}: nothing pushes the page sideways`, await noOverflow(page))
  ck(`${width}: no script errors`, errors.length === 0, errors.join(' | ').slice(0, 200))
  await page.getByTestId('rebuild-schedule').scrollIntoViewIfNeeded()
  await page.screenshot({ path: `${SHOTS}/rebuild-schedule-${width}.png`, fullPage: false })
  await ctx.close()
}

// Close to 2am the default rolls to the following night; an hour or more ahead it stays tonight.
for (const [clock, want, why] of [
  ['2026-12-04T01:30:00+10:00', '2026-12-05T02:00', 'half an hour before 2am'],
  ['2026-12-04T00:30:00+10:00', '2026-12-04T02:00', 'ninety minutes before 2am'],
  ['2026-12-04T03:00:00+10:00', '2026-12-05T02:00', 'after 2am'],
]) {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 }, timezoneId: 'Australia/Brisbane' })
  const page = await ctx.newPage()
  await page.clock.install({ time: new Date(clock) })
  await stubSuper(page, makeState())
  await page.goto(`${BASE}/admin/super/clubs`)
  await page.getByRole('button', { name: 'REBUILD PUBLIC PAGES' }).click()
  const v = await page.getByLabel('Rebuild at').inputValue()
  ck(`default time ${why}`, v === want, `${v} want ${want}`)
  await ctx.close()
}


// ── Progress is visible whenever the panel is open ────────────────────────────
// A run that starts elsewhere (a schedule coming due, another tab) appears without a reload, the progress sits at
// the top of the panel (not under the schedule list), carries a bar, and keeps moving.
for (const width of [1440, 390]) {
  const ctx = await browser.newContext({ viewport: { width, height: 800 } })
  const page = await ctx.newPage()
  const errors = []
  page.on('pageerror', (e) => errors.push(e.message))
  const state = makeState()
  state.polls = -100
  state.frozen = true
  state.schedules = Array.from({ length: 6 }, (_, i) => ({ id: `q${i}`, run_at: new Date(Date.now() + 86400000 * (i + 1)).toISOString(),
    label: 'Current trials', status: 'pending', clubs: 3, total: 3, done: 0, failed_clubs: 0, note: null }))
  await stubSuper(page, state)
  await page.goto(`${BASE}/admin/super/clubs`)
  await page.getByRole('button', { name: 'REBUILD PUBLIC PAGES' }).click()
  await page.getByTestId('rebuild-schedule').waitFor()
  ck(`${width}: nothing shown while idle`, (await page.getByTestId('rebuild-progress').count()) === 0)

  // a scheduled run starts on the server while the panel is open
  state.bulk = { running: true, cancel: false, total: 4, done: 1, failed: 1, current: 'charlie', ids: ['a', 'b', 'charlie', 'd'],
    started_at: Date.now() / 1000, finished_at: null, results: [] }
  await page.getByTestId('rebuild-progress').waitFor({ timeout: 20000 })
  const txt = await page.getByTestId('rebuild-progress').innerText()
  ck(`${width}: a run that started elsewhere appears without a reload`, /Building 2 of 4: Charlie CC/.test(txt), txt)
  ck(`${width}: it says the percentage and the failed count`, /25% done, 1 with failed pages/.test(txt), txt)
  const bar = page.getByRole('progressbar', { name: 'Rebuild progress' })
  ck(`${width}: the bar carries the numbers`, (await bar.getAttribute('aria-valuenow')) === '1' && (await bar.getAttribute('aria-valuemax')) === '4')
  ck(`${width}: and is 25% wide`, await bar.locator('div').evaluate((el) => Math.abs(el.getBoundingClientRect().width / el.parentElement.getBoundingClientRect().width - 0.25) < 0.02))

  const prog = await page.getByTestId('rebuild-progress').boundingBox()
  const sched = await page.getByTestId('rebuild-schedule').boundingBox()
  const btn = await rebuildBtn(page).boundingBox()
  ck(`${width}: progress sits above the schedule section and the rebuild button`, prog.y + prog.height <= sched.y && prog.y < btn.y, JSON.stringify({ prog, sched, btn }))
  const panel = await page.getByTestId('public-cache-rebuild').boundingBox()
  ck(`${width}: and near the top of the panel`, prog.y - panel.y < 140, String(prog.y - panel.y))

  // it keeps moving
  state.bulk = { ...state.bulk, done: 3, current: 'd', failed: 1 }
  await page.getByText(/Building 4 of 4: /).waitFor({ timeout: 8000 })
  ck(`${width}: it follows the run`, /75% done/.test(await page.getByTestId('rebuild-progress').innerText()))
  state.bulk = { ...state.bulk, cancel: true }
  await page.getByText('Stopping after the club being built now.').waitFor({ timeout: 8000 })
  ck(`${width}: a stop is shown as stopping`, true)

  // the schedule list is refreshed while it runs
  const listCalls = state.calls.filter((c) => c.method === 'GET' && c.p.endsWith('/schedules')).length
  await page.waitForTimeout(5500)
  ck(`${width}: the schedule list refreshes during a run`, state.calls.filter((c) => c.method === 'GET' && c.p.endsWith('/schedules')).length > listCalls)

  // it ends
  state.bulk = { ...state.bulk, running: false, done: 4, current: null, finished_at: Date.now() / 1000, results: [{ org_id: 'charlie', seconds: 2, failures: 1 }] }
  await page.getByText(/^Finished 4 of 4 clubs/).waitFor({ timeout: 8000 })
  ck(`${width}: the end is shown, with the club that had failures`, /did not build for: Charlie CC/.test(await page.getByTestId('rebuild-progress').innerText()))
  ck(`${width}: the bar is gone at the end`, (await page.getByRole('progressbar').count()) === 0)
  ck(`${width}: nothing pushes the page sideways`, await noOverflow(page))
  ck(`${width}: no script errors`, errors.length === 0, errors.join(' | ').slice(0, 200))
  await page.evaluate(() => window.scrollTo(0, 0))
  await page.getByTestId('public-cache-rebuild').scrollIntoViewIfNeeded()
  await page.screenshot({ path: `${SHOTS}/rebuild-progress-${width}.png`, fullPage: false })
  await ctx.close()
}

// A run already going when the page opens is picked up, and it can be cancelled.
{
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } })
  const page = await ctx.newPage()
  const state = makeState()
  state.bulk = { running: true, cancel: false, total: 5, done: 2, current: 'charlie', ids: ['a', 'b', 'charlie', 'd', 'e'], started_at: Date.now() / 1000, finished_at: null, results: [] }
  state.polls = -100   // never finishes by itself
  state.frozen = true  // and stays on the club it was on
  await stubSuper(page, state)
  await page.goto(`${BASE}/admin/super/clubs`)
  await page.getByRole('button', { name: 'REBUILD PUBLIC PAGES' }).click()
  await page.getByTestId('rebuild-progress').waitFor({ timeout: 10000 })
  ck('running at page open: shown', /Building 3 of 5: Charlie CC/.test(await page.getByTestId('rebuild-progress').innerText()), await page.getByTestId('rebuild-progress').innerText())
  ck('running: a second run cannot be started', await rebuildBtn(page).isDisabled())
  state.calls.length = 0
  await page.getByRole('button', { name: 'CANCEL' }).click()
  await page.waitForTimeout(300)
  ck('cancel sends the cancel request', state.calls.some((c) => c.method === 'POST' && c.p === '/club-admin/super/public-caches/bulk-cancel'))
  await ctx.close()
}

// ── Club Sync screen ───────────────────────────────────────────────────────
for (const role of ['club_admin', 'super_admin']) {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } })
  const page = await ctx.newPage()
  const errors = []
  page.on('pageerror', (e) => errors.push(e.message))
  const calls = []
  let dialogs = 0
  page.on('dialog', async (d) => { dialogs++; await d.accept() })
  await page.route(/\/api\//, async (route) => {
    const req = route.request()
    const url = new URL(req.url())
    const p = url.pathname.replace(/^\/api/, '')
    calls.push({ method: req.method(), p })
    const json = (b, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(b) })
    if (p === '/auth/me') return json({ id: 'u1', username: 'pat', display_name: 'Pat', role, club_id: 'alpha', club_slug: 'alpha', is_primary_admin: true,
      can_switch_clubs: role === 'super_admin', entitlements: { modules: ['select'], status: 'active', billing_modules: [] }, capabilities: [] })
    if (p === '/club-admin/settings') return json({ id: 'alpha', name: 'Alpha CC', slug: 'alpha' })
    if (p === '/club-admin/public-caches/status') return json({ state: 'idle', last: { seconds: 41.2, failures: [], finished_at: 1 }, inventory: { kept: { records: 3 }, player_pages: 12, newest_built_epoch: Date.now() / 1000 - 600 } })
    if (p === '/club-admin/public-caches/rebuild') return json({ queued: true, status: { state: 'waiting', queued_reasons: ['manual'], last: null } }, 202)
    if (p === '/club-admin/public-caches/reset') return json({ queued: true, status: { state: 'waiting', queued_reasons: ['manual'], last: null } }, 202)
    if (p === '/club-admin/sync-requests') return json([])
    return json(req.method() === 'GET' ? [] : {}, 200)
  })
  await page.goto(`${BASE}/admin/sync`)
  const btn = page.getByRole('button', { name: 'REBUILD PUBLIC PAGES' })
  await btn.waitFor({ timeout: 20000 })
  await page.getByText(/Last rebuild took 41.2 seconds/).waitFor({ timeout: 8000 })
  ck(`${role}: the line says how the last rebuild went`, true)
  const reset = page.getByRole('button', { name: /Reset and rebuild/ })
  ck(`${role}: reset link only for a Super Admin`, (await reset.count()) === (role === 'super_admin' ? 1 : 0))
  calls.length = 0
  await btn.click()
  await page.waitForTimeout(400)
  const rb = calls.filter((c) => c.method === 'POST' && c.p === '/club-admin/public-caches/rebuild')
  ck(`${role}: rebuild sends one POST`, rb.length === 1, JSON.stringify(calls))
  ck(`${role}: no confirm for a plain rebuild`, dialogs === 0)
  if (role === 'super_admin') {
    await page.waitForTimeout(1700)
    await reset.click()
    await page.waitForTimeout(400)
    ck('super_admin: reset asks first and then posts', dialogs === 1 && calls.some((c) => c.method === 'POST' && c.p === '/club-admin/public-caches/reset'))
  }
  ck(`${role}: no script errors`, errors.length === 0, errors.join(' | ').slice(0, 200))
  await ctx.close()
}

// ── One big club moves the bar inside the club ────────────────────────────────
// The reported case: one club selected, 0 clubs finished, and the bar sat at 0% for the whole build. The server now
// sends the fraction of the club's own work, the parts that are mid-way and how long since anything moved.
for (const width of [1440, 390]) {
  const ctx = await browser.newContext({ viewport: { width, height: 800 }, deviceScaleFactor: 1 })
  const page = await ctx.newPage()
  const errors = []
  page.on('pageerror', (e) => errors.push(e.message))
  const state = makeState()
  state.polls = -100
  state.frozen = true
  await stubSuper(page, state)
  await page.goto(`${BASE}/admin/super/clubs`)
  await page.getByRole('button', { name: 'REBUILD PUBLIC PAGES' }).click()
  await page.getByTestId('rebuild-schedule').waitFor()
  const parts = (over = {}) => [
    { key: 'milestone', label: 'Milestones in reach', state: 'done', done: 1, total: 1 },
    { key: 'board', label: 'Leaderboard', state: 'done', done: 4, total: 4 },
    { key: 'records', label: 'Records', state: 'building', done: 3, total: 5, ...over },
    { key: 'players', label: 'Player pages', state: 'waiting', done: 0, total: 0 },
  ]
  state.bulk = { running: true, cancel: false, total: 1, done: 0, failed: 0, current: 'charlie', ids: ['charlie'],
    started_at: Date.now() / 1000, finished_at: null, results: [],
    step: { label: 'Default filter pages', index: 5, of: 8, seconds: 30, detail: 'records club' }, club_seconds: 95,
    parts: parts(), club_fraction: 0.37, since_progress: 1.2 }
  await page.getByTestId('rebuild-progress').waitFor({ timeout: 20000 })
  await page.getByText(/37% done/).waitFor({ timeout: 8000 })
  const txt = await page.getByTestId('rebuild-progress').innerText()
  ck(`${width}: one club, none finished, still shows its own progress (37%, not 0%)`, /Building 1 of 1: Charlie CC/.test(txt) && /37% done/.test(txt), txt)
  const bar = page.getByRole('progressbar', { name: 'Rebuild progress' })
  ck(`${width}: the bar is 37% wide`, await bar.locator('div').evaluate((el) => Math.abs(el.getBoundingClientRect().width / el.parentElement.getBoundingClientRect().width - 0.37) < 0.02))
  ck(`${width}: the step line names the request in flight`, /Default filter pages, now on records club \(30 s, 1 min 35 s on this club\)/.test(await page.getByTestId('rebuild-step').innerText()), await page.getByTestId('rebuild-step').innerText())
  ck(`${width}: it names the part that is mid-way, with counts`, /Records 3 of 5/.test(await page.getByTestId('rebuild-parts').innerText()))
  ck(`${width}: finished and waiting parts are not listed as building`, !/Leaderboard \d/.test(await page.getByTestId('rebuild-parts').innerText()))
  ck(`${width}: it says it is moving`, /Moving now/.test(await page.getByTestId('rebuild-heartbeat').innerText()))

  // the next poll: a few more queries done inside Records, bar moves with no club finishing
  state.bulk = { ...state.bulk, club_fraction: 0.41, parts: parts({ done: 4 }), since_progress: 7 }
  await page.getByText(/41% done/).waitFor({ timeout: 8000 })
  ck(`${width}: the bar moves again on the next poll`, /Records 4 of 5/.test(await page.getByTestId('rebuild-parts').innerText()))
  ck(`${width}: and says how long since the last movement`, /Last progress 7 s ago/.test(await page.getByTestId('rebuild-heartbeat').innerText()))

  state.bulk = { ...state.bulk, since_progress: 200 }
  await page.getByText(/Last progress 3 min 20 s ago/).waitFor({ timeout: 8000 })
  ck(`${width}: a long quiet spell is said plainly and points at the logs`, /check the backend logs/.test(await page.getByTestId('rebuild-heartbeat').innerText()))

  await page.getByTestId('rebuild-progress').screenshot({ path: `${SHOTS}/rebuild-granular-${width}.png` })

  // a server without the new fields still works: falls back to the step, then to whole clubs
  const { parts: _p, club_fraction: _c, since_progress: _s, ...old } = state.bulk
  state.bulk = old
  await page.getByText(/50% done/).waitFor({ timeout: 8000 })
  ck(`${width}: no fine fields falls back to the step (4 of 8 steps done)`, (await page.getByTestId('rebuild-parts').count()) === 0 && (await page.getByTestId('rebuild-heartbeat').count()) === 0)

  const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
  ck(`${width}: no sideways overflow`, over <= 0, String(over))
  ck(`${width}: no script errors`, errors.length === 0, errors.join(' | ').slice(0, 200))
  await ctx.close()
}

await browser.close()
console.log(`\n${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
