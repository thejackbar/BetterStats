// Drives BetterAssociation (an association socials workspace's own module) in
// Chromium, with the API stubbed at the network layer (backend:
// routers/association.py, services/association_sources.py, and the weekend
// reference in services/social_competition.py).
//
//   npx vite build && npx vite preview --port 5198 &
//   node frontend/verification/verify_association_module_browser.mjs [baseUrl]
//
// What a build cannot tell you: that a workspace lands on its own module, not the
// club dashboard; that saving an association page sends the link pasted; that the
// weekend picker ticks the saved grades, defaults fixtures to the coming weekend
// and results to the last one, and reads ONE weekend link per playing grade;
// that a multi-grade roundup is one slide per grade with a fixed page count; that
// Team of the Week pools every grade in one call; and that the Round Tracker
// turns a weekend into one round with a competition per grade.
// SHOTS=dir saves screenshots.
import { existsSync, mkdirSync } from 'node:fs'
import { chromium } from 'playwright'

const BASE = process.argv[2] || 'http://127.0.0.1:5198'
const EXECUTABLE = process.env.PW_CHROMIUM || '/opt/pw-browsers/chromium'
const SHOTS = process.env.SHOTS || ''
if (SHOTS) mkdirSync(SHOTS, { recursive: true })

let pass = 0, fail = 0
const ck = (name, cond, extra = '') => {
  if (cond) { pass++; console.log(`PASS ${name}`) } else { fail++; console.log(`FAIL ${name}${extra ? `  ${extra}` : ''}`) }
}

const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAYAAABytg0kAAAAFElEQVR42mP8z8BQz0AEYBxVSF+FABJADveWkH6oAAAAAElFTkSuQmCC', 'base64')
const SETTINGS = { id: 'ws-1', name: 'WASTCA', short_name: 'WASTCA', slug: null, workspace_kind: 'association', logo_url: null, primary_color: '#0b1530', accent_color: '#ffc233', theme_config: null }
const PSWL = 'https://play.cricket.com.au/club/perth-scorchers-women-s-league/93af5915-5c32-ec11-981f-501ac52e1666?tab=grades'
const WASTCA = 'https://play.cricket.com.au/club/west-australian-suburban-turf-cricket-assoc/f5ab258e-b1dc-eb11-a7ad-501ac52e1bf9?tab=grades'
const SRC = { id: 'src-1', ca_org_id: 'f5ab258e-b1dc-eb11-a7ad-501ac52e1bf9', name: "West Australian Suburban Turf Cricket Assoc", url: WASTCA, grade_picks: ['g1', 'g2', 'g3'] }
// Grade 4 is not in the saved ticks, so it starts unticked.
const GRADES = [
  { id: 'g1', name: '1st Grade' }, { id: 'g2', name: '2nd Grade' }, { id: 'g3', name: 'T20 Div 1' }, { id: 'g4', name: 'Under 17' },
]
const AHEAD = '2026-11-09'
const DONE = '2026-11-02'
const WEEKS = {
  weeks: [
    { week: DONE, sat: '2026-11-07', label: 'Sat 7 Nov', ahead: 0, done: 4, live: 0,
      grades: { g1: { fixtures: 2, results: 2, done: 2, live: 0, ahead: 0, round: 'Round 5', result_round: 'Round 5' },
        g2: { fixtures: 2, results: 2, done: 2, live: 0, ahead: 0, round: 'Round 5', result_round: 'Round 5' } } },
    { week: AHEAD, sat: '2026-11-14', label: 'Sat 14 Nov', ahead: 4, done: 0, live: 0,
      grades: { g1: { fixtures: 2, results: 0, done: 0, live: 0, ahead: 2, round: 'Round 6', result_round: '' },
        g3: { fixtures: 2, results: 0, done: 0, live: 0, ahead: 2, round: 'Rounds 1 & 2', result_round: '' } } },
  ],
  next_week: AHEAD, last_week: DONE, failed: [],
}
const link = (g, w) => `https://play.cricket.com.au/grade/${g}?week=${w}`
const TEAMS = { g1: ['APPLECROSS', 'BENTLEY'], g2: ['FREMANTLE', 'KALAMUNDA'], g3: ['SWAN VALLEY', 'SOUTH PERTH'] }
const NAME = { g1: '1st Grade', g2: '2nd Grade', g3: 'T20 Div 1' }
const gidOf = (q) => (q.match(/grade\/(g\d)/) || [])[1]
const side = (home, opp) => ({ grade: home, home, homeClub: `${home} CC`, homeMono: home.slice(0, 3), homeLogo: null, opp, oppClub: `${opp} CC`, oppMono: opp.slice(0, 3), oppLogo: null, neutral: true, categories: [] })
const fixturesFor = (q) => {
  const g = gidOf(q)
  const [a, b] = TEAMS[g] || ['X', 'Y']
  return { kind: 'round', neutral: true, season: '2026/27', grade: NAME[g], club: {},
    dates: [{ date: '2026-11-14', label: 'SAT 14 NOV', round: 'ROUND 6', comp: NAME[g]?.toUpperCase(), fixtures: [{ ...side(a, b), ha: 'H', time: '12:00 PM', venue: `${a} OVAL` }] }] }
}
const resultsFor = (q) => {
  const g = gidOf(q)
  const [a, b] = TEAMS[g] || ['X', 'Y']
  return { kind: 'round', neutral: true, season: '2026/27', grade: NAME[g], club: {}, skipped: [],
    dates: [{ date: '2026-11-07', label: 'SAT 7 NOV', round: 'ROUND 5', comp: NAME[g]?.toUpperCase(), results: [{ ...side(a, b), us: '5/200', them: '150', outcome: 'W', margin: 'BY 50 RUNS', winnerSide: 'home', topBat: [], topBowl: [], oppTopBat: [], oppTopBowl: [], leadBat: [], leadBowl: [] }] }] }
}
const lineupsFor = (q) => {
  const g = gidOf(q)
  const [a, b] = TEAMS[g] || ['X', 'Y']
  const team = (id, label, home) => ({ id, label, name: `${label} XI`, club: `${label} CC`, logo_url: null, is_home: home, published: true,
    players: Array.from({ length: 11 }, (_, i) => ({ participant_id: `${id}${i}`, name: `${label.split(' ')[0]} Player${i}`, is_captain: i === 0, is_wicket_keeper: i === 1 })) })
  return { kind: 'round', neutral: true, grade: NAME[g], round: 'Round 6', matches: [{ match_id: `m-${g}`, date: '2026-11-14', time: '12:00', round: 'Round 6', grade: NAME[g], venue: 'Oval', teams: [team(`${g}a`, a, true), team(`${g}b`, b, false)] }] }
}
const TOTW = { kind: 'round', neutral: true, season: '2026/27', club: {}, grade: '1st Grade, 2nd Grade', comp: '', round: 'ROUND 5', grades: ['1st Grade', '2nd Grade'],
  date: '2026-11-07', label: 'SAT 7 NOV', matches: 4, scope: 'all', mode: 'week', cap: 0, clubs: 4, liveMatches: 0, skipped: [], scopeMatches: { junior: 0, senior: 4 },
  players: Array.from({ length: 11 }, (_, i) => ({ first: `First${i}`, last: `Last${i}`, short: `F. LAST${i}`, pid: null, guid: `p${i}`, points: 100 - i,
    batting: { r: 50 - i, b: 40, notOut: false, fours: 0, sixes: 0, sr: 120 }, bowling: null, fielding: null, grade: 'X', opp: 'Y', oppMono: 'Y', outcome: 'W', kind: 'BAT', categories: [],
    club: ['APPLECROSS', 'BENTLEY', 'FREMANTLE', 'KALAMUNDA'][i % 4], clubFull: 'CC', clubId: `c${i % 4}`, clubMono: 'CC', clubLogo: null })) }

