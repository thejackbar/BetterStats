// Drives the REAL admin Fill-in Players screen in Chromium with the API stubbed at the network layer.
//
//   npx vite build && npx vite preview --port 5199 &
//   node frontend/verification/verify_admin_fill_ins_browser.mjs [baseUrl]
//
// Asks: the menu has a Fill-in Players entry; a pasted link calls the fill-in lookup with that link;
// the found game lists our side with each person's figures and status; Add on a fill-in sends the
// game, the participant and the name typed; linking to an existing player sends that player's id
// and no name; a same-day clash shows the warning and "Add anyway" resends with the confirmation;
// Add on a held player with missing stats sends the participant alone; a PlayHQ link offers the
// games to choose from and a pick looks that game up; no overflow at 390px.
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

const GAME = '11111111-2222-4333-8444-555555555555'
const fig = (bat, bowl, field) => ({ batting: bat, bowling: bowl, fielding: field || { catches: 0, run_outs: 0, stumpings: 0 } })
const FOUND = {
  kind: 'game',
  game: {
    game_id: GAME, played_at: '2026-11-28', home_team: 'Our Club 3rd XI', away_team: 'Rivals 3rd XI', grade: '3rd Grade', season: '2026/27', source: 'api',
    players: [
      { participant_id: 'g-anna', name: 'Anna Allrounder', team: 'Our Club 3rd XI', status: 'stored', player_id: 'p-anna', player_name: 'Anna Allrounder', ...fig([{ innings: 1, did_not_bat: false, runs: 40, balls: 50, how_out: 'Bowled' }], []) },
      { participant_id: 'g-ben', name: 'Ben Batter', team: 'Our Club 3rd XI', status: 'missing', player_id: 'p-ben', player_name: 'Ben Batter', ...fig([{ innings: 1, did_not_bat: false, runs: 12, balls: 20, how_out: 'Caught' }], []) },
      { participant_id: 'g-fred', name: 'Fred Fillin', team: 'Our Club 3rd XI', status: 'fill_in', player_id: null, player_name: null,
        ...fig([{ innings: 1, did_not_bat: false, runs: 33, balls: 41, how_out: 'Not Out' }], [{ innings: 2, overs: 7.2, maidens: 2, runs: 18, wickets: 4 }], { catches: 2, run_outs: 1, stumpings: 0 }) },
      { participant_id: 'g-gus', name: 'Gus Guest', team: 'Our Club 3rd XI', status: 'fill_in', player_id: null, player_name: null, ...fig([{ innings: 1, did_not_bat: false, runs: 7, balls: 9, how_out: 'Bowled' }], []) },
      { participant_id: 'hidden:1:1', slot: '1:1', bat_order: 1, only_hidden: true, name: '********', team: 'Our Club 3rd XI', status: 'hidden', link_id: null, player_id: null, player_name: null,
        ...fig([{ innings: 1, did_not_bat: false, runs: 52, balls: 60, how_out: 'Caught' }], [{ innings: 2, overs: 4, maidens: 0, runs: 15, wickets: 1 }]) },
      { participant_id: 'hidden:1:9', slot: '1:9', bat_order: 9, only_hidden: true, name: '********', team: 'Our Club 3rd XI', status: 'linked', link_id: 41, player_id: 'p-erin', player_name: 'Erin Earlier', ...fig([{ innings: 1, did_not_bat: false, runs: 3, balls: 4, how_out: 'Bowled' }], []) },
    ],
  },
}
const CHOICES = [
  { key: 'bowling:2:1', kind: 'bowling', innings: 2, label: 'Bowling 2-0-15-1', taken: false, taken_by: null },
  { key: 'bowling:2:2', kind: 'bowling', innings: 2, label: 'Bowling 5-1-12-3', taken: true, taken_by: 'Jo Bat' },
  { key: 'fielding:2:1', kind: 'fielding', innings: 2, label: 'Fielding 1 catch', taken: false, taken_by: null },
]
// Two hidden players: one batted at seven (linked to Jo), one did not bat.
const FOUND_TWO = { kind: 'game', game: { ...FOUND.game, players: [
  FOUND.game.players[0],
  { participant_id: 'hidden:1:7', slot: '1:7', bat_order: 7, did_not_bat: false, only_hidden: false, name: '********', team: 'Our Club 3rd XI', status: 'linked',
    link_id: 51, player_id: 'p-jo', player_name: 'Jo Bat', extras: ['bowling:2:2'], extra_choices: CHOICES, ...fig([{ innings: 1, did_not_bat: false, runs: 11, balls: 13, how_out: 'Bowled' }], [{ innings: 2, overs: 5, maidens: 1, runs: 12, wickets: 3 }]) },
  { participant_id: 'hidden:0:1', slot: '0:1', bat_order: null, did_not_bat: true, only_hidden: false, name: '********', team: 'Our Club 3rd XI', status: 'hidden',
    link_id: null, player_id: null, player_name: null, extras: [], extra_choices: CHOICES, ...fig([], []) },
] } }
const wire = { lookups: [], adds: [], links: [], removes: [] }
const LINKS = { links: [{ id: 41, game_id: GAME, innings_number: 1, bat_order: 9, player_id: 'p-erin', player_name: 'Erin Earlier', played_at: '2026-11-28', home_team: 'Our Club 3rd XI', away_team: 'Rivals 3rd XI', grade: '3rd Grade' }] }

