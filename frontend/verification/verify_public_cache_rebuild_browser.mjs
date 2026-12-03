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
  club('charlie', 'Charlie CC', { module_subscriptions: [sub('core', 'trial', { trial_ends_at: iso(2) })], public_pages_built_at: hoursAgo(72) }),
  club('delta', 'Delta CC', { module_subscriptions: [sub('core', 'trial', { is_trial_expired: true, trial_ends_at: iso(-5) })], public_pages_built_at: hoursAgo(30) }),
  club('foxtrot', 'Foxtrot Wanderers', { module_subscriptions: [sub('core', 'active'), sub('select', 'active')], public_pages_built_at: hoursAgo(80), last_active_at: iso(-10) }),
  club('golf', 'Golf CC'),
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
  await chipText(page, 'Not built in the last day').click()
  ck(`${width}: not built in a day = everyone but Alpha`,
    JSON.stringify((await names(page)).sort()) === JSON.stringify(['Bravo CC', 'Charlie CC', 'Delta CC', 'Foxtrot Wanderers', 'Golf CC']), JSON.stringify(await names(page)))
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

await browser.close()
console.log(`\n${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
