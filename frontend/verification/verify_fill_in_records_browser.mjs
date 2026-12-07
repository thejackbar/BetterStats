// Drives the REAL Manual Entries screen's Fill-in Players tab in Chromium with the API stubbed at the network layer.
//
//   npx vite build && npx vite preview --port 5199 &
//   node frontend/verification/verify_fill_in_records_browser.mjs [baseUrl]
//
// Asks: the tab is there and opens from #fillins; every record is a row with its game, the name on the
// card, who it counts for and how; a removed hidden link stays listed and says when it was removed; Remove
// shows only on a live hidden link and calls remove for it; a link into an existing player points to
// Merge Players; a live hidden link says whether the scorecard shows the name and has Show name / Hide name,
// which posts show for that link; a player who asked to be hidden has no switch; no page overflow at 390px.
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

const G = 'f96feb83-0b3e-4b78-a453-3f4a6554a6b4'
const base = { game_id: G, played_at: '2026-11-28', home_team: 'Our Club 3rd XI', away_team: 'Rivals 3rd XI', grade: '3rd Grade', by: 'jack', created_at: '2026-12-07T04:00:00Z' }
const st = { shown: false }
const RECORDS = () => ({ records: [
  { ...base, source: 'hidden', id: 7, kind: 'hidden', sheet_name: '********', bat_order: 1, player_id: 'p-emily', player_name: 'Emily Ballantyne', added: { batting: 1, bowling: 1, fielding: 0, appearance: 1 }, removed_at: null, show_name: st.shown, privacy_hidden: false },
  { ...base, source: 'hidden', id: 8, kind: 'hidden', sheet_name: '********', bat_order: 10, player_id: 'p-zed', player_name: 'Zed Private', added: { batting: 1 }, removed_at: null, show_name: false, privacy_hidden: true },
  { ...base, source: 'add', id: 3, kind: 'new', sheet_name: 'Fred Fillin', bat_order: null, player_id: 'p-fred', player_name: 'Fred Fillin', added: { batting: 1, bowling: 1, fielding: 1, appearances: 1 }, removed_at: null },
  { ...base, source: 'add', id: 4, kind: 'linked', sheet_name: 'Gus Guest', bat_order: null, player_id: 'p-carl', player_name: 'Carl Regular', added: { batting: 1 }, removed_at: null },
  { ...base, source: 'hidden', id: 6, kind: 'hidden', sheet_name: '********', bat_order: 9, player_id: 'p-erin', player_name: 'Erin Earlier', added: { batting: 1 }, removed_at: '2026-12-07T05:00:00Z', show_name: false, privacy_hidden: false },
] })
const wire = { removes: [], names: [] }

const browser = await chromium.launch(existsSync(EXECUTABLE) ? { executablePath: EXECUTABLE } : {})
const page = await browser.newPage({ viewport: { width: 1280, height: 900 }, deviceScaleFactor: SHOT ? 2 : 1 })
const errors = []
page.on('pageerror', e => errors.push(String(e)))
page.on('dialog', d => d.accept())
const json = (r, body) => r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) })
await page.route('**/api/**', r => json(r, []))
await page.route('**/api/auth/me', r => json(r, { id: 'u1', username: 'admin', role: 'club_admin', club_id: 'o1', club_slug: 'our-club', organisation_id: 'o1', capabilities: ['*'], entitlements: { modules: [], status: 'active' } }))
await page.route('**/api/admin/fill-ins/records', r => json(r, RECORDS()))
await page.route('**/api/admin/fill-ins/links/*/show-name', r => {
  const body = JSON.parse(r.request().postData() || '{}')
  wire.names.push({ path: new URL(r.request().url()).pathname, show: body.show }); st.shown = !!body.show
  return json(r, { link_id: 7, show_name: st.shown })
})
await page.route('**/api/admin/fill-ins/links/*/remove', r => { wire.removes.push(new URL(r.request().url()).pathname); return json(r, { removed: { batting: 1 } }) })

const row = (kind, name) => page.locator(`[data-testid="fillin-record"][data-kind="${kind}"]`, { hasText: name })