const browser = await chromium.launch(existsSync(EXECUTABLE) ? { executablePath: EXECUTABLE } : {})

async function open(path, viewport = { width: 1600, height: 1000 }, opts = {}) {
  const ctx = await browser.newContext({ viewport })
  const page = await ctx.newPage()
  const calls = []
  const errors = []
  let sources = opts.sources ?? [SRC]
  let round = null
  let accessList = {
    workspaces: [{ id: 'ws-1', name: 'WASTCA', short_name: 'WASTCA' }, { id: 'ws-2', name: 'PSWL', short_name: 'PSWL' }],
    users: [
      { id: 'u3', username: 'eve', display_name: 'Eve', kind: 'association', invite_pending: false, workspace_ids: ['ws-1'] },
      { id: 'u1', username: 'staff', display_name: 'Staff', kind: 'super_admin', workspace_ids: ['ws-1'] },
      { id: 'u2', username: 'sam', display_name: 'Sam', kind: 'super_admin', workspace_ids: [] },
    ],
    email_live: false,
  }
  let signedIn = !opts.loggedOut
  const meOf = () => ({
    id: 'u1', username: 'staff', role: 'super_admin', club_id: 'ws-1', club_slug: null, club_name: 'WASTCA', workspace_kind: 'association',
    acting_as_club: true, home_club_name: 'BetterCricket', can_switch_clubs: true, entitlements: { modules: ['socials'], status: 'active' },
    ...(opts.me || {}),
  })
  page.on('pageerror', (e) => errors.push(String(e)))
  page.on('dialog', (d) => d.accept())
  const json = (body, status = 200) => ({ status, contentType: 'application/json', body: JSON.stringify(body) })
  await page.route('**/*', async (route) => {
    const req = route.request()
    const url = req.url()
    if (!/\/api\//.test(url)) return route.continue()
    const u = new URL(url)
    const m = req.method()
    const q = u.searchParams.get('q') || ''
    calls.push({ method: m, path: u.pathname, search: u.search, q, body: req.postData() })
    const p = u.pathname
    if (p.endsWith('/auth/login') && m === 'POST') { signedIn = true; return route.fulfill(json(meOf())) }
    if (/\/auth\/me/.test(p)) return route.fulfill(signedIn ? json(meOf()) : json({ detail: 'Not signed in' }, 401))
    if (p.endsWith('/club-admin/super/association-users') && m === 'POST') {
      const body = JSON.parse(req.postData() || '{}')
      const row = { id: 'u9', username: body.username, display_name: body.display_name, email: body.email, kind: 'association', invite_pending: true,
        workspace_ids: body.workspace_ids, invite_link: 'https://betterat.cricket/login?invite=tok123', email_live: false }
      accessList = { ...accessList, users: [row, ...accessList.users] }
      return route.fulfill(json(row, 201))
    }
    if (p.endsWith('/auth/switch-club')) return route.fulfill(json({ ok: true, club_slug: null }))
    if (/super\/association-workspaces/.test(p)) return route.fulfill(json({ workspaces: [
      { id: 'ws-1', name: 'WASTCA', short_name: 'WASTCA', logo_url: null, primary_color: '#0b1530', accent_color: '#ffc233', archived_at: null, can_open: true },
      { id: 'ws-2', name: 'PSWL', short_name: 'PSWL', logo_url: null, primary_color: '#0b1530', accent_color: '#ffc233', archived_at: null, can_open: false },
    ] }))
    if (p.endsWith('/club-admin/super/association-access')) return route.fulfill(json(accessList))
    if (/\/club-admin\/super\/association-access\//.test(p) && m === 'PUT') {
      const id = p.split('/').pop()
      const body = JSON.parse(req.postData() || '{}')
      accessList = { ...accessList, users: accessList.users.map((u) => (u.id === id ? { ...u, workspace_ids: body.workspace_ids } : u)) }
      return route.fulfill(json(accessList.users.find((u) => u.id === id)))
    }
    if (p.endsWith('/club-admin/users/capabilities')) return route.fulfill(json({ modules: [], catalogue: [] }))
    if (p.endsWith('/club-admin/users')) return route.fulfill(json([{ id: 'u1', username: 'staff', display_name: 'Staff', role: 'super_admin', last_login_at: null }]))
    if (p.endsWith('/admin/association/sources') && m === 'GET') return route.fulfill(json({ sources }))
    if (p.endsWith('/admin/association/sources') && m === 'POST') {
      const body = JSON.parse(req.postData() || '{}')
      const row = { id: 'src-2', ca_org_id: '93af5915-5c32-ec11-981f-501ac52e1666', name: "Perth Scorchers Women's League", url: body.url, grade_picks: [] }
      sources = [...sources, row]
      return route.fulfill(json(row, 201))
    }
    if (/\/admin\/association\/sources\/[^/]+\/grades$/.test(p)) return route.fulfill(json({ seasons: [{ id: 's1', name: '2026/27', current: true }], season_id: 's1', grades: GRADES }))
    if (/\/admin\/association\/sources\/[^/]+$/.test(p) && m === 'PATCH') {
      const body = JSON.parse(req.postData() || '{}')
      const id = p.split('/').pop()
      sources = sources.map((s) => (s.id === id ? { ...s, ...body } : s))
      return route.fulfill(json(sources.find((s) => s.id === id)))
    }
    if (p.endsWith('/admin/association/weeks')) return route.fulfill(json(WEEKS))
    if (p.endsWith('/admin/social/fixtures')) return route.fulfill(json(fixturesFor(q)))
    if (p.endsWith('/admin/social/results')) return route.fulfill(json(resultsFor(q)))
    if (p.endsWith('/admin/social/totw')) return route.fulfill(json(TOTW))
    if (p.endsWith('/admin/social/competition/lineups')) return route.fulfill(json(lineupsFor(q)))
    if (p.endsWith('/admin/social/competition/matches')) return route.fulfill(json(lineupsFor(q)))
    if (p.endsWith('/admin/performance/rounds') && m === 'GET') return route.fulfill(json({ rounds: round ? [{ id: round.id, round_label: round.round_label, round_date: round.round_date }] : [] }))
    if (p.endsWith('/admin/performance/rounds') && m === 'POST') { round = { id: 'r1', round_label: '', round_date: null, data: { competitions: [] } }; return route.fulfill(json(round, 201)) }
    if (/\/admin\/performance\/rounds\/r1$/.test(p)) {
      if (m === 'PATCH') { round = { ...round, ...JSON.parse(req.postData() || '{}') }; return route.fulfill(json(round)) }
      return route.fulfill(json(round))
    }
    if (/\/admin\/performance\/rounds\/r1\/season$/.test(p)) return route.fulfill(json({ leaders: {}, milestones: [], career: { pending: [] } }))
    if (p.endsWith('/admin/performance/pull')) {
      const g = gidOf(q)
      return route.fulfill(json({ kind: 'round', grade: NAME[g], round: 'Round 5', round_id: `rid-${g}`, date: '2026-11-07', week: DONE, results: [], players: [], next_round: null }))
    }
    if (/\/admin\/social\/templates|\/admin\/social\/media|\/admin\/social\/crests/.test(p)) return route.fulfill(json(/crests/.test(p) ? { crests: [] } : []))
    if (/\/club-admin\/settings/.test(p)) return route.fulfill(json(m === 'PATCH' ? {} : SETTINGS))
    if (/\/club-admin\/players/.test(p) || /sponsors/.test(p)) return route.fulfill(json([]))
    return route.fulfill(json({}))
  })
  await page.goto(`${BASE}${path}`, { waitUntil: 'domcontentloaded' })
  return { ctx, page, calls, errors }
}

const seen = async (loc) => { try { return (await loc.count()) > 0 && await loc.first().isVisible() } catch { return false } }
const press = async (loc) => { try { if (await loc.count()) { await loc.first().click(); return true } } catch { /* reported */ } return false }
const waitFor = async (loc, ms = 20000) => { try { await loc.first().waitFor({ timeout: ms }); return true } catch { return false } }
const postText = (page) => page.evaluate(() => {
  const holder = [...document.querySelectorAll('div')].find((d) => d.style.left === '-9999px' && d.style.position === 'absolute')
  return holder ? holder.innerText : ''
})
// The export holder draws every slide; each child is one slide.
const slideTexts = (page) => page.evaluate(() => {
  const holder = [...document.querySelectorAll('div')].find((d) => d.style.left === '-9999px' && d.style.position === 'absolute')
  return holder ? [...holder.children].map((c) => c.innerText) : []
})
const pageTabs = (page) => page.evaluate(() => {
  const label = [...document.querySelectorAll('span')].find((s) => s.textContent.trim() === 'PAGES')
  if (!label) return null
  const rail = label.parentElement
  return { numbered: [...rail.querySelectorAll('button')].filter((b) => /^\d+/.test(b.textContent.trim())).length, add: !!rail.querySelector('button[title="Add a page"]') }
})
async function toData(page) {
  if (await seen(page.getByTestId('assoc-picker'))) return
  await press(page.getByRole('button', { name: /^Data$/ }))
  await page.waitForTimeout(300)
}
async function pickerReady(page) {
  await waitFor(page.getByTestId('assoc-week'))
  await page.waitForTimeout(200)
}

// ── Landing and the module's own navigation ─────────────────────────────────
{
  const { ctx, page, errors } = await open('/admin')
  await page.waitForURL(/\/admin\/association$/, { timeout: 20000 }).catch(() => {})
  ck('a workspace opening /admin lands on BetterAssociation', /\/admin\/association$/.test(page.url()), page.url())
  const onHome = await waitFor(page.getByTestId('assoc-source'))
  for (const label of ['Round Tracker', 'Post Designer', 'Associations', 'Branding']) {
    ck(`the module menu offers ${label}`, await seen(page.getByRole('link', { name: new RegExp(`^${label}$`) })))
  }
  ck('the club dashboard is not in the menu', onHome && !(await seen(page.getByRole('link', { name: /^Dashboard$/ }))))
  ck('the module names itself BetterAssociation', await seen(page.getByText(/BetterAssociation/).first()))
  ck('the old strip above the page is gone', onHome && !(await seen(page.getByTestId('association-workspace-banner'))))
  ck('a super admin can leave the workspace from the menu', await seen(page.getByTestId('leave-workspace')))
  ck('the saved association is listed', (await page.getByTestId('assoc-source').count()) === 1)
  ck('no page errors on landing', onHome && errors.length === 0, errors.join(' | '))
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/association-home.png` })
  await ctx.close()
}
{
  const { ctx, page } = await open('/admin/bettersocials')
  await page.waitForURL(/\/admin\/association$/, { timeout: 20000 }).catch(() => {})
  ck('the BetterSocials home also sends a workspace to BetterAssociation', /\/admin\/association$/.test(page.url()), page.url())
  await ctx.close()
}

// ── Saving an association page and its default grades ────────────────────────
{
  const { ctx, page, calls } = await open('/admin/association')
  await waitFor(page.getByTestId('assoc-source'))
  await page.getByLabel('Association page link').fill(PSWL, { timeout: 5000 }).catch(() => {})
  await press(page.getByTestId('assoc-add'))
  await waitFor(page.getByTestId('assoc-note'), 5000)
  const post = calls.find((c) => c.method === 'POST' && c.path.endsWith('/admin/association/sources'))
  let body = {}
  try { body = JSON.parse(post?.body || '{}') } catch { /* reported */ }
  ck('Save sends the link as pasted', body.url === PSWL, post?.body)
  ck('the new association joins the list', (await page.getByTestId('assoc-source').count()) === 2)
  ck('the note says the name came from the link', /came from the link/.test(await page.getByTestId('assoc-note').innerText().catch(() => '')))
  await press(page.getByTestId('assoc-source').first().getByRole('button', { name: /choose which grades/ }))
  await waitFor(page.getByTestId('assoc-source-grades'))
  const chips = page.getByTestId('assoc-source-grades').first().getByRole('button')
  ck('the saved ticks show: Under 17 starts unticked', (await page.getByTestId('assoc-source-grades').first().getByRole('button', { name: 'Under 17' }).getAttribute('aria-pressed', { timeout: 3000 }).catch(() => null)) === 'false')
  ck('every grade of the association is listed', (await chips.count()) === 4)
  await press(page.getByTestId('assoc-source-grades').first().getByRole('button', { name: 'Under 17' }))
  await page.waitForTimeout(400)
  const patch = calls.filter((c) => c.method === 'PATCH' && c.path.endsWith('/admin/association/sources/src-1')).at(-1)
  ck('ticking the last grade saves "every grade" as an empty list', patch && JSON.parse(patch.body || '{}').grade_picks?.length === 0, patch?.body)
  await ctx.close()
}

// ── Fixtures: the coming weekend, one slide per grade ────────────────────────
{
  const { ctx, page, calls, errors } = await open('/admin/social-post?type=fixtures')
  await page.getByRole('button', { name: /DOWNLOAD PNG|SLIDES/ }).first().waitFor({ timeout: 25000 }).catch(() => {})
  await toData(page)
  await pickerReady(page)
  ck('fixtures: the picker is offered', await seen(page.getByTestId('assoc-picker')))
  ck('fixtures: the weekend defaults to the coming one', (await page.getByTestId('assoc-week').inputValue().catch(() => '')) === AHEAD)
  const pressed = await page.getByTestId('assoc-grade-chip').evaluateAll((els) => els.map((e) => `${e.textContent}:${e.getAttribute('aria-pressed')}`))
  ck('fixtures: the saved ticks are the starting ticks', pressed.join(',') === '1st Grade:true,2nd Grade:true,T20 Div 1:true,Under 17:false', pressed.join(','))
  ck('fixtures: a ticked grade with no match that weekend is named', /2nd Grade/.test(await page.getByTestId('assoc-idle').innerText().catch(() => '')))
  const weeksCall = calls.filter((c) => c.path.endsWith('/admin/association/weeks')).at(-1)
  ck('fixtures: the draw is read for the ticked grades only', new URLSearchParams(weeksCall?.search || '').get('grades') === 'g1,g2,g3', weeksCall?.search)
  ck('fixtures: the button counts the grades that play', /Pull all \(2\)/.test(await page.getByTestId('assoc-pull').innerText().catch(() => '')))
  await press(page.getByTestId('assoc-pull'))
  await page.waitForFunction(() => /across/.test(document.querySelector('[data-testid="assoc-status"]')?.textContent || ''), null, { timeout: 15000 }).catch(() => {})
  const fx = calls.filter((c) => c.path.endsWith('/admin/social/fixtures')).map((c) => c.q).sort()
  ck('fixtures: one weekend link per playing grade on the wire', JSON.stringify(fx) === JSON.stringify([link('g1', AHEAD), link('g3', AHEAD)].sort()), JSON.stringify(fx))
  ck('fixtures: the status says a slide each', /2 grades, a slide each/.test(await page.getByTestId('assoc-status').innerText().catch(() => '')))
  const tabs = await pageTabs(page)
  ck('fixtures: two pages, one per grade, and no adding pages', tabs && tabs.numbered === 2 && !tabs.add, JSON.stringify(tabs))
  const slides = await slideTexts(page)
  ck('fixtures: the export draws two slides', slides.length === 2, String(slides.length))
  ck('fixtures: slide 1 is 1st Grade only', /APPLECROSS/.test(slides[0] || '') && !/SWAN VALLEY/.test(slides[0] || '') && /1ST GRADE/.test(slides[0] || ''), (slides[0] || '').slice(0, 200))
  ck('fixtures: slide 2 is T20 Div 1 only', /SWAN VALLEY/.test(slides[1] || '') && !/APPLECROSS/.test(slides[1] || '') && /T20 DIV 1/.test(slides[1] || ''), (slides[1] || '').slice(0, 200))
  await press(page.getByRole('button', { name: /^Content$/ }))
  await page.waitForTimeout(400)
  ck('fixtures: the page stepper says one slide per grade', await seen(page.getByText('One slide per grade')))
  ck('fixtures: no page errors', errors.length === 0, errors.join(' | '))
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/fixtures-weekend.png` })
  await ctx.close()
}

