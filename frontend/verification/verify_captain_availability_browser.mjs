// Drives the REAL player page (/avail/:token) in Chromium with the API stubbed at the network
// layer: the captain's after-the-game sheet ("Next week, from the team").
//   * a player who did not captain gets no card at all
//   * the captain gets the card: the squad, the date, every player, Available / Maybe / Unavailable
//   * a tap POSTs exactly {tz, date, player_id, status} to /me/captain/availability, and the row
//     shows the new answer and "Marked by the captain" straight away; the tally moves
//   * tapping the answer that is already there POSTs NO_RESPONSE (a mis-tap can be taken back)
//   * the second date is its own tab, and a tap there POSTs that date
//   * a refused write shows the server's sentence and puts the old answer back
//   * with Maybe switched off the club's three buttons are two
//   * the captain call failing leaves the page loaded with no card
//   * 390px: no sideways overflow, tap targets at least 44px tall
//
//   npx vite preview --outDir /tmp/dist --port 5199 &    node verify_captain_availability_browser.mjs
import { chromium } from 'playwright'

const BASE = process.env.APP_URL || 'http://localhost:5199'
const SHOTS = process.env.SHOTS_DIR || '.'
let PASS = 0, FAIL = 0
const check = (label, cond, detail = '') => {
  if (cond) { PASS++; console.log(`  ok   ${label}`) } else { FAIL++; console.log(`  FAIL ${label}  ${detail}`) }
}
const safe = async (label, fn) => { try { await fn() } catch (e) { check(`${label}: step could not run`, false, String(e.message).split('\n')[0]) } }
const iso = (n) => { const d = new Date(); d.setDate(d.getDate() + n); return d.toISOString().slice(0, 10) }

const D1 = iso(6), D2 = iso(13)
const state = { captain: null, posts: [], refuse: null, fail: false }
const sheet = (over = {}) => ({
  squad: { id: 't1', name: '1st XI' }, played_on: iso(-1), allow_maybe: true,
  dates: [{ date: D1, label: 'Sat 5 Dec', opponent: 'Rivals CC' }, { date: D2, label: 'Sat 12 Dec', opponent: 'Others CC' }],
  players: [
    { player_id: 'p-carl', name: 'Carl Cover', answers: {} },
    { player_id: 'p-ann', name: 'Ann Anchor', answers: { [D1]: { status: 'UNAVAILABLE', source: 'self' } } },
    { player_id: 'p-sam', name: 'Sam Sledge', answers: {} },
  ],
  ...over,
})
const player = () => ({ id: 'p-sam', display_name: 'Sam Sledge', photo_url: null, shirt_number: '7', profile_path: '/players/p-sam' })
const me = () => ({ club: { name: 'Captain CC' }, player: player(), has_squad: true, squads: ['1sts'], allow_maybe: true, week_names: {}, dates: [], availability: {} })
const profile = () => ({
  club: {}, player: player(), can_update_details: false, squads: ['1sts'], squads_visible: true,
  modules: ['squad', 'selected', 'training'], selected: [],
  training: { upcoming: [], attended_8_weeks: 0, last_attended: null }, nets: [],
  season: null, fees: null, votes: [], votes_cast: [], fines: [], fantasy: null, cards: null,
})

