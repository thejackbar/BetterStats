// Drives the REAL match page in Chromium with the API stubbed at the network layer.
//
//   npx vite build && npx vite preview --port 5199 &
//   node frontend/verification/verify_hidden_fill_in_names_browser.mjs [baseUrl]
//
// Asks: a club admin sees the hidden fill-ins panel with each linked ******** player and a SHOW NAME
// switch; pressing it posts show=true for that link and reloads the card, which then reads the name; the
// switch then reads HIDE NAME and posts show=false; a person who asked to be hidden has no switch and no
// name; a visitor without Manage players gets no panel and never asks for it; no overflow at 390px.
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
const bat = (pos, name, extra = {}) => ({ innings_number: 1, batting_position: pos, player_name: name, player_id: null, runs: 10, balls: 12,
  fours: 1, sixes: 0, dismissal_type: 'bowled', not_out: false, did_not_bat: false, ...extra })
const card = (shown) => ({
  id: G, home_team: 'Our Club 3rd XI', away_team: 'Rivals 3rd XI', played_at: '2026-11-28', organisation_id: 'o1', is_manual: false,
  innings_totals: { 1: { runs: 120, wickets: 6, extras: 4, batting_team: 'Our Club 3rd XI' } },
  batting: [bat(1, shown ? 'Emily Ballantyne' : '********', shown ? { player_id: 'p-emily' } : { is_redacted: true }),
            bat(2, 'Anna Allrounder', { player_id: 'p-anna' })],
  bowling: [], opp_batting: [], opp_bowling: [], fielding: [], fall_of_wickets: [], partnerships: [],
})
const state = { shown: false, links: null }
const LINKS = () => [
  { id: 7, innings_number: 1, bat_order: 1, player_id: 'p-emily', player_name: 'Emily Ballantyne', show_name: state.shown, privacy_hidden: false },
  { id: 8, innings_number: 1, bat_order: 9, player_id: 'p-zed', player_name: null, show_name: false, privacy_hidden: true },
]
const wire = { posts: [], gameLinks: 0 }

const browser = await chromium.launch(existsSync(EXECUTABLE) ? { executablePath: EXECUTABLE } : {})

async function open(caps) {
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 }, deviceScaleFactor: SHOT ? 2 : 1 })
  const errors = []
  page.on('pageerror', e => errors.push(String(e)))
  const json = (r, body) => r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) })
  await page.route('**/api/**', r => json(r, []))
  await page.route('**/api/auth/me', r => json(r, { id: 'u1', username: 'admin', role: caps.length ? 'club_admin' : 'member', club_id: 'o1',
    club_slug: 'our-club', organisation_id: 'o1', capabilities: caps, entitlements: { modules: [], status: 'active' } }))
  await page.route(/\/api\/games\/[^/]+\/scorecard/, r => json(r, card(state.shown)))
  await page.route('**/api/admin/fill-ins/game-links?*', r => { wire.gameLinks++; return json(r, { links: LINKS() }) })
  await page.route('**/api/admin/fill-ins/links/*/show-name', r => {
    const body = JSON.parse(r.request().postData() || '{}')
    wire.posts.push({ path: new URL(r.request().url()).pathname, body })
    state.shown = !!body.show
    return json(r, { link_id: 7, show_name: state.shown })
  })
  await page.goto(`${BASE}/games/${G}`)
  await page.getByText('Allrounder, Anna').first().waitFor({ timeout: 15000 }).catch(() => {})
  return { page, errors }
}

const { page, errors } = await open(['*'])
const panel = page.getByTestId('hidden-fill-in-names')
await panel.waitFor({ timeout: 5000 }).catch(() => {})
ck('an admin sees the hidden fill-ins panel', await panel.count() === 1)
const rows = page.getByTestId('hidden-fill-in-row')
ck('one row per link', await rows.count() === 2)
const emily = await rows.nth(0).innerText().catch(() => '')
ck('the linked row names Emily and says the card shows ********', /batting 1st/.test(emily) && /Emily Ballantyne/.test(emily)
  && /This scorecard shows \*{8}/.test(emily), emily)
const zed = await rows.nth(1).innerText().catch(() => '')
ck('a person who asked to be hidden: no switch, said so', await rows.nth(1).getByTestId('hidden-fill-in-toggle').count() === 0
  && /asked for their name to be hidden/.test(zed) && /can.t be shown/.test(zed), zed)
ck('the card starts with ********', await page.locator('main').getByText('Ballantyne, Emily').count() === 0)
if (SHOT) await page.screenshot({ path: `${SHOT}/hidden_fill_in_off.png`, fullPage: true })

await rows.nth(0).getByTestId('hidden-fill-in-toggle').click({ timeout: 3000 }).catch(() => {})
await page.waitForTimeout(600)
ck('SHOW NAME posts show=true for that link', wire.posts[0]?.path === '/api/admin/fill-ins/links/7/show-name' && wire.posts[0]?.body?.show === true,
  JSON.stringify(wire.posts))
ck('the card reloads with her name', await page.locator('main').getByText('Ballantyne, Emily').count() === 1)
ck('the switch now reads HIDE NAME', /HIDE NAME/i.test(await rows.nth(0).getByTestId('hidden-fill-in-toggle').innerText().catch(() => '')))
if (SHOT) await page.screenshot({ path: `${SHOT}/hidden_fill_in_on.png`, fullPage: true })
await rows.nth(0).getByTestId('hidden-fill-in-toggle').click({ timeout: 3000 }).catch(() => {})
await page.waitForTimeout(600)
ck('HIDE NAME posts show=false', wire.posts[1]?.body?.show === false, JSON.stringify(wire.posts))

await page.setViewportSize({ width: 390, height: 844 })
await page.waitForTimeout(300)
const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
ck('no page overflow at 390px', overflow <= 0, `overflow ${overflow}px`)
if (SHOT) await page.screenshot({ path: `${SHOT}/hidden_fill_in_390.png`, fullPage: true })
ck('no page errors', errors.length === 0, errors.join(' | '))

wire.gameLinks = 0
const visitor = await open([])
await visitor.page.waitForTimeout(800)
ck('a visitor without Manage players gets no panel', await visitor.page.getByTestId('hidden-fill-in-names').count() === 0)
ck('...and the page never asks for the links', wire.gameLinks === 0, `asked ${wire.gameLinks}`)
ck('...while the card itself rendered', await visitor.page.getByText('Allrounder, Anna').count() > 0)
await browser.close()
console.log(`\n${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
