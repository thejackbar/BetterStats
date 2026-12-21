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
//   * after the opt-out the segment STILL lists the three people, marked Unsubscribed, with how many will not be emailed;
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
let OPTED_OUT = false   // after 'Unsubscribe these': same three people, now unsubscribed
const sent = { optout: [] }
const SEG = { id: 'seg-1', name: 'Alpha committee', definition: { match: 'all', rules: [] }, member_count: 3 }
const SAMPLE = [
  { name: 'Ann Admin', email: 'ann@alpha.test', club: 'Alpha CC' },
  { name: 'Bob Secretary', email: 'bob@alpha.test', club: 'Alpha CC' },
  { name: null, email: 'carol@alpha.test', club: 'Alpha CC' },
]

const member = (c, i, out) => ({ id: `c${i}`, email: c.email, name: c.name, subscribed: !out, bounced: false, suppressed: false, tags: [], marketing_club_id: 'mc-1',
  unsubscribed_at: out ? '2026-12-14T03:00:00+00:00' : null, unsubscribe_reason: out ? 'The committee asked not to be emailed by BetterCricket' : null, unsubscribed_by: out ? 'Boss' : null,
  marketing_club: { id: 'mc-1', name: 'Alpha CC' } })
const membersNow = () => SAMPLE.map((c, i) => member(c, i, OPTED_OUT))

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
  if (/\/comms\/segments\/seg-1\/members$/.test(url)) return json(membersNow())
  if (/\/comms\/segments\/resolve$/.test(url)) return json({ count: 3, contacts: membersNow(), member_ids: membersNow().map(m => m.id), universe: 40, out_count: 37,
    reachable: OPTED_OUT ? 0 : 3, clubs: OPTED_OUT ? 0 : 1, clubs_matching: 1, other_route: 0, not_emailable: OPTED_OUT ? 3 : 0, unsubscribed: OPTED_OUT ? 3 : 0 })
  if (/\/comms\/segments\/options$/.test(url)) return json({})
  if (/\/comms\/contacts/.test(url) && method === 'GET') return json({ contacts: membersNow(), total: 3 })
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

  // ── After the opt-out the segment still lists the people, marked unsubscribed ──
  {
    INTERNAL = true; OPTED_OUT = true; PREVIEW_COUNT = 0; STALE = false; sent.optout = []
    const { ctx, page, errors } = await open(browser, '/admin/comms/segments')
    let t = await text(page)
    const tile = await page.locator('text=In this segment').first().locator('xpath=ancestor::*[self::button or self::div][1]').innerText().catch(() => '')
    check('the segment still counts the 3 contacts it matched before', /\b3\b/.test(tile) && !/^0\b/.test(tile.trim()), tile)
    check('it says 3 will not be emailed and that they are unsubscribed, and still shows the club',
      /3\s*will not be emailed\s*\(3 unsubscribed\)/.test(t.replace(/\n/g, ' ')) && /1\s*club/.test(t.replace(/\n/g, ' ')), t.replace(/\n/g, ' ').slice(0, 700))
    check('it reads "0 reachable by email" beside it', /0\s*reachable by email/.test(t.replace(/\n/g, ' ')))
    check('Email these counts only people who can be emailed, so it reads 0 and is disabled',
      /Email these 0 now/.test(t) && await page.locator('button:has-text("Email these")').first().isDisabled())
    check('Unsubscribe these is disabled: there is nobody left to unsubscribe', await page.locator('button:has-text("Unsubscribe these")').isDisabled())
    await page.locator('text=In this segment').first().click().catch(() => {})
    await page.waitForTimeout(700)
    t = await text(page)
    check('opening the list shows the three contacts, each marked Unsubscribed',
      /ann@alpha\.test/.test(t) && /bob@alpha\.test/.test(t) && /carol@alpha\.test/.test(t) && (t.match(/UNSUBSCRIBED/gi) || []).length >= 3, (t.match(/UNSUBSCRIBED/gi) || []).length)
    check('hovering the badge says why', (await page.locator('[title^="Unsubscribed on"]').first().getAttribute('title').catch(() => '')).includes('The committee asked not to be emailed by BetterCricket'))
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/segment-optedout.png` })
    check('no page errors in the opted-out view', errors.length === 0, errors.join(' | '))
    await ctx.close()
  }

  // ── A club's own Segments screen does not get it ─────────────────────────
  {
    INTERNAL = false; PREVIEW_COUNT = 3; OPTED_OUT = false
    const { ctx, page } = await open(browser, '/admin/comms/segments')
    check('a club\'s own Segments screen has no Unsubscribe button', (await btn(page).count()) === 0)
    await ctx.close()
  }

  // ── 390px ────────────────────────────────────────────────────────────────
  {
    INTERNAL = true; PREVIEW_COUNT = 3; STALE = false; OPTED_OUT = false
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