const run = async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH || undefined, args: ['--no-sandbox'] })
  const errors = []
  const json = (r, body, status = 200) => r.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })
  const ctx = await browser.newContext({ viewport: { width: 1000, height: 900 }, deviceScaleFactor: 1 })
  await ctx.addInitScript(() => { try { localStorage.setItem('bs.playerpage.open', JSON.stringify({ availability: true, selection: true })) } catch (e) { /* no storage */ } })
  const page = await ctx.newPage()
  page.setDefaultTimeout(6000)
  page.on('pageerror', (e) => errors.push(e.message))
  await page.route('**/api/**', (r) => json(r, {}))
  await page.route(/\/api\/public\/availability\/tok\/me\/profile(\?.*)?$/, (r) => json(r, profile()))
  await page.route(/\/api\/public\/availability\/tok\/me\/nets$/, (r) => json(r, { sessions: [] }))
  await page.route(/\/api\/public\/availability\/tok\/me\/captain(\?.*)?$/, (r) => {
    if (state.fail) return json(r, { detail: 'boom' }, 500)
    return json(r, { captain: state.captain })
  })
  await page.route(/\/api\/public\/availability\/tok\/me\/captain\/availability$/, (r) => {
    const body = JSON.parse(r.request().postData() || '{}')
    state.posts.push(body)
    if (state.refuse) return json(r, { detail: state.refuse }, 403)
    return json(r, { status: 'ok', answer: { status: body.status, source: 'captain' } })
  })
  await page.route(/\/api\/public\/availability\/tok\/me(\?.*)?$/, (r) => json(r, me()))
  await page.route(/\/api\/public\/availability\/tok$/, (r) => json(r, { club: me().club, require_pin: true, players: [{ id: 'p-sam', display_name: 'Sam Sledge', has_phone: true }] }))

  const load = async () => {
    await page.goto(`${BASE}/avail/tok`)
    await page.locator('[data-hero]').waitFor({ timeout: 20000 })
    await page.locator('[data-groups]').waitFor()
  }
  const card = () => page.locator('[data-captains-night]')
  const row = (name) => page.locator(`[data-captain-player="${name}"]`)
  const tap = (name, status) => row(name).locator(`[data-captain-answer="${status}"]`).click()

  await safe('Not the captain', async () => {
    console.log('\n── Not the captain ──')
    state.captain = null
    await load()
    await page.waitForTimeout(400)
    check('no card at all', (await card().count()) === 0)
    check('the heading is not on the page', !(await page.locator('body').innerText()).includes('Next week, from the team'))
  })

  await safe('The captain', async () => {
    console.log('\n── The captain ──')
    state.captain = sheet()
    state.posts = []
    await load()
    await card().waitFor()
    const text = await card().innerText()
    check('it says which squad and which date', text.includes('You captained 1st XI') && text.includes('Sat 5 Dec'), text.slice(0, 160))
    check('every player in the squad is listed', (await page.locator('[data-captain-player]').count()) === 3)
    check('two dates, two tabs', (await page.locator('[data-captain-date]').count()) === 2)
    check('Available, Maybe and Unavailable for each player', (await row('Carl Cover').locator('[data-captain-answer]').count()) === 3)
    check('a player\'s own answer says whose it is', (await row('Ann Anchor').locator('[data-captain-who]').innerText()) === 'Their own answer')
    check('an unanswered player says so', (await row('Carl Cover').locator('[data-captain-who]').innerText()) === 'No answer yet')
    const tallyText = async () => (await page.locator('[data-captain-tally]').innerText()).toLowerCase()   // CSS uppercase (rule 20)
    check('the tally counts them', (await tallyText()).includes('0 in') && (await tallyText()).includes('1 out') && (await tallyText()).includes('2 to go'), await tallyText())
    await page.screenshot({ path: `${SHOTS}/captain-desktop.png`, fullPage: true })

    await tap('Carl Cover', 'AVAILABLE')
    await page.waitForFunction(() => document.querySelector('[data-captain-player="Carl Cover"] [data-captain-who]')?.textContent === 'Marked by the captain')
    check('the tap POSTs exactly the date, the player and the answer', state.posts.length === 1
      && state.posts[0].date === D1 && state.posts[0].player_id === 'p-carl' && state.posts[0].status === 'AVAILABLE'
      && Object.keys(state.posts[0]).sort().join() === 'date,player_id,status,tz', JSON.stringify(state.posts[0]))
    check('the button is pressed', (await row('Carl Cover').locator('[data-captain-answer="AVAILABLE"]').getAttribute('aria-pressed')) === 'true')
    check('the tally moved', (await tallyText()).includes('1 in'), await tallyText())

    await tap('Carl Cover', 'AVAILABLE')
    await page.waitForFunction(() => document.querySelector('[data-captain-player="Carl Cover"] [data-captain-who]')?.textContent === 'No answer yet')
    check('tapping the answer again takes it back (NO_RESPONSE)', state.posts.length === 2 && state.posts[1].status === 'NO_RESPONSE', JSON.stringify(state.posts[1]))

    await tap('Ann Anchor', 'MAYBE')
    await page.waitForFunction(() => document.querySelector('[data-captain-player="Ann Anchor"] [data-captain-who]')?.textContent === 'Marked by the captain')
    check('a player\'s own answer can be changed by the captain', state.posts[2].player_id === 'p-ann' && state.posts[2].status === 'MAYBE')

    await page.locator(`[data-captain-date="${D2}"]`).click()
    check('the second date has its own heading', (await card().innerText()).includes('Sat 12 Dec'))
    check('...and starts with nothing answered', (await row('Ann Anchor').locator('[data-captain-who]').innerText()) === 'No answer yet')
    await tap('Sam Sledge', 'UNAVAILABLE')
    await page.waitForFunction(() => document.querySelector('[data-captain-player="Sam Sledge"] [data-captain-who]')?.textContent === 'Marked by the captain')
    check('a tap on the second date POSTs that date', state.posts[3].date === D2 && state.posts[3].player_id === 'p-sam' && state.posts[3].status === 'UNAVAILABLE', JSON.stringify(state.posts[3]))
  })

  await safe('Refused', async () => {
    console.log('\n── The server says no ──')
    state.captain = sheet()
    state.refuse = 'Only the captain of the side that has just played can mark the team.'
    state.posts = []
    await load()
    await card().waitFor()
    await tap('Carl Cover', 'AVAILABLE')
    await page.locator('[data-captain-error]').waitFor()
    check('the server\'s sentence is shown', (await page.locator('[data-captain-error]').innerText()).includes('Only the captain'))
    check('the old answer is back', (await row('Carl Cover').locator('[data-captain-who]').innerText()) === 'No answer yet'
      && (await row('Carl Cover').locator('[data-captain-answer="AVAILABLE"]').getAttribute('aria-pressed')) === 'false')
    state.refuse = null
  })

  await safe('Maybe off', async () => {
    console.log('\n── Maybe switched off ──')
    state.captain = sheet({ allow_maybe: false })
    await load()
    await card().waitFor()
    check('two buttons, no Maybe', (await row('Carl Cover').locator('[data-captain-answer]').count()) === 2
      && (await row('Carl Cover').locator('[data-captain-answer="MAYBE"]').count()) === 0)
  })

  await safe('No game after it', async () => {
    console.log('\n── No next game ──')
    state.captain = sheet({ dates: [] })
    await load()
    await card().waitFor()
    check('it says there is nothing to mark and offers no buttons', (await card().innerText()).includes('nothing to mark') && (await page.locator('[data-captain-answer]').count()) === 0)
  })

  await safe('The call fails', async () => {
    console.log('\n── The captain call fails ──')
    state.fail = true
    await load()
    await page.waitForTimeout(400)
    check('the page still loads, with no card', (await card().count()) === 0 && (await page.locator('[data-hero]').count()) === 1)
    state.fail = false
  })

  await safe('390px', async () => {
    console.log('\n── 390px ──')
    state.captain = sheet({ players: Array.from({ length: 14 }, (_, i) => ({ player_id: `p${i}`, name: i === 0 ? 'Alexander Montgomery-Featherstonehaugh Jr' : `Player Number ${i}`, answers: {} })) })
    await page.setViewportSize({ width: 390, height: 844 })
    await load()
    await card().waitFor()
    const m = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth }))
    check('no sideways overflow', m.sw <= m.cw, JSON.stringify(m))
    const box = await page.locator('[data-captain-answer]').first().boundingBox()
    check('the answer buttons are tap sized (44px)', box && box.height >= 44, JSON.stringify(box))
    const inside = await page.evaluate(() => {
      const c = document.querySelector('[data-captains-night]').getBoundingClientRect()
      return [...document.querySelectorAll('[data-captain-answer]')].every((b) => { const r = b.getBoundingClientRect(); return r.left >= c.left - 1 && r.right <= c.right + 1 })
    })
    check('every button sits inside the card', inside)
    await card().scrollIntoViewIfNeeded()
    await page.screenshot({ path: `${SHOTS}/captain-390.png`, fullPage: true })
  })

  check('no page errors', errors.length === 0, errors.join(' | ').slice(0, 300))
  await browser.close()
  console.log(`\n${PASS} passed, ${FAIL} failed`)
  process.exit(FAIL ? 1 : 0)
}

run().catch((e) => { console.error(e); process.exit(1) })
