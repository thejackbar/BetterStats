// The chips beside each team on the Fixtures and Results roundups, in the real
// BetterPosts editor in Chromium, with the API stubbed at the network layer.
//
// Asked for (December 2026, North Perth): the chips read as each team's recent
// form, but were the club's record against that week's opponent, across every
// grade, newest on the left. Now the club picks Recent form (the default), Head
// to head (that team's games against that opponent only) or Off; the choice is
// saved with the club's Style; the chips read oldest on the left; and a word in
// front of them (FORM or H2H) says which on the post itself.
//
//   npm run build && npx vite preview --port 5199 &
//   node verification/verify_round_chips_browser.mjs http://127.0.0.1:5199
//
// Control: on the previous commit the editor asks head-to-head/batch with an
// empty grade per row, there is no Recent form choice and no label, and the
// chips run newest first, so the checks below fail on exactly the complaint.
import { existsSync, mkdirSync } from 'node:fs'
import { chromium } from 'playwright'

const BASE = process.argv[2] || 'http://127.0.0.1:5199'
const EXE = process.env.PW_CHROMIUM || '/opt/pw-browsers/chromium'
const SHOTS = process.env.SHOTS || ''
let pass = 0, fail = 0
const ck = (name, cond, extra = '') => {
  if (cond) { pass++; console.log(`PASS ${name}`) } else { fail++; console.log(`FAIL ${name}${extra ? `  ${extra}` : ''}`) }
}
const textOf = async (loc) => { try { return (await loc.count()) ? await loc.first().innerText() : '' } catch { return '' } }
const press = async (loc) => { try { if (await loc.count()) { await loc.first().click(); return true } } catch { /* reported by the check */ } return false }

const CLUB = { id: 'org-1', name: 'Test Cricket Club', short_name: 'TCC', slug: 'tcc', logo_url: null, primary_color: '#0b1530', accent_color: '#ffc233', theme_config: null }
// Newest first, as the API answers. Read oldest-left on the post: L W W L W.
const FORM = { found: true, kind: 'form', opponent: null, grade: '1ST XI', meetings: 5, wins: 3, losses: 2, draws: 0, ties: 0, no_result: 0, form: ['W', 'L', 'W', 'W', 'L'], recent: [] }
const H2H = { found: true, opponent: 'Subiaco-Floreat', meetings: 3, wins: 1, losses: 2, draws: 0, ties: 0, no_result: 0, form: ['L', 'L', 'W'], recent: [] }
const MISS = { found: false, opponent: null, meetings: 0, wins: 0, losses: 0, draws: 0, ties: 0, no_result: 0, form: [], recent: [], reason: 'none' }

const browser = await chromium.launch(existsSync(EXE) ? { executablePath: EXE } : {})

async function open(template, { settings = CLUB, viewport = { width: 1600, height: 1000 } } = {}) {
  const ctx = await browser.newContext({ viewport, deviceScaleFactor: 1 })
  await ctx.addInitScript(() => { try { localStorage.clear() } catch { /* fresh */ } })
  const page = await ctx.newPage()
  const errors = [], form = [], h2h = [], writes = []
  page.on('pageerror', (e) => errors.push(String(e)))
  const json = (b) => ({ status: 200, contentType: 'application/json', body: JSON.stringify(b) })
  await page.route('**/api/**', (route) => {
    const req = route.request()
    const url = req.url()
    if (req.method() !== 'GET') writes.push({ url, method: req.method(), body: req.postData() })
    if (/\/admin\/social\/recent-form\/batch/.test(url)) {
      form.push({ url, method: req.method() })
      const gs = new URL(url).searchParams.getAll('g')
      return route.fulfill(json({ results: gs.map((g) => (/^1st xi$/i.test(g) ? FORM : { ...MISS, kind: 'form' })) }))
    }
    if (/\/admin\/social\/head-to-head\/batch/.test(url)) {
      h2h.push({ url, method: req.method() })
      const os = new URL(url).searchParams.getAll('o')
      return route.fulfill(json({ results: os.map((o) => (/subiaco/i.test(o) ? H2H : MISS)) }))
    }
    if (/\/auth\/me/.test(url)) return route.fulfill(json({ id: 'u1', role: 'club_admin', club_slug: 'tcc', entitlements: { modules: ['socials', 'select', 'stats'], status: 'active' } }))
    if (/\/club-admin\/settings/.test(url)) return route.fulfill(json(settings))
    if (/social\/media|templates|sponsors|players|ladders/.test(url)) return route.fulfill(json([]))
    return route.fulfill(json({}))
  })
  await page.goto(`${BASE}/admin/social-post?template=${template}`, { waitUntil: 'domcontentloaded' })
  await page.getByRole('button', { name: /DOWNLOAD PNG|SLIDES/ }).first().waitFor({ timeout: 25000 }).catch(() => {})
  await page.waitForTimeout(1300)
  return { ctx, page, errors, form, h2h, writes }
}

// Every chip strip on the post as drawn for export: its kind, its word, its chips in order.
const strips = (page) => page.evaluate(() => {
  const h = [...document.querySelectorAll('div')].find((d) => d.style.left === '-9999px')
  return [...(h ? h.querySelectorAll('[data-row-form]') : [])].map((el) => ({
    kind: el.getAttribute('data-row-form-kind'),
    label: el.querySelector('[data-row-form-label]')?.textContent || '',
    chips: [...el.children].filter((c) => !c.hasAttribute('data-row-form-label')).map((c) => c.textContent),
  }))
})