await page.goto(`${BASE}/admin/manual-entries#fillins`)
await page.getByTestId('fillin-records').waitFor({ timeout: 15000 }).catch(() => {})
ck('the Fill-in Players tab is on Manual Entries', await page.getByRole('button', { name: 'Fill-in Players' }).count() > 0)
ck('every record is a row', await page.getByTestId('fillin-record').count() === 5)
const em = await row('hidden', 'Emily').innerText().catch(() => '')
ck('a hidden link reads: the game, ******** (batted 1), Emily, how and what', /Our Club 3rd XI v Rivals 3rd XI/.test(em) && /\*{8} \(batted 1\)/.test(em)
  && /Emily Ballantyne/.test(em) && /Hidden player linked/.test(em) && /1 batting, 1 bowling/.test(em) && /by jack/.test(em), em)
ck('a new player add reads as such', /Added as a new player/.test(await row('new', 'Fred').innerText().catch(() => '')))
ck('an add into an existing player names who it counts for and points to Merge Players',
  /Gus Guest[\s\S]*Carl Regular[\s\S]*Added to an existing player/.test(await row('linked', 'Carl').innerText().catch(() => ''))
  && await row('linked', 'Carl').getByRole('link', { name: 'Merge Players' }).count() === 1)
const removed = page.locator('[data-testid="fillin-record"][data-removed="yes"]')
ck('a removed link stays listed, saying when', await removed.count() === 1 && /Removed 2026-12-07/.test(await removed.innerText().catch(() => '')))
ck('Remove shows only on the live hidden links', await page.getByTestId('fillin-record-remove').count() === 2
  && await row('hidden', 'Emily').getByTestId('fillin-record-remove').count() === 1)
ck('each row links to its game', await row('new', 'Fred').getByRole('link', { name: 'View game' }).getAttribute('href').catch(() => null) === `/games/${G}`)
if (SHOT) await page.screenshot({ path: `${SHOT}/manual_entries_fillins.png`, fullPage: true })
const em2 = row('hidden', 'Emily')
ck('the live link says the scorecard shows ********', /Scorecard shows \*{8}/.test(await em2.getByTestId('fillin-record-name-state').innerText().catch(() => '')))
ck('Show name is offered on the live link only, not for a player who asked to be hidden',
  await page.getByTestId('fillin-record-show-name').count() === 1 && await em2.getByTestId('fillin-record-show-name').count() === 1
  && /Asked to be hidden/.test(await row('hidden', 'Zed').innerText().catch(() => '')))
await em2.getByTestId('fillin-record-show-name').click({ timeout: 3000 }).catch(() => {})
await page.waitForTimeout(500)
ck('Show name posts show=true for that link', wire.names[0]?.path === '/api/admin/fill-ins/links/7/show-name' && wire.names[0]?.show === true, JSON.stringify(wire.names))
ck('...and the row then reads shown, with Hide name', /Name shown on the scorecard/.test(await em2.innerText().catch(() => ''))
  && /Hide name/.test(await em2.getByTestId('fillin-record-show-name').innerText().catch(() => '')))
if (SHOT) await page.screenshot({ path: `${SHOT}/manual_entries_fillins_shown.png`, fullPage: true })
await em2.getByTestId('fillin-record-show-name').click({ timeout: 3000 }).catch(() => {})
await page.waitForTimeout(500)
ck('Hide name posts show=false', wire.names[1]?.show === false, JSON.stringify(wire.names))
await em2.getByTestId('fillin-record-remove').click({ timeout: 3000 }).catch(() => {})
await page.waitForTimeout(400)
ck('Remove calls remove for that link', wire.removes[0] === '/api/admin/fill-ins/links/7/remove', JSON.stringify(wire.removes))

await page.setViewportSize({ width: 390, height: 844 })
await page.waitForTimeout(300)
const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
ck('no page overflow at 390px', overflow <= 0, `overflow ${overflow}px`)
ck('no page errors', errors.length === 0, errors.join(' | '))
await browser.close()
console.log(`\n${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
