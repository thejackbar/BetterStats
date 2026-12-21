// Round Review rows (Association Socials): untick a row, retype it, clear the
// list and add your own, on the Milestones (RV7) and Top Performers (RV2)
// posts. Drives the real editor in Chromium with the API stubbed at the network
// layer and reads the off-screen export node, so what is checked is what the
// downloaded PNG draws.
//
//   npx vite build && npx vite preview --port 5199 &
//   node frontend/verification/verify_round_review_rows_browser.mjs [baseUrl]
//
// The round is synthetic (one grade, made-up players), so no real pull is needed.
// SHOTS=dir saves screenshots.
import { existsSync, mkdirSync } from 'node:fs'
import { chromium } from 'playwright'

const BASE = process.argv[2] || 'http://127.0.0.1:5199'
const EXECUTABLE = process.env.PW_CHROMIUM || '/opt/pw-browsers/chromium'
const SHOTS = process.env.SHOTS || ''
if (SHOTS) mkdirSync(SHOTS, { recursive: true })

let pass = 0, fail = 0
const ck = (name, cond, extra = '') => {
  if (cond) { pass++; console.log(`PASS ${name}`) } else { fail++; console.log(`FAIL ${name}${extra ? `  ${extra}` : ''}`) }
}

const bat = (name, team, opp, runs, balls) => ({ name, team, opp, runs, balls, not_out: false, team_id: team })
const bowl = (name, team, opp, wickets, runs) => ({ name, team, opp, wickets, runs, team_id: team })
const PULL = {
  kind: 'round', grade: 'South A', round: 'Round 1',
  batting: [bat('Isuri Wijesinghe', 'Applecross', 'Bayswater', 104, 60), bat('Lauren Moore', 'Willetton', 'Rockingham', 56, 30), bat('Helen Jancey', 'Canning Vale', 'Melville', 55, 30), bat('Jasmeet Gill', 'Canning Vale', 'Melville', 54, 29), bat('Molly Healy', 'South Perth', 'Fremantle', 51, 25), bat('Zara Quill', 'Fremantle', 'South Perth', 40, 33)],
  bowling: [bowl('Anita Weir', 'Bayswater', 'Applecross', 5, 8), bowl('Jessica Oliver', 'Rockingham', 'Willetton', 4, 13), bowl('Sarah Addison', 'Melville', 'Canning Vale', 3, 4), bowl('Kavya Patel', 'Melville', 'Canning Vale', 3, 4), bowl('Lauren OConnor', 'Fremantle', 'South Perth', 3, 8), bowl('Yasmin Ruiz', 'Willetton', 'Rockingham', 2, 20)],
  results: [{ home: 'Applecross', away: 'Bayswater', home_score: '4/210', away_score: '98', winner: 'home', result: 'Applecross won by 112 runs', margin: { runs: 112, closeness: 0.5 } }],
  milestones: [
    { kind: 'hundred', name: 'Isuri Wijesinghe', team: 'Applecross', text: 'Isuri Wijesinghe (Applecross) made 104 off 60 against Bayswater' },
    { kind: 'five_for', name: 'Anita Weir', team: 'Bayswater', text: 'Anita Weir (Bayswater) took 5/8 against Applecross' },
    { kind: 'fifty', name: 'Lauren Moore', team: 'Willetton', text: 'Lauren Moore (Willetton) made 56 off 30 against Rockingham' },
  ],
  performers: [], next_round: { round: 'Round 2', fixtures: [] }, ladder: [],
}
const ROUND = { id: 'r1', round_label: 'Round 1', round_date: '2026-10-10', data: { competitions: [{ key: 'g1', name: 'PSWL South A', link: 'x', pull: PULL }] } }
const SEASON = { competitions: [{ key: 'g1', name: 'PSWL South A', players: [], season_milestones: [], career_milestones: [] }] }
const SETTINGS = { id: 'ws-1', name: 'PSWL South', short_name: 'PSWL', slug: null, workspace_kind: 'association', logo_url: null, primary_color: '#0b1530', accent_color: '#ffc233', theme_config: null }

const browser = await chromium.launch(existsSync(EXECUTABLE) ? { executablePath: EXECUTABLE } : {})