// ── Results: the last weekend played ─────────────────────────────────────────
{
  const { ctx, page, calls } = await open('/admin/social-post?type=results')
  await page.getByRole('button', { name: /DOWNLOAD PNG|SLIDES/ }).first().waitFor({ timeout: 25000 }).catch(() => {})
  await toData(page)
  await pickerReady(page)
  ck('results: the weekend defaults to the last one played', (await page.getByTestId('assoc-week').inputValue().catch(() => '')) === DONE)
  await press(page.getByTestId('assoc-pull'))
  await page.waitForFunction(() => /across/.test(document.querySelector('[data-testid="assoc-status"]')?.textContent || ''), null, { timeout: 15000 }).catch(() => {})
  const rr = calls.filter((c) => c.path.endsWith('/admin/social/results')).map((c) => c.q).sort()
  ck('results: the last weekend\'s links for its two grades', JSON.stringify(rr) === JSON.stringify([link('g1', DONE), link('g2', DONE)].sort()), JSON.stringify(rr))
  const rs = await slideTexts(page)
  ck('results: a slide per grade, each with only its own result', rs.length === 2 && /APPLECROSS/.test(rs[0]) && /BY 50 RUNS/.test(rs[0]) && !/FREMANTLE/.test(rs[0]) && /FREMANTLE/.test(rs[1]) && /2ND GRADE/.test(rs[1]), JSON.stringify(rs.map((x) => x.slice(0, 80))))
  // Narrow by a group chip: only the T20 group leaves nothing to pull that weekend.
  await press(page.getByRole('button', { name: /^None$/ }))
  await page.waitForTimeout(500)
  ck('results: None unticks every grade and the Pull button greys out', (await page.getByTestId('assoc-grade-chip').count()) > 0 && (await page.getByTestId('assoc-grade-chip').evaluateAll((els) => els.every((e) => e.getAttribute('aria-pressed') === 'false'))) && !(await seen(page.getByTestId('assoc-week'))))
  await ctx.close()
}