// ── 1. Fixtures: recent form by default ─────────────────────────────────────
{
  const { ctx, page, errors, form, h2h, writes } = await open('FX1')
  const first = form[0]
  const gs = first ? new URL(first.url).searchParams.getAll('g') : []
  ck('by default a roundup asks for each team\'s recent form, once, as a GET', form.length === 1 && first.method === 'GET', `${form.length} asks`)
  ck('…one grade per team, every row\'s grade sent', gs.length === 6 && gs.every((g) => g.length > 0), gs.join(', '))
  ck('…and never the whole-club head to head', h2h.length === 0, String(h2h.length))
  const s = await strips(page)
  ck('only the team with results carries chips', s.length === 1, JSON.stringify(s))
  ck('the post itself says they are FORM', s[0]?.kind === 'form' && s[0]?.label === 'FORM', JSON.stringify(s[0]))
  ck('chips read oldest on the left, latest on the right', JSON.stringify(s[0]?.chips) === JSON.stringify(['L', 'W', 'W', 'L', 'W']), JSON.stringify(s[0]?.chips))

  await press(page.getByRole('button', { name: 'Content', exact: true }))
  await page.waitForTimeout(250)
  ck('Content offers Recent form, Head to head and Off, with Recent form picked',
    await page.getByTestId('round-chips-form').isChecked().catch(() => false) && await page.getByTestId('round-chips-h2h').count() === 1 && await page.getByTestId('round-chips-off').count() === 1)
  ck('Content says what it found', /Found recent form for 1 of 6 teams/.test(await textOf(page.getByTestId('past-status'))), await textOf(page.getByTestId('past-status')))

  // Head to head: that team's games against that opponent, never the whole club's.
  await press(page.getByTestId('round-chips-h2h'))
  await page.waitForTimeout(1000)
  const hq = h2h[0]
  const hg = hq ? new URL(hq.url).searchParams.getAll('g') : []
  ck('Head to head asks per team: every opponent goes with its row\'s grade', h2h.length === 1 && hg.length === 6 && hg.every((g) => g.length > 0), hg.join(', '))
  const s2 = await strips(page)
  ck('Head to head chips carry H2H on the post', s2.length === 1 && s2[0].kind === 'h2h' && s2[0].label === 'H2H', JSON.stringify(s2))
  ck('Head to head reads oldest on the left too', JSON.stringify(s2[0]?.chips) === JSON.stringify(['W', 'L', 'L']), JSON.stringify(s2[0]?.chips))

  await press(page.getByTestId('round-chips-off'))
  await page.waitForTimeout(1600)
  ck('Off: no chips on any row', (await strips(page)).length === 0)
  const saved = writes.filter((w) => /club-admin\/settings/.test(w.url)).map((w) => { try { return JSON.parse(w.body || '{}').socials_style?.round_chips } catch { return undefined } })
  ck('the choice is saved with the club\'s Style, so every admin sees it', saved.includes('off'), JSON.stringify(saved))
  ck('no page errors on Fixtures', errors.length === 0, errors.slice(0, 2).join(' | '))
  await ctx.close()
}

// ── 2. A club that saved Head to head opens on it ───────────────────────────
{
  const { ctx, form, h2h, errors } = await open('FX1', { settings: { ...CLUB, socials_style: { round_chips: 'h2h' } } })
  ck('a club that chose Head to head gets it on load, from its saved Style', h2h.length >= 1 && new URL(h2h[h2h.length - 1].url).searchParams.getAll('g').every((g) => g.length > 0), `${form.length} form, ${h2h.length} h2h`)
  ck('no page errors loading a saved choice', errors.length === 0, errors.slice(0, 2).join(' | '))
  await ctx.close()
}

// ── 3. Results: the row's own result goes with the ask, on every roundup ────
{
  const { ctx, page, form, errors } = await open('RR7')
  const q = form[0] ? new URL(form[0].url).searchParams : null
  const gs = q ? q.getAll('g') : [], rs = q ? q.getAll('r') : []
  const i = gs.findIndex((g) => /^1st xi$/i.test(g))
  ck('Results: each row\'s own W or L is sent, to stand as its newest chip', i >= 0 && rs[i] === 'W' && rs.includes('L'), JSON.stringify(rs))
  const s = await strips(page)
  ck('RR7 (the layout in the email) shows FORM chips on the one row', s.length === 1 && s[0].label === 'FORM', JSON.stringify(s))
  if (SHOTS) {
    mkdirSync(SHOTS, { recursive: true })
    const h = page.locator('[data-testid="post-preview"], .post-preview').first()
    await (await h.count() ? h : page).screenshot({ path: `${SHOTS}/rr7-form.png` })
  }
  ck('no page errors on Results', errors.length === 0, errors.slice(0, 2).join(' | '))
  await ctx.close()
}

for (const id of ['FX2', 'FX3', 'FX4', 'FX5', 'FX6', 'DL4', 'RR1', 'RR2', 'RR3', 'RR4', 'RR5', 'RR6', 'RR8', 'DL5']) {
  const { ctx, page, errors } = await open(id)
  const s = await strips(page)
  ck(`${id}: FORM chips on the one team with results, oldest first`, s.length === 1 && s[0].label === 'FORM' && s[0].chips.join('') === 'LWWLW', JSON.stringify(s))
  if (errors.length) ck(`${id}: no page errors`, false, errors.slice(0, 2).join(' | '))
  await ctx.close()
}

// ── 4. 390px: the Content panel does not overflow ───────────────────────────
{
  const { ctx, page } = await open('FX1', { viewport: { width: 390, height: 844 } })
  await press(page.getByRole('button', { name: /full editor/i }))
  await page.waitForTimeout(300)
  await press(page.getByRole('button', { name: 'Content', exact: true }))
  await page.waitForTimeout(300)
  const over = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  ck('390px: no horizontal overflow with Content open', over <= 1, `overflow ${over}px`)
  await ctx.close()
}

await browser.close()
console.log(`\n${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
