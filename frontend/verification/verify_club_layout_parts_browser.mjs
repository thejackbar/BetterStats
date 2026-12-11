// Drives the real BetterPosts editor in Chromium with the API stubbed at the
// network layer, for the layout parts (each layout's own colours, strengths and
// words, social/layoutParts.js).
//
//   npx vite build && npx vite preview --port 5199 &
//   node frontend/verification/verify_club_layout_parts_browser.mjs [baseUrl]
//
// Before: the parts lived only in this browser (localStorage bs_social_parts,
// one key for every club), so one club's picks drew on the next club's posts
// and never reached the club's other admins.
//
// What this proves: the club's stored copy (socials_style.parts) applies in a
// fresh browser and wins over this browser's copy; another club's browser copy
// is not drawn; the untagged copy from before is adopted by the club that opens
// the editor, saved to it and tagged; a change in the editor reaches the server;
// and opening the editor with nothing changed saves nothing.
import { existsSync } from 'node:fs'
import { chromium } from 'playwright'

const BASE = process.argv[2] || 'http://127.0.0.1:5199'
const EXECUTABLE = process.env.PW_CHROMIUM || '/opt/pw-browsers/chromium'

let pass = 0, fail = 0
const ck = (name, cond, extra = '') => {
  if (cond) { pass++; console.log(`PASS ${name}`) }
  else { fail++; console.log(`FAIL ${name}${extra ? `  ${extra}` : ''}`) }
}

// Two colours no palette or layout draws on its own.
const GREEN = '#12ab34', GREEN_RGB = 'rgb(18, 171, 52)'
const PINK = '#d4148c', PINK_RGB = 'rgb(212, 20, 140)'
const settingsFor = (style) => ({
  id: 'org-A', name: 'Applecross Cricket Club', short_name: 'ACC', slug: 'applecross',
  logo_url: null, primary_color: '#0b1530', accent_color: '#c8102e', theme_config: null,
  ...(style ? { socials_style: style } : {}),
})

const browser = await chromium.launch(existsSync(EXECUTABLE) ? { executablePath: EXECUTABLE } : {})

async function openEditor({ local = {}, style = null, viewport = { width: 1700, height: 1400 } } = {}) {
  const ctx = await browser.newContext({ viewport })
  const page = await ctx.newPage()
  const errors = []
  const patches = []
  page.on('pageerror', (e) => errors.push(String(e)))
  page.on('console', (m) => { if (m.type() === 'error' && /Uncaught render error/.test(m.text())) errors.push(m.text().slice(0, 200)) })
  const json = (body) => ({ status: 200, contentType: 'application/json', body: JSON.stringify(body) })
  await page.route(/fonts\.(googleapis|gstatic)\.com/, (route) => route.abort())
  await page.route('**/api/**', async (route) => {
    const req = route.request()
    const url = req.url()
    if (/\/auth\/me/.test(url)) return route.fulfill(json({
      id: 'u1', username: 'admin', role: 'club_admin', club_slug: 'applecross',
      entitlements: { modules: ['socials', 'select', 'stats', 'admin', 'iq'], status: 'active' },
    }))
    if (/\/club-admin\/settings/.test(url)) {
      if (req.method() === 'PATCH') { try { patches.push(JSON.parse(req.postData() || '{}')) } catch { /* reported below */ } return route.fulfill(json({})) }
      return route.fulfill(json(settingsFor(style)))
    }
    if (/\/admin\/social\/templates/.test(url)) return route.fulfill(json([]))
    if (/\/admin\/social\/media/.test(url)) return route.fulfill(json([]))
    if (/\/club-admin\/players/.test(url)) return route.fulfill(json([]))
    if (/sponsors/.test(url)) return route.fulfill(json([]))
    return route.fulfill(json({}))
  })
  await page.addInitScript((loc) => {
    if (sessionStorage.getItem('seeded')) return
    sessionStorage.setItem('seeded', '1')
    localStorage.setItem('bs_social_template', 'FX1')
    localStorage.setItem('bs_social_palette', 'club')
    for (const [k, v] of Object.entries(loc)) localStorage.setItem(k, v)
  }, local)
  await page.goto(`${BASE}/admin/social-post?type=fixtures&template=FX1`, { waitUntil: 'domcontentloaded' })
  await page.getByRole('button', { name: /DOWNLOAD PNG|SLIDES/ }).first().waitFor({ timeout: 30000 })
  await page.waitForTimeout(2200) // past the 1.2s debounced save
  return { ctx, page, errors, patches }
}

