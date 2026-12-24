// BetterComms Campaigns: the optional "Leave when" rule on Setup, and "Remove from campaign" in a club's history,
// against the REAL screen with the API stubbed at the network layer.
//
// What is asserted:
//   * Setup shows "Leave when (optional)" with "No rule" selected for a campaign that has none, and a save sends
//     leave_segment_id: null (a clear), never an empty string and never a missing key;
//   * choosing a segment sends its id on save; a campaign that already has a rule shows it selected;
//   * saving a RUNNING campaign after changing the rule asks first and says what happens to clubs that match;
//   * a club still in the campaign has a "Remove from campaign" button in its history; the first click sends
//     NOTHING and asks; "Keep it in" sends nothing; "Remove club" sends exactly one POST to
//     /enrolments/{id}/remove, after which the drawer shows the run as removed and the button is gone;
//   * a club that has already left has no button (the PAIR to the one that has);
//   * the server's refusal is shown in the drawer;
//   * the Overview counts clubs removed by hand;
//   * no page errors, and no horizontal overflow at 390px on Setup or in the drawer.
//
//   node verify_comms_leave_and_remove_browser.mjs                (preview server on :4199)
import { chromium } from 'playwright'

const BASE = process.argv[2] || process.env.APP_URL || 'http://localhost:4199'
const PASS = [], FAIL = []
const check = (name, cond, detail = '') => {
  ;(cond ? PASS : FAIL).push(name)
  console.log(`${cond ? '  ok  ' : ' FAIL '} ${name}${!cond && detail ? '  | ' + detail : ''}`)
}

const OPTIONS = {
  segments: [
    { id: 'seg-trial', name: 'Trial, 14 days left', source: 'saved', origin: 'club' },
    { id: 'seg-over', name: 'Trial is over', source: 'saved', origin: 'club' },
  ],
  templates: [{ id: 'tpl-welcome', name: 'Trial welcome', subject: 'Welcome' }],
  roles: [], goal_kinds: ['none', 'paid_module', 'segment'],
  recipient_modes: ['primary_admin', 'all_contacts', 'segment_contacts', 'roles'],
  schedule_modes: ['rolling', 'recurring'], frequencies: ['daily', 'weekly', 'fortnightly', 'monthly'],
  anchors: ['enrolment', 'previous_step', 'trial_end', 'trial_end_after'], timezone: 'Australia/Perth',
}
const STEP = { id: 'step-welcome', name: 'Welcome', anchor: 'enrolment', offset_days: 0, variants: [{ template_id: 'tpl-welcome' }] }
const baseSeq = (o) => ({
  id: 'seq-1', name: 'Trial Nurturing', description: null, status: 'draft', category: 'marketing', goal_kind: 'none', goal_label: null,
  goal_segment_id: null, leave_segment_id: null, entry_segment_id: 'seg-trial', recipient_mode: 'all_contacts', recipient_roles: [],
  schedule_mode: 'rolling', recurrence: {}, send_time: '09:00', timezone: 'Australia/Perth', steps: [STEP],
  include_existing: true, activated_at: null, ended_at: null, last_run_at: null, last_run_note: null,
  created_at: '2026-12-07T01:00:00+00:00', updated_at: '2026-12-07T01:00:00+00:00', ...o,
})
let SEQ = baseSeq({})
let REMOVED = false
let REFUSE = false
const sent = { updates: [], removes: [] }
const summary = { enrolled: 2, active: 2, completed: 0, goal_reached: 0, unique_contacts_emailed: 2, emails_sent: 2, next_activity_at: null, next_activity_label: null }