// ── Team of the Week: every grade pooled in one call ─────────────────────────
{
  const { ctx, page, calls } = await open('/admin/social-post?type=totw')
  await page.getByRole('button', { name: /DOWNLOAD PNG|SLIDES/ }).first().waitFor({ timeout: 25000 }).catch(() => {})
  await toData(page)
  await pickerReady(page)
  await press(page.getByTestId('assoc-pull'))
  await page.waitForTimeout(1200)
  const tw = calls.filter((c) => c.path.endsWith('/admin/social/totw'))
  ck('totw: one call with both grades\' weekend links', tw.length === 1 && tw[0].q === `${link('g1', DONE)} ${link('g2', DONE)}`, JSON.stringify(tw.map((c) => c.q)))
  ck('totw: the team is on the post', /LAST0/i.test(await postText(page)))
  await ctx.close()
}

// ── Lineup: the weekend's matches, grade by grade ────────────────────────────
{
  const { ctx, page, calls } = await open('/admin/social-post?type=lineup')
  await page.getByRole('button', { name: /DOWNLOAD PNG|SLIDES/ }).first().waitFor({ timeout: 25000 }).catch(() => {})
  await toData(page)
  await pickerReady(page)
  ck('lineup: looks ahead to the coming weekend', (await page.getByTestId('assoc-week').inputValue().catch(() => '')) === AHEAD)
  await press(page.getByTestId('assoc-pull'))
  await waitFor(page.getByTestId('weekend-lineup'), 10000)
  const lu = calls.filter((c) => c.path.endsWith('/admin/social/competition/lineups')).map((c) => c.q).sort()
  ck('lineup: one lineups call per playing grade', JSON.stringify(lu) === JSON.stringify([link('g1', AHEAD), link('g3', AHEAD)].sort()), JSON.stringify(lu))
  const list = await page.getByTestId('weekend-lineup').innerText().catch(() => '')
  ck('lineup: the list names each grade', /1st Grade/i.test(list) && /T20 Div 1/i.test(list), list.slice(0, 200))
  await press(page.getByTestId('weekend-lineup').getByRole('button', { name: /SWAN VALLEY/ }))
  await page.waitForTimeout(500)
  const t = (await postText(page)).toUpperCase()
  ck('lineup: picking a side puts its players on the post', t.includes('PLAYER0 SWAN') && !t.includes('PLAYER0 SOUTH'), t.slice(0, 200))
  await ctx.close()
}