const drawn = async (page) => {
  const html = (await page.content()).toLowerCase()
  return { green: html.includes(GREEN) || html.includes(GREEN_RGB), pink: html.includes(PINK) || html.includes(PINK_RGB) }
}
const lastStyle = (patches) => patches.map((p) => p.socials_style).filter(Boolean).pop()
const stored = async (page) => page.evaluate(() => { try { return JSON.parse(localStorage.getItem('bs_social_parts') || 'null') } catch { return null } })
// A presence-safe read: a build without the key reports "absent", not a crash.
const partsOf = (st) => (st && typeof st === 'object' && 'parts' in st ? st.parts : 'absent')

// A. The untagged copy from before parts were saved, on a club whose stored
// style predates parts: the club adopts it, saves it, and the copy is tagged.
{
  const { ctx, page, errors, patches } = await openEditor({
    style: { palette: 'club' },
    local: { bs_social_parts: JSON.stringify({ FIXTURES: { headerBg: GREEN } }) },
  })
  const d = await drawn(page)
  ck('A the untagged browser copy still draws on the club that opens it', d.green, JSON.stringify(d))
  const sent = lastStyle(patches)
  ck('A the adopted picks are saved to the club', partsOf(sent)?.FIXTURES?.headerBg === GREEN, JSON.stringify(partsOf(sent)))
  const s = await stored(page)
  ck('A the browser copy is now tagged with this club', s && s.org === 'org-A' && s.parts?.FIXTURES?.headerBg === GREEN, JSON.stringify(s))
  ck('A no page errors', errors.length === 0, errors.slice(0, 2).join(' | '))
  await ctx.close()
}

// B. Another club's tagged copy is not drawn and not saved here.
{
  const { ctx, page, patches } = await openEditor({
    style: { palette: 'club' },
    local: { bs_social_parts: JSON.stringify({ org: 'org-B', parts: { FIXTURES: { headerBg: GREEN } } }) },
  })
  const d = await drawn(page)
  ck('B another club\'s browser picks do not draw on this club', !d.green, JSON.stringify(d))
  const sent = lastStyle(patches)
  ck('B nothing of theirs is saved to this club', !sent || !JSON.stringify(partsOf(sent)).includes(GREEN), JSON.stringify(sent && partsOf(sent)))
  await ctx.close()
}

// C. The club's stored copy applies in a fresh browser (a second admin).
{
  const { ctx, page, patches } = await openEditor({ style: { palette: 'club', parts: { FIXTURES: { headerBg: PINK } } } })
  const d = await drawn(page)
  ck('C the club\'s stored picks draw in a fresh browser', d.pink, JSON.stringify(d))
  ck('C loading them saves nothing back', patches.length === 0, String(patches.length))
  await ctx.close()
}

// D. The club's stored copy wins over this club's own older browser copy.
{
  const { ctx, page } = await openEditor({
    style: { palette: 'club', parts: { FIXTURES: { headerBg: PINK } } },
    local: { bs_social_parts: JSON.stringify({ org: 'org-A', parts: { FIXTURES: { headerBg: GREEN } } }) },
  })
  const d = await drawn(page)
  ck('D the club\'s copy wins over this browser\'s', d.pink && !d.green, JSON.stringify(d))
  await ctx.close()
}

// E. A change in the editor reaches the server.
{
  const { ctx, page, patches } = await openEditor({ style: { palette: 'club' } })
  for (const t of ['Design', 'Brand']) {
    if (await page.getByTestId('layout-elements-toggle').count()) break
    const b = page.getByRole('button', { name: t, exact: true })
    if (await b.count()) { await b.first().click(); await page.waitForTimeout(300) }
  }
  const toggle = page.getByTestId('layout-elements-toggle')
  if (await toggle.count()) {
    if (!(await page.getByTestId('part-title1').count())) { await toggle.first().click(); await page.waitForTimeout(300) }
    await page.getByTestId('part-title1').locator('input').fill('GAMEDAY')
    await page.waitForTimeout(2000)
    const sent = lastStyle(patches)
    ck('E a word typed into the layout reaches the club', partsOf(sent)?.FIXTURES?.title1 === 'GAMEDAY', JSON.stringify(partsOf(sent)))
  } else ck('E the layout elements panel is reachable', false)
  await ctx.close()
}

// F. Opening the editor on a club with nothing stored, changing nothing, saves nothing.
{
  const { ctx, patches } = await openEditor()
  ck('F a visit with nothing changed sends no save', patches.length === 0, JSON.stringify(patches.map((p) => Object.keys(p.socials_style || {}))))
  await ctx.close()
}

await browser.close()
console.log(`\n${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
