// BetterAdmin Segments (the internal builder): the "Module trial" rule and "is not",
// against the REAL screen with the API stubbed at the network layer.
//
// What is asserted:
//   * "Module trial" is offered, with a module pick and a trial-state pick;
//   * picking only the module sends a half value ("core:") and does not reset when the state is picked;
//   * "ended early" is offered and sends "core:ended_early";
//   * BetterStats + expired sends {field:"module_trial", op:"eq", value:"core:expired"};
//   * switching the operator to "is not" sends op:"neq" with the same value;
//   * "Club trial" now offers "is" and "is not", and sends op:"neq";
//   * a yes/no field still offers "is" only (the PAIR: the screen can show a field without "is not");
//   * the club builder offers neither "Module trial" nor "Club trial";
//   * no page errors, and no horizontal overflow at 390px.
//
//   node verify_module_trial_rule_browser.mjs      (BASE via APP_URL, default :4199)
import { chromium } from 'playwright'

const BASE = process.env.APP_URL || 'http://localhost:4199'
const SHOTS = process.env.SHOT_DIR || '/tmp'
const PASS = [], FAIL = []
const check = (name, cond, detail = '') => {
  ;(cond ? PASS : FAIL).push(name)
  console.log(`${cond ? '  ok  ' : ' FAIL '} ${name}${!cond && detail ? '  | ' + detail : ''}`)
}
let INTERNAL = true

const routes = (page, calls) => page.route('**/api/**', async (route) => {
  const req = route.request()
  const url = req.url()
  calls.push({ url, method: req.method(), body: req.postData() })
  const json = (b) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(b) })
  if (url.includes('/auth/me')) {
    return json({
      id: 'boss', username: 'boss', display_name: 'Boss', role: 'club_admin', club_slug: 'test-cc',
      can_switch_clubs: INTERNAL, is_marketing_org: INTERNAL,
      entitlements: { modules: ['fees', 'comms', 'merch', 'crm', 'admin'], status: 'active' },
    })
  }
  if (/\/comms\/segments\/options/.test(url)) {
    return json({ roles: [], genders: [], teams: [], membership_types: [], membership_tiers: [], squads: [],
      club_roles: [], honours: [], states: ['WA', 'VIC'], associations: [], countries: ['Australia'] })
  }
  if (/\/comms\/segments\/(resolve|preview)/.test(url)) {
    return json({ count: 0, universe: 0, out_count: 0, member_ids: [], contacts: [], reachable: 0, other_route: 0, clubs: 0 })
  }
  if (/\/comms\/segments$/.test(url) && req.method() === 'GET') return json([])
  if (/\/comms\/contacts/.test(url)) return json({ contacts: [] })
  if (/\/comms\/context/.test(url)) return json({ current: { is_marketing: INTERNAL } })
  if (/\/notifications\/(count|summary)/.test(url)) return json({ unseen_count: 0, items: [] })
  return json({})
})

const open = async (browser) => {
  const ctx = await browser.newContext({ viewport: { width: 1500, height: 1000 } })
  await ctx.addInitScript(() => {
    localStorage.setItem('token', 'stub')
    localStorage.setItem('bs_clubhouse_intro_mode_boss', JSON.stringify('never'))
    localStorage.setItem('bs_clubhouse_intro_mode_anon', JSON.stringify('never'))
  })
  const page = await ctx.newPage()
  const calls = [], errors = []
  page.on('pageerror', e => errors.push(String(e)))
  await routes(page, calls)
  await page.goto(BASE + '/admin/comms/segments', { waitUntil: 'domcontentloaded' })
  await page.waitForSelector('h1', { timeout: 15000 })
  await page.waitForTimeout(1200)
  // With no saved segments the builder may not be open yet.
  const hasRule = () => page.locator('option', { hasText: 'Has tag' }).count()
  if (!(await hasRule())) {
    const fresh = page.getByRole('button', { name: /new segment/i }).first()
    if (await fresh.count()) await fresh.click()
    await page.waitForTimeout(600)
  }
  if (!(await hasRule())) {
    const add = page.getByRole('button', { name: /add condition/i }).first()
    if (await add.count()) await add.click()
    await page.waitForTimeout(600)
  }
  return { page, calls, errors }
}

// The rule the screen last sent for a field, read off the resolve wire.
const lastRule = (calls, from, field) => {
  const sent = calls.slice(from).filter(c => /\/comms\/segments\/(resolve|preview)/.test(c.url) && c.body)
    .map(c => { try { const b = JSON.parse(c.body); return (b.definition?.rules || b.rules || []) } catch { return [] } })
  for (let i = sent.length - 1; i >= 0; i--) {
    const r = sent[i].find(x => x.field === field)
    if (r) return r
  }
  return null
}
const texts = async (loc) => (await loc.locator('option').allTextContents()).map(s => s.trim())