const recipients = () => [
  { enrolment_id: 'en-1', club: 'Alpha CC', contact_id: 'c1', contact_name: 'Ann Admin', email: 'ann@alpha.test',
    last_email: { template: 'Trial welcome', step: 'Welcome', at: '2026-12-08T22:00:00+00:00' }, delivery: 'delivered', state: 'sent',
    enrolment_status: REMOVED ? 'removed' : 'active', end_reason: REMOVED ? 'Removed by Boss' : null,
    current_step: REMOVED ? 'Removed' : 'Step 2 of 3: Next steps', next_email_at: REMOVED ? null : '2026-12-14T22:00:00+00:00',
    hold_reason: null, sent: 1, failed: 0, skipped: 0, enrolled_at: '2026-12-08T21:00:00+00:00', can_remove: !REMOVED },
  { enrolment_id: 'en-2', club: 'Bravo CC', contact_id: 'c2', contact_name: 'Bob Chair', email: 'bob@bravo.test',
    last_email: { template: 'Trial welcome', step: 'Welcome', at: '2026-12-08T22:00:00+00:00' }, delivery: 'sent', state: 'sent',
    enrolment_status: 'stopped', end_reason: 'Met the leave rule', current_step: 'Stopped', next_email_at: null, hold_reason: null,
    sent: 1, failed: 0, skipped: 0, enrolled_at: '2026-12-08T21:00:00+00:00', can_remove: false },
]
const history = (id) => id === 'en-2'
  ? { enrolment: { id: 'en-2', club: 'Bravo CC', status: 'stopped', enrolled_at: '2026-12-08T21:00:00+00:00', end_reason: 'Met the leave rule', entry_criteria: {}, hold_reason: null },
      events: [{ id: 'b1', type: 'stopped', at: '2026-12-10T22:00:00+00:00', step: null, step_name: null, reason: 'The club met the campaign\'s leave rule ("Trial is over"), so it left and its remaining emails were cancelled.', criteria: {} }], upcoming: [] }
  : { enrolment: { id: 'en-1', club: 'Alpha CC', status: REMOVED ? 'removed' : 'active', enrolled_at: '2026-12-08T21:00:00+00:00',
        end_reason: REMOVED ? 'Removed by Boss' : null, entry_criteria: {}, hold_reason: null },
      events: [{ id: 'e1', type: 'enrolled', at: '2026-12-08T21:00:00+00:00', step: null, step_name: null, reason: null, criteria: {} },
        ...(REMOVED ? [{ id: 'e9', type: 'stopped', at: '2026-12-11T01:00:00+00:00', step: null, step_name: null, reason: 'Removed from the campaign by Boss.', criteria: {} }] : [])],
      upcoming: [] }

const routes = (page) => page.route('**/api/**', async (route) => {
  const req = route.request()
  const url = req.url()
  const method = req.method()
  const body = req.postData() || ''
  const json = (b, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(b) })
  if (url.includes('/auth/me')) {
    return json({ id: 'boss', username: 'boss', display_name: 'Boss', role: 'super_admin', club_slug: 'bettercricket',
      can_switch_clubs: true, is_marketing_org: true, entitlements: { modules: ['fees', 'comms', 'merch', 'crm', 'admin'], status: 'active' } })
  }
  let m
  if (url.includes('/comms/sequences')) {
    const path = url.split('/comms/sequences')[1].split('?')[0]
    if (path === '/options') return json(OPTIONS)
    if (path === '/segment-summary') return json({ clubs: 10, contacts: 20, clubs_in_trial: 5, clubs_trial_ended: 5 })
    if (path === '' && method === 'GET') return json([{ ...SEQ, summary }])
    if ((m = path.match(/^\/enrolments\/|^\/[^/]+\/enrolments\/([^/]+)\/remove$/)) && method === 'POST') {
      sent.removes.push({ url: url.split('/api')[1], method, body })
      if (REFUSE) return json({ detail: 'This club is no longer in the campaign.' }, 409)
      REMOVED = true
      return json({ status: 'removed', enrolment_id: 'en-1', club: 'Alpha CC' })
    }
    if ((m = path.match(/^\/[^/]+\/enrolments\/([^/]+)$/))) return json(history(m[1]))
    if ((m = path.match(/^\/([^/]+)$/))) {
      if (method === 'GET') return json(SEQ)
      if (method === 'PUT') {
        const raw = JSON.parse(body)
        sent.updates.push({ raw, hasKey: Object.prototype.hasOwnProperty.call(raw, 'leave_segment_id') })
        SEQ = { ...SEQ, ...raw, updated_at: new Date().toISOString() }
        const live = ['active', 'paused'].includes(SEQ.status)
        return json(live ? { ...SEQ, impact: { clubs_in_campaign: 2, clubs_moved: 0, clubs_finishing: 0, enrolled_now: 0, notes: [] } } : SEQ)
      }
    }
    if (/\/overview$/.test(path)) return json({ status: SEQ.status, next_activity_at: null, next_activity_label: null, last_run_at: null, last_run_note: null,
      enrolled: 2, unique_clubs: 2, active: REMOVED ? 0 : 1, completed: 0, goal_reached: 0, stopped: 1, removed: REMOVED ? 1 : 0, held: 0,
      unique_contacts_emailed: 2, clubs_emailed: 2, emails_sent: 2, emails_failed: 0, emails_skipped: 0, emails_in_flight: 0, delivered: 2, bounced: 0 })
    if (/\/recipients$/.test(path)) return json({ total: 2, rows: recipients(), limit: 50, offset: 0 })
    if (/\/cannot-be-emailed$/.test(path)) return json({ total: 0, rows: [] })
    return json({})
  }
  if (/\/comms\/context/.test(url)) return json({ current: { is_marketing: true } })
  if (/\/comms\/settings/.test(url)) return json({ provider: { live: true } })
  if (/\/notifications\/(count|summary)/.test(url)) return json({ unseen_count: 0, items: [] })
  if (/\/comms\/(campaigns|segments|templates)/.test(url)) return json([])
  return json({})
})

