// The "no mobile" list on the Player Dashboard settings screen, against the real page with the API stubbed at
// the network layer. The amber note offers "See who", which lists each active player without a usable mobile
// (phone_coverage.missing); a name opens /admin/players?edit=<id>, and the Players page opens that profile.
// Also: an older server that sends no `missing` key still shows the note, just without the button. 390px checked.
//
//   APP_URL=http://localhost:4173 SHOT_DIR=/tmp/mp node verification/verify_missing_phones_browser.mjs
import { chromium } from 'playwright'
import fs from 'node:fs'

const BASE = process.env.APP_URL || 'http://localhost:4173'
const SHOT = process.env.SHOT_DIR || ''
if (SHOT) fs.mkdirSync(SHOT, { recursive: true })
const PASS = [], FAIL = []
const check = (name, cond, detail = '') => {
  ;(cond ? PASS : FAIL).push(name)
  console.log(`${cond ? '  ok  ' : ' FAIL '} ${name}${!cond && detail ? '  -- ' + detail : ''}`)
}

const MISSING = [
  { id: 'p-1', name: 'Sam Archer' },
  { id: 'p-2', name: 'Tom Bright' },
  { id: 'p-3', name: 'Lee Cole' },
]
let sendMissing = true
const payload = () => ({
  enabled: true, has_select: false, availability_enabled: false, require_pin: true, show_on_site: true,
  dashboard_modules: [], token: 'tok', path: '/playerdash/tok',
  phone_coverage: sendMissing ? { with_phone: 20, total: 23, missing: MISSING } : { with_phone: 20, total: 23 },
})
const PLAYERS = MISSING.map((m) => ({ id: m.id, name: m.name, status: 'active', is_current: true, is_public: true }))
  .concat([{ id: 'p-9', name: 'Zed Young', status: 'active', is_current: true, is_public: true, phone: '0400 000 000' }])

const run = async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH || '/opt/pw-browsers/chromium' })
  const ctx = await browser.newContext({ viewport: { width: 1200, height: 1000 } })
  await ctx.addInitScript(() => {
    localStorage.setItem('token', 'stub')
    localStorage.setItem('bs_clubhouse_intro_mode_boss', JSON.stringify('never'))
    localStorage.setItem('bs_clubhouse_intro_mode_anon', JSON.stringify('never'))
  })
  const page = await ctx.newPage()
  page.setDefaultTimeout(10000)
  const errors = [], calls = []
  page.on('pageerror', (e) => errors.push(String(e)))
  page.on('console', (m) => { if (m.type() === 'error' && !/favicon|Failed to load resource/.test(m.text())) errors.push(m.text()) })
  await page.route('**/api/**', async (route) => {
    const url = route.request().url()
    const json = (b) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(b) })
    if (/\/auth\/me/.test(url)) return json({ id: 'boss', username: 'boss', display_name: 'Boss', role: 'club_admin', club_slug: 'test-cc', entitlements: { modules: [], status: 'active' } })
    const path = new URL(url).pathname.replace(/^\/api/, '')
    calls.push(path)
    if (path === '/player-dashboard/settings') return json(payload())
    if (path === '/club-admin/players') return json(PLAYERS)
    const one = path.match(/^\/players\/([^/]+)\/profile$/)
    if (one) return json({ ...PLAYERS.find((p) => p.id === one[1]), first_name: 'Tom', last_name: 'Bright', phone: '' })
    if (/teams|^\/nets\/|\/aliases$/.test(path)) return json([])
    return json({})
  })
  const shot = async (name) => { if (SHOT) await page.screenshot({ path: `${SHOT}/${name}.png`, fullPage: true }) }
  const overflow = () => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)

  await page.goto(`${BASE}/admin/player-dashboard`)
  const note = page.locator('[data-missing-phones]')
  await note.waitFor({ timeout: 20000 })
  check('note keeps its count sentence', /3 players can't sign in without a mobile number/.test(await note.innerText()), await note.innerText())
  const toggle = page.locator('[data-missing-phones-toggle]')
  check('"See who" button shows the count', (await toggle.innerText()).trim() === 'See who (3)', await toggle.innerText())
  check('list is closed until asked', (await page.locator('[data-missing-phones-list]').count()) === 0)
  await toggle.click()
  const links = page.locator('[data-missing-phones-list] a')
  check('list names every player without a mobile', JSON.stringify(await links.allInnerTexts()) === JSON.stringify(MISSING.map((m) => m.name)), JSON.stringify(await links.allInnerTexts()))
  check('each name links to its profile', (await links.nth(1).getAttribute('href')) === '/admin/players?edit=p-2', await links.nth(1).getAttribute('href'))
  check('button now says Hide the list', (await toggle.innerText()).trim() === 'Hide the list')
  await shot('dashboard-open')

  await page.setViewportSize({ width: 390, height: 900 })
  await page.waitForTimeout(200)
  check('no horizontal scroll at 390px', (await overflow()) <= 0, `overflow ${await overflow()}`)
  await shot('dashboard-390')
  await page.setViewportSize({ width: 1200, height: 1000 })

  await links.nth(1).click()
  await page.waitForURL(/\/admin\/players/)
  await page.waitForFunction(() => !location.search.includes('edit='), null, { timeout: 5000 }).catch(() => {})
  check('Players page drops ?edit once read', !page.url().includes('edit='), page.url())
  await page.waitForTimeout(1200)
  check('Players page opens that player\'s profile', calls.includes('/players/p-2/profile'), JSON.stringify(calls.filter((c) => /players/.test(c))))
  await shot('players-profile')

  // Control: the same page without a missing list (an older backend) shows the note with no button.
  sendMissing = false
  await page.goto(`${BASE}/admin/player-dashboard`)
  await note.waitFor({ timeout: 20000 })
  check('control: no list from the server, no button', (await page.locator('[data-missing-phones-toggle]').count()) === 0)
  check('control: the note itself still shows', /3 players can't sign in/.test(await note.innerText()))

  check('no page errors', errors.length === 0, errors.join(' | '))
  await browser.close()
  console.log(`\n${PASS.length} passed, ${FAIL.length} failed`)
  process.exit(FAIL.length ? 1 : 0)
}
run().catch((e) => { console.error(e); process.exit(1) })