// ── Round Tracker: a weekend becomes one round ───────────────────────────────
{
  const { ctx, page, calls } = await open('/admin/performance')
  await pickerReady(page)
  ck('tracker: called Round Tracker', await seen(page.getByText('Round Tracker').first()))
  await press(page.getByTestId('assoc-pull'))
  await page.waitForTimeout(3500)
  ck('tracker: a round is started for the weekend', calls.some((c) => c.method === 'POST' && c.path.endsWith('/admin/performance/rounds')))
  const pulls = calls.filter((c) => c.path.endsWith('/admin/performance/pull')).map((c) => c.q).sort()
  ck('tracker: each grade is pulled by its weekend link', JSON.stringify(pulls) === JSON.stringify([link('g1', DONE), link('g2', DONE)].sort()), JSON.stringify(pulls))
  const save = calls.filter((c) => c.method === 'PATCH' && c.path.endsWith('/admin/performance/rounds/r1')).at(-1)
  let body = {}
  try { body = JSON.parse(save?.body || '{}') } catch { /* reported */ }
  const comps = body.data?.competitions || []
  ck('tracker: the round is named for the round and weekend', body.round_label === 'Round 5 · Sat 7 Nov', body.round_label)
  ck('tracker: dated the Saturday', body.round_date === '2026-11-07', body.round_date)
  ck('tracker: one competition per grade, each with its pull', comps.length === 2 && comps.every((c) => c.pull?.kind === 'round'), JSON.stringify(comps.map((c) => [c.name, c.link, c.pull?.kind])))
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/tracker-weekend.png` })
  await ctx.close()
}

// ── BetterAssociation sits with the other modules ───────────────────────────
const CLUB_ME = { club_id: 'c-1', club_slug: 'subiaco', club_name: 'Subiaco', workspace_kind: null, acting_as_club: false, entitlements: { modules: ['socials', 'select'], status: 'active' }, association_workspace_ids: ['ws-1'] }
{
  const { ctx, page, calls } = await open('/admin/super/association-socials', { width: 1600, height: 1000 }, { me: CLUB_ME })
  const tile = page.getByTestId('module-association')
  const shown = await waitFor(tile)
  ck('club, super admin: BetterAssociation is in the Modules list', shown)
  ck('club, super admin: it sits after the club modules', shown && await page.evaluate(() => {
    const a = document.querySelector('[data-testid="module-association"]')
    const prev = a?.previousElementSibling
    return !!prev && /Better/.test(prev.textContent || '') && a.parentElement.firstElementChild?.textContent === 'Modules'
  }))
  ck('club, super admin: it opens the workspace list', (await tile.getAttribute('href', { timeout: 3000 }).catch(() => null)) === '/admin/super/association-socials')
  ck('club, super admin: BetterSelect is still listed beside it', await seen(page.getByRole('link', { name: /BetterSelect/ })))
  await press(page.getByRole('button', { name: /Open BetterAssociation/ }))
  await page.waitForURL(/\/admin\/association$/, { timeout: 10000 }).catch(() => {})
  const sw = calls.find((c) => c.method === 'POST' && c.path.endsWith('/auth/switch-club'))
  ck('opening a workspace switches into it and lands on BetterAssociation', sw && JSON.parse(sw.body || '{}').club_id === 'ws-1' && /\/admin\/association$/.test(page.url()), `${sw?.body} ${page.url()}`)
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/club-modules.png` })
  await ctx.close()
}
{
  // A module's own sidebar (BetterSelect here) carries the switcher in its footer.
  const { ctx, page } = await open('/admin/betterselect', { width: 1600, height: 1000 }, { me: CLUB_ME })
  await waitFor(page.locator('a[title="BetterSelect"]'), 20000)
  const pill = page.locator('a[title^="BetterAssociation"]')
  ck('club, super admin: the module switcher has an Association pill', (await pill.count()) > 0 && (await pill.first().getAttribute('href')) === '/admin/super/association-socials')
  await ctx.close()
}
{
  const { ctx, page } = await open('/admin/bettersocials', { width: 1600, height: 1000 }, { me: { ...CLUB_ME, role: 'club_admin' } })
  await waitFor(page.getByRole('link', { name: /BetterSelect/ }), 20000)
  ck('club admin: the Modules list is there', await seen(page.getByRole('link', { name: /BetterSelect/ })))
  ck('club admin: no BetterAssociation (super admin only)', !(await seen(page.getByTestId('module-association'))))
  await ctx.close()
}
{
  const { ctx, page } = await open('/admin/settings')
  const tile = page.getByTestId('module-association')
  ck('workspace: Branding lists BetterAssociation as its module', await waitFor(tile) && (await tile.getAttribute('href')) === '/admin/association')
  const beside = await page.evaluate(() => {
    const a = document.querySelector('[data-testid="module-association"]')
    return a ? [...a.parentElement.querySelectorAll('a, [title]')].filter((e) => e !== a).map((e) => e.textContent.trim()) : null
  })
  ck('workspace: no club modules beside it', Array.isArray(beside) && beside.length === 0, JSON.stringify(beside))
  await ctx.close()
}

