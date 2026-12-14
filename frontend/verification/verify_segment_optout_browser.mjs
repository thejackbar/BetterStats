// "Unsubscribe these…" on the internal Segments screen: opt out the contacts in a segment today.
//
// Drives the real screen in Chromium with the API stubbed at the network layer and asserts the exact requests on
// the wire. Serve a production build first:
//   npx vite build && npx vite preview --port 4199 --strictPort
//   CHROMIUM_PATH=/opt/pw-browsers/chromium node verification/verify_segment_optout_browser.mjs
//
//   * the button is on the internal Segments screen only, and only for a saved segment with people in it;
//   * opening it asks the server for a PREVIEW (no apply) and shows the count, the clubs and who;
//   * nothing is applied until the person confirms, and the request carries the reason and the count they saw;
//   * an empty reason cannot be submitted; a stale count (409) shows the server's message and changes nothing;
//   * a segment nobody can be emailed from says so and offers nothing to do;
//   * a club's own Segments screen has no such button; nothing overflows at 390px.
import { chromium } from 'playwright'

const BASE = process.argv[2] || process.env.APP_URL || 'http://localhost:4199'
const PASS = [], FAIL = []
const check = (name, cond, detail = '') => {
  ;(cond ? PASS : FAIL).push(name)
  console.log(`${cond ? ' ok  ' : ' FAIL'} ${name}${cond ? '' : `  | ${detail}`}`)
}

let INTERNAL = true
let PREVIEW_COUNT = 3
let STALE = false
const sent = { optout: [] }
const SEG = { id: 'seg-1', name: 'Alpha committee', definition: { match: 'all', rules: [] }, member_count: 3 }
const SAMPLE = [
  { name: 'Ann Admin', email: 'ann@alpha.test', club: 'Alpha CC' },
  { name: 'Bob Secretary', email: 'bob@alpha.test', club: 'Alpha CC' },
  { name: null, email: 'carol@alpha.test', club: 'Alpha CC' },
]

const MEMBERS = SAMPLE.map((c, i) => ({ id: `c${i}`, email: c.email, name: c.name, subscribed: true, bounced: false, tags: [], marketing_club: { id: 'mc-1', name: 'Alpha CC' } }))

const routes = (page) => page.route('**/api/**', async (route) => {
  const req = route.request()
  const url = req.url()
  const method = req.method()
  const body = req.postData() || ''
  const json = (b, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(b) })
  if (url.includes('/auth/me')) {
    return json({
      id: 'boss', username: 'boss', display_name: 'Boss', role: INTERNAL ? 'super_admin' : 'club_admin', club_slug: 'bettercricket',
      can_switch_clubs: INTERNAL, is_marketing_org: INTERNAL,
      entitlements: { modules: ['fees', 'comms', 'merch', 'crm', 'admin'], status: 'active' },
    })
  }
  if (/\/comms\/segments\/seg-1\/opt-out-contacts$/.test(url)) {
    const b = JSON.parse(body)
    sent.optout.push(b)
    if (b.apply && STALE) return json({ detail: 'This segment now has 2 contacts to opt out, not 3. Nobody was changed. Preview it again.' }, 409)
    if (b.apply) return json({ applied: true, stale: false, contacts: b.expected_count, clubs: 1, directory_contacts_updated: b.expected_count })
    return json({ applied: false, contacts: PREVIEW_COUNT, clubs: PREVIEW_COUNT ? 1 : 0, no_club: 0, sample: PREVIEW_COUNT ? SAMPLE : [] })
  }
  if (/\/comms\/segments\/seg-1\/size$/.test(url)) return json({ count: 3 })
  if (/\/comms\/segments\/seg-1\/members$/.test(url)) return json(MEMBERS)
  if (/\/comms\/segments\/resolve$/.test(url)) return json({ count: 3, contacts: MEMBERS })
  if (/\/comms\/segments\/options$/.test(url)) return json({})
  if (/\/comms\/segments$/.test(url) && method === 'GET') return json([SEG])
  if (/\/comms\/context/.test(url)) return json({ current: { is_marketing: INTERNAL } })
  if (/\/comms\/settings/.test(url)) return json({ provider: { live: true } })
  if (/\/notifications\/(count|summary)/.test(url)) return json({ unseen_count: 0, items: [] })
  return json({})
})

