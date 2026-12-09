// Player games, against the REAL screen with the API stubbed at the network layer.
//
// What is asserted:
//   * the page finds a player by typing part of a name (two letters or more) and says so when nobody matches;
//   * picking a player asks for that player's games and nothing else, and draws one line per season (listed,
//     counted, the profile figure, and a flag where the two differ) and one row per game with its batting,
//     bowling and fielding, and a verdict that says why a game does not count;
//   * choosing a season sends that season on the wire, narrows the table, hides the Season column, and the
//     download link follows; "Show every season" puts it back;
//   * a player the server refuses shows the server's words, not a blank page;
//   * no horizontal overflow at 390px, and no errors raised.
//
//   node verify_player_games_browser.mjs   (BASE via APP_URL, default :5179)
import { chromium } from 'playwright'
import { mkdirSync } from 'node:fs'

const BASE = process.env.APP_URL || 'http://localhost:5179'
const SHOTS = new URL('./shots/', import.meta.url).pathname
mkdirSync(SHOTS, { recursive: true })
const PASS = [], FAIL = []
const check = (name, cond, detail = '') => {
  ;(cond ? PASS : FAIL).push(name)
  console.log(`${cond ? '  ok  ' : ' FAIL '} ${name}${!cond && detail ? '  — ' + detail : ''}`)
}

const P1 = 'cccccccc-0000-4000-8000-000000000001'
const P2 = 'cccccccc-0000-4000-8000-000000000002'
const PLAYERS = [
  { id: P1, display_name: 'Roberts, Lochlan', is_player: true },
  { id: P2, display_name: 'Robertson, Sam', is_player: true },
  { id: 'cccccccc-0000-4000-8000-000000000003', display_name: 'Smith, Jo', is_player: true },
]
const game = (o) => ({
  game_id: o.id, source: 'api', source_label: 'Cricket Australia', date: o.date, season: o.season, season_year: 2009,
  grade: 'ISC Teamwear LO Division 4', team: 'Payneham', opposition: o.opp, result: 'WIN', batting: [], bowling: [],
  fielding: null, fielding_text: '', counts: true, why_key: 'played', why: 'Batted or bowled', ...o,
})
const GAMES = [
  game({ id: 'g1', date: '2010-03-06', season: 'Summer 2009/10', opp: 'Modbury', batting: [{ text: '34 (52b) bowled' }], bowling: [{ text: '4-1-20-2' }], fielding_text: '1 ct' }),
  game({ id: 'g2', date: '2010-02-27', season: 'Summer 2009/10', opp: 'Gaza', counts: false, why_key: 'not_played',
    why: 'Game not played: nothing recorded (called off, washed out or never scored)' }),
  game({ id: 'g3', date: '2010-02-20', season: 'Summer 2009/10', opp: 'Glenunga', counts: true, why_key: 'named',
    why: 'Named in the side for a game that was played; nothing recorded for him' }),
  game({ id: 'g4', date: '2009-03-14', season: 'Summer 2008/09', opp: 'Para Hills', source: 'manual', source_label: 'Club scorecard',
    batting: [{ text: '50 caught' }], why: 'Batted or bowled' }),
]
const SEASONS = [
  { season: 'Summer 2009/10', year: 2009, listed: 3, counted: 2, profile: 3, differs: true },
  { season: 'Summer 2008/09', year: 2008, listed: 1, counted: 1, profile: 1, differs: false },
]

const routes = (page, calls) => page.route('**/api/**', async (route) => {
  const req = route.request()
  const url = req.url()
  calls.push({ url, method: req.method() })
  const json = (b, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(b) })
  if (url.includes('/auth/me')) {
    return json({ id: 'boss', username: 'boss', display_name: 'Boss', role: 'club_admin', club_slug: 'test-cc', club_id: 'org1', entitlements: { modules: ['admin'], status: 'active' } })
  }
  if (/\/club-admin\/players(\?|$)/.test(url)) return json(PLAYERS)
  const m = url.match(/\/club-admin\/player-games\/([0-9a-f-]{36})(\?.*)?$/)
  if (m) {
    if (m[1] === P2) return json({ detail: 'That player is not one of this club\'s.' }, 404)
    const season = new URL(url).searchParams.get('season')
    const games = season ? GAMES.filter(g => g.season === season) : GAMES
    return json({ player: { id: P1, name: 'Roberts, Lochlan' }, seasons: season ? SEASONS.filter(s => s.season === season) : SEASONS, games })
  }
  if (/\/organisations\/|\/orgs?\//.test(url)) return json({ id: 'org1', slug: 'test-cc', name: 'Test CC' })
  if (/\/notifications\/(count|summary)/.test(url)) return json({ unseen_count: 0, items: [] })
  return json({})
})