// ── Only nominated super admins (Users → Set BetterAssociation users) ───────
{
  const { ctx, page } = await open('/admin/bettersocials', { width: 1600, height: 1000 }, { me: { ...CLUB_ME, association_workspace_ids: [] } })
  await waitFor(page.getByRole('link', { name: /BetterSelect/ }), 20000)
  ck('a super admin not on the list: BetterSelect is listed (the page drew)', await seen(page.getByRole('link', { name: /BetterSelect/ })))
  ck('a super admin not on the list: no BetterAssociation in Modules', !(await seen(page.getByTestId('module-association'))))
  await ctx.close()
}
{
  const { ctx, page } = await open('/admin/super/association-socials', { width: 1600, height: 1000 }, { me: CLUB_ME })
  await waitFor(page.getByTestId('assoc-workspace'))
  const rows = page.getByTestId('assoc-workspace')
  ck('workspace list: a workspace not on your list says so', await seen(rows.nth(1).getByTestId('assoc-not-listed')) && !(await seen(rows.nth(0).getByTestId('assoc-not-listed'))))
  ck('workspace list: and its open button is greyed out',
    await rows.nth(1).getByRole('button', { name: /Open BetterAssociation/ }).isDisabled().catch(() => false)
    && !(await rows.nth(0).getByRole('button', { name: /Open BetterAssociation/ }).isDisabled().catch(() => true)))
  await ctx.close()
}
{
  const { ctx, page, calls } = await open('/admin/users', { width: 1600, height: 1000 }, { me: CLUB_ME })
  const btn = page.getByTestId('set-assoc-users')
  ck('users page: a super admin can "Set BetterAssociation users"', await waitFor(btn))
  await press(btn)
  await waitFor(page.getByTestId('assoc-user-row'))
  ck('users page: every super admin is a row, under BetterAssociation users', (await page.getByTestId('assoc-group-super_admin').getByTestId('assoc-user-row').count()) === 2 && (await page.getByTestId('assoc-group-association').getByTestId('assoc-user-row').count()) === 1)
  const pressedOf = (row) => page.getByTestId('assoc-user-row').nth(row).getByTestId('assoc-user-chip').evaluateAll((els) => els.map((e) => `${e.textContent}:${e.getAttribute('aria-pressed')}`).join(','))
  ck('users page: the saved picks show', (await pressedOf(1)) === 'WASTCA:true,PSWL:false' && (await pressedOf(2)) === 'WASTCA:false,PSWL:false', `${await pressedOf(1)} | ${await pressedOf(2)}`)
  await press(page.getByTestId('assoc-user-row').nth(2).getByRole('button', { name: 'PSWL' }))
  await page.waitForTimeout(500)
  const put = calls.filter((c) => c.method === 'PUT' && c.path.endsWith('/club-admin/super/association-access/u2')).at(-1)
  ck('users page: ticking a workspace saves that user\'s list', put && JSON.stringify(JSON.parse(put.body).workspace_ids) === '["ws-2"]', put?.body)
  ck('users page: the tick shows', (await pressedOf(2)) === 'WASTCA:false,PSWL:true', await pressedOf(2))
  await press(page.getByTestId('assoc-user-row').nth(1).getByRole('button', { name: 'WASTCA' }))
  await page.waitForTimeout(500)
  const off = calls.filter((c) => c.method === 'PUT' && c.path.endsWith('/club-admin/super/association-access/u1')).at(-1)
  ck('users page: unticking sends the list without it', off && JSON.stringify(JSON.parse(off.body).workspace_ids) === '[]', off?.body)
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/users-assoc.png` })
  await ctx.close()
}
{
  const { ctx, page } = await open('/admin/users', { width: 390, height: 844 }, { me: CLUB_ME })
  await waitFor(page.getByTestId('set-assoc-users'))
  await press(page.getByTestId('set-assoc-users'))
  await waitFor(page.getByTestId('assoc-user-row'))
  await page.waitForTimeout(400)
  const over = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  ck('390px: the users page with the panel open has no horizontal overflow', (await page.getByTestId('assoc-user-row').count()) > 0 && over <= 0, `over by ${over}px`)
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/users-assoc-390.png` })
  await ctx.close()
}
{
  const { ctx, page } = await open('/admin/users', { width: 1600, height: 1000 }, { me: { ...CLUB_ME, role: 'club_admin' } })
  await waitFor(page.getByText('Club Users'), 20000)
  ck('users page: a club admin sees the page', await seen(page.getByText('Club Users')))
  ck('users page: but no BetterAssociation button', !(await seen(page.getByTestId('set-assoc-users'))))
  await ctx.close()
}