const overflow = (page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
const text = (page) => page.evaluate(() => document.body.innerText)

async function open(browser, path, width = 1400) {
  const ctx = await browser.newContext({ viewport: { width, height: 1000 } })
  await ctx.addInitScript(() => {
    localStorage.setItem('token', 'stub')
    localStorage.setItem('bs_clubhouse_intro_mode_boss', JSON.stringify('never'))
  })
  const page = await ctx.newPage()
  const errors = []
  page.on('pageerror', e => errors.push(String(e)))
  await routes(page)
  await page.goto(BASE + path, { waitUntil: 'domcontentloaded' })
  await page.waitForTimeout(1500)
  await page.locator('text=Alpha committee').first().click().catch(() => {})   // open the saved segment
  await page.waitForTimeout(1200)
  return { ctx, page, errors }
}

const run = async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH || undefined })
  const btn = (page) => page.locator('button:has-text("Unsubscribe these")')

  // ── The internal screen ───────────────────────────────────────────────────
  {
    INTERNAL = true; PREVIEW_COUNT = 3; STALE = false; sent.optout = []
    const { ctx, page, errors } = await open(browser, '/admin/comms/segments')
    check('the internal Segments screen has the Unsubscribe button for a saved segment with people in it', (await btn(page).count()) === 1, (await text(page)).slice(0, 200))
    await btn(page).click().catch(() => {})
    await page.waitForTimeout(700)
    let t = await text(page)
    check('opening it asks for a preview first, with no apply', sent.optout.length === 1 && !sent.optout[0].apply && !!sent.optout[0].reason, JSON.stringify(sent.optout))
    check('the preview says how many contacts and clubs, and who', /3\s*contacts at\s*1\s*club/.test(t.replace(/\n/g, ' ')) && /ann@alpha\.test/.test(t) && /Alpha CC/.test(t), t.slice(0, 500))
    check('it says only today\'s people are covered and later contacts are emailed as usual', /Anyone added to these clubs later is a new contact and is emailed as\s+usual/.test(t.replace(/\n/g, ' ')), t.slice(0, 500))
    check('the confirm button says how many it will unsubscribe, and nothing was applied yet',
      (await page.locator('button:has-text("Unsubscribe 3 contacts")').count()) === 1 && !sent.optout.some(r => r.apply))
    await page.fill('textarea[aria-label="Reason for unsubscribing"]', ' ')
    check('an empty reason cannot be submitted', await page.locator('button:has-text("Unsubscribe 3 contacts")').isDisabled())
    await page.fill('textarea[aria-label="Reason for unsubscribing"]', 'Committee asked by phone on 14 Dec')
    await page.locator('button:has-text("Unsubscribe 3 contacts")').click()
    await page.waitForTimeout(700)
    const ap = sent.optout.find(r => r.apply) || {}
    check('confirming sends the reason and the count the person saw', ap.apply === true && ap.expected_count === 3 && ap.reason === 'Committee asked by phone on 14 Dec', JSON.stringify(ap))
    t = await text(page)
    check('it then says what was done', /Done\.\s*3\s*contacts are unsubscribed at 1 club/.test(t.replace(/\n/g, ' ')) && (await page.locator('[data-testid="optout-done"]').count()) === 1, t.slice(0, 400))
    await page.locator('div[role="dialog"] button:has-text("Close")').click().catch(() => {})

    // A stale count is refused with the server's own words, and the modal stays.
    STALE = true; sent.optout = []
    await btn(page).click().catch(() => {})
    await page.waitForTimeout(600)
    await page.locator('button:has-text("Unsubscribe 3 contacts")').click()
    await page.waitForTimeout(600)
    t = await text(page)
    check('a segment that changed in between is refused, says so, and stays open', /now has 2 contacts to opt out, not 3\. Nobody was changed/.test(t) && (await page.locator('[data-testid="optout-modal"]').count()) === 1, t.slice(0, 300))
    await page.keyboard.press('Escape')
    await page.waitForTimeout(300)

    // Nobody to do.
    STALE = false; PREVIEW_COUNT = 0
    await btn(page).click().catch(() => {})
    await page.waitForTimeout(600)
    t = await text(page)
    check('a segment nobody can be emailed from says there is nothing to do and offers no button to press',
      /Nobody in this segment can be emailed today/.test(t) && await page.locator('button:has-text("Unsubscribe 0 contacts")').isDisabled(), t.slice(0, 300))
    await page.keyboard.press('Escape')
    check('no page errors on the desktop run', errors.length === 0, errors.join(' | '))
    await ctx.close()
  }

  // ── A club's own Segments screen does not get it ─────────────────────────
  {
    INTERNAL = false; PREVIEW_COUNT = 3
    const { ctx, page } = await open(browser, '/admin/comms/segments')
    check('a club\'s own Segments screen has no Unsubscribe button', (await btn(page).count()) === 0)
    await ctx.close()
  }

  // ── 390px ────────────────────────────────────────────────────────────────
  {
    INTERNAL = true; PREVIEW_COUNT = 3; STALE = false
    const { ctx, page, errors } = await open(browser, '/admin/comms/segments', 390)
    await btn(page).click().catch(() => {})
    await page.waitForTimeout(700)
    check('the modal shows at 390px', (await page.locator('[data-testid="optout-modal"]').count()) === 1)
    check('the modal has no horizontal page overflow at 390px', (await overflow(page)) <= 1, String(await overflow(page)))
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/segment-optout-390.png` })
    check('no page errors at 390px', errors.length === 0, errors.join(' | '))
    await ctx.close()
  }

  await browser.close()
  console.log(`\n${PASS.length} passed, ${FAIL.length} failed`)
  if (FAIL.length) { console.log('FAILED:\n  ' + FAIL.join('\n  ')); process.exit(1) }
}

run().catch(e => { console.error(e); process.exit(2) })