const browser = await chromium.launch(existsSync(EXECUTABLE) ? { executablePath: EXECUTABLE } : {})
const page = await browser.newPage({ viewport: { width: 1280, height: 900 }, deviceScaleFactor: SHOT ? 2 : 1 })
const errors = []
page.on('pageerror', e => errors.push(String(e)))
const json = (r, body, status = 200) => r.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })
await page.route('**/api/**', r => json(r, {}))
await page.route('**/api/auth/me', r => json(r, { id: 'u1', username: 'admin', role: 'club_admin', club_id: 'o1', club_slug: 'our-club', organisation_id: 'o1', capabilities: ['*'], entitlements: { modules: [], status: 'active' } }))
await page.route('**/api/players?**', r => json(r, [{ id: 'p-carl', name: 'Carl Regular' }, { id: 'p-dora', name: 'Dora Double' }, { id: 'p-emily', name: 'Emily Ballantyne' }]))
await page.route('**/api/admin/fill-ins/links', r => json(r, LINKS))
await page.route('**/api/admin/fill-ins/link-hidden', r => {
  const b = JSON.parse(r.request().postData() || '{}'); wire.links.push(b)
  return json(r, { link_id: 42, player_id: b.player_id, player_name: 'Emily Ballantyne', rows: {}, only_hidden: true })
})
await page.route('**/api/admin/fill-ins/links/*/remove', r => { wire.removes.push(r.request().url()); return json(r, { removed: { batting: 1 } }) })
await page.route('**/api/admin/fill-ins/lookup**', r => {
  const link = new URL(r.request().url()).searchParams.get('link')
  wire.lookups.push(link)
  if (link.includes('playhq.com')) {
    return json(r, { kind: 'choose', message: 'That\'s a PlayHQ link. Pick the game.', matches: [{ game_id: GAME, played_at: '2026-11-28', grade: '3rd Grade', home_team: 'Our Club 3rd XI', away_team: 'Rivals 3rd XI' }] })
  }
  return json(r, link.includes('two-hidden') ? FOUND_TWO : FOUND)
})
await page.route('**/api/admin/fill-ins/add', r => {
  const b = JSON.parse(r.request().postData() || '{}'); wire.adds.push(b)
  if (b.existing_player_id === 'p-dora' && !b.confirm_same_day_clash) {
    return json(r, { detail: { code: 'same_day_clash', message: 'These two records both have games on the same date.' } }, 409)
  }
  return json(r, { player_id: b.existing_player_id || b.participant_id, player_name: b.name || 'Linked', added: { batting: 1 }, merged: !!b.existing_player_id })
})

const tryClick = async (loc) => { if (await loc.count()) await loc.first().click({ timeout: 3000 }).catch(() => {}) }
const row = name => page.locator('[data-testid="fillin-row"]', { hasText: name })

await page.goto(`${BASE}/admin/fill-ins`)
await page.getByTestId('match-link').waitFor({ timeout: 15000 }).catch(() => {})
ck('the menu lists Fill-in Players', await page.getByRole('link', { name: /^Fill-in Players/ }).count() > 0)

const pc = `https://play.cricket.com.au/match/${GAME}/our-club-v-rivals`
await page.getByTestId('match-link').fill(pc).catch(() => {})
await tryClick(page.getByTestId('match-find'))
await page.getByTestId('fillin-list').waitFor({ timeout: 5000 }).catch(() => {})
ck('the lookup is sent the pasted link', wire.lookups[0] === pc, JSON.stringify(wire.lookups))
ck('the found game is headed', /Our Club 3rd XI v Rivals 3rd XI/.test(await page.getByTestId('found-title').innerText().catch(() => '')))
ck('our side is listed, one row each', await page.locator('[data-testid="fillin-row"]').count() === 6)
ck('the summary counts who is not in the stats', /3 people aren't in your stats/.test(await page.getByTestId('fillin-summary').innerText().catch(() => '')),
  await page.getByTestId('fillin-summary').innerText().catch(() => ''))
ck('Fred\'s figures read 33* (41) · 4/18 (7.2) · 2 ct, 1 ro',
  (await row('Fred Fillin').getByTestId('fillin-figures').innerText().catch(() => '')) === '33* (41) · 4/18 (7.2) · 2 ct, 1 ro',
  await row('Fred Fillin').getByTestId('fillin-figures').innerText().catch(() => ''))
