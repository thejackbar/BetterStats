// Drives the screens behind "what does not count towards the senior tally" in Chromium, with the API
// stubbed at the network layer. The figures are proved in backend/verification/verify_senior_tally.py.
//
//   npx vite build && npx vite preview --port 5199 &
//   node frontend/verification/verify_senior_tally_browser.mjs [baseUrl]
//
// Checks: Club Settings sends the unticked match type and cannot untick the last one; a grade's and a
// competition's switch send exactly that one thing; a junior grade has no switch; the profile draws the
// left-out games; the leaderboard says what is left out, stops saying it when T20 or a grade is picked,
// and says nothing for a club with nothing set; Records names it. 390px has no sideways overflow.
// Guarded so a control run on the previous build reports instead of crashing.
import { existsSync } from 'node:fs'
import { chromium } from 'playwright'

const BASE = process.argv[2] || 'http://127.0.0.1:5199'
const EXECUTABLE = process.env.PW_CHROMIUM || '/opt/pw-browsers/chromium'
const SHOT = process.env.SHOT_DIR
let pass = 0, fail = 0
const ck = (name, cond, extra = '') => {
  if (cond) { pass++; console.log(`PASS ${name}`) }
  else { fail++; console.log(`FAIL ${name}${extra ? `  ${extra}` : ''}`) }
}

const CLUB = { id: 'o1', name: 'Our Club', slug: 'our-club', short_name: 'OCC', is_active: true, theme_config: {}, font_config: {}, modules: [] }
const ME = { id: 'u1', username: 'admin', role: 'club_admin', club_slug: 'our-club', organisation_id: 'o1', capabilities: ['*'], entitlements: { modules: [], status: 'active' } }
const SETTINGS = { ...CLUB, available_grade_categories: ['senior', 'junior'], effective_stats_grade_categories: ['senior', 'womens', 'masters', 'mixed'], available_match_formats: ['two_day', 'one_day', 't20'], senior_excluded_formats: [] }
const grade = (name, categories, counts, formats = ['one_day']) => ({ grade_name: name, display_name: name, aliases: [], categories, suggested_categories: categories, categories_confirmed: true, match_formats: formats, suggested_formats: formats, formats_confirmed: true, is_public: true, games: 12, runs: 900, display_order: null, counts_senior: counts })
const GRADES = [grade('1st XI', ['senior'], true), grade('Sunday Social', ['senior'], false), grade('Under 14 A', ['junior'], true)]
const comp = (id, name, junior, counts) => ({ id, name, association_name: 'VTCA', season_count: 2, grade_count: 1, is_junior_tag: null, is_junior: junior, suggested_junior: junior, counts_senior: counts })
const COMPS = [comp('c1', 'Border Cup', false, true), comp('c2', 'Kurle Shield', true, true)]
const LEFT = { formats: ['t20'], names: ['Sunday Social'] }
const scope = left => ({ active: true, category_active: true, excluded_categories: ['junior'], categories: ['senior'], not_senior: left })
const STATS = {
  player: { id: 'p1', name: 'McKinnon, Jarrett', display_name: 'McKinnon, Jarrett', organisation_id: 'o1' },
  career_batting: { games: 148, innings: 130, total_runs: 2100, average: 18.2 }, career_bowling: { games: 148, total_wickets: 90 }, career_fielding: {},
  grade_scope: scope(LEFT),
  left_out: [{ kind: 'formats', label: 'T20 matches', matches: 33, runs: 410, wickets: 1, catches: 9 },
             { kind: 'grades', label: 'Sunday Social matches', matches: 4, runs: 60, wickets: 3, catches: 0 }],
}

