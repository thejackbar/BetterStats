// Drives the REAL Captains and Venues screens (v9.170.11) in Chromium with the API stubbed at the
// network layer, checking the "Paste a match link" box.
//
//   npx vite build && npx vite preview --port 5199 &
//   node frontend/verification/verify_match_link_finder_browser.mjs [baseUrl]
//
// Asks: the box sends the pasted link and the screen's purpose; a found game shows its own captain
// (or ground) cell, and saving sends that game and then looks it up again so the row updates; a card
// that names a captain or ground shows it with Change, which saves the club's pick over it (v9.170.12); a PlayHQ link lists games
// and picking one looks up its id; a refusal shows its message; no overflow at 390px.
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

const ANNA = { id: 'p-anna', name: 'Anna Allrounder' }
const BEN = { id: 'p-ben', name: 'Ben Batter' }
const GID = '11111111-2222-3333-4444-555555555555'
const CAPPED = '99999999-2222-3333-4444-555555555555'
const base = { played_at: '2019-11-02', home_team: 'Applecross 1st XI', away_team: 'Rivals 1st XI', grade: '1st Grade', season: '2019/20' }
let typedCaptain = null
let typedGround = null
let cappedCaptain = null
let cappedGround = null
const lookups = []
const wire = { set: [], fill: [] }

function lookup(link, purpose) {
  if (link.includes('playhq.com')) {
    return { kind: 'choose', message: 'That\'s a PlayHQ link, which uses a different match id to play.cricket.com.au. Pick the game from your club\'s games in that grade and season.',
      matches: [{ game_id: GID, ...base, venue: null }, { game_id: CAPPED, ...base, played_at: '2019-11-09', venue: 'Main Oval' }] }
  }
  if (link.includes('junk')) return { kind: 'unknown', message: 'That doesn\'t look like a match link.' }
  if (link.includes(CAPPED)) {
    return purpose === 'captain'
      ? { kind: 'game', game: { game_id: CAPPED, ...base, source: 'api', fill_id: cappedCaptain ? 2 : null, captain: cappedCaptain, suggested: null, players: [ANNA, BEN], card_captain: 'Anna Allrounder' } }
      : { kind: 'game', game: { game_id: CAPPED, ...base, fill_id: cappedGround ? 2 : null, venue: cappedGround, card_venue: 'Main Oval' } }
  }
  if (link.includes(GID)) {
    return purpose === 'captain'
      ? { kind: 'game', game: { game_id: GID, ...base, source: 'api', fill_id: typedCaptain ? 1 : null, captain: typedCaptain,
          suggested: { ...BEN, from: 'team_sheet' }, players: [ANNA, BEN], card_captain: null } }
      : { kind: 'game', game: { game_id: GID, ...base, fill_id: typedGround ? 1 : null, venue: typedGround, card_venue: null } }
  }
  return { kind: 'unknown', message: 'We don\'t hold that match yet.' }
}

const browser = await chromium.launch(existsSync(EXECUTABLE) ? { executablePath: EXECUTABLE } : {})
const page = await browser.newPage({ viewport: { width: 1280, height: 900 }, deviceScaleFactor: SHOT ? 2 : 1 })
const errors = []
page.on('pageerror', e => errors.push(String(e)))
const json = (r, body) => r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) })
await page.route('**/api/**', r => json(r, {}))
await page.route('**/api/auth/me', r => json(r, { id: 'u1', username: 'admin', role: 'club_admin', club_slug: 'our-club', organisation_id: 'o1', capabilities: ['*'], entitlements: { modules: [], status: 'active' } }))
await page.route('**/api/admin/captains/games**', r => json(r, { games: [], missing: 0, typed: 0, no_players: 0 }))
await page.route('**/api/admin/venues', r => json(r, [{ spelling: 'Back Oval', name: 'Back Oval', games: 3 }]))
await page.route('**/api/admin/venue-merges', r => json(r, []))
await page.route('**/api/admin/venues/games**', r => json(r, { games: [], no_venue_on_card: 4, typed: 0 }))
await page.route('**/api/admin/match-lookup**', r => {
  const u = new URL(r.request().url())
  const q = { link: u.searchParams.get('link'), purpose: u.searchParams.get('purpose') }
  lookups.push(q)
  return json(r, lookup(q.link, q.purpose))
})
await page.route('**/api/admin/captains/set', r => {
  const b = JSON.parse(r.request().postData() || '{}'); wire.set.push(b)
  const who = [ANNA, BEN].find(x => x.id === b.player_id)
  if (b.game_id === CAPPED) cappedCaptain = who; else typedCaptain = who
  return json(r, { status: 'saved', game_id: b.game_id, captain: who, source: 'api' })
})
await page.route('**/api/admin/venues/fill', r => {
  const b = JSON.parse(r.request().postData() || '{}'); wire.fill.push(b)
  if (b.game_ids[0] === CAPPED) cappedGround = b.venue; else typedGround = b.venue
  return json(r, { saved: 1, skipped_card_has_venue: [] })
})

