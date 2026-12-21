// Mid Season Review (v9.175.0): the review page and its carousel post.
// Drives the real screens in Chromium with the API stubbed at the network layer,
// asserts the requests on the wire, and reads the off-screen export nodes (what
// the downloaded PNGs draw).
//
//   npx vite build && npx vite preview --port 5199 &
//   node frontend/verification/verify_season_review_browser.mjs [baseUrl]
//
// SHOTS=dir saves a PNG of every slide at square, portrait and story, and the
// page at 390px.
import { existsSync, mkdirSync } from 'node:fs'
import { chromium } from 'playwright'

const BASE = process.argv[2] || 'http://127.0.0.1:5199'
const EXECUTABLE = process.env.PW_CHROMIUM || '/opt/pw-browsers/chromium'
const SHOTS = process.env.SHOTS || ''
if (SHOTS) mkdirSync(SHOTS, { recursive: true })

let pass = 0, fail = 0
const ck = (name, cond, extra = '') => {
  if (cond) { pass++; console.log(`PASS ${name}`) } else { fail++; console.log(`FAIL ${name}${extra ? `  ${extra}` : ''}`) }
}

const NAMES = ['Sam Smith', 'Jo Jones', 'Alex Pemberton-Whitlock', 'Chris Ng', 'Dale Ray', 'Eli Moss', 'Finn Hart', 'Gus Lee', 'Hugo Park', 'Ian Bell', 'Jack Quinn', 'Kai Tran']
const pid = (i) => `00000000-0000-0000-0000-${String(i + 1).padStart(12, '0')}`
const DATA = {
  period: { start: '2026-09-01', end: null, last: '2026-12-16', key: '2026-09-01:now', season_start: '2026-09-01' },
  grades: [
    { key: 'a grade', name: 'A Grade', order: 2, junior: false, played: 8, won: 6, lost: 2, drawn: 0, tied: 0, no_result: 0, undecided: 0, form: ['W', 'W', 'L', 'W', 'W', 'W'], win_pct: 75 },
    { key: 'b grade', name: 'B Grade', order: 1, junior: false, played: 7, won: 3, lost: 3, drawn: 1, tied: 0, no_result: 0, undecided: 0, form: ['L', 'W', 'D', 'L', 'W', 'W'], win_pct: 50 },
    { key: 'c grade', name: 'C Grade Saturday Turf Competition', order: 3, junior: false, played: 6, won: 1, lost: 5, drawn: 0, tied: 0, no_result: 0, undecided: 0, form: ['L', 'L', 'W', 'L', 'L', 'L'], win_pct: 17 },
  ],
  picked: [], juniors_hidden: false,
  club: { games: 21, won: 10, lost: 10, drawn: 1, tied: 0, no_result: 0, win_pct: 50, runs: 6123, fours: 640, sixes: 88, fifties: 19, hundreds: 3, wickets: 290, maidens: 61, five_fors: 4, catches: 120, stumpings: 9, run_outs: 14 },
  batting: NAMES.map((n, i) => ({ player_id: pid(i), name: n, innings: 8, runs: 520 - i * 35, not_outs: 1, hs: 120 - i * 7, hs_not_out: i === 0, fours: 40, sixes: 6, fifties: 2, hundreds: i === 0 ? 1 : 0, ducks: 0, average: Math.round((74.3 - i * 4) * 10) / 10, strike_rate: 88.1 })),
  bowling: NAMES.map((n, i) => ({ player_id: pid(i), name: n, spells: 8, wickets: 24 - i * 2, runs: 300, balls: 400, maidens: 6, five_fors: i === 0 ? 1 : 0, average: 12.5 + i, economy: 4.5, overs: '66.4', best: `${6 - (i % 4)}/22` })),
  fielding: NAMES.slice(0, 8).map((n, i) => ({ player_id: pid(i), name: n, catches: 12 - i, catches_wk: 0, stumpings: i === 2 ? 4 : 0, run_outs: 1, dismissals: 13 - i + (i === 2 ? 4 : 0) })),
  top_scores: NAMES.map((n, i) => ({ player_id: pid(i), name: n, runs: 150 - i * 8, balls: 120, not_out: i % 3 === 0, fours: 12, sixes: 3, grade: 'A Grade', opp: 'Subiaco-Floreat 1st XI', date: '2026-11-07' })),
  best_bowling: NAMES.map((n, i) => ({ player_id: pid(i), name: n, wickets: 7 - Math.floor(i / 2), runs: 20 + i, overs: '10', grade: 'B Grade', opp: 'Gosnells 2nd XI', date: '2026-10-17' })),
  months: [{ month: '2026-09', games: 4, runs: 1100, wickets: 48 }, { month: '2026-10', games: 8, runs: 2400, wickets: 120 }, { month: '2026-11', games: 6, runs: 1900, wickets: 90 }, { month: '2026-12', games: 3, runs: 723, wickets: 32 }],
  players: 34,
  milestones: [
    { player_id: pid(0), name: 'Sam Smith', type: 'runs', value: 2000, date: '2026-11-07', detail: null },
    { player_id: pid(1), name: 'Jo Jones', type: 'wickets', value: 100, date: '2026-10-17', detail: null },
    { player_id: pid(3), name: 'Chris Ng', type: 'matches', value: 50, date: '2026-12-05', detail: null },
  ],
}
const NOTES = { headline: 'Top four in two grades', hide: { batting: [pid(2)] } }
const CLUB = { id: 'org-1', name: 'Willetton Cricket Club', short_name: 'Willetton', slug: 'willetton', workspace_kind: null, logo_url: null, primary_color: '#0b1530', accent_color: '#ffc233', theme_config: null }
const WORKSPACE = { ...CLUB, id: 'ws-1', name: 'PSWL South', slug: null, workspace_kind: 'association' }

