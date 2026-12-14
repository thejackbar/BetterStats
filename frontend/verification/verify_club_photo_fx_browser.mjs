// Drives the real BetterPosts editor in Chromium with the API stubbed at the
// network layer, for the photo look on a built-in layout's own photos (Effects
// with nothing selected: Colour pop, Noir, Club duotone and the rest).
//
//   npx vite build && npx vite preview --port 5199 &
//   node frontend/verification/verify_club_photo_fx_browser.mjs [baseUrl]
//
// Before: the look lived only in this browser (localStorage bs_social_photo_fx,
// one key for every club), so one club's look landed on the next club's photos
// and never reached the club's other admins.
//
// What this proves: the club's stored look (socials_style.photo_fx) applies in a
// fresh browser and wins over this browser's copy; another club's browser copy
// does not apply; the untagged copy from before is adopted by the club that
// opens the editor, saved and tagged; picking and removing a look reach the
// server; and a visit with nothing changed saves nothing.
import { existsSync } from 'node:fs'
import { chromium } from 'playwright'

const BASE = process.argv[2] || 'http://127.0.0.1:5199'
const EXECUTABLE = process.env.PW_CHROMIUM || '/opt/pw-browsers/chromium'

let pass = 0, fail = 0
const ck = (name, cond, extra = '') => {
  if (cond) { pass++; console.log(`PASS ${name}`) }
  else { fail++; console.log(`FAIL ${name}${extra ? `  ${extra}` : ''}`) }
}

const NOIR = { tone: 'mono', splash: [], contrast: 32, brightness: -4, saturation: 0, grain: 8 }
const VIVID = { tone: 'none', splash: [], contrast: 18, saturation: 40, grain: 0 }
const settingsFor = (style) => ({
  id: 'org-A', name: 'Applecross Cricket Club', short_name: 'ACC', slug: 'applecross',
  logo_url: null, primary_color: '#0b1530', accent_color: '#c8102e', theme_config: null,
  ...(style ? { socials_style: style } : {}),
})

const browser = await chromium.launch(existsSync(EXECUTABLE) ? { executablePath: EXECUTABLE } : {})

async function openEditor({ local = {}, style = null } = {}) {
  const ctx = await browser.newContext({ viewport: { width: 1700, height: 1400 } })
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
    localStorage.setItem('bs_social_palette', 'club')
    for (const [k, v] of Object.entries(loc)) localStorage.setItem(k, v)
  }, local)
  await page.goto(`${BASE}/admin/social-post?template=C3`, { waitUntil: 'domcontentloaded' })
  await page.getByRole('button', { name: /DOWNLOAD PNG|SLIDES/ }).first().waitFor({ timeout: 30000 })
  await page.waitForTimeout(2200) // past the 1.2s debounced save
  return { ctx, page, errors, patches }
}

const openEffects = async (page) => {
  const b = page.locator('nav button[title="Effects"]')
  if (await b.count()) { await b.first().click(); await page.waitForTimeout(300) }
  return (await page.getByTestId('fx-layout-photos').count()) > 0
}
// The panel offers "Take the photo look off" only while a look is set.
const lookOn = async (page) => (await page.getByTestId('fx-layout-reset').count()) > 0
const lastStyle = (patches) => patches.map((p) => p.socials_style).filter(Boolean).pop()
// A presence-safe read: a build without the key reports "absent", not a crash.
const fxOf = (st) => (st && typeof st === 'object' && 'photo_fx' in st ? st.photo_fx : 'absent')
const stored = async (page) => page.evaluate(() => { try { return JSON.parse(localStorage.getItem('bs_social_photo_fx') || 'null') } catch { return null } })

// A. The untagged copy from before, on a club whose stored style predates looks.
{
  const { ctx, page, errors, patches } = await openEditor({ style: { palette: 'club' }, local: { bs_social_photo_fx: JSON.stringify(NOIR) } })
  ck('A Effects offers the layout photo look', await openEffects(page))
  ck('A the untagged browser look still applies on the club that opens it', await lookOn(page))
  const sent = lastStyle(patches)
  ck('A the adopted look is saved to the club', fxOf(sent)?.tone === 'mono' && fxOf(sent)?.contrast === 32, JSON.stringify(fxOf(sent)))
  const s = await stored(page)
  ck('A the browser copy is now tagged with this club', s && s.org === 'org-A' && s.fx?.tone === 'mono', JSON.stringify(s))
  ck('A no page errors', errors.length === 0, errors.slice(0, 2).join(' | '))
  await ctx.close()
}

// B. Another club's tagged copy does not apply and is not saved here.
{
  const { ctx, page, patches } = await openEditor({ style: { palette: 'club' }, local: { bs_social_photo_fx: JSON.stringify({ org: 'org-B', fx: NOIR }) } })
  await openEffects(page)
  ck('B another club\'s browser look does not apply to this club', !(await lookOn(page)))
  const sent = lastStyle(patches)
  ck('B nothing of theirs is saved to this club', !sent || fxOf(sent) === null || fxOf(sent) === 'absent', JSON.stringify(sent && fxOf(sent)))
  await ctx.close()
}

// C. The club's stored look applies in a fresh browser, with no save back.
{
  const { ctx, page, patches } = await openEditor({ style: { palette: 'club', photo_fx: NOIR } })
  await openEffects(page)
  ck('C the club\'s stored look applies in a fresh browser', await lookOn(page))
  ck('C loading it saves nothing back', patches.length === 0, String(patches.length))
  await ctx.close()
}

// D. The club's stored "no look" wins over this club's own older browser look.
{
  const { ctx, page } = await openEditor({ style: { palette: 'club', photo_fx: null }, local: { bs_social_photo_fx: JSON.stringify({ org: 'org-A', fx: VIVID }) } })
  await openEffects(page)
  ck('D the club\'s copy (no look) wins over this browser\'s look', !(await lookOn(page)))
  await ctx.close()
}

// E. Picking a look, then taking it off, both reach the server.
{
  const { ctx, page, patches } = await openEditor({ style: { palette: 'club' } })
  await openEffects(page)
  const noir = page.getByTestId('look-noir')
  if (await noir.count()) {
    await noir.first().click()
    await page.waitForTimeout(2000)
    ck('E picking Noir saves it to the club', fxOf(lastStyle(patches))?.tone === 'mono', JSON.stringify(fxOf(lastStyle(patches))))
    if (await lookOn(page)) {
      await page.getByTestId('fx-layout-reset').first().click()
      await page.waitForTimeout(2000)
      ck('E taking the look off saves "no look" to the club', fxOf(lastStyle(patches)) === null, JSON.stringify(fxOf(lastStyle(patches))))
    } else ck('E the take-off chip shows once a look is picked', false)
  } else ck('E the Noir look is offered', false)
  await ctx.close()
}

// F. A visit with nothing stored and nothing changed saves nothing.
{
  const { ctx, patches } = await openEditor()
  ck('F a visit with nothing changed sends no save', patches.length === 0, JSON.stringify(patches.map((p) => Object.keys(p.socials_style || {}))))
  await ctx.close()
}

await browser.close()
console.log(`\n${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