const finder = () => page.getByTestId('match-finder')
async function find(link) {
  await page.getByTestId('match-link').fill(link)
  const n = lookups.length
  await page.getByTestId('match-find').click()
  for (let i = 0; i < 50 && lookups.length === n; i++) await page.waitForTimeout(100)
  await page.waitForTimeout(250)
}

// ── Captains ──
await page.goto(`${BASE}/admin/captains`)
await page.getByTestId('match-link').waitFor({ timeout: 15000 }).catch(() => {})
ck('Captains has the paste box', await page.getByTestId('match-link').count() === 1)
const pc = `https://play.cricket.com.au/match/${GID}/applecross-v-rivals`
await find(pc)
const last = lookups.at(-1) || {}
ck('Find sends the pasted link and purpose=captain', last.link === pc && last.purpose === 'captain', JSON.stringify(last))
ck('the found game is named', /Applecross 1st XI v Rivals 1st XI/.test(await page.getByTestId('found-title').innerText().catch(() => '')))
ck('the found game offers the team sheet captain', await page.getByTestId('captain-use-sheet').count() === 1)
if (SHOT) await page.screenshot({ path: `${SHOT}/finder_captain.png` })
const before = lookups.length
await page.getByTestId('captain-use-sheet').click().catch(() => {})
await page.waitForTimeout(600)
ck('saving sends that game and player', JSON.stringify(wire.set.at(-1)) === JSON.stringify({ game_id: GID, player_id: BEN.id }), JSON.stringify(wire.set))
ck('then looks the game up again by its id', lookups.length > before && lookups.at(-1).link === GID, JSON.stringify(lookups.at(-1)))
ck('and the found row shows the typed captain', /Ben Batter/.test(await page.getByTestId('found-captain').innerText().catch(() => '')) && await page.getByTestId('captain-clear').count() === 1)

await find(`https://play.cricket.com.au/match/${CAPPED}`)
const found = page.getByTestId('match-found')
ck('a card that names a captain shows them, marked as the scorecard\'s',
  (await found.getByTestId('captain-card-name').innerText().catch(() => '')) === 'Anna Allrounder'
  && /On the scorecard/i.test(await found.innerText().catch(() => '')))
await found.getByTestId('captain-change-card').click().catch(() => {})
await found.getByTestId('captain-pick').selectOption(BEN.id).catch(() => {})
await found.getByTestId('captain-save').click().catch(() => {})
await page.waitForTimeout(600)
ck('Change on a scorecard captain sends the new pick for that game', JSON.stringify(wire.set.at(-1)) === JSON.stringify({ game_id: CAPPED, player_id: BEN.id }), JSON.stringify(wire.set.at(-1)))
ck('then the found row shows the pick and what it replaces',
  /Ben Batter/.test(await page.getByTestId('found-captain').innerText().catch(() => ''))
  && /replaces Anna Allrounder/.test(await page.getByTestId('found-replaces').innerText().catch(() => '')))
ck('no "scorecard always wins" wording anywhere', !/always wins/i.test(await page.locator('body').innerText()))