async function open(path, viewport) {
  const ctx = await browser.newContext({ viewport })
  const page = await ctx.newPage()
  const errors = []
  page.on('pageerror', (e) => errors.push(String(e)))
  const json = (body) => ({ status: 200, contentType: 'application/json', body: JSON.stringify(body) })
  await page.route('**/*', async (route) => {
    const url = route.request().url()
    if (!/\/api\//.test(url)) return route.continue()
    const u = new URL(url)
    if (/\/auth\/me/.test(url)) return route.fulfill(json({
      id: 'u1', username: 'staff', role: 'super_admin', club_slug: null, club_name: 'PSWL South', workspace_kind: 'association',
      acting_as_club: true, home_club_name: 'BetterCricket', can_switch_clubs: true, entitlements: { modules: ['socials'], status: 'active' },
    }))
    if (u.pathname.endsWith('/admin/performance/rounds')) return route.fulfill(json({ rounds: [{ id: 'r1', round_label: 'Round 1', round_date: '2026-10-10' }] }))
    if (u.pathname.endsWith('/admin/performance/rounds/r1/season')) return route.fulfill(json(SEASON))
    if (u.pathname.endsWith('/admin/performance/rounds/r1')) return route.fulfill(json(ROUND))
    if (/\/admin\/social\/crests/.test(url)) return route.fulfill(json({ crests: [] }))
    if (/\/admin\/social\/templates|\/admin\/social\/media/.test(url)) return route.fulfill(json([]))
    if (/\/club-admin\/settings/.test(url)) return route.fulfill(json(SETTINGS))
    if (/\/club-admin\/players/.test(url)) return route.fulfill(json([]))
    if (/sponsors/.test(url)) return route.fulfill(json([]))
    return route.fulfill(json({}))
  })
  await page.goto(`${BASE}${path}`, { waitUntil: 'domcontentloaded' })
  return { ctx, page, errors }
}

// The off-screen export node: what the downloaded PNG draws.
const postText = (page) => page.evaluate(() => {
  const holder = [...document.querySelectorAll('div')].find((d) => d.style.left === '-9999px' && d.style.position === 'absolute')
  return holder ? holder.innerText : ''
})
const settle = (page) => page.waitForTimeout(450)

// ── Milestones (RV7) ─────────────────────────────────────────────────────────
{
  const { ctx, page, errors } = await open('/admin/social-post?template=RV7&round=r1', { width: 1600, height: 1000 })
  await page.getByRole('button', { name: /DOWNLOAD PNG|SLIDES/ }).first().waitFor({ timeout: 25000 })
  await page.waitForTimeout(1500)
  const t0 = await postText(page)
  ck('control: the round\'s milestones are on the post', t0.includes('ISURI WIJESINGHE') && t0.includes('ANITA WEIR') && t0.includes('LAUREN MOORE'), t0.slice(0, 200))
  const rows = page.getByTestId('rv-rows-milestones')
  ck('the Data step lists the milestones', (await rows.count()) === 1 && (await rows.locator('li').count()) === 3)
  ck('it counts the spaces used', (await rows.innerText()).includes('3 of 8 spaces'))

  // Untick one.
  await rows.getByRole('checkbox', { name: /Anita Weir/ }).uncheck()
  await settle(page)
  let t = await postText(page)
  ck('an unticked milestone leaves the post', !t.includes('ANITA WEIR') && t.includes('ISURI WIJESINGHE'), t.slice(0, 200))
  ck('and the count drops', (await rows.innerText()).includes('2 of 8 spaces'))

  // Retype one.
  const lauren = rows.locator('li', { hasText: 'Lauren Moore' })
  await lauren.getByRole('button', { name: 'Edit' }).click()
  await page.getByLabel('Milestone, Milestones').fill('Maiden fifty')
  await page.getByLabel('Detail, Milestones').fill('56 off 30 v Rockingham')
  await settle(page)
  t = await postText(page)
  ck('a retyped milestone shows the new words', t.includes('MAIDEN FIFTY') && t.includes('56 OFF 30 V ROCKINGHAM') && t.split('\n').filter(l => l.trim() === 'FIFTY').length === 0, t.slice(0, 260))
  ck('the row says it was edited', (await rows.innerText()).includes('edited'))

  // Clear all, leaving a blank list, then add your own.
  await rows.getByRole('button', { name: 'Clear all' }).click()
  await settle(page)
  t = await postText(page)
  ck('clear all leaves a blank milestones post', t.includes('NO MILESTONES') && !t.includes('ISURI WIJESINGHE'), t.slice(0, 200))
  await rows.getByRole('button', { name: '+ Add a row' }).click()
  await page.getByLabel('Player, Milestones').fill('Ella Brown')
  await page.getByLabel('Club, Milestones').fill('Bayswater')
  await page.getByLabel('Milestone, Milestones').fill('100 games')
  await page.getByLabel('Detail, Milestones').fill('Debut 2014')
  await settle(page)
  t = await postText(page)
  ck('a row you add is drawn', t.includes('ELLA BROWN') && t.includes('100 GAMES') && t.includes('BAYSWATER · DEBUT 2014'), t.slice(0, 200))
  ck('and is marked yours', (await rows.innerText()).includes('yours'))
  // Tick one of the round's back on: kept edit survives the clear.
  await rows.getByRole('checkbox', { name: /Lauren Moore/ }).check()
  await settle(page)
  t = await postText(page)
  ck('ticking a row back keeps its edit', t.includes('MAIDEN FIFTY') && t.includes('ELLA BROWN'))
  // Scope filter still applies to the round's rows, never removes your own.
  await page.getByRole('group', { name: 'Milestone kind' }).getByRole('button', { name: 'In the match' }).click()
  await settle(page)
  t = await postText(page)
  ck('a filter never removes a row you added', t.includes('ELLA BROWN') && !t.includes('MAIDEN FIFTY'), t.slice(0, 200))
  await page.getByRole('group', { name: 'Milestone kind' }).getByRole('button', { name: 'In the match' }).click()
  await settle(page)
  // Undo typing removes edits and own rows.
  await rows.getByRole('button', { name: 'Undo typing' }).click()
  await rows.getByRole('button', { name: 'Show all' }).click()
  await settle(page)
  t = await postText(page)
  ck('undo and show all brings back the round as read', t.includes('ANITA WEIR') && t.includes('LAUREN MOORE') && !t.includes('ELLA BROWN') && !t.includes('MAIDEN FIFTY'), t.slice(0, 200))
  ck('RV7: no page errors', errors.length === 0, errors.join(' | '))
  if (SHOTS) {
    await rows.getByRole('checkbox', { name: /Anita Weir/ }).uncheck()
    await rows.getByRole('button', { name: '+ Add a row' }).click()
    await page.getByLabel('Player, Milestones').fill('Ella Brown')
    await page.getByLabel('Milestone, Milestones').fill('100 games')
    await settle(page)
    await page.screenshot({ path: `${SHOTS}/rv7-rows.png` })
  }
  await ctx.close()
}

// ── Top Performers (RV2): two lists ──────────────────────────────────────────
{
  const { ctx, page, errors } = await open('/admin/social-post?template=RV2&round=r1', { width: 1600, height: 1000 })
  await page.getByRole('button', { name: /DOWNLOAD PNG|SLIDES/ }).first().waitFor({ timeout: 25000 })
  await page.waitForTimeout(1500)
  let t = await postText(page)
  ck('control: the top five scores are drawn', t.includes('MOLLY HEALY') && !t.includes('ZARA QUILL'), t.slice(0, 200))
  const scores = page.getByTestId('rv-rows-scores')
  ck('both lists are offered', (await scores.count()) === 1 && (await page.getByTestId('rv-rows-bowling').count()) === 1)
  ck('six scores listed, more than fit', (await scores.innerText()).includes('6 of 5 spaces'))
  await scores.getByRole('checkbox', { name: /Helen Jancey/ }).uncheck()
  await settle(page)
  t = await postText(page)
  ck('untick a score and the sixth moves up', !t.includes('HELEN JANCEY') && t.includes('ZARA QUILL'), t.slice(0, 260))
  await scores.locator('li', { hasText: 'Isuri Wijesinghe' }).getByRole('button', { name: 'Edit' }).click()
  await page.getByLabel('Player, Top scores').fill('Isuri W.')
  await settle(page)
  t = await postText(page)
  ck('a retyped name reaches the post', t.includes('ISURI W.') && !t.includes('ISURI WIJESINGHE'), t.slice(0, 200))
  const bowling = page.getByTestId('rv-rows-bowling')
  await bowling.getByRole('checkbox', { name: /Anita Weir/ }).uncheck()
  await settle(page)
  t = await postText(page)
  ck('the bowling list is its own', !t.includes('ANITA WEIR') && t.includes('ISURI W.'))
  ck('RV2: no page errors', errors.length === 0, errors.join(' | '))
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/rv2-rows.png` })
  await ctx.close()
}

// ── 390px: the Data step does not overflow ───────────────────────────────────
{
  const { ctx, page } = await open('/admin/social-post?template=RV7&round=r1', { width: 390, height: 844 })
  await page.waitForTimeout(6000)
  const over = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  ck('390px: no sideways overflow', over <= 1, `overflow ${over}px`)
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/rv7-390.png` })
  await ctx.close()
}

await browser.close()
console.log(`\n${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