const browser = await chromium.launch(existsSync(EXECUTABLE) ? { executablePath: EXECUTABLE } : {})
async function open(path, { width = 1280, left = LEFT, me = ME, stats = STATS } = {}) {
  const page = await browser.newPage({ viewport: { width, height: 1000 }, deviceScaleFactor: SHOT ? 2 : 1 })
  const wire = [], errors = []
  page.on('pageerror', e => errors.push(String(e)))
  await page.route('**/api/**', async (route) => {
    const req = route.request(), p = new URL(req.url()).pathname.replace(/^\/api/, '')
    const json = (b, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(b) })
    if (req.method() !== 'GET') { if (/^\/(admin|club-admin)/.test(p)) wire.push([req.method(), p, JSON.parse(req.postData() || '{}')]); return json({ status: 'ok' }) }
    if (p === '/auth/me') return me ? json(me) : json({}, 401)
    if (p === '/club-admin/settings') return json(SETTINGS)
    if (p === '/admin/juniors/preview') return json({ junior_competitions: [], hidden_players: [] })
    if (p === '/admin/grades-with-stats') return json(GRADES)
    if (p === '/admin/competitions') return json({ competitions: COMPS, grades: [], associations: [] })
    if (/^\/clubs\/our-club$/.test(p) || p === '/organisations/o1') return json(CLUB)
    if (/grade-categories$/.test(p)) return json({ available: ['senior', 'junior'], default: ['senior', 'womens', 'masters', 'mixed'], available_formats: ['one_day', 't20'], available_competitions: [], not_senior: left })
    if (/\/organisations\/o1\/grades$/.test(p)) return json([{ id: 'g1', name: '1st XI' }])
    if (/\/organisations\/o1\/seasons$/.test(p)) return json([{ id: 's1', name: 'Summer 2025/26', year: 2025 }])
    if (p === '/players/p1/stats') return json(stats)
    if (/^\/records\/o1\/club/.test(p)) return json({ grade_scope: scope(left), summary: { played: 3 }, boards: {}, coverage: {} })
    if (/^\/records\/o1/.test(p)) return json({ grade_scope: scope(left), batting: {}, bowling: {}, fielding: {}, team: {} })
    if (/team-breakdown|captain-stats|self-serve|usage/.test(p)) return json({})
    if (/^\/(leaderboard|players|seasons|organisations|games|admin|club-admin)/.test(p)) return json([])
    return json(/^\/(clubs|competitions|sponsors)/.test(p) ? {} : [])
  })
  await page.goto(BASE + path)
  return { page, wire, errors }
}
const has = async (loc, ms = 8000) => loc.first().waitFor({ timeout: ms }).then(() => true, () => false)
const text = async loc => (await loc.count()) ? loc.first().innerText({ timeout: 3000 }).catch(() => '') : ''
const click = async loc => { if (await loc.count()) await loc.first().click({ timeout: 3000 }).catch(() => {}) }
const wide = page => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
const last = wire => JSON.stringify(wire[wire.length - 1] || null)
const shot = async (loc, name) => { if (SHOT && await loc.count()) await loc.first().screenshot({ path: `${SHOT}/${name}.png` }) }

