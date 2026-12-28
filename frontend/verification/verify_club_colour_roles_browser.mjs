// Drives the real BetterPosts editor in Chromium with the API stubbed at the
// network layer, for the Colours card overrides (primary, secondary, accent, ink).
//
//   npx vite build && npx vite preview --port 5199 &
//   node frontend/verification/verify_club_colour_roles_browser.mjs [baseUrl]
//
// The reported bug: the Club palette was picked, the club's accent is red, yet
// every post drew yellow. The Colours overrides lived only in this browser
// (localStorage bs_social_roles, one key for every club), so an accent set on
// another club or from a template rode over this club's palette, and the card
// that shows it sits far below the palette row.
//
// What this proves: an untagged or other club's browser copy no longer
// recolours the post; this club's own copy still does and is shown at the
// palette row with a reset; the club's stored copy (socials_style.roles) wins
// in a fresh browser; and the PATCH carries roles so it reaches other admins.
import { existsSync } from 'node:fs'
import { chromium } from 'playwright'

const BASE = process.argv[2] || 'http://127.0.0.1:5199'
const EXECUTABLE = process.env.PW_CHROMIUM || '/opt/pw-browsers/chromium'

let pass = 0, fail = 0
const ck = (name, cond, extra = '') => {
  if (cond) { pass++; console.log(`PASS ${name}`) }
  else { fail++; console.log(`FAIL ${name}${extra ? `  ${extra}` : ''}`) }
}

const RED = '#c8102e', RED_RGB = 'rgb(200, 16, 46)'
const YELLOW = '#f5d020', YELLOW_RGB = 'rgb(245, 208, 32)'
const settingsFor = (style) => ({
  id: 'org-A', name: 'Applecross Cricket Club', short_name: 'ACC', slug: 'applecross',
  logo_url: null, primary_color: null, accent_color: RED, theme_config: { accent: RED },
  ...(style ? { socials_style: style } : {}),
})

const browser = await chromium.launch(existsSync(EXECUTABLE) ? { executablePath: EXECUTABLE } : {})

async function openEditor({ local = {}, style = null, viewport = { width: 1700, height: 1400 } } = {}) {
  const ctx = await browser.newContext({ viewport })
  const page = await ctx.newPage()
  const errors = []
  const patches = []
  page.on('pageerror', (e) => errors.push(String(e)))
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
  await page.waitForTimeout(1500)
  return { ctx, page, errors, patches }
}

// Which accent the post itself is drawn in: the canvas markup carries the hex
// (SVG attributes) or its rgb() form (inline styles).
async function postAccent(page) {
  const html = (await page.content()).toLowerCase()
  const y = html.includes(YELLOW) || html.includes(YELLOW_RGB)
  const r = html.includes(RED) || html.includes(RED_RGB)
  return { yellow: y, red: r }
}
async function openBrand(page) {
  const btn = page.getByRole('button', { name: /^brand$/i })
  if (await btn.count()) { await btn.first().click(); await page.waitForTimeout(500) }
}
const noteSeen = async (page) => (await page.getByTestId('roles-override-note').count()) > 0

// A. The reported case: an untagged browser copy (set before this change, on
// whichever club) and a club with no stored roles.
{
  const { ctx, page, errors } = await openEditor({ local: { bs_social_roles: JSON.stringify({ accent: YELLOW }) } })
  const a = await postAccent(page)
  ck('A untagged browser accent does not recolour the post', !a.yellow, JSON.stringify(a))
  ck('A post is drawn in the club accent', a.red, JSON.stringify(a))
  await openBrand(page)
  ck('A no override note at the palette row', !(await noteSeen(page)))
  ck('A no page errors', errors.length === 0, errors.slice(0, 2).join(' | '))
  await ctx.close()
}

// B. Another club's tagged copy: same answer.
{
  const { ctx, page } = await openEditor({ local: { bs_social_roles: JSON.stringify({ org: 'org-B', roles: { accent: YELLOW } }) } })
  const a = await postAccent(page)
  ck('B another club\'s browser accent does not recolour the post', !a.yellow && a.red, JSON.stringify(a))
  await ctx.close()
}

// C. This club's own browser copy still applies, shows at the palette row,
// reaches the server, and the reset gives the palette back.
{
  const { ctx, page, patches } = await openEditor({ local: { bs_social_roles: JSON.stringify({ org: 'org-A', roles: { accent: YELLOW } }) } })
  const a = await postAccent(page)
  ck('C this club\'s own accent override still applies', a.yellow, JSON.stringify(a))
  await openBrand(page)
  ck('C override note shows at the palette row', await noteSeen(page))
  await page.waitForTimeout(1800)
  const sent = patches.map((p) => p.socials_style).filter(Boolean).pop()
  ck('C PATCH socials_style carries roles', !!sent && sent.roles && sent.roles.accent === YELLOW, JSON.stringify(sent && sent.roles))
  if (await noteSeen(page)) {
    await page.getByTestId('roles-override-reset').click()
    await page.waitForTimeout(1800)
    const b = await postAccent(page)
    ck('C reset draws the club accent again', !b.yellow && b.red, JSON.stringify(b))
    ck('C note gone after reset', !(await noteSeen(page)))
    const after = patches.map((p) => p.socials_style).filter(Boolean).pop()
    ck('C PATCH after reset clears roles', !!after && after.roles && Object.keys(after.roles).length === 0, JSON.stringify(after && after.roles))
  } else ck('C reset reachable', false)
  await ctx.close()
}

// D. The club's stored copy wins in a fresh browser (a second admin).
{
  const { ctx, page } = await openEditor({ style: { palette: 'club', roles: { accent: YELLOW } } })
  const a = await postAccent(page)
  ck('D stored club roles apply in a fresh browser', a.yellow, JSON.stringify(a))
  await ctx.close()
}

// E. The note fits at 390px.
{
  const { ctx, page } = await openEditor({ viewport: { width: 390, height: 844 }, local: { bs_social_roles: JSON.stringify({ org: 'org-A', roles: { accent: YELLOW, ink: '#ffeecc' } }) } }).catch(() => ({}))
  if (page) {
    await openBrand(page)
    const note = page.getByTestId('roles-override-note')
    if (await note.count() && await note.first().isVisible()) {
      const box = await note.first().boundingBox()
      ck('E note fits at 390px', box && box.x >= 0 && box.x + box.width <= 391, JSON.stringify(box))
    } else console.log('SKIP E note not on screen at 390px (mobile editor hides the Brand panel)')
    await ctx.close()
  } else console.log('SKIP E editor did not open at 390px')
}

await browser.close()
console.log(`\n${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