const run = async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH || '/opt/pw-browsers/chromium' })

  INTERNAL = true
  {
    const { page, calls, errors } = await open(browser)
    const field = page.locator('select', { has: page.locator('option', { hasText: 'Has tag' }) }).first()
    const row = field.locator('xpath=..')
    const fields = await texts(field)
    check('the internal builder offers "Module trial"', fields.includes('Module trial'), JSON.stringify(fields))
    check('it sits straight after "Club trial"', fields[fields.indexOf('Club trial') + 1] === 'Module trial')

    await field.selectOption({ label: 'Module trial' })
    await page.waitForTimeout(300)
    const sels = row.locator('select')
    check('the row is field, operator, module, trial state', await sels.count() === 4, String(await sels.count()))
    check('the operator offers is and is not', (await texts(sels.nth(1))).join('|') === 'is|is not')
    check('the module pick lists the six modules',
      (await texts(sels.nth(2))).join('|') === 'module…|BetterStats|BetterSelect|BetterSocials|BetterAdmin|BetterIQ|BetterFantasyCricket',
      (await texts(sels.nth(2))).join('|'))
    check('the state pick reads after either operator',
      (await texts(sels.nth(3))).join('|') === 'choose…|running now|expired|ended early|no trial on record', (await texts(sels.nth(3))).join('|'))

    let at = calls.length
    await sels.nth(2).selectOption({ label: 'BetterStats' })
    await page.waitForTimeout(1500)
    let r = lastRule(calls, at, 'module_trial')
    check('the module alone sends a half value the server reads as no condition', r && r.value === 'core:', JSON.stringify(r))
    at = calls.length
    await sels.nth(3).selectOption({ label: 'expired' })
    await page.waitForTimeout(1500)
    r = lastRule(calls, at, 'module_trial')
    check('BetterStats + expired sends {module_trial, eq, "core:expired"}',
      r && r.op === 'eq' && r.value === 'core:expired', JSON.stringify(r))
    check('picking the state kept the module', await sels.nth(2).inputValue() === 'core', await sels.nth(2).inputValue())
    at = calls.length
    await sels.nth(1).selectOption({ label: 'is not' })
    await page.waitForTimeout(1500)
    r = lastRule(calls, at, 'module_trial')
    check('"is not" sends op "neq" with the same value', r && r.op === 'neq' && r.value === 'core:expired', JSON.stringify(r))
    // "ended early": the state a Leave when rule wants, so a trial that ran its full length stays in.
    at = calls.length
    await sels.nth(1).selectOption({ label: 'is' })
    await sels.nth(3).selectOption({ label: 'ended early' })
    await page.waitForTimeout(1500)
    r = lastRule(calls, at, 'module_trial')
    check('BetterStats + ended early sends {module_trial, eq, "core:ended_early"}',
      r && r.op === 'eq' && r.value === 'core:ended_early', JSON.stringify(r))
    await page.screenshot({ path: `${SHOTS}/module-trial-rule.png` })

    await page.setViewportSize({ width: 390, height: 800 })
    await page.waitForTimeout(500)
    const ov = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
    check('no horizontal overflow at 390px with the four-part row', ov <= 1, String(ov))
    await page.screenshot({ path: `${SHOTS}/module-trial-rule-390.png` })
    await page.setViewportSize({ width: 1500, height: 1000 })

    await field.selectOption({ label: 'Club trial' })
    await page.waitForTimeout(300)
    check('Club trial offers is and is not', (await texts(sels.nth(1))).join('|') === 'is|is not', (await texts(sels.nth(1))).join('|'))
    at = calls.length
    await sels.nth(1).selectOption({ label: 'is not' })
    await sels.nth(2).selectOption({ label: 'running now' })
    await page.waitForTimeout(1500)
    r = lastRule(calls, at, 'trial_status')
    check('Club trial offers "ended early" too', (await texts(sels.nth(2))).includes('ended early'), (await texts(sels.nth(2))).join('|'))
    check('Club trial is not running now sends {trial_status, neq, "in_trial"}',
      r && r.op === 'neq' && r.value === 'in_trial', JSON.stringify(r))

    await field.selectOption({ label: 'Opened an email' })
    await page.waitForTimeout(300)
    check('a yes/no field still offers "is" only', (await texts(sels.nth(1))).join('|') === 'is', (await texts(sels.nth(1))).join('|'))
    check('no page errors on the internal builder', errors.length === 0, errors.join('; '))
    await page.context().close()
  }

  INTERNAL = false
  {
    const { page, errors } = await open(browser)
    const field = page.locator('select', { has: page.locator('option', { hasText: 'Has tag' }) }).first()
    const fields = await texts(field)
    check('the club builder is showing its own fields', fields.includes('Has tag') && fields.length > 3, JSON.stringify(fields))
    check('the club builder offers neither trial field', !fields.includes('Module trial') && !fields.includes('Club trial'), JSON.stringify(fields))
    check('no page errors on the club builder', errors.length === 0, errors.join('; '))
  }

  await browser.close()
  console.log(`\n${PASS.length} passed, ${FAIL.length} failed`)
  process.exit(FAIL.length ? 1 : 0)
}
run()