const jobs = {
  async settings() {
    const { page, wire, errors } = await open('/admin/settings')
    ck('Club Settings loads', await has(page.getByText('Stats by grade')))
    const box = page.getByTestId('senior-match-types')
    const tick = n => box.getByRole('checkbox', { name: n })
    ck('it lists the match types the club plays, all ticked', await box.getByRole('checkbox', { checked: true }).count() === 3)
    await click(tick(/^T20/))
    await shot(box, 'settings')
    await click(page.getByRole('button', { name: /^save settings/i }))
    await page.waitForTimeout(500)
    const sent = wire.find(w => w[1] === '/club-admin/settings')
    ck('unticking T20 saves it as left out', JSON.stringify(sent?.[2]?.senior_excluded_formats) === '["t20"]', JSON.stringify(sent?.[2]?.senior_excluded_formats))
    await click(tick(/^One Day/))
    ck('the last match type cannot be unticked', await tick(/^Two Day/).count() === 1 && await tick(/^Two Day/).isDisabled())
    await page.waitForTimeout(100)
    ck('settings: no script errors', !errors.length, errors.join(' | '))
    await page.close()
  },
  async grades() {
    const { page, wire, errors } = await open('/admin/grades')
    ck('Grades & Competitions loads', await has(page.getByRole('row', { name: /1st XI/ })))
    const row = n => page.getByRole('row', { name: n })
    ck('a grade that counts and one that does not', /Counts/.test(await text(row(/1st XI/))) && /Not counted/.test(await text(row(/Sunday Social/))))
    ck('a junior grade has no switch', await row(/Under 14 A/).count() === 1 && await row(/1st XI/).getByRole('button', { name: /senior tally/ }).count() === 1
      && await row(/Under 14 A/).getByRole('button', { name: /senior tally/ }).count() === 0)
    await click(row(/1st XI/).getByRole('button', { name: /senior tally/ }))
    await page.waitForTimeout(300)
    ck('switching a grade off sends that and nothing else', last(wire) === JSON.stringify(['PATCH', '/admin/grades/classify', { grade_name: '1st XI', counts_senior: false }]), last(wire))
    await click(row(/Sunday Social/).getByRole('button', { name: /senior tally/ }))
    await page.waitForTimeout(300)
    ck('switching one back on', last(wire) === JSON.stringify(['PATCH', '/admin/grades/classify', { grade_name: 'Sunday Social', counts_senior: true }]), last(wire))
    const sw = page.getByTestId('competition-senior-tally')
    ck('a senior competition has the switch and a junior one does not', await sw.count() === 1 && await page.getByTestId('competition-card').count() === 2)
    await click(sw)
    await page.waitForTimeout(300)
    ck('a competition switch sends its id', last(wire) === JSON.stringify(['PATCH', '/admin/competitions/c1/counts-senior', { counts_senior: false }]), last(wire))
    if (SHOT) await page.screenshot({ path: `${SHOT}/grades.png`, fullPage: true })
    ck('grades: no script errors', !errors.length, errors.join(' | '))
    await page.close()
  },
  async profile() {
    for (const width of [1280, 390]) {
      const { page, errors } = await open('/players/p1', { me: null, width })
      ck(`${width}px profile loads`, await has(page.getByText('MATCHES', { exact: true })))
      const box = page.getByTestId('left-out')
      const t = (await text(box)).replace(/\s+/g, ' ')
      ck(`${width}px profile draws both left-out lines`, /T20 matches 33 matches · 410 runs · 1 wicket · 9 catches/.test(t) && /Sunday Social matches 4 matches · 60 runs/.test(t), t)
      ck(`${width}px profile says why`, /T20 and Sunday Social matches do not count towards senior figures/.test(await text(page.locator('body'))))
      ck(`${width}px profile: no overflow, no errors`, await wide(page) <= 0 && !errors.length, `${await wide(page)} ${errors.join(' | ')}`)
      if (SHOT) await page.screenshot({ path: `${SHOT}/profile_${width}.png` })
      await page.close()
    }
    const { page } = await open('/players/p1', { me: null, stats: { ...STATS, left_out: [], grade_scope: scope(null) } })
    ck('a player with nothing left out has no such card', await has(page.getByText('MATCHES', { exact: true })) && await page.getByTestId('left-out').count() === 0)
    await page.close()
  },
  async boards() {
    const { page, errors } = await open('/our-club/leaderboard', { me: null })
    const note = page.getByTestId('senior-tally-note')
    ck('the leaderboard says what is left out', await has(note) && /^T20 and Sunday Social matches do not count/.test(await text(note)), await text(note))
    if (SHOT) await page.screenshot({ path: `${SHOT}/leaderboard.png` })
    const t20 = page.getByRole('button', { name: 'T20', exact: true })
    await click(t20)
    await page.waitForTimeout(200)
    ck('with T20 picked it names only the grade', /^Sunday Social matches do not count/.test(await text(note)), await text(note))
    const sel = page.locator('select').filter({ hasText: 'All grades' })
    if (await sel.count()) await sel.first().selectOption('1st XI')
    await page.waitForTimeout(200)
    ck('with a grade picked it says nothing', await sel.count() > 0 && await note.count() === 0)
    ck('leaderboard: no script errors', !errors.length, errors.join(' | '))
    await page.close()
    const plain = await open('/our-club/leaderboard', { me: null, left: null })
    ck('a club with nothing set reads nothing about it', await has(plain.page.getByRole('button', { name: 'T20', exact: true })) && await plain.page.getByTestId('senior-tally-note').count() === 0)
    await plain.page.close()
    const small = await open('/our-club/leaderboard', { me: null, width: 390 })
    await has(small.page.getByTestId('senior-tally-note'))
    ck('390px leaderboard: no overflow', await wide(small.page) <= 0, String(await wide(small.page)))
    await small.page.close()
    const rec = await open('/our-club/records', { me: null })
    ck('Records says it too', await has(rec.page.getByTestId('senior-tally-note')))
    ck('records: no script errors', !rec.errors.length, rec.errors.join(' | '))
    await rec.page.close()
  },
  async adminSmall() {
    for (const path of ['/admin/settings', '/admin/grades']) {
      const { page } = await open(path, { width: 390 })
      await has(page.getByText(/Stats by grade|Labels & Visibility/i))
      ck(`390px ${path}: no overflow`, await wide(page) <= 0, String(await wide(page)))
      if (SHOT) await page.screenshot({ path: `${SHOT}/390${path.replace(/\//g, '_')}.png`, fullPage: true })
      await page.close()
    }
  },
}
await Promise.all(Object.entries(jobs).map(([n, f]) => f().catch(e => ck(`${n} ran to the end`, false, String(e).slice(0, 300)))))
await browser.close()
console.log(`\n${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