const browser = await chromium.launch(existsSync(EXECUTABLE) ? { executablePath: EXECUTABLE } : {})

async function open(path, { viewport = { width: 1600, height: 1000 }, settings = CLUB } = {}) {
  const ctx = await browser.newContext({ viewport, acceptDownloads: true })
  const page = await ctx.newPage()
  const errors = []
  const wire = []
  page.on('pageerror', (e) => errors.push(String(e)))
  page.on('console', (m) => { if (m.type() === 'error' && /Uncaught render error/.test(m.text())) errors.push(m.text()) })
  const json = (body) => ({ status: 200, contentType: 'application/json', body: JSON.stringify(body) })
  await page.route('**/*', async (route) => {
    const req = route.request()
    const url = req.url()
    if (!/\/api\//.test(url)) return route.continue()
    const u = new URL(url)
    if (/\/admin\/season-review/.test(u.pathname)) wire.push({ method: req.method(), path: u.pathname, search: u.search, body: req.postData() })
    if (/\/auth\/me/.test(url)) return route.fulfill(json({
      id: 'u1', username: 'staff', role: 'club_admin', club_slug: settings.slug, club_name: settings.name, workspace_kind: settings.workspace_kind,
      entitlements: { modules: ['socials'], status: 'active' }, capabilities: ['manage_social'],
    }))
    if (u.pathname.endsWith('/admin/season-review/notes')) {
      if (req.method() === 'PUT') {
        const patch = JSON.parse(req.postData() || '{}')
        return route.fulfill(json({ key: u.searchParams.get('key'), data: { ...NOTES, ...patch } }))
      }
      return route.fulfill(json({ key: u.searchParams.get('key'), data: NOTES }))
    }
    // Like the real route, the reading names the period it was asked for.
    if (u.pathname.endsWith('/admin/season-review')) {
      const start = u.searchParams.get('start') || DATA.period.start
      return route.fulfill(json({ ...DATA, period: { ...DATA.period, start, key: `${start}:now` } }))
    }
    if (/\/admin\/social\/crests/.test(url)) return route.fulfill(json({ crests: [] }))
    if (/\/admin\/social\/templates|\/admin\/social\/media/.test(url)) return route.fulfill(json([]))
    if (/\/club-admin\/settings/.test(url)) return route.fulfill(json(settings))
    if (/\/club-admin\/players/.test(url)) return route.fulfill(json([]))
    if (/sponsors/.test(url)) return route.fulfill(json([]))
    return route.fulfill(json({}))
  })
  await page.goto(`${BASE}${path}`, { waitUntil: 'domcontentloaded' })
  return { ctx, page, errors, wire }
}

// A control the page may not have yet: a missing one is a FAIL, not a crash, so a
// run against older code reports everything it lacks.
const act = async (name, fn) => { try { await fn(); return true } catch (e) { ck(`${name} (control present)`, false, String(e.message || e).split('\n')[0]); return false } }
const val = (loc) => loc.inputValue({ timeout: 3000 }).catch(() => '(missing)')

const settle = (page, ms = 500) => page.waitForTimeout(ms)
const holderText = (page) => page.evaluate(() => {
  const h = [...document.querySelectorAll('div')].find((d) => d.style.left === '-9999px' && d.style.position === 'absolute')
  return h ? h.innerText : ''
})
// Each export page: its text, and whether every drawn box stays inside the page
// and clear of the footer (the lists must fit at any row count and size).
const exportPages = (page) => page.evaluate(() => {
  const h = [...document.querySelectorAll('div')].find((d) => d.style.left === '-9999px' && d.style.position === 'absolute')
  if (!h) return []
  return [...h.children].map((p) => {
    const pr = p.getBoundingClientRect()
    const foot = p.querySelector('[data-layer="Footer"]')
    const fr = foot ? foot.getBoundingClientRect() : null
    const body = [...p.querySelectorAll('[data-layer="Leader bars"],[data-layer="Performance cards"],[data-layer="Milestone rows"],[data-layer="Grade rows"],[data-layer="Number tiles"]')]
    const bodyBottom = body.length ? Math.max(...body.map(b => b.getBoundingClientRect().bottom)) - pr.top : null
    // Rows inside a list: their own boxes, not the container.
    const rows = body.flatMap(b => [...b.children]).map(r => r.getBoundingClientRect())
    const rowOut = rows.filter(r => r.bottom - pr.top > (fr ? fr.top - pr.top : pr.height) + 1 || r.right - pr.left > pr.width + 1).length
    const sideOut = [...p.querySelectorAll('*')].filter(el => { const r = el.getBoundingClientRect(); return r.width > 0 && (r.right - pr.left > pr.width + 2) && getComputedStyle(el).position !== 'absolute' }).length
    return { text: p.innerText, h: pr.height, footTop: fr ? fr.top - pr.top : null, bodyBottom, rows: rows.length, rowOut, sideOut }
  })
})

// ── The review page ─────────────────────────────────────────────────────────
{
  const { ctx, page, errors, wire } = await open('/admin/season-review')
  await page.getByTestId('section-batting').waitFor({ timeout: 25000 })
  await settle(page)
  const first = wire.find(w => w.path.endsWith('/admin/season-review') && w.method === 'GET')
  ck('page: asks for this season from 1 September', !!first && /start=2026-09-01/.test(first.search), JSON.stringify(first))
  ck('page: reads the saved words for the period', wire.some(w => w.path.endsWith('/notes') && /key=2026-09-01%3Anow/.test(w.search)))
  const bat = await page.getByTestId('section-batting').innerText()
  ck('page: the run makers are listed', bat.includes('Sam Smith') && bat.includes('Jo Jones'))
  ck('page: a row the club hid says so', /Alex Pemberton-Whitlock[\s\S]*HIDDEN/.test(bat), bat.slice(0, 400))
  ck('page: five rows are on the post by default, the sixth below the cut', (bat.match(/YES(?=Hide)/g) || []).length === 5 && bat.includes('BELOW THE CUT'), bat.replace(/\s+/g, ' ').slice(0, 900))

  await page.getByTestId('section-batting').getByRole('button', { name: 'Hide' }).first().click()
  await settle(page)
  const put = wire.filter(w => w.method === 'PUT').pop()
  ck('page: Hide saves the row key under hide.batting', !!put && JSON.parse(put.body).hide?.batting?.includes(pid(0)) && JSON.parse(put.body).hide?.batting?.includes(pid(2)), put && put.body)

  await page.getByTestId('headline-input').fill('Flying at the break')
  await page.getByTestId('headline-input').blur()
  await settle(page)
  const put2 = wire.filter(w => w.method === 'PUT').pop()
  ck('page: the headline saves on leaving the box', !!put2 && JSON.parse(put2.body).headline === 'Flying at the break', put2 && put2.body)

  await page.getByRole('button', { name: /^A Grade/ }).click()
  await settle(page)
  const g = wire.filter(w => w.method === 'GET' && w.path.endsWith('/admin/season-review')).pop()
  ck('page: a grade pick is on the wire', !!g && /g=a\+grade|g=a%20grade/.test(g.search), g && g.search)

  // Grades on the post: the club's own order by default, or best win rate first.
  const gradeRows = async () => (await page.getByTestId('section-grades').locator('tbody tr').allInnerTexts()).map(t => t.split('\t')[0].trim())
  ck('page: grades in the club\'s own order (B, A, C)', (await gradeRows()).join('|') === 'B Grade|A Grade|C Grade Saturday Turf Competition', (await gradeRows()).join('|'))
  await act('page: By win rate', () => page.getByTestId('section-grades').getByRole('button', { name: 'By win rate' }).click({ timeout: 3000 }))
  await page.waitForTimeout(900)
  const putSort = wire.filter(w => w.method === 'PUT').pop()
  ck('page: By win rate saves slides.grades.sort', !!putSort && JSON.parse(putSort.body).slides?.grades?.sort === 'win', putSort && putSort.body)
  ck('page: and the grades reorder, best win rate first (A, B, C)', (await gradeRows()).join('|') === 'A Grade|B Grade|C Grade Saturday Turf Competition', (await gradeRows()).join('|'))

  // Rows for one list only.
  await act('page: rows on Wicket Takers', () => page.getByRole('button', { name: 'More rows on Wicket Takers' }).click({ timeout: 3000 }))
  await page.waitForTimeout(900)
  const putRows = wire.filter(w => w.method === 'PUT').pop()
  ck('page: a slide\'s own rows save under slides.bowling.rows', !!putRows && JSON.parse(putRows.body).slides?.bowling?.rows === 6 && JSON.parse(putRows.body).slides?.grades?.sort === 'win', putRows && putRows.body)
  const bowl = await page.getByTestId('section-bowling').innerText()
  const bat2 = await page.getByTestId('section-batting').innerText()
  ck('page: Wicket Takers now has six on the post, Run Makers still five', (bowl.match(/YES(?=Hide)/g) || []).length === 6 && (bat2.match(/YES(?=Hide)/g) || []).length === 5,
    `${(bowl.match(/YES(?=Hide)/g) || []).length} / ${(bat2.match(/YES(?=Hide)/g) || []).length}`)

  // A heading of the club's own, where the default would read wrong.
  const starT = page.getByTestId('settings-star-t2')
  const starV = await val(starT)
  ck('page: the standout heading defaults to the season, not "the half"', starV === 'the season', starV)
  await act('page: standout heading box', () => starT.fill('the first half', { timeout: 3000 }))
  await page.waitForTimeout(900)
  const putT = wire.filter(w => w.method === 'PUT').pop()
  ck('page: a typed heading saves under slides.star.t2', !!putT && JSON.parse(putT.body).slides?.star?.t2 === 'the first half', putT && putT.body)

  await page.getByRole('button', { name: 'From a date' }).click()
  await page.getByTestId('period-start').fill('2026-10-01')
  await settle(page)
  const d = wire.filter(w => w.method === 'GET' && w.path.endsWith('/admin/season-review')).pop()
  ck('page: a picked start date is on the wire', !!d && /start=2026-10-01/.test(d.search), d && d.search)
  await page.waitForTimeout(600)
  const st = [await val(page.getByTestId('settings-star-t1')), await val(page.getByTestId('settings-star-t2'))]
  ck('page: from a picked date the standout heading reads "Standout player"', st.join(' ') === 'Standout player', st.join(' '))

  await page.getByRole('button', { name: 'More rows', exact: true }).click()
  await page.getByTestId('section-bowling').getByRole('button', { name: 'Make post' }).click()
  await page.waitForURL(/social-post/, { timeout: 10000 })
  const url = new URL(page.url())
  ck('page: Make post opens the slide with the period, grade and rows',
    url.searchParams.get('template') === 'SR5' && url.searchParams.get('srStart') === '2026-10-01' && url.searchParams.get('srGrades') === 'a grade' && url.searchParams.get('srRows') === '6', page.url())
  ck('page: no page errors', errors.length === 0, errors.join(' | '))
  await ctx.close()
}
{
  const { ctx, page, errors } = await open('/admin/season-review', { viewport: { width: 390, height: 844 } })
  await page.getByTestId('section-batting').waitFor({ timeout: 25000 })
  await settle(page)
  const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
  ck('page at 390px: no sideways scroll', over <= 0, `overflow ${over}px`)
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/page-390.png`, fullPage: true })
  ck('page at 390px: no page errors', errors.length === 0, errors.join(' | '))
  await ctx.close()
}

// ── The carousel post ───────────────────────────────────────────────────────
{
  const { ctx, page, errors, wire } = await open('/admin/social-post?template=SR1')
  await page.getByRole('button', { name: /SLIDES|DOWNLOAD PNG/ }).first().waitFor({ timeout: 25000 })
  await page.waitForTimeout(1500)
  ck('post: reads the season on the wire', wire.some(w => w.method === 'GET' && w.path.endsWith('/admin/season-review') && /start=2026-09-01/.test(w.search)))
  const btn = await page.getByRole('button', { name: /SLIDES/ }).first().innerText().catch(() => '')
  ck('post: a carousel of all eleven slides', /11 SLIDES/.test(btn), btn)
  let pages = await exportPages(page)
  ck('post: eleven export pages', pages.length === 11, String(pages.length))
  const all = pages.map(p => p.text).join('\n')
  ck('post: the cover carries the headline and the page count', all.includes('MID SEASON') && all.includes('TOP FOUR IN TWO GRADES') && /SWIPE\s+→\s+10 MORE/.test(all), all.slice(0, 300))
  ck('post: slides number themselves', all.includes('04 / 11') && all.includes('11 / 11'))
  const runPage = pages.find(p => p.text.includes('MAKERS')) || { text: '' }
  ck('post: Run Makers leads with Sam Smith', runPage.text.indexOf('SAM SMITH') >= 0 && runPage.text.indexOf('SAM SMITH') < runPage.text.indexOf('JO JONES'))
  ck('post: the row the club hid is not on the post', !runPage.text.includes('PEMBERTON'), runPage.text.slice(0, 300))
  ck('post: and the next player moves up into five rows', runPage.text.includes('ELI MOSS') && !runPage.text.includes('FINN HART'), runPage.text.slice(0, 400))
  ck('post: rows sit above the footer at square', pages.every(p => p.rowOut === 0), JSON.stringify(pages.map(p => p.rowOut)))
  const grades = pages.find(p => p.text.includes('RESULTS BY')) || { text: '' }
  ck('post: the long grade name is drawn', grades.text.includes('C GRADE'))
  const pulse = pages.find(p => p.text.includes('PULSE')) || { text: '' }
  ck('post: the pulse names its biggest month', /BIGGEST MONTH:\s*OCT/.test(pulse.text), pulse.text.slice(0, 200))
  const star = pages.find(p => p.text.includes('PLAYER OF')) || { text: '' }
  ck('post: the standout slide is titled for the period (season, not "the half")', star.text.includes('PLAYER OF THE SEASON') && !all.includes('THE HALF'), star.text.slice(0, 120))
  ck('post: the standout player is the impact leader with ring shares', star.text.includes('SMITH') && /8\s*%/.test(star.text), star.text.slice(0, 300))
  const gOrder = ['B GRADE', 'A GRADE', 'C GRADE'].map(n => grades.text.indexOf(n))
  ck('post: grades in the club\'s own order on the slide', gOrder.every(i => i >= 0) && gOrder[0] < gOrder[1] && gOrder[1] < gOrder[2], JSON.stringify(gOrder))
  // Outline type is drawn by the filter, never by a stroke (which draws the font's inner joins).
  const outline = await page.evaluate(() => {
    const h = [...document.querySelectorAll('div')].find((d) => d.style.left === '-9999px' && d.style.position === 'absolute')
    const els = [...h.querySelectorAll('*')]
    return { hollow: h.querySelectorAll('[data-hollow]').length, stroked: els.filter(e => parseFloat(getComputedStyle(e).webkitTextStrokeWidth) > 0).length,
      review: [...h.querySelectorAll('[data-hollow]')].map(e => e.innerText).join('|') }
  })
  ck('post: the cover\'s REVIEW is outline type through the filter', outline.hollow >= 1 && /REVIEW/.test(outline.review), JSON.stringify(outline))
  ck('post: no text stroke anywhere on the carousel', outline.stroked === 0, JSON.stringify(outline))

  // Rows per list: ten fits, and the list grows.
  for (let i = 0; i < 5; i++) await page.getByRole('button', { name: 'More rows', exact: true }).click().catch(() => {})
  await settle(page, 800)
  pages = await exportPages(page)
  const run10 = pages.find(p => p.text.includes('MAKERS')) || { text: '' }
  ck('post: ten rows on Run Makers after turning the count up', ['KAI TRAN', 'JACK QUINN'].every(n => run10.text.includes(n)) || run10.text.includes('JACK QUINN'), run10.text.slice(0, 500))
  ck('post: ten rows still sit above the footer', pages.every(p => p.rowOut === 0), JSON.stringify(pages.map(p => p.rowOut)))

  // Every size: rows fit and nothing runs off the side.
  for (const size of ['Portrait', 'Story', 'Square']) {
    await page.getByRole('button', { name: 'Design' }).first().click().catch(() => {})
    await page.getByRole('button', { name: new RegExp(`^${size}`) }).first().click()
    await settle(page, 900)
    pages = await exportPages(page)
    const H = { Square: 1080, Portrait: 1350, Story: 1920 }[size]
    ck(`post ${size}: pages are ${H} tall`, pages.length === 11 && pages.every(p => Math.round(p.h) === H), JSON.stringify(pages.map(p => p.h)))
    ck(`post ${size}: every list row sits above the footer`, pages.every(p => p.rowOut === 0), JSON.stringify(pages.map(p => p.rowOut)))
    ck(`post ${size}: nothing runs off the side`, pages.every(p => p.sideOut === 0), JSON.stringify(pages.map(p => p.sideOut)))
    if (SHOTS) {
      await page.evaluate(() => {
        const h = [...document.querySelectorAll('div')].find((d) => d.style.left === '-9999px' && d.style.position === 'absolute')
        if (h) { h.style.left = '0px'; h.style.zIndex = '99999'; h.dataset.shot = '1' }
      })
      const nodes = await page.locator('[data-shot="1"] > div').all()
      for (let i = 0; i < nodes.length; i++) await nodes[i].screenshot({ path: `${SHOTS}/${size.toLowerCase()}-${String(i + 1).padStart(2, '0')}.png` })
      await page.evaluate(() => { const h = document.querySelector('[data-shot="1"]'); if (h) { h.style.left = '-9999px'; h.style.zIndex = '-1'; delete h.dataset.shot } })
    }
  }

  // The carousel can be cut down and reordered.
  await page.getByRole('button', { name: 'Data' }).first().click().catch(() => {})
  await page.getByLabel('Include Safe Hands').uncheck()
  await settle(page)
  const btn2 = await page.getByRole('button', { name: /SLIDES/ }).first().innerText().catch(() => '')
  ck('post: taking a slide out of the carousel drops it', /10 SLIDES/.test(btn2) && !(await holderText(page)).includes('SAFE'), btn2)

  // Downloads: one PNG per slide.
  const files = []
  page.on('download', (dl) => files.push(dl.suggestedFilename()))
  await page.getByRole('button', { name: /SLIDES/ }).first().click()
  for (let t = 0; t < 120 && files.length < 10; t++) await page.waitForTimeout(500)
  ck('post: download gives one PNG per slide, in order', files.length === 10 && /slide1\.png$/.test(files[0]) && /slide10\.png$/.test(files[9]), files.join(','))

  await page.getByLabel('Carousel').uncheck()
  await settle(page)
  const single = await page.getByRole('button', { name: /DOWNLOAD PNG/ }).count()
  ck('post: carousel off is a single post', single === 1)
  ck('post: no page errors', errors.length === 0, errors.join(' | '))
  await ctx.close()
}

// Opened from the page's link: the slide, period, grades and rows carry over.
{
  const { ctx, page, errors, wire } = await open('/admin/social-post?template=SR5&srStart=2026-10-01&srGrades=a%20grade&srRows=7')
  await page.getByRole('button', { name: /SLIDES|DOWNLOAD PNG/ }).first().waitFor({ timeout: 25000 })
  await page.waitForTimeout(1200)
  const g = wire.find(w => w.method === 'GET' && w.path.endsWith('/admin/season-review'))
  ck('link: the editor asks for the linked period and grade', !!g && /start=2026-10-01/.test(g.search) && /g=a(\+|%20)grade/.test(g.search), g && g.search)
  const rows = await page.getByTestId('season-rows').innerText().catch(() => '')
  ck('link: rows per list carried', rows.trim() === '7', rows)
  const strip = (await page.locator('body').innerText()).match(/PAGE \d+ OF \d+ · CAROUSEL/)
  ck('link: the canvas opens on the Wicket Takers page of the carousel', !!strip && strip[0].startsWith('PAGE 5 OF 11'), strip && strip[0])
  ck('link: no page errors', errors.length === 0, errors.join(' | '))
  await ctx.close()
}

// One slide's own design and rows, in the editor.
{
  const { ctx, page, errors, wire } = await open('/admin/social-post?template=SR4')
  await page.getByRole('button', { name: /SLIDES|DOWNLOAD PNG/ }).first().waitFor({ timeout: 25000 })
  await page.waitForTimeout(1200)
  await page.getByRole('button', { name: 'Data' }).first().click().catch(() => {})
  const panel = page.getByTestId('slide-settings')
  ck('slide: the Data step shows this slide\'s settings (Run Makers)', (await page.getByTestId('season-controls').innerText()).includes('Run Makers'))
  await act('slide: Podium design', () => panel.getByRole('button', { name: 'Podium' }).click({ timeout: 3000 }))
  await act('slide: rows on Run Makers', () => page.getByRole('button', { name: 'More rows on Run Makers' }).click({ timeout: 3000 }))
  await page.waitForTimeout(1200)
  const pages = await exportPages(page)
  const run = pages.find(p => p.text.includes('MAKERS')) || { text: '' }
  const bowl = pages.find(p => p.text.includes('WICKET TAKERS')) || { text: '' }
  const podium = await page.evaluate(() => {
    const h = [...document.querySelectorAll('div')].find((d) => d.style.left === '-9999px' && d.style.position === 'absolute')
    return [...h.children].map(p => !!p.querySelector('[data-layer="Podium"]'))
  })
  ck('slide: Run Makers is drawn as a podium, the other slides are not', podium.filter(Boolean).length === 1, JSON.stringify(podium))
  ck('slide: six on Run Makers, five on Wicket Takers', run.text.includes('FINN HART') && !run.text.includes('GUS LEE') && bowl.text.includes('DALE RAY') && !bowl.text.includes('ELI MOSS'), run.text.slice(0, 300))
  ck('slide: the podium rows sit above the footer', pages.every(p => p.rowOut === 0 && p.sideOut === 0), JSON.stringify(pages.map(p => [p.rowOut, p.sideOut])))
  const put = wire.filter(w => w.method === 'PUT').pop()
  ck('slide: saved once, after the pause, with both changes', !!put && JSON.parse(put.body).slides?.batting?.look === 'podium' && JSON.parse(put.body).slides?.batting?.rows === 6 && wire.filter(w => w.method === 'PUT').length === 1, put && put.body)
  ck('slide: no page errors', errors.length === 0, errors.join(' | '))
  await ctx.close()
}

// The BetterSocials menu lists the page.
{
  const { ctx, page } = await open('/admin/bettersocials')
  await page.getByText('BetterPosts').first().waitFor({ timeout: 25000 })
  const link = page.locator('a[href="/admin/season-review"]')
  const listed = (await link.count()) === 1
  ck('menu: BetterSocials lists Mid Season Review', listed && (await link.innerText()).includes('Mid Season Review'))
  if (listed) {
    await link.click()
    await page.waitForURL(/season-review/, { timeout: 10000 })
    ck('menu: and it opens the page', /\/admin\/season-review$/.test(new URL(page.url()).pathname))
  } else ck('menu: and it opens the page', false, 'no link')
  await ctx.close()
}

// A workspace has no Mid Season Review; a club has it.
{
  const { ctx, page } = await open('/admin/social-post', { settings: WORKSPACE })
  await page.getByText('What are you posting?').waitFor({ timeout: 25000 })
  await page.waitForTimeout(800)
  ck('workspace: no Mid Season Review post type', (await page.getByText('Mid Season Review', { exact: true }).count()) === 0)
  await ctx.close()
  const c = await open('/admin/social-post')
  await c.page.getByText('What are you posting?').waitFor({ timeout: 25000 })
  await c.page.waitForTimeout(800)
  ck('club: the Mid Season Review post type is offered (guard)', (await c.page.getByText('Mid Season Review', { exact: true }).count()) > 0)
  await c.ctx.close()
}

await browser.close()
console.log(`\n${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