const overflow = (page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
const text = (page) => page.evaluate(() => document.body.innerText)
const click = async (page, sel, wait = 500) => { await page.click(sel, { timeout: 4000 }).catch(() => {}); await page.waitForTimeout(wait) }

async function open(browser, width = 1400) {
  const ctx = await browser.newContext({ viewport: { width, height: 1000 } })
  await ctx.addInitScript(() => {
    localStorage.setItem('token', 'stub')
    localStorage.setItem('bs_clubhouse_intro_mode_boss', JSON.stringify('never'))
    localStorage.setItem('bs_clubhouse_intro_mode_anon', JSON.stringify('never'))
  })
  const page = await ctx.newPage()
  const errors = []
  page.on('pageerror', e => errors.push(String(e)))
  await routes(page)
  await page.goto(BASE + '/admin/comms/campaigns/seq-1', { waitUntil: 'domcontentloaded' })
  await page.waitForSelector('text=Trial Nurturing', { timeout: 15000 }).catch(() => {})
  await page.waitForTimeout(800)
  return { ctx, page, errors }
}
// The Leave when select: the one whose first option is "No rule".
const leaveSelect = (page) => page.locator('select').filter({ has: page.locator('option', { hasText: /^No rule$/ }) }).first()

const run = async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH || undefined })

  // ── Setup: the rule on a draft ─────────────────────────────────────────────
  {
    SEQ = baseSeq({}); sent.updates = []
    const { ctx, page, errors } = await open(browser)
    await click(page, 'button:has-text("Setup")', 600)
    let t = await text(page)
    check('Setup shows the Leave when field and says it is optional', /Leave when \(optional\)/i.test(t), t.slice(0, 200))
    check('it explains what the rule does and that an archived club always leaves',
      /Checked before every email/i.test(t) && /not counted as reaching the goal/i.test(t) && /archived always\s+leaves/i.test(t.replace(/\n/g, ' ')), '')
    const n = await leaveSelect(page).count()
    check('a campaign with no rule shows "No rule" selected', n === 1 && (await leaveSelect(page).inputValue()) === '', String(n))
    await leaveSelect(page).selectOption('seg-over').catch(() => {})
    await click(page, 'button:has-text("Save draft")', 700)
    let u = sent.updates[sent.updates.length - 1]
    check('choosing a segment sends its id', sent.updates.length === 1 && !!u && u.raw.leave_segment_id === 'seg-over', JSON.stringify(u && u.raw.leave_segment_id))
    const first = u
    await leaveSelect(page).selectOption('').catch(() => {})
    await click(page, 'button:has-text("Save draft")', 700)
    u = sent.updates[sent.updates.length - 1]
    check('going back to "No rule" sends leave_segment_id: null (a clear, not a missing key or an empty string)',
      sent.updates.length === 2 && u.hasKey && u.raw.leave_segment_id === null, JSON.stringify(u && u.raw.leave_segment_id))
    u = first
    check('the entry segment and goal are sent unchanged beside it', u.raw.entry_segment_id === 'seg-trial' && u.raw.goal_kind === 'none')
    check('no page errors on Setup', errors.length === 0, errors.join(' | '))
    await ctx.close()
  }

  // ── Setup: a running campaign that already has the rule ────────────────────
  {
    SEQ = baseSeq({ status: 'active', activated_at: '2026-12-08T20:00:00+00:00', leave_segment_id: 'seg-over' }); sent.updates = []
    const { ctx, page } = await open(browser)
    await click(page, 'button:has-text("Setup")', 600)
    check('a campaign that has a rule shows it selected', (await leaveSelect(page).inputValue()) === 'seg-over', await leaveSelect(page).inputValue().catch(() => 'none'))
    await leaveSelect(page).selectOption('').catch(() => {})
    await click(page, 'button:has-text("Save changes")', 700)
    let t = (await text(page)).replace(/\n/g, ' ')
    check('saving a running campaign asks first and says the rule was cleared',
      /Save changes to a running campaign\?/.test(t) && /"Leave when" rule was cleared/.test(t) && sent.updates.length === 0, t.slice(-400))
    await ctx.close()
  }

  // ── Removing a club ────────────────────────────────────────────────────────
  {
    SEQ = baseSeq({ status: 'active', activated_at: '2026-12-08T20:00:00+00:00' }); REMOVED = false; REFUSE = false; sent.removes = []
    const { ctx, page, errors } = await open(browser)
    await click(page, 'button:has-text("Recipients")', 800)
    // The PAIR first: a club that has already left offers no removal.
    await page.locator('[role="button"]:has-text("Bravo CC")').first().click().catch(() => {})
    await page.waitForTimeout(700)
    let t = await text(page)
    check('a club that has already left has no Remove button, and its reason is shown',
      /Bravo CC/.test(t) && /Met the leave rule/.test(t) && (await page.locator('button:has-text("Remove from campaign")').count()) === 0, t.slice(0, 200))
    await click(page, 'button[aria-label="Close"]', 400)
    await page.locator('[role="button"]:has-text("Alpha CC")').first().click().catch(() => {})
    await page.waitForTimeout(700)
    check('a club still in the campaign has a Remove from campaign button', (await page.locator('button:has-text("Remove from campaign")').count()) === 1)
    await click(page, 'button:has-text("Remove from campaign")', 400)
    t = (await text(page)).replace(/\n/g, ' ')
    check('the first click asks and sends nothing',
      sent.removes.length === 0 && /Remove Alpha CC from this campaign\?/.test(t) && /Its trial, its contacts and its other campaigns are not changed/.test(t), t.slice(-300))
    await click(page, 'button:has-text("Keep it in")', 400)
    check('Keep it in sends nothing and puts the button back',
      sent.removes.length === 0 && (await page.locator('button:has-text("Remove from campaign")').count()) === 1)
    REFUSE = true
    await click(page, 'button:has-text("Remove from campaign")', 300)
    await click(page, 'button:has-text("Remove club")', 700)
    t = await text(page)
    check('a refusal from the server is shown', /This club is no longer in the campaign/.test(t), t.slice(-200))
    REFUSE = false; sent.removes = []
    await click(page, 'button:has-text("Remove club")', 900)
    const r = sent.removes[0] || {}
    check('Remove club sends exactly one POST to the removal route for that club',
      sent.removes.length === 1 && r.method === 'POST' && /\/club-admin\/comms\/sequences\/seq-1\/enrolments\/en-1\/remove$/.test(r.url || ''), JSON.stringify(sent.removes))
    t = await text(page)
    check('the drawer then shows the run as removed and the button is gone',
      /Removed by Boss/.test(t) && (await page.locator('button:has-text("Remove from campaign")').count()) === 0 && (await page.locator('button:has-text("Remove club")').count()) === 0, t.slice(0, 300))
    await click(page, 'button[aria-label="Close"]', 500)
    t = await text(page)
    check('the Recipients list behind it has refreshed', /Removed by Boss/.test(t) && /Removed/.test(t), t.slice(-300))
    await click(page, 'button:has-text("Overview")', 700)
    t = await text(page)
    check('the Overview counts the club removed by hand', /1 club was removed by hand/.test(t), t.slice(-300))
    check('no page errors while removing', errors.length === 0, errors.join(' | '))
    await ctx.close()
  }

  // ── 390px ──────────────────────────────────────────────────────────────────
  {
    SEQ = baseSeq({ status: 'active', activated_at: '2026-12-08T20:00:00+00:00', leave_segment_id: 'seg-over' }); REMOVED = false
    const { ctx, page } = await open(browser, 390)
    await click(page, 'button:has-text("Setup")', 700)
    await leaveSelect(page).scrollIntoViewIfNeeded().catch(() => {})
    check('Setup does not overflow at 390px', (await overflow(page)) <= 1, String(await overflow(page)))
    await page.screenshot({ path: process.env.SHOT_DIR ? `${process.env.SHOT_DIR}/leave-when-390.png` : '/dev/null' }).catch(() => {})
    await click(page, 'button:has-text("Recipients")', 800)
    await page.locator('[role="button"]:has-text("Alpha CC")').first().click().catch(() => {})
    await page.waitForTimeout(700)
    await click(page, 'button:has-text("Remove from campaign")', 400)
    check('the removal question fits at 390px', (await overflow(page)) <= 1 && (await page.locator('button:has-text("Remove club")').count()) === 1, String(await overflow(page)))
    await page.screenshot({ path: process.env.SHOT_DIR ? `${process.env.SHOT_DIR}/remove-club-390.png` : '/dev/null' }).catch(() => {})
    await ctx.close()
  }

  await browser.close()
  console.log(`\n${PASS.length} passed, ${FAIL.length} failed`)
  process.exit(FAIL.length ? 1 : 0)
}
run()