ck('a counted player has no Add button', await row('Anna Allrounder').getByRole('button').count() === 0)
const hiddenRow = page.locator('[data-testid="fillin-row"][data-status="hidden"]')
ck('the hidden player reads ******** (batted 1) with their figures', /\(batted 1\)/.test(await hiddenRow.innerText().catch(() => ''))
  && (await hiddenRow.getByTestId('fillin-figures').innerText().catch(() => '')) === '52 (60) · 1/15 (4)', await hiddenRow.innerText().catch(() => ''))
ck('the hidden player has Link, not Add', await hiddenRow.getByTestId('hidden-link').count() === 1 && await hiddenRow.getByTestId('fillin-add').count() === 0)
const linkedRow = page.locator('[data-testid="fillin-row"][data-status="linked"]')
ck('a linked spot names the player and offers Remove', /is\s+Erin Earlier/.test(await linkedRow.innerText().catch(() => '')) && await linkedRow.getByTestId('hidden-remove').count() === 1)
ck('the page lists the club\'s links', await page.getByTestId('hidden-link-row').count() === 1
  && /Erin Earlier/.test(await page.getByTestId('hidden-links').innerText().catch(() => '')))
if (SHOT) await page.screenshot({ path: `${SHOT}/admin_fill_ins.png`, fullPage: true })

// Fill-in as a new player, name edited
await tryClick(row('Fred Fillin').getByTestId('fillin-add'))
await row('Fred Fillin').getByTestId('fillin-name').fill('Freddie Fillin').catch(() => {})
if (SHOT) await page.screenshot({ path: `${SHOT}/admin_fill_ins_form.png`, fullPage: true })
await tryClick(row('Fred Fillin').getByTestId('fillin-save'))
await page.waitForTimeout(400)
ck('Add sends the game, the participant and the typed name',
  JSON.stringify(wire.adds[0]) === JSON.stringify({ game_id: GAME, participant_id: 'g-fred', name: 'Freddie Fillin', existing_player_id: null, confirm_same_day_clash: false }),
  JSON.stringify(wire.adds[0]))
ck('the game is looked up again after the save', wire.lookups.length >= 2 && wire.lookups.at(-1) === GAME, JSON.stringify(wire.lookups))

// Linked to an existing player, with a same-day clash
await page.getByTestId('fillin-list').waitFor({ timeout: 5000 }).catch(() => {})
await tryClick(row('Gus Guest').getByTestId('fillin-add'))
await row('Gus Guest').getByTestId('fillin-search').fill('dora').catch(() => {})
await tryClick(row('Gus Guest').getByTestId('fillin-pick'))
ck('the picked player is shown', /Add to Dora Double/.test(await row('Gus Guest').getByTestId('fillin-linked').innerText().catch(() => '')))
await tryClick(row('Gus Guest').getByTestId('fillin-save'))
await page.getByTestId('fillin-clash').waitFor({ timeout: 3000 }).catch(() => {})
const linkAdd = wire.adds[1] || {}
ck('linking sends the player\'s id', linkAdd.existing_player_id === 'p-dora' && linkAdd.participant_id === 'g-gus' && linkAdd.confirm_same_day_clash === false, JSON.stringify(linkAdd))
ck('a same-day clash shows the warning', /same date/.test(await page.getByTestId('fillin-clash').innerText().catch(() => '')))
await tryClick(page.getByTestId('fillin-clash-confirm'))
await page.waitForTimeout(400)
ck('"Add anyway" resends with the confirmation', (wire.adds[2] || {}).confirm_same_day_clash === true && wire.adds[2].existing_player_id === 'p-dora', JSON.stringify(wire.adds[2]))

// Held player with missing stats
await page.getByTestId('fillin-list').waitFor({ timeout: 5000 }).catch(() => {})
await tryClick(row('Ben Batter').getByTestId('fillin-attach'))
await page.waitForTimeout(400)
ck('Add on a held player sends the participant alone', JSON.stringify(wire.adds[3]) === JSON.stringify({ game_id: GAME, participant_id: 'g-ben', confirm_same_day_clash: false }), JSON.stringify(wire.adds[3]))

// Link the hidden player to Emily
await page.getByTestId('fillin-list').waitFor({ timeout: 5000 }).catch(() => {})
await tryClick(page.locator('[data-testid="fillin-row"][data-status="hidden"]').getByTestId('hidden-link'))
await page.getByTestId('hidden-search').fill('emily').catch(() => {})
await tryClick(page.getByTestId('hidden-form').getByTestId('fillin-pick'))
if (SHOT) await page.screenshot({ path: `${SHOT}/admin_fill_ins_hidden.png`, fullPage: true })
ck('with one hidden player there is nothing to tick', await page.getByTestId('hidden-extras').count() === 0)
await tryClick(page.getByTestId('hidden-save'))
await page.waitForTimeout(400)
ck('Link sends the game, the batting spot and Emily', JSON.stringify(wire.links[0]) === JSON.stringify({ game_id: GAME, slot: '1:1', player_id: 'p-emily', confirm_same_day_clash: false, extras: [] }), JSON.stringify(wire.links[0]))