// ── Adding a BetterAssociation user, the way a club adds a colleague ────────
{
  const { ctx, page, calls } = await open('/admin/users', { width: 1600, height: 1000 }, { me: CLUB_ME })
  await waitFor(page.getByTestId('set-assoc-users'))
  await press(page.getByTestId('set-assoc-users'))
  await waitFor(page.getByTestId('assoc-add-open'))
  await press(page.getByTestId('assoc-add-open'))
  const form = page.getByTestId('assoc-add-user')
  const hasForm = await waitFor(form)
  ck('add user: the button opens the form', hasForm)
  if (!hasForm) {
    for (const n of ['it cannot be sent empty', 'sends the person and the workspaces ticked, in order', 'with email off, the invite link is shown to copy', 'they appear with the BetterAssociation users, invite pending']) ck(`add user: ${n}`, false, 'no form')
  } else {
  ck('add user: it cannot be sent empty', await page.getByTestId('assoc-add-submit').isDisabled())
  await form.getByLabel('Username', { exact: true }).fill('jo.pswl')
  await form.getByLabel('Name', { exact: true }).fill('Jo')
  await form.getByLabel('Email', { exact: true }).fill('jo@example.com')
  await press(form.getByRole('button', { name: 'PSWL' }))
  await press(form.getByRole('button', { name: 'WASTCA' }))
  await press(page.getByTestId('assoc-add-submit'))
  await waitFor(page.getByTestId('assoc-invited'))
  const post = calls.find((c) => c.method === 'POST' && c.path.endsWith('/club-admin/super/association-users'))
  let body = {}
  try { body = JSON.parse(post?.body || '{}') } catch { /* reported */ }
  ck('add user: sends the person and the workspaces ticked, in order', body.username === 'jo.pswl' && body.email === 'jo@example.com' && body.display_name === 'Jo' && JSON.stringify(body.workspace_ids) === '["ws-2","ws-1"]', post?.body)
  const banner = await page.getByTestId('assoc-invited').innerText().catch(() => '')
  ck('add user: with email off, the invite link is shown to copy', banner.includes('/login?invite=tok123') && /not set up/i.test(banner), banner)
  await page.waitForTimeout(400)
  const group = page.getByTestId('assoc-group-association')
  ck('add user: they appear with the BetterAssociation users, invite pending', (await group.getByTestId('assoc-user-row').count()) === 2 && await seen(group.getByTestId('assoc-invite-pending')))
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/users-assoc-add.png` })
  }
  await ctx.close()
}

// ── A BetterAssociation user logs in ─────────────────────────────────────────
const ASSOC_USER = {
  id: 'u9', username: 'jo.pswl', display_name: 'Jo', role: 'club_admin', club_id: 'ws-1', club_slug: null, club_name: 'WASTCA', workspace_kind: 'association',
  acting_as_club: false, can_switch_clubs: false, home_club_name: 'WASTCA', association_user: true, association_locked: false,
  association_workspace_ids: ['ws-1', 'ws-2'],
  association_workspaces: [{ id: 'ws-2', name: 'PSWL', short_name: 'PSWL' }, { id: 'ws-1', name: 'WASTCA', short_name: 'WASTCA' }],
  entitlements: { modules: ['socials'], status: 'active' },
}
{
  const { ctx, page, calls } = await open('/login', { width: 1600, height: 1000 }, { me: ASSOC_USER, loggedOut: true })
  const userBox = page.locator('input[autocomplete="username"]')
  const passBox = page.locator('input[autocomplete="current-password"]')
  await waitFor(userBox, 20000)
  await userBox.fill('jo.pswl')
  await passBox.fill('a-long-enough-password')
  await passBox.press('Enter')
  await page.waitForURL(/\/admin\/association$/, { timeout: 15000 }).catch(() => {})
  ck('association user: logging in lands on BetterAssociation', /\/admin\/association$/.test(page.url()), page.url())
  ck('association user: the login was sent', calls.some((c) => c.method === 'POST' && c.path.endsWith('/auth/login')))
  await waitFor(page.getByTestId('assoc-source'), 15000)
  ck('association user: their workspace\'s saved association pages show', await seen(page.getByTestId('assoc-source')))
  const picker = page.getByTestId('workspace-picker')
  ck('association user: the sidebar has a workspace picker', await waitFor(picker))
  const opts = await picker.locator('option').allInnerTexts().catch(() => [])
  ck('association user: it lists their two workspaces, the current one picked', JSON.stringify(opts) === '["PSWL","WASTCA"]' && (await picker.inputValue().catch(() => '')) === 'ws-1', JSON.stringify(opts))
  ck('association user: no "leave this workspace" (they have no club to go back to)', !(await seen(page.getByTestId('leave-workspace'))))
  await picker.selectOption('ws-2').catch(() => {})
  await page.waitForTimeout(800)
  const sw = calls.filter((c) => c.method === 'POST' && c.path.endsWith('/auth/switch-club')).at(-1)
  ck('association user: picking another workspace switches into it', sw && JSON.parse(sw.body || '{}').club_id === 'ws-2', sw?.body)
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/assoc-user-home.png` })
  await ctx.close()
}
{
  const { ctx, page } = await open('/admin/settings', { width: 1600, height: 1000 }, { me: ASSOC_USER })
  const tile = page.getByTestId('module-association')
  ck('association user: BetterAssociation is in the sidebar\'s Modules list', await waitFor(tile, 20000) && (await tile.getAttribute('href')) === '/admin/association')
  await ctx.close()
}
{
  const { ctx, page } = await open('/admin', { width: 1600, height: 1000 }, { me: ASSOC_USER })
  await page.waitForURL(/\/admin\/association$/, { timeout: 15000 }).catch(() => {})
  ck('association user: the club dashboard sends them to BetterAssociation', /\/admin\/association$/.test(page.url()), page.url())
  await ctx.close()
}
{
  const { ctx, page } = await open('/admin', { width: 1600, height: 1000 }, { me: { ...ASSOC_USER, club_id: null, workspace_kind: null, association_locked: true, association_workspaces: [], association_workspace_ids: [] } })
  ck('association user with every workspace taken off: told so', await waitFor(page.getByTestId('association-locked'), 15000))
  ck('and offered a log out, not a club screen', await seen(page.getByTestId('association-locked').getByRole('button', { name: /Log out/i })))
  await ctx.close()
}
{
  const { ctx, page } = await open('/admin/association', { width: 390, height: 844 }, { me: ASSOC_USER })
  await waitFor(page.getByTestId('assoc-source'), 15000)
  await page.waitForTimeout(600)
  const over = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  ck('390px: an association user\'s home has no horizontal overflow', over <= 0, `over by ${over}px`)
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/assoc-user-390.png` })
  await ctx.close()
}
{
  const { ctx, page } = await open('/admin/users', { width: 390, height: 844 }, { me: CLUB_ME })
  await waitFor(page.getByTestId('set-assoc-users'))
  await press(page.getByTestId('set-assoc-users'))
  await press(page.getByTestId('assoc-add-open'))
  const drawn = await waitFor(page.getByTestId('assoc-add-user'))
  await page.waitForTimeout(400)
  const over = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  ck('390px: the add-user form has no horizontal overflow', drawn && over <= 0, `over by ${over}px`)
  await ctx.close()
}

// ── 390px ─────────────────────────────────────────────────────────────────────
for (const path of ['/admin/association', '/admin/performance']) {
  const { ctx, page } = await open(path, { width: 390, height: 844 })
  await waitFor(page.getByTestId(path.endsWith('association') ? 'assoc-source' : 'assoc-picker'))
  await page.waitForTimeout(800)
  const over = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  ck(`390px: ${path} has no horizontal overflow`, over <= 0, `over by ${over}px`)
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/390${path.replace(/\//g, '-')}.png` })
  await ctx.close()
}

console.log(`\n${pass} passed, ${fail} failed`)
await browser.close()
process.exit(fail ? 1 : 0)