async function open(browser, width, path) {
  const ctx = await browser.newContext({ viewport: { width, height: 1000 } })
  await ctx.addInitScript(() => {
    localStorage.setItem('token', 'stub')
    localStorage.setItem('bs_clubhouse_intro_mode_boss', JSON.stringify('never'))
    localStorage.setItem('bs_clubhouse_intro_mode_anon', JSON.stringify('never'))
  })
  const page = await ctx.newPage()
  const calls = [], errors = []
  page.on('pageerror', e => errors.push(String(e)))
  await routes(page, calls)
  await page.goto(BASE + path, { waitUntil: 'domcontentloaded' })
  return { ctx, page, calls, errors }
}
const overflow = page => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
const gameCalls = calls => calls.filter(c => /\/club-admin\/player-games\//.test(c.url))

const browser = await chromium.launch({ executablePath: process.env.CHROMIUM || '/opt/pw-browsers/chromium-1194/chrome-linux/chrome', args: ['--no-sandbox'] })

{
  console.log('\n-- finding a player')
  const { ctx, page, calls, errors } = await open(browser, 1440, '/admin/player-games')
  await page.waitForSelector('[data-testid="player-search"]', { timeout: 15000 })
  await page.fill('[data-testid="player-search"]', 'r')
  check('one letter lists nobody (it waits for two)', (await page.locator('[data-testid="player-match"]').count()) === 0)
  await page.fill('[data-testid="player-search"]', 'rob')
  await page.waitForSelector('[data-testid="player-match"]')
  check('two letters or more lists the matching players', (await page.locator('[data-testid="player-match"]').count()) === 2)
  await page.fill('[data-testid="player-search"]', 'zzz')
  check('a name nobody has says so', (await page.locator('body').innerText()).includes('No player at the club matches that'))
  check('nothing is asked of the games route before a player is picked', gameCalls(calls).length === 0)
  await page.fill('[data-testid="player-search"]', 'roberts, l')
  await page.click('[data-testid="player-match"]')
  await page.waitForSelector('[data-testid="games-table"]')
  check('picking a player opens that player', page.url().endsWith(`/admin/player-games/${P1}`), page.url())
  const first = gameCalls(calls)[0]
  check('and asks for that player\'s games, with no season', first && first.url.endsWith(`/club-admin/player-games/${P1}`), first && first.url)
  check('the screen raised no errors', errors.length === 0, errors.join(' | '))
  await ctx.close()
}

{
  console.log('\n-- the seasons and the games')
  const { ctx, page, calls, errors } = await open(browser, 1440, `/admin/player-games/${P1}`)
  await page.waitForSelector('[data-testid="games-table"]', { timeout: 15000 })
  check('one line per season', (await page.locator('[data-testid="season-line"]').count()) === 2)
  const flagged = page.locator('[data-testid="season-line"][data-differs="true"]')
  check('a season where the profile differs from the count is flagged', (await flagged.count()) === 1)
  check('and says by how many and which way', (await flagged.innerText()).toLowerCase().includes('profile is higher by 1'))
  check('one row per game', (await page.locator('[data-testid="game-row"]').count()) === 4)
  const totals = await page.locator('[data-testid="game-totals"]').innerText()
  check('the totals say how many are listed and how many count', totals.includes('4 listed') && totals.includes('3 count') && totals.includes('1 do not'), totals)
  const notCounted = page.locator('[data-testid="game-row"][data-counts="no"]')
  check('a game that does not count is marked, with the reason', (await notCounted.count()) === 1 && (await notCounted.innerText()).includes('Game not played'))
  const row1 = await page.locator('[data-testid="game-row"]').first().innerText()
  check('a row shows batting, bowling and fielding', row1.includes('34 (52b) bowled') && row1.includes('4-1-20-2') && row1.includes('1 ct'), row1)
  check('a row says whose card it is', row1.includes('Cricket Australia') && (await page.locator('[data-testid="game-row"]').nth(3).innerText()).includes('Club scorecard'))
  check('the Season column shows while every season is listed', (await page.locator('[data-testid="games-table"] thead th', { hasText: /^season$/i }).count()) === 1)
  check('the download link is for this player', (await page.getAttribute('[data-testid="export-link"]', 'href')).endsWith(`/club-admin/player-games/${P1}/export.csv`))
  await page.screenshot({ path: SHOTS + 'player_games_1440.png', fullPage: true })

  console.log('\n-- one season')
  const before = gameCalls(calls).length
  await page.locator('[data-testid="season-line"] button', { hasText: 'Summer 2009/10' }).click()
  await page.waitForFunction(() => document.querySelectorAll('[data-testid="game-row"]').length === 3)
  const withSeason = gameCalls(calls).slice(before).pop()
  check('choosing a season sends it on the wire', withSeason && withSeason.url.includes('season=Summer%202009%2F10'), withSeason && withSeason.url)
  check('and it is in the address, so the page can be shared', page.url().includes('season=Summer'))
  check('the table narrows to that season', (await page.locator('[data-testid="game-row"]').count()) === 3)
  check('the download follows the season', (await page.getAttribute('[data-testid="export-link"]', 'href')).includes('season=Summer%202009%2F10'))
  check('the Season column goes, since every row is the same', (await page.locator('[data-testid="games-table"] thead th', { hasText: /^season$/i }).count()) === 0)
  await page.click('text=Show every season')
  await page.waitForFunction(() => document.querySelectorAll('[data-testid="game-row"]').length === 4)
  check('"Show every season" puts every game back', (await page.locator('[data-testid="game-row"]').count()) === 4)
  check('the screen raised no errors', errors.length === 0, errors.join(' | '))
  await ctx.close()
}

{
  console.log('\n-- a player the server refuses')
  const { ctx, page, errors } = await open(browser, 1440, `/admin/player-games/${P2}`)
  await page.waitForSelector('text=not one of this club', { timeout: 15000 })
  check('the server\'s words are shown, not a blank page', (await page.locator('body').innerText()).includes("That player is not one of this club's."))
  check('the screen raised no errors', errors.length === 0, errors.join(' | '))
  await ctx.close()
}

{
  console.log('\n-- 390px')
  const { ctx, page } = await open(browser, 390, `/admin/player-games/${P1}`)
  await page.waitForSelector('[data-testid="games-table"]', { timeout: 15000 })
  check('no page-level horizontal overflow (the tables scroll inside their own box)', (await overflow(page)) <= 1, `overflow ${await overflow(page)}px`)
  await page.screenshot({ path: SHOTS + 'player_games_390.png', fullPage: true })
  await ctx.close()
}

await browser.close()
console.log(`\n${PASS.length} passed, ${FAIL.length} failed`)
process.exit(FAIL.length ? 1 : 0)