// Remove a link, from the row and from the list
page.on('dialog', d => d.accept())
await page.getByTestId('fillin-list').waitFor({ timeout: 5000 }).catch(() => {})
await tryClick(page.locator('[data-testid="fillin-row"][data-status="linked"]').getByTestId('hidden-remove'))
await page.waitForTimeout(400)
ck('Remove on the row calls remove for that link', wire.removes[0]?.endsWith('/admin/fill-ins/links/41/remove'), JSON.stringify(wire.removes))
await tryClick(page.getByTestId('hidden-link-remove'))
await page.waitForTimeout(400)
ck('Remove in the list calls remove for that link', wire.removes[1]?.endsWith('/admin/fill-ins/links/41/remove'), JSON.stringify(wire.removes))

// Two hidden players: the one who did not bat is linkable, and their bowling and catches are picked
await page.getByTestId('match-link').fill(`https://betterat.cricket/games/two-hidden`).catch(() => {})
await tryClick(page.getByTestId('match-find'))
await page.waitForTimeout(600)
const nob = page.locator('[data-testid="fillin-row"][data-status="hidden"]')
ck('a hidden player who did not bat reads (didn\'t bat) and has Link', /\(didn't bat\)/.test(await nob.innerText().catch(() => ''))
  && await nob.getByTestId('hidden-link').count() === 1, await nob.innerText().catch(() => ''))
ck('the linked batter reads (batted 7) is Jo Bat', /\(batted 7\) is\s+Jo Bat/.test(await page.locator('[data-testid="fillin-row"][data-status="linked"]').innerText().catch(() => '')))
await tryClick(nob.getByTestId('hidden-link'))
const boxes = page.getByTestId('hidden-extra')
ck('the form offers the hidden bowling and fielding lines to tick', await boxes.count() === 3
  && /Bowling 2-0-15-1/.test(await page.getByTestId('hidden-extras').innerText().catch(() => '')))
ck('a line another link holds is disabled and says whose', await page.locator('[data-key="bowling:2:2"]').isDisabled().catch(() => false)
  && /linked to Jo Bat/.test(await page.getByTestId('hidden-extras').innerText().catch(() => '')))
await page.locator('[data-key="bowling:2:1"]').check().catch(() => {})
await page.locator('[data-key="fielding:2:1"]').check().catch(() => {})
await page.getByTestId('hidden-search').fill('emily').catch(() => {})
await tryClick(page.getByTestId('hidden-form').getByTestId('fillin-pick'))
if (SHOT) await page.screenshot({ path: `${SHOT}/admin_fill_ins_two_hidden.png`, fullPage: true })
await tryClick(page.getByTestId('hidden-save'))
await page.waitForTimeout(400)
ck('Link sends the did-not-bat slot and the ticked lines', JSON.stringify(wire.links.at(-1)) === JSON.stringify({ game_id: GAME, slot: '0:1', player_id: 'p-emily',
  confirm_same_day_clash: false, extras: ['bowling:2:1', 'fielding:2:1'] }), JSON.stringify(wire.links.at(-1)))

// PlayHQ: choose a game
const phq = 'https://www.playhq.com/cricket-australia/org/x/2026-27/3rd-grade/game-centre/abc123'
await page.getByTestId('match-link').fill(phq).catch(() => {})
await tryClick(page.getByTestId('match-find'))
await page.getByTestId('match-choices').waitFor({ timeout: 3000 }).catch(() => {})
ck('a PlayHQ link offers the games to pick from', await page.getByTestId('match-choice').count() === 1)
await tryClick(page.getByTestId('match-choice'))
await page.getByTestId('fillin-list').waitFor({ timeout: 3000 }).catch(() => {})
ck('picking one looks that game up', wire.lookups.at(-1) === GAME && await page.getByTestId('fillin-list').count() === 1)

// 390px
await page.setViewportSize({ width: 390, height: 844 })
await tryClick(row('Fred Fillin').getByTestId('fillin-add'))
await page.waitForTimeout(300)
const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
ck('no overflow at 390px', overflow <= 0, `overflow ${overflow}px`)
if (SHOT) await page.screenshot({ path: `${SHOT}/admin_fill_ins_390.png`, fullPage: true })

ck('no page errors', errors.length === 0, errors.join(' | '))
await browser.close()
console.log(`\n${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