await find('https://www.playhq.com/cricket-australia/org/x/summer-2019-20/1st-grade/game-centre/abecedd5')
ck('a PlayHQ link lists games to pick', await page.getByTestId('match-choice').count() === 2)
ck('...and says why', /PlayHQ link/.test(await page.getByTestId('match-choices').innerText().catch(() => '')))
const n2 = lookups.length
await page.getByTestId('match-choice').first().click().catch(() => {})
await page.waitForTimeout(500)
ck('picking one looks up its id', lookups.length > n2 && lookups.at(-1).link === GID, JSON.stringify(lookups.at(-1)))
ck('...and shows that game', await page.getByTestId('found-captain').count() === 1)

await find('junk')
ck('a refusal shows its message', /doesn't look like a match link/.test(await finder().innerText().catch(() => '')))

await page.setViewportSize({ width: 390, height: 844 })
await find(pc)
let over = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
ck('Captains: no sideways overflow at 390px', over <= 1, `overflow ${over}px`)
if (SHOT) await page.screenshot({ path: `${SHOT}/finder_captain_390.png` })
await page.setViewportSize({ width: 1280, height: 900 })

// ── Venues ──
await page.goto(`${BASE}/admin/venues`)
await page.getByTestId('match-link').waitFor({ timeout: 15000 }).catch(() => {})
ck('Venues has the paste box', await page.getByTestId('match-link').count() === 1)
await find(pc)
ck('Find sends purpose=venue', (lookups.at(-1) || {}).purpose === 'venue', JSON.stringify(lookups.at(-1)))
await page.getByTestId('match-found').getByTestId('ground-add').click().catch(() => {})
await page.getByTestId('match-found').getByTestId('ground-input').fill('Back Oval').catch(() => {})
const n3 = lookups.length
await page.getByTestId('match-found').getByTestId('ground-save').click().catch(() => {})
await page.waitForTimeout(600)
ck('saving sends that one game and the ground', JSON.stringify(wire.fill.at(-1)) === JSON.stringify({ game_ids: [GID], venue: 'Back Oval', override: true }), JSON.stringify(wire.fill))
ck('then the found row shows the typed ground', lookups.length > n3 && /Back Oval/.test(await page.getByTestId('found-ground').innerText().catch(() => '')))
if (SHOT) await page.screenshot({ path: `${SHOT}/finder_venue.png` })
await find(`https://play.cricket.com.au/match/${CAPPED}`)
const vf = page.getByTestId('match-found')
ck('a card that names a ground shows it, marked as the scorecard\'s',
  (await vf.getByTestId('ground-card-name').innerText().catch(() => '')) === 'Main Oval' && /On the scorecard/i.test(await vf.innerText().catch(() => '')))
await vf.getByTestId('ground-change-card').click().catch(() => {})
await vf.getByTestId('ground-input').fill('Right Oval').catch(() => {})
await vf.getByTestId('ground-save').click().catch(() => {})
await page.waitForTimeout(600)
ck('Change on a scorecard ground sends that game with override', JSON.stringify(wire.fill.at(-1)) === JSON.stringify({ game_ids: [CAPPED], venue: 'Right Oval', override: true }), JSON.stringify(wire.fill.at(-1)))
ck('then the found row shows the typed ground and what it replaces',
  /Right Oval/.test(await page.getByTestId('found-ground').innerText().catch(() => '')) && /replaces Main Oval/.test(await page.getByTestId('found-replaces').innerText().catch(() => '')))
await page.getByRole('button', { name: 'Games with a ground' }).click().catch(() => {})
ck('the box stays on the Games with a ground tab', await page.getByTestId('match-link').count() === 1)
await page.getByRole('button', { name: 'Spellings' }).click().catch(() => {})
ck('...and is not on the Spellings tab', await page.getByTestId('match-link').count() === 0)

await page.getByRole('button', { name: 'Games with no ground' }).click().catch(() => {})
await page.setViewportSize({ width: 390, height: 844 })
await find(pc)
over = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
ck('Venues: no sideways overflow at 390px', over <= 1, `overflow ${over}px`)

ck('no page errors', errors.length === 0, errors.join(' | '))
await browser.close()
console.log(`\n${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
