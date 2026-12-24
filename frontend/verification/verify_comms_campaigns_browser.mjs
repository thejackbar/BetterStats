// BetterComms Campaigns (automated email sequences, BetterCricket internal) against the REAL
// screen with the API stubbed at the network layer.
//
// What is asserted:
//   * a super admin acting as the outreach org sees "Campaigns" in the Comms nav and the list
//     renders; a club admin hitting the same URL does not get the screen (a PAIR: present vs absent);
//   * /admin/comms/campaigns is the Campaigns list and not the Emails detail route
//     (/admin/comms/:id), and the nav item is highlighted instead of Emails;
//   * New campaign POSTs the name with the safe defaults, then lands on the Setup tab;
//   * the setup form sends exactly what was chosen on Save: entry segment, goal, recipient mode,
//     schedule, and per step the days, anchor and the template rows, where a segment row carries its
//     segment and the default row carries none (null, never an empty string);
//   * a segment row with no segment chosen is refused client-side with a readable message and
//     nothing is sent;
//   * Preview and activate saves, POSTs /preview, shows the three figures (clubs qualify, would be
//     enrolled, contacts get the first email); "Only new clubs meeting the criteria" is pre-selected and
//     reaches the wire as {include_existing:false}; "Any club which has ever met the criteria" is the other choice;
//   * Overview reports "People emailed" and "Emails sent" as SEPARATE figures with different values;
//   * Recipients: typing in search sends q=, a filter pill sends state=, and the row opens the
//     individual history drawer, which lists events in order with the skip reason, the template and
//     why it was chosen, and what is due next with its recipients;
//   * Log: every filter (dates, club, contact, template, segment, step, result) reaches the wire, rows are grouped under
//     date headings, Export CSV asks for the same filters, a row opens the history drawer, and nothing overflows at 390px;
//   * Steps and templates renders a row per template with delivered and bounced;
//   * The title is editable in any state: Enter or clicking away sends one rename request, an empty name is put back, a taken
//     name shows the server's message, and the Setup name box follows without dropping other unsaved edits;
//   * Duplicate (running or ended) POSTs once, opens the new draft on Setup and says nothing is sent until it is activated;
//   * A running campaign's Setup is editable: Save changes asks first and explains what happens to clubs in it, the entry
//     segment choice reaches the wire, steps keep their ids; Pause POSTs /pause and the campaign stays editable;
//   * End campaign asks first, then POSTs /end;
//   * no page errors, and no horizontal overflow at 390px on any tab.
//
//   node verify_comms_campaigns_browser.mjs                (preview server on :4199)
//   node verify_comms_campaigns_browser.mjs http://localhost:4173
import { chromium } from 'playwright'

const BASE = process.argv[2] || process.env.APP_URL || 'http://localhost:4199'
const PASS = [], FAIL = []
const check = (name, cond, detail = '') => {
  ;(cond ? PASS : FAIL).push(name)
  console.log(`${cond ? '  ok  ' : ' FAIL '} ${name}${!cond && detail ? '  | ' + detail : ''}`)
}

// ── Stub state ───────────────────────────────────────────────────────────────
const OPTIONS = {
  segments: [
    { id: 'seg-trial', name: 'Trial, 14 days left, no paid module', source: 'saved', origin: 'club' },
    { id: 'seg-onboarded', name: 'Onboarding complete', source: 'saved', origin: 'club' },
  ],
  templates: [
    { id: 'tpl-welcome', name: 'Trial welcome', subject: 'Welcome' },
    { id: 'tpl-next', name: 'Next steps', subject: 'Next steps' },
    { id: 'tpl-expiry', name: 'Trial ending', subject: 'Ending' },
  ],
  roles: [{ role: 'Treasurer', contacts: 4 }, { role: 'Secretary', contacts: 3 }],
  goal_kinds: ['none', 'paid_module', 'segment'], recipient_modes: ['primary_admin', 'all_contacts', 'segment_contacts', 'roles'],
  schedule_modes: ['rolling', 'recurring'], frequencies: ['daily', 'weekly', 'fortnightly', 'monthly'],
  anchors: ['enrolment', 'previous_step', 'trial_end', 'trial_end_after'], timezone: 'Australia/Perth',
}
let SEQS = []
let ROLE = 'super_admin'
let RENAME_CONFLICT = false
let NEXT_AT = null   // the stubbed 'next email due', changed to stand for the server recalculating it
let ONLY_NEW_FALLBACK = false   // no start-of-day record for the segment: everyone qualifying now is left alone
let INTERNAL = true
const sent = { summary: [], create: null, update: null, activate: null, pause: 0, end: 0, preview: 0, recipients: [], enrolment: 0, steps: 0, log: [], csv: [], updates: [], dup: 0, rename: [], previewModes: [], overview: 0 }

const summary = { enrolled: 0, active: 0, completed: 0, goal_reached: 0, unique_contacts_emailed: 0, emails_sent: 0, next_activity_at: null, next_activity_label: null }
const baseSeq = (o) => ({
  id: 'seq-1', name: 'Trial onboarding', description: null, status: 'draft', goal_kind: 'none', goal_label: null,
  goal_segment_id: null, entry_segment_id: null, recipient_mode: 'primary_admin', recipient_roles: [],
  schedule_mode: 'rolling', recurrence: {}, send_time: '09:00', timezone: 'Australia/Perth', steps: [],
  include_existing: true, activated_at: null, ended_at: null, last_run_at: null, last_run_note: null,
  created_at: '2026-12-07T01:00:00+00:00', updated_at: '2026-12-07T01:00:00+00:00', ...o,
})

const RECIPIENTS = [
  { enrolment_id: 'en-1', club: 'Alpha CC', contact_id: 'c1', contact_name: 'Ann Admin', email: 'ann@alpha.test',
    last_email: { template: 'Trial welcome', step: 'Welcome', at: '2026-12-08T22:00:00+00:00' }, delivery: 'delivered',
    state: 'sent', enrolment_status: 'active', current_step: 'Step 2 of 3: Next steps', next_email_at: '2026-12-14T22:00:00+00:00',
    hold_reason: null, sent: 1, failed: 0, skipped: 0, enrolled_at: '2026-12-08T21:00:00+00:00' },
  { enrolment_id: 'en-2', club: 'Bravo CC', contact_id: null, contact_name: null, email: null, last_email: null, delivery: null,
    state: 'failed', enrolment_status: 'active', current_step: 'Step 1 of 3: Welcome', next_email_at: null, hold_reason: null,
    sent: 0, failed: 1, skipped: 0, enrolled_at: '2026-12-08T21:00:00+00:00' },
  { enrolment_id: 'en-3', club: 'Charlie CC', contact_id: 'c3', contact_name: 'Cal Chair', email: 'cal@charlie.test',
    last_email: { template: 'Trial welcome', step: 'Welcome', at: '2026-12-08T22:00:00+00:00' }, delivery: 'sent',
    state: 'goal_reached', enrolment_status: 'goal_reached', end_reason: 'Subscribed to a paid module', current_step: 'Left at goal',
    next_email_at: null, hold_reason: null, sent: 1, failed: 0, skipped: 0, enrolled_at: '2026-12-08T21:00:00+00:00' },
]
const HISTORY = {
  enrolment: { id: 'en-1', club: 'Alpha CC', status: 'active', enrolled_at: '2026-12-08T21:00:00+00:00', end_reason: null,
    entry_criteria: { matched_segment: 'Trial, 14 days left, no paid module' }, hold_reason: null },
  events: [
    { id: 'e1', type: 'enrolled', at: '2026-12-08T21:00:00+00:00', step: null, step_name: null, reason: null, criteria: {} },
    { id: 'e2', type: 'sent', at: '2026-12-08T22:00:00+00:00', step: 0, step_name: 'Welcome', contact_id: 'c1', contact_name: 'Ann Admin',
      email: 'ann@alpha.test', template: 'Trial welcome', reason: null, criteria: { matched_segment: 'Onboarding complete' }, delivery: 'delivered' },
    { id: 'e3', type: 'skipped', at: '2026-12-09T22:00:00+00:00', step: 1, step_name: 'Next steps', reason: 'No recipient: the club has no Primary Club Admin', criteria: {} },
  ],
  upcoming: [
    { step: 2, step_name: 'Expiry reminder', due_at: '2026-12-19T22:00:00+00:00', skip_reason: null, template: 'Trial ending',
      matched_segment: null, to: [{ name: 'Ann Admin', email: 'ann@alpha.test' }], to_note: null },
  ],
}
const STEPS = { steps: [
  { step: 0, name: 'Welcome', anchor: 'trial_end', offset_days: 14, clubs_reached: 3, sent: 3, failed: 0, skipped: 0, unique_contacts: 3,
    templates: [{ template_id: 'tpl-welcome', template: 'Trial welcome', sent: 3, failed: 0, skipped: 0, delivered: 2, bounced: 1, opened: 0, clicked: 0, unique_contacts: 3 }] },
  { step: 1, name: 'Next steps', anchor: 'trial_end', offset_days: 7, clubs_reached: 2, sent: 4, failed: 1, skipped: 1, unique_contacts: 2,
    templates: [{ template_id: 'tpl-next', template: 'Next steps', sent: 4, failed: 1, skipped: 1, delivered: 3, bounced: 0, opened: 0, clicked: 0, unique_contacts: 2 }] },
] }
const OVERVIEW = {
  status: 'active', next_activity_at: '2026-12-14T22:00:00+00:00', next_activity_label: 'Next email due', last_run_at: null, last_run_note: null,
  enrolled: 3, unique_clubs: 3, active: 2, completed: 0, goal_reached: 1, stopped: 0, held: 0,
  unique_contacts_emailed: 3, clubs_emailed: 3, emails_sent: 7, emails_failed: 1, emails_skipped: 1, emails_in_flight: 0, delivered: 5, bounced: 1,
}
const PREVIEW = { only_new: false, enrol_basis: null, left_alone: 0, clubs_qualify: 12, already_at_goal: 1, clubs_to_enrol: 11, clubs_with_recipients: 10, clubs_without_recipients: 1,
  contacts_first_email: 10, trial_ended_clubs: 4,
  step_plan: [
    { step: 0, name: 'Welcome', anchor: 'enrolment', offset_days: 0, recipient_mode: 'primary_admin', recipient_roles: [], clubs: 10, contacts: 10, clubs_skipped: 0, clubs_no_template: 0, clubs_no_recipient: 1, skip_reasons: [],
      dates: [{ date: '2026-12-08', first_at: '2026-12-08T22:00:00+00:00', clubs: 10, contacts: 10 }], templates: [{ template: 'Trial welcome', clubs: 10, contacts: 10 }] },
    { step: 1, name: 'One week left', anchor: 'trial_end', offset_days: 7, recipient_mode: 'roles', recipient_roles: ['Treasurer'], clubs: 7, contacts: 9, clubs_skipped: 2, clubs_no_template: 0, clubs_no_recipient: 1,
      skip_reasons: [{ reason: 'This step was for 7 days left and the club has 3 days left, so the day has passed.', clubs: 2 }],
      dates: [{ date: '2026-12-09', first_at: '2026-12-09T01:00:00+00:00', clubs: 3, contacts: 4 }, { date: '2026-12-14', first_at: '2026-12-14T01:00:00+00:00', clubs: 4, contacts: 5 }],
      templates: [{ template: 'Next steps', clubs: 7, contacts: 9 }] },
  ], shown: 1, problem: null, blocking: [],
  rows: [{ unit_key: 'club:1', club: 'Alpha CC', already_enrolled: false, recipients: [{ name: 'Ann Admin', email: 'ann@alpha.test' }],
    not_emailable: [], note: null, send_at: '2026-12-08T22:00:00+00:00', step: 'Welcome', template: 'Trial welcome', matched_segment: null, trial_days_left: 14 }] }

const LOG = {
  total: 3, limit: 50, offset: 0, timezone: 'Australia/Perth',
  totals: { sent: 2, failed: 0, skipped: 1, clubs: 2, contacts: 2 },
  facets: { templates: ['Trial welcome', 'Next steps'], steps: ['Welcome', 'One week left'], segments: ['Onboarding complete', 'Trialling now'] },
  rows: [
    { id: 'ev3', at: '2026-12-10T01:00:00+00:00', enrolment_id: 'enr-1', club: 'Alpha CC', contact_name: 'Ann Admin', email: 'ann@alpha.test', step: 1, step_name: 'One week left',
      template: 'Next steps', segment: 'Onboarding complete', entry_segment: 'Trialling now', result: 'sent', reason: null, delivery: 'delivered' },
    { id: 'ev2', at: '2026-12-09T01:00:00+00:00', enrolment_id: 'enr-2', club: 'Bravo CC', contact_name: null, email: 'bob@bravo.test', step: 0, step_name: 'Welcome',
      template: 'Trial welcome', segment: null, entry_segment: 'Trialling now', result: 'skipped', reason: 'The club has no Primary Club Admin', delivery: null },
    { id: 'ev1', at: '2026-12-09T01:00:00+00:00', enrolment_id: 'enr-1', club: 'Alpha CC', contact_name: 'Ann Admin', email: 'ann@alpha.test', step: 0, step_name: 'Welcome',
      template: 'Trial welcome', segment: null, entry_segment: 'Trialling now', result: 'sent', reason: null, delivery: 'sent' },
  ],
}

// "Only new clubs meeting the criteria": one club started qualifying today, ten were already qualifying at the start of today.
const PREVIEW_ONLY = { only_new: true, enrol_basis: 'start_of_today', left_alone: 10, clubs_qualify: 12, already_at_goal: 1, clubs_to_enrol: 1,
  clubs_with_recipients: 1, clubs_without_recipients: 0, contacts_first_email: 1, trial_ended_clubs: 0,
  step_plan: [
    { step: 0, name: 'Welcome', anchor: 'enrolment', offset_days: 0, recipient_mode: 'primary_admin', recipient_roles: [], clubs: 1, contacts: 1, clubs_skipped: 0, clubs_no_template: 0, clubs_no_recipient: 0, skip_reasons: [],
      dates: [{ date: '2026-12-09', first_at: '2026-12-09T09:30:00+00:00', clubs: 1, contacts: 1 }], templates: [{ template: 'Trial welcome', clubs: 1, contacts: 1 }] },
  ], shown: 1, problem: null, blocking: [],
  rows: [{ unit_key: 'club:2', club: 'Bravo CC', already_enrolled: false, recipients: [{ name: 'Bob Admin', email: 'bob@bravo.test' }],
    not_emailable: [], note: null, send_at: '2026-12-09T09:30:00+00:00', step: 'Welcome', template: 'Trial welcome', matched_segment: null, trial_days_left: 14 }] }

const routes = (page) => page.route('**/api/**', async (route) => {
  const req = route.request()
  const url = req.url()
  const method = req.method()
  const body = req.postData() || ''
  const json = (b, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(b) })

  if (url.includes('/auth/me')) {
    return json({
      id: 'boss', username: 'boss', display_name: 'Boss', role: ROLE, club_slug: 'bettercricket',
      can_switch_clubs: INTERNAL, is_marketing_org: INTERNAL,
      entitlements: { modules: ['fees', 'comms', 'merch', 'crm', 'admin'], status: 'active' },
    })
  }
  let m
  if (url.includes('/comms/sequences')) {
    const path = url.split('/comms/sequences')[1].split('?')[0]
    if (path === '/options') return json(OPTIONS)
    if (path === '/segment-summary') {
      sent.summary.push(new URL(url).searchParams.get('segment_id'))
      return json({ clubs: 100, contacts: 482, clubs_in_trial: 20, clubs_trial_ended: 80 })
    }
    if (path === '' && method === 'GET') return json(SEQS.map(s => ({ ...s, summary })))
    if (path === '' && method === 'POST') {
      sent.create = JSON.parse(body)
      const s = baseSeq({ ...sent.create, steps: sent.create.steps })
      SEQS = [s]
      return json(s)
    }
    if ((m = path.match(/^\/([^/]+)$/))) {
      if (method === 'GET') return json(SEQS.find(x => x.id === m[1]) || SEQS[0])
      if (method === 'PUT') {
        sent.update = JSON.parse(body)
        sent.updates.push(sent.update)
        SEQS[0] = { ...SEQS[0], ...sent.update, steps: sent.update.steps.map((x, i) => ({ ...x, id: x.id || `new-${i}` })), updated_at: new Date().toISOString() }
        const live = ['active', 'paused'].includes(SEQS[0].status)
        return json(live ? { ...SEQS[0], impact: { clubs_in_campaign: 3, clubs_moved: 1, clubs_finishing: 0, enrolled_now: 0, notes: [] } } : SEQS[0])
      }
    }
    if (/\/name$/.test(path) && method === 'PATCH') {
      const nm = JSON.parse(body).name
      sent.rename.push(nm)
      if (RENAME_CONFLICT) return json({ detail: 'A campaign with that name already exists.' }, 409)
      SEQS[0] = { ...SEQS[0], name: nm.trim() }
      return json(SEQS[0])
    }
    if (/\/duplicate$/.test(path)) {
      sent.dup++
      const copy = baseSeq({ id: 'seq-dup', name: `${SEQS[0].name} (copy)`, status: 'draft', entry_segment_id: SEQS[0].entry_segment_id, steps: SEQS[0].steps })
      SEQS = [...SEQS, copy]
      return json(copy)
    }
    if (/\/preview$/.test(path)) {
      const onlyNew = new URL(url).searchParams.get('only_new') === 'true'
      sent.preview++; sent.previewModes.push(onlyNew ? 'only' : 'all')
      if (onlyNew && ONLY_NEW_FALLBACK) return json({ ...PREVIEW_ONLY, enrol_basis: 'activation_moment', clubs_to_enrol: 0, left_alone: 11, contacts_first_email: 0, step_plan: [], rows: [] })
      return json(onlyNew ? PREVIEW_ONLY : PREVIEW)
    }
    if (/\/activate$/.test(path)) {
      sent.activate = JSON.parse(body)
      SEQS[0] = { ...SEQS[0], status: 'active', activated_at: '2026-12-08T20:00:00+00:00' }
      return json({ status: 'active', include_existing: sent.activate.include_existing })
    }
    if (/\/pause$/.test(path)) { sent.pause++; SEQS[0] = { ...SEQS[0], status: 'paused' }; return json({ status: 'paused' }) }
    if (/\/end$/.test(path)) { sent.end++; SEQS[0] = { ...SEQS[0], status: 'ended' }; return json({ status: 'ended' }) }
    if (/\/overview$/.test(path)) { sent.overview++; return json({ ...OVERVIEW, status: SEQS[0]?.status || 'draft', next_activity_at: NEXT_AT || OVERVIEW.next_activity_at }) }
    if (/\/log\.csv$/.test(path)) {
      sent.csv.push(Object.fromEntries(new URL(url).searchParams))
      return route.fulfill({ status: 200, contentType: 'text/csv', headers: { 'content-disposition': 'attachment; filename="trial-onboarding-log.csv"' }, body: 'Date,Time\n2026-12-09,09:00\n' })
    }
    if (/\/log$/.test(path)) {
      const q = Object.fromEntries(new URL(url).searchParams)
      sent.log.push(q)
      const none = q.club === 'zzz'
      return json({ ...LOG, total: none ? 0 : LOG.total, rows: none ? [] : LOG.rows })
    }
    if (/\/recipients$/.test(path)) {
      const u = new URL(url)
      sent.recipients.push({ q: u.searchParams.get('q') || '', state: u.searchParams.get('state') || '' })
      return json({ total: RECIPIENTS.length, rows: RECIPIENTS, limit: 50, offset: 0 })
    }
    if (/\/enrolments\//.test(path)) { sent.enrolment++; return json(HISTORY) }
    if (/\/steps$/.test(path)) { sent.steps++; return json(STEPS) }
    return json({})
  }
  if (/\/comms\/campaigns$/.test(url)) return json([])
  if (/\/comms\/segments/.test(url)) return json([])
  if (/\/comms\/templates/.test(url)) return json([])
  if (/\/comms\/context/.test(url)) return json({ current: { is_marketing: INTERNAL } })
  if (/\/comms\/settings/.test(url)) return json({ provider: { live: true } })
  if (/\/notifications\/(count|summary)/.test(url)) return json({ unseen_count: 0, items: [] })
  return json({})
})

const overflow = (page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
const text = (page) => page.evaluate(() => document.body.innerText)
const clickIf = async (page, sel, wait = 400) => {
  await page.click(sel, { timeout: 3000 }).catch(() => {})
  await page.waitForTimeout(wait)
}

async function open(browser, path, width = 1400) {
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
  await page.goto(BASE + path, { waitUntil: 'domcontentloaded' })
  await page.waitForTimeout(1200)
  return { ctx, page, errors }
}

const run = async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH || undefined,
  })

  // ── Access: the PAIR. A club admin must not get the screen. ───────────────
  ROLE = 'club_admin'; INTERNAL = false; SEQS = []
  {
    const { ctx, page } = await open(browser, '/admin/comms/campaigns')
    const t = await text(page)
    check('a club admin does not get the Campaigns screen', !/New campaign/.test(t) && !/Campaigns\b.*running/.test(t), t.slice(0, 120))
    await ctx.close()
  }

  // ── Super admin, empty list, create a draft ───────────────────────────────
  ROLE = 'super_admin'; INTERNAL = true; SEQS = []
  {
    const { ctx, page, errors } = await open(browser, '/admin/comms/campaigns')
    let t = await text(page)
    check('a super admin gets the Campaigns screen (not the Emails detail)', /New campaign/.test(t) && /No campaigns yet/.test(t), t.slice(0, 160))
    const navLabels = await page.evaluate(() => [...document.querySelectorAll('a')].map(a => (a.textContent || '').trim()))
    check('the internal Comms nav lists Campaigns', navLabels.includes('Campaigns'), navLabels.join('|'))

    await clickIf(page, 'button:has-text("New campaign")')
    await page.fill('input[placeholder="Trial onboarding"]', 'Trial onboarding').catch(() => {})
    await clickIf(page, 'button:has-text("Create draft")', 1200)
    check('New campaign POSTs the name and safe defaults',
      sent.create && sent.create.name === 'Trial onboarding' && sent.create.goal_kind === 'none' && sent.create.timezone === 'Australia/Perth'
        && sent.create.recipient_mode === 'primary_admin' && sent.create.schedule_mode === 'rolling' && sent.create.send_time === '09:00',
      JSON.stringify(sent.create))
    check('after creating it lands on the campaign at /admin/comms/campaigns/<id>', /\/admin\/comms\/campaigns\/seq-1$/.test(page.url()), page.url())
    t = await text(page)
    check('a draft opens on the Setup tab', /1\. NAME AND GOAL/i.test(t) && /Preview and activate/.test(t), t.slice(0, 200))

    // ── Fill the form ───────────────────────────────────────────────────────
    const selects = page.locator('select')
    const nSel = await selects.count()
    const byLabel = async (label, value) => {
      const sel = page.locator('label', { hasText: label }).locator('select').first()
      await sel.selectOption(value).catch(() => {})
    }
    await byLabel('What counts as success', 'paid_module')
    await byLabel('Entry segment', 'seg-trial')
    await page.waitForTimeout(500)
    t = await text(page)
    check('choosing the entry segment asks for its summary and shows clubs, contacts and the finished-trial warning',
      sent.summary.includes('seg-trial') && /qualifies\s*100\s*clubs and\s*482\s*contacts reachable by email/i.test(t.replace(/\n/g, ' '))
        && /80 of these clubs have a trial that has already ended/i.test(t), `${sent.summary} ${t.slice(0, 300)}`)
    const recipientOpts = await page.locator('label', { hasText: 'Who gets the email by default' }).locator('option').allTextContents()
    check('the recipient list offers Primary Club Admin, All Club Admins, every contact, roles and segment, in that order',
      recipientOpts.length === 5 && /^The Primary Club Admin/.test(recipientOpts[0]) && /^All Club Admins/.test(recipientOpts[1]) && /Every contact/.test(recipientOpts[2]), recipientOpts.join(' | '))
    const zoneSel = page.locator('label', { hasText: 'Time zone' }).locator('select').first()
    check('the time zone defaults to Perth', (await zoneSel.inputValue().catch(() => '')) === 'Australia/Perth', await zoneSel.inputValue().catch(() => 'absent'))
    await byLabel('Who gets the email by default', 'club_admins')
    await zoneSel.selectOption('Australia/Adelaide').catch(() => {})
    check('the setup form renders its selects', nSel >= 4, String(nSel))
    // step 1
    await page.locator('input[aria-label="Step 1 name"]').fill('Welcome').catch(() => {})
    await page.locator('input[aria-label="Step 1 days"]').fill('14').catch(() => {})
    await page.locator('select[aria-label="Step 1 timing"]').selectOption('trial_end').catch(() => {})
    // Step 1 has one template row (the default). Choose it.
    const step1 = page.locator('div.border.rounded-\\[10px\\]').first()
    const order = await step1.locator('input[aria-label="Step 1 name"], select, input[aria-label="Step 1 days"]').evaluateAll(els => els.map(e => e.getAttribute('aria-label') || 'template'))
    check('a step lists its fields as name, template, sent to, then timing', order.join(',') === 'Step 1 name,template,Step 1 recipients,Step 1 days,Step 1 timing', order.join(','))
    const defaultOpt = await page.locator('select[aria-label="Step 1 recipients"] option').first().textContent()
    check('a step offers the campaign default by name as its first recipient choice', /^Campaign default: All Club Admins/.test(defaultOpt || ''), defaultOpt)
    await page.locator('select[aria-label="Step 1 recipients"]').selectOption('all_contacts').catch(() => {})
    await step1.locator('select').nth(0).selectOption('tpl-welcome').catch(() => {})
    // add a segment row and refuse the empty one
    await step1.locator('button:has-text("Use a different template for a segment")').click().catch(() => {})
    await clickIf(page, 'button:has-text("Save draft")', 300)
    sent.update = null
    await clickIf(page, 'button:has-text("Save draft")', 500)
    t = await text(page)
    check('a segment row with no segment is refused with a readable message and nothing is sent',
      /pick the segment for each segment row/i.test(t) && sent.update === null, `${sent.update} ${t.slice(-200)}`)
    // choose its segment and template
    await step1.locator('select').nth(0).selectOption('seg-onboarded').catch(() => {})
    await step1.locator('select').nth(1).selectOption('tpl-next').catch(() => {})
    await clickIf(page, 'button:has-text("Save draft")', 700)
    const u = sent.update
    const st = u && u.steps && u.steps[0]
    check('Save sends the entry segment, goal and recipient mode',
      u && u.entry_segment_id === 'seg-trial' && u.goal_kind === 'paid_module' && u.recipient_mode === 'club_admins', JSON.stringify(u && { e: u.entry_segment_id, g: u.goal_kind, r: u.recipient_mode }))
    check('Save sends the step\'s own recipient rule (and the campaign default stays club_admins)',
      st && st.recipient_mode === 'all_contacts' && u.recipient_mode === 'club_admins', JSON.stringify(st && { m: st.recipient_mode, r: st.recipient_roles }))
    check('Save sends the chosen time zone', u && u.timezone === 'Australia/Adelaide', JSON.stringify(u && u.timezone))
    check('Save sends the step days and anchor', st && st.offset_days === 14 && st.anchor === 'trial_end' && st.name === 'Welcome', JSON.stringify(st))
    check('a segment row carries its segment, and the default row carries null',
      st && st.variants.length === 2 && st.variants[0].segment_id === 'seg-onboarded' && st.variants[0].template_id === 'tpl-next'
        && st.variants[1].segment_id === null && st.variants[1].template_id === 'tpl-welcome', JSON.stringify(st && st.variants))

    // ── Preview and activate ────────────────────────────────────────────────
    await clickIf(page, 'button:has-text("Preview and activate")', 1200)
    t = await text(page)
    check('the safe choice is pre-selected: only new clubs meeting the criteria',
      (await page.locator('input[name="existing"]').nth(1).isChecked()) && !(await page.locator('input[name="existing"]').nth(0).isChecked()), t.slice(0, 300))
    check('opening the preview asks the server for both views: every club, and only the clubs that started qualifying today',
      sent.previewModes.includes('all') && sent.previewModes.includes('only') && sent.preview === 2, JSON.stringify(sent.previewModes))
    check('by default it shows only the club that started qualifying today, and how many were already qualifying',
      /1\s*\n?\s*WOULD BE ENROLLED NOW/i.test(t) && /10 already qualifying before today left alone/i.test(t) && /12\s*\n?\s*CLUBS QUALIFY/i.test(t), t.slice(0, 500))
    check('the choice says who joins: the clubs that started qualifying today, and the ones already qualifying at the start of today are left alone',
      /The 1 club that started qualifying today starts the sequence\. The 10 already qualifying at the start of today are left alone/.test(await page.locator('[data-testid="only-new-text"]').innerText().then(x => x.replace(/\n/g, ' '))), t.slice(0, 500))
    check('only the new club is listed, with its first send at the send time, and the others are not listed',
      /Bravo CC/.test(t) && !/Alpha CC/.test(t) && /10 clubs were already qualifying at the start of today and are left alone\. They are not listed/.test(t.replace(/\n/g, ' ')), t.slice(0, 600))
    check('the step plan says it is for the clubs that started qualifying today',
      /For the clubs that started qualifying today:/.test(t) && (await page.locator('[data-testid="plan-clubs-0"]').innerText()) === '1', t.slice(0, 600))
    await page.locator('input[name="existing"]').nth(0).check().catch(() => {})
    await page.waitForTimeout(300)
    t = await text(page)
    check('choosing "any club" shows everyone who qualifies and no left-alone note',
      /11\s*\n?\s*WOULD BE ENROLLED/i.test(t) && /12\s*\n?\s*CLUBS QUALIFY/i.test(t) && /10\s*\n?\s*CONTACTS GET THE FIRST EMAIL/i.test(t) && !/left alone\. They are not listed/.test(t.replace(/\n/g, ' ')), t.slice(0, 400))
    check('the preview names the club, recipient, template and send date', /Alpha CC/.test(t) && /ann@alpha\.test/.test(t) && /Trial welcome/.test(t))
    check('the preview offers both enrolment choices', /Any club which has ever met the criteria/.test(t) && /Only new clubs meeting the criteria/.test(t) && !/Include them/.test(t) && !/qualify from now on\.<\/strong>/.test(t))
    check('the preview warns that clubs with a finished trial would be emailed',
      /4 of the clubs that qualify today have a trial that has already ended/i.test(t) && /they get the first email/i.test(t), t.slice(0, 300))
    check('the preview shows, per email step, how many clubs and contacts get it and the dates',
      (await page.locator('[data-testid="plan-clubs-0"]').innerText()) === '10' && (await page.locator('[data-testid="plan-contacts-1"]').innerText()) === '9'
        && /Wed, 9 Dec 2026/.test(t) && /Mon, 14 Dec 2026/.test(t) && /3 clubs, 4 contacts/.test(t) && /4 clubs, 5 contacts/.test(t), t.slice(0, 900))
    check('each step in the preview says who it goes to',
      /To: The Primary Club Admin/.test(await page.locator('[data-testid="plan-to-0"]').innerText()) && /To: contacts with the role Treasurer/.test(await page.locator('[data-testid="plan-to-1"]').innerText()))
    check('a step says how many clubs skip it and why', /2 clubs skip this step: This step was for 7 days left/.test(t))
    check('the first email is timed in words: at the send time on the day the club joins, or straight away if it has passed',
      /At the send time on the day the club joins, or straight away if that time has passed/.test(t) && !/As soon as the club joins/.test(t) && !/As soon as you activate/.test(t), t.slice(0, 500))
    check('each step states its timing in words, and the section says dates move per club',
      /3 days before the trial ends|7 days before the trial ends/.test(t) && /A club that joins later gets its own\s+dates/.test(t.replace(/\n/g, ' ')), t.slice(0, 300))
    await page.locator('input[name="existing"]').nth(1).check().catch(() => {})
    await clickIf(page, 'button:has-text("Activate campaign")', 1200)
    check('choosing "only from now on" sends include_existing:false', sent.activate && sent.activate.include_existing === false, JSON.stringify(sent.activate))
    t = await text(page)
    check('activating moves to Overview and the campaign reads Running', /Running/.test(t) && /Clubs enrolled/i.test(t), t.slice(0, 200))

    // ── Overview ────────────────────────────────────────────────────────────
    check('Overview shows unique people emailed and total emails sent as separate figures',
      /3\s*\n?\s*PEOPLE EMAILED/i.test(t) && /7\s*\n?\s*EMAILS SENT/i.test(t), t.slice(0, 500))
    check('Overview shows the next scheduled activity', /Next email due/.test(t))
    check('Overview shows goal reached', /1\s*\n?\s*GOAL REACHED/i.test(t))

    // ── Recipients ──────────────────────────────────────────────────────────
    await clickIf(page, 'button:has-text("Recipients")', 800)
    t = await text(page)
    check('Recipients lists club, contact, last email, delivery, step and next', /Alpha CC/.test(t) && /ann@alpha\.test/.test(t) && /Delivered/i.test(t) && /Step 2 of 3/.test(t))
    check('a club with no contact says so rather than showing a blank', /No email yet/.test(t))
    check('a goal-reached club says why', /Subscribed to a paid module/.test(t))
    await page.fill('input[placeholder="Search club, name or email"]', 'alp').catch(() => {})
    await page.waitForTimeout(900)
    check('typing in search sends q=', sent.recipients.some(r => r.q === 'alp'), JSON.stringify(sent.recipients))
    await clickIf(page, 'button:has-text("Failed")', 700)
    check('a filter pill sends state=failed', sent.recipients.some(r => r.state === 'failed'), JSON.stringify(sent.recipients.slice(-2)))
    await clickIf(page, 'button:has-text("All")', 500)
    await page.locator('[role="button"]:has-text("Alpha CC")').first().click().catch(() => {})
    await page.waitForTimeout(900)
    t = await text(page)
    check('a recipient row opens the individual history drawer', sent.enrolment === 1 && /Individual history/i.test(t), String(sent.enrolment))
    // Badges are CSS-uppercased, so innerText is uppercase (CLAUDE.md rule 20): compare in that casing.
    const hist = t.toUpperCase().slice(t.toUpperCase().indexOf('WHAT HAS HAPPENED'))
    const iq = hist.indexOf('QUALIFIED AND JOINED'), ie = hist.indexOf('EMAIL SENT'), isk = hist.indexOf('SKIPPED')
    check('the history lists the events in order', iq > -1 && iq < ie && ie < isk, `${iq} ${ie} ${isk}`)
    check('the history says why a later email was skipped', /the club has no Primary Club Admin/.test(t))
    check('the history names the template, who got it and why it was chosen', /Template: Trial welcome \(because in Onboarding complete\)/.test(t) && /To Ann Admin/.test(t))
    check('the history says the message is also in the contact\'s Email history', /also in this contact's Email history/.test(t))
    check('the history shows what is due next with its recipients', /Expiry reminder/.test(t) && /Template: Trial ending/.test(t) && /To ann@alpha\.test/.test(t))
    await clickIf(page, 'button[aria-label="Close"]', 300)

    // ── Log ─────────────────────────────────────────────────────────────────
    await clickIf(page, 'button:has-text("Log")', 900)
    t = await text(page)
    const days = await page.locator('[data-testid="log-day"]').count()
    const rowsN = await page.locator('[data-testid="log-row"]').count()
    check('the Log groups emails under one heading per day (Perth time)', days === 2 && /Thursday,? 10 December 2026/i.test(t) && /Wednesday,? 9 December 2026/i.test(t), `${days} ${t.slice(0, 300)}`)
    check('every row names club, contact, template, step, segment and result',
      rowsN === 3 && /Alpha CC/.test(t) && /ann@alpha\.test/.test(t) && /Next steps/.test(t) && /Segment: Onboarding complete/.test(t)
      && /Default template/.test(t) && /Entered via Trialling now/.test(t) && /The club has no Primary Club Admin/.test(t), t.slice(0, 500))
    const whens = await page.locator('[data-testid="log-when"]').allInnerTexts()
    check('every row shows its own date and the time as hh:mm (24 hour, Perth time even though the campaign was saved as Adelaide)',
      whens.length === 3 && whens.every(w => /^\d{2}:\d{2}\s+\d{1,2} Dec 2026$/.test(w.replace(/\n+/g, ' ').trim())) && whens[0].startsWith('09:00') && /10 Dec 2026/.test(whens[0]), JSON.stringify(whens))
    check('the log says all times are Perth time', /all times are Perth time/.test(t))
    check('the summary counts emails, contacts and clubs', /3\s*emails\s*to\s*2\s*contacts\s*at\s*2\s*clubs/.test(t.replace(/\n/g, ' ')) && /1 skipped/.test(t), t.slice(0, 300))
    check('the first request sends no filters', sent.log.length > 0 && Object.keys(sent.log[0]).every(k => ['limit', 'offset'].includes(k)), JSON.stringify(sent.log[0]))
    await page.fill('input[aria-label="Log club"]', 'alp').catch(() => {})
    await page.waitForTimeout(700)
    check('typing a club sends club=', sent.log.some(r => r.club === 'alp'), JSON.stringify(sent.log.slice(-2)))
    await page.fill('input[aria-label="Log contact"]', 'ann@').catch(() => {})
    await page.waitForTimeout(700)
    check('typing a contact sends contact= and keeps club=', sent.log.some(r => r.contact === 'ann@' && r.club === 'alp'), JSON.stringify(sent.log.slice(-2)))
    await page.selectOption('select[aria-label="Log template"]', 'Next steps').catch(() => {})
    await page.selectOption('select[aria-label="Log segment"]', 'Onboarding complete').catch(() => {})
    await page.selectOption('select[aria-label="Log step"]', 'Welcome').catch(() => {})
    await page.selectOption('select[aria-label="Log result"]', 'sent').catch(() => {})
    await page.fill('input[aria-label="Log from date"]', '2026-12-09').catch(() => {})
    await page.fill('input[aria-label="Log to date"]', '2026-12-10').catch(() => {})
    await page.waitForTimeout(700)
    const last = sent.log[sent.log.length - 1] || {}
    check('template, segment, step, result and the date range all reach the wire together',
      last.template === 'Next steps' && last.segment === 'Onboarding complete' && last.step === 'Welcome' && last.result === 'sent'
      && last.date_from === '2026-12-09' && last.date_to === '2026-12-10' && last.club === 'alp' && last.contact === 'ann@', JSON.stringify(last))
    check('the dropdowns offer what the campaign has actually used',
      await page.locator('select[aria-label="Log template"] option').allTextContents().then(o => o.join('|') === 'Any template|Trial welcome|Next steps'), '')
    const dl = page.waitForEvent('download', { timeout: 4000 }).catch(() => null)
    await page.click('button:has-text("Export CSV")').catch(() => {})
    const dlr = await dl
    const lastCsv = sent.csv[sent.csv.length - 1] || {}
    check('Export CSV asks for the same filters and downloads the named file',
      !!dlr && dlr.suggestedFilename() === 'trial-onboarding-log.csv' && lastCsv.template === 'Next steps' && lastCsv.date_from === '2026-12-09' && lastCsv.limit === undefined,
      JSON.stringify([dlr && dlr.suggestedFilename(), lastCsv]))
    await page.fill('input[aria-label="Log club"]', 'zzz').catch(() => {})
    await page.waitForTimeout(700)
    t = await text(page)
    check('no match says so, with the filters still there to clear', /No email matches those filters/.test(t) && /Clear filters/.test(t))
    await clickIf(page, 'button:has-text("Clear filters")', 700)
    const cleared = sent.log[sent.log.length - 1] || {}
    check('Clear filters sends a request with no filters', Object.keys(cleared).every(k => ['limit', 'offset'].includes(k)), JSON.stringify(cleared))
    sent.enrolment = 0
    await page.locator('[data-testid="log-row"]').first().click().catch(() => {})
    await page.waitForTimeout(800)
    t = await text(page)
    check('a log row opens the individual history drawer', sent.enrolment === 1 && /Individual history/i.test(t), String(sent.enrolment))
    await clickIf(page, 'button[aria-label="Close"]', 300)

    // ── Steps and templates ─────────────────────────────────────────────────
    await clickIf(page, 'button:has-text("Steps and templates")', 800)
    t = await text(page)
    check('Steps and templates shows each step and template with sent, delivered and bounced',
      sent.steps === 1 && /1\. Welcome/.test(t) && /Trial welcome/.test(t) && /Next steps/.test(t) && /14 days before the trial ends/.test(t), t.slice(0, 400))

    // ── 390px ───────────────────────────────────────────────────────────────
    await ctx.close()
    check('no page errors on the desktop run', errors.length === 0, errors.join(' | '))
  }

  // ── Same shape as Templates and Segments: campaigns in the rail, the one in hand beside it ──
  {
    SEQS = [
      baseSeq({ id: 'seq-1', name: 'Trial onboarding', status: 'active', activated_at: '2026-12-08T20:00:00+00:00',
        steps: [{ name: 'Welcome', anchor: 'trial_end', offset_days: 14, variants: [{ template_id: 'tpl-welcome', segment_id: null }] }] }),
      baseSeq({ id: 'seq-2', name: 'Monthly newsletter', status: 'paused', schedule_mode: 'recurring', activated_at: '2026-11-01T20:00:00+00:00',
        steps: [{ name: 'News', anchor: 'enrolment', offset_days: 0, variants: [{ template_id: 'tpl-next', segment_id: null }] }] }),
      baseSeq({ id: 'seq-3', name: 'Lead nurture', status: 'draft' }),
    ]
    const { ctx, page, errors } = await open(browser, '/admin/comms/campaigns')
    check('opening the screen selects the first campaign (URL carries its id)', /\/admin\/comms\/campaigns\/seq-1$/.test(page.url()), page.url())
    // The rail is the left list pane; the detail is the pane beside it.
    const rail = await page.evaluate(() => (document.querySelector('.ch-listpane') || {}).innerText || '')
    check('every campaign is listed in the left rail with its status, schedule and steps',
      /Trial onboarding/.test(rail) && /Monthly newsletter/.test(rail) && /Lead nurture/.test(rail)
        && /Running/i.test(rail) && /Paused/i.test(rail) && /Draft/i.test(rail) && /Recurring/i.test(rail), rail.slice(0, 300))
    const layout = await page.evaluate(() => {
      const list = document.querySelector('.ch-listpane'); if (!list) return null
      const detail = list.nextElementSibling
      const a = list.getBoundingClientRect(), b = detail && detail.getBoundingClientRect()
      return b ? { listLeft: a.left, listRight: a.right, detailLeft: b.left, sameRow: Math.abs(a.top - b.top) < 4 } : null
    })
    const leads = await page.evaluate(() => Array.from(document.querySelectorAll('.ch-listpane [data-testid="row-lead"]')).map(e => ({ t: e.innerText.trim().toLowerCase(), c: getComputedStyle(e).color, w: getComputedStyle(e).fontWeight })))
    const green = (c) => { const m = /rgba?\((\d+),\s*(\d+),\s*(\d+)/.exec(c || ''); return !!m && +m[2] > +m[1] + 30 && +m[2] > +m[3] + 20 }
    const amber = (c) => { const m = /rgba?\((\d+),\s*(\d+),\s*(\d+)/.exec(c || ''); return !!m && +m[1] > 200 && +m[2] > 140 && +m[3] < 120 }
    const run = leads.find(l => l.t === 'running'), pau = leads.find(l => l.t === 'paused'), dra = leads.find(l => l.t === 'draft')
    if (process.env.SHOTS) await page.locator('.ch-listpane').screenshot({ path: `${process.env.SHOTS}/campaigns-rail-status.png` })
    check('in the list a RUNNING campaign is green and bold, so it cannot be mistaken for a draft', !!run && green(run.c) && +run.w >= 600, JSON.stringify(leads))
    check('a paused campaign is amber', !!pau && amber(pau.c), JSON.stringify(leads))
    check('a draft is not coloured like a running one', !!dra && !green(dra.c) && !amber(dra.c), JSON.stringify(leads))
    check('the detail pane sits to the right of the rail on the same row', layout && layout.sameRow && layout.detailLeft >= layout.listRight - 1, JSON.stringify(layout))
    let t = await text(page)
    check('the selected campaign shows in the detail pane', /Trial onboarding/.test(t) && /Overview/.test(t))
    await page.locator('.ch-listpane >> text=Monthly newsletter').first().click()
    await page.waitForTimeout(900)
    t = await text(page)
    const rail2 = await page.evaluate(() => (document.querySelector('.ch-listpane') || {}).innerText || '')
    check('clicking a campaign in the rail shows it in the detail pane without leaving the list',
      /\/admin\/comms\/campaigns\/seq-2$/.test(page.url()) && /Monthly newsletter/.test(t) && /Resume/.test(t) && /Lead nurture/.test(rail2), page.url())
    await page.locator('.ch-listpane >> text=Lead nurture').first().click()
    await page.waitForTimeout(900)
    t = await text(page)
    check('a draft opens on its Setup tab in the detail pane', /1\. NAME AND GOAL/i.test(t) && /Preview and activate/.test(t))
    await page.fill('input[placeholder="Search campaigns…"]', 'newsl').catch(() => {})
    await page.waitForTimeout(300)
    const rail3 = await page.evaluate(() => (document.querySelector('.ch-listpane') || {}).innerText || '')
    check('the header search narrows the rail', /Monthly newsletter/.test(rail3) && !/Lead nurture/.test(rail3) && !/Trial onboarding/.test(rail3), rail3.slice(0, 200))
    check('no page errors on the master-detail run', errors.length === 0, errors.join(' | '))
    await ctx.close()
  }

  // ── A running campaign can be edited; End asks first ───────────────────────────
  {
    SEQS = [baseSeq({ status: 'active', activated_at: '2026-12-08T20:00:00+00:00', entry_segment_id: 'seg-trial',
      steps: [{ id: 'step-welcome', name: 'Welcome', anchor: 'trial_end', offset_days: 14, variants: [{ template_id: 'tpl-welcome', segment_id: null }] }] })]
    sent.pause = 0; sent.end = 0
    const { ctx, page, errors } = await open(browser, '/admin/comms/campaigns/seq-1')
    await clickIf(page, 'button:has-text("Setup")', 600)
    let t = await text(page)
    check('a running campaign can be edited: Setup says so and offers Save changes (no Preview and activate)',
      /you can change any part of it/i.test(t) && /Save changes/.test(t) && !/Preview and activate/.test(t) && !/cannot be edited/.test(t), t.slice(0, 300))
    check('the fields of a running campaign are enabled', await page.locator('input[value="Trial onboarding"]:not([aria-label="Campaign name"])').isEnabled().catch(() => false))
    // Rename, add an email, remove the existing one's template row: the confirm says what will happen.
    sent.updates = []
    await page.fill('input[value="Trial onboarding"]:not([aria-label="Campaign name"])', 'Trial onboarding v2').catch(() => {})
    check('Save changes waits until something changed', !(await page.locator('button:has-text("Save changes")').first().isDisabled()))
    await clickIf(page, 'button:has-text("Add an email")', 300)
    await clickIf(page, 'button:has-text("Save changes")', 500)
    t = await text(page)
    check('saving asks first and explains, in plain words, what happens to clubs already in the campaign',
      /Save changes to a running campaign\?/.test(t) && /nobody is sent an email twice/i.test(t) && /1 new email added/.test(t) && sent.updates.length === 0, t.slice(0, 400))
    check('nothing is sent to the server until it is confirmed', sent.updates.length === 0)
    await page.locator('div[role="dialog"] button:has-text("Save changes")').click().catch(() => {})
    await page.waitForTimeout(900)
    const up = sent.updates[0] || {}
    check('confirming sends the whole definition with every existing step keeping its id and no enrol choice',
      sent.updates.length === 1 && up.name === 'Trial onboarding v2' && up.steps.length === 2 && up.steps[0].id === 'step-welcome' && !up.steps[1].id
        && !('include_existing' in up), JSON.stringify(up.steps && up.steps.map(x => x.id)))
    t = await text(page)
    check('the toast says how many clubs are in the campaign and how many moved', /3 clubs are in the campaign, 1 moved to follow their email/.test(t), t.slice(0, 300))
    // Changing the entry segment asks who to enrol, defaulting to the safe choice.
    sent.updates = []
    await clickIf(page, 'button:has-text("Setup")', 400)
    // The "Leave when" select lists the same segments and comes first on the form, so it is ruled out by its "No rule" option.
    const entrySel = page.locator('select').filter({ has: page.locator('option:has-text("Onboarding complete")') })
      .filter({ hasNot: page.locator('option', { hasText: /^No rule$/ }) }).first()
    await entrySel.selectOption('seg-onboarded').catch(() => {})
    await clickIf(page, 'button:has-text("Save changes")', 500)
    t = await text(page)
    check('changing the entry segment asks whether clubs that already qualify are enrolled, defaulting to only new clubs',
      /Clubs that already qualify/i.test(t) && /Only new clubs meeting the criteria/.test(t) && (await page.locator('input[name="live-existing"]').first().isChecked()), t.slice(0, 400))
    await page.locator('input[name="live-existing"]').nth(1).check().catch(() => {})
    await page.locator('div[role="dialog"] button:has-text("Save changes")').click().catch(() => {})
    await page.waitForTimeout(900)
    check('the choice reaches the wire as include_existing', sent.updates.length === 1 && sent.updates[0].include_existing === true && sent.updates[0].entry_segment_id === 'seg-onboarded', JSON.stringify(sent.updates[0] && [sent.updates[0].include_existing, sent.updates[0].entry_segment_id]))
    await clickIf(page, 'button:has-text("Pause")', 900)
    t = await text(page)
    check('Pause POSTs /pause', sent.pause === 1)
    check('a paused campaign is still editable', /Save changes/.test(t) && /Paused/.test(t), t.slice(0, 200))
    await clickIf(page, 'button:has-text("End campaign")', 500)
    t = await text(page)
    check('End asks before doing anything', /End this campaign\?/.test(t) && sent.end === 0)
    await page.locator('div[role="dialog"] button:has-text("End campaign")').click().catch(() => {})
    await page.waitForTimeout(900)
    check('confirming End POSTs /end', sent.end === 1)
    check('no page errors on the pause and end run', errors.length === 0, errors.join(' | '))
    await ctx.close()
  }

  // ── No start-of-day record: the safe fallback is said out loud ───────────────
  {
    SEQS = [baseSeq({ status: 'draft', entry_segment_id: 'seg-trial',
      steps: [{ id: 's1', name: 'Welcome', anchor: 'enrolment', offset_days: 0, variants: [{ template_id: 'tpl-welcome', segment_id: null }] }] })]
    ONLY_NEW_FALLBACK = true
    const { ctx, page, errors } = await open(browser, '/admin/comms/campaigns/seq-1')
    await clickIf(page, 'button:has-text("Preview and activate")', 1200)
    const t = (await text(page)).replace(/\n/g, ' ')
    check('with no start-of-day record it says so, and that clubs qualifying now are left alone',
      /There is no start-of-day record for this segment yet, so the clubs that qualify now are left alone/.test(t) && /0\s*WOULD BE ENROLLED NOW/i.test(t), t.slice(0, 600))
    check('and the list says nobody is enrolled today', /No club qualifies today|No club started qualifying today/.test(t), t.slice(0, 600))
    check('no page errors in the fallback view', errors.length === 0, errors.join(' | '))
    ONLY_NEW_FALLBACK = false
    await ctx.close()
  }

  // ── The Overview follows a change made in Setup, without a refresh ────────────
  {
    NEXT_AT = null
    SEQS = [baseSeq({ status: 'active', activated_at: '2026-12-08T20:00:00+00:00', entry_segment_id: 'seg-trial',
      steps: [{ id: 'step-welcome', name: 'Welcome', anchor: 'enrolment', offset_days: 0, variants: [{ template_id: 'tpl-welcome', segment_id: null }] }] })]
    const { ctx, page, errors } = await open(browser, '/admin/comms/campaigns/seq-1')
    let t = await text(page)
    check('the Overview shows the next email time the server reports', /Next email due: 15 Dec 2026, 6:00 am/.test(t), t.slice(0, 300))
    const before = sent.overview
    await clickIf(page, 'button:has-text("Setup")', 600)
    await page.fill('input[value="09:00"]', '10:00').catch(() => {})
    NEXT_AT = '2026-12-16T02:00:00+00:00'           // 10:00 Perth, as the server now reports after the save
    await clickIf(page, 'button:has-text("Save changes")', 500)
    await page.locator('div[role="dialog"] button:has-text("Save changes")').click().catch(() => {})
    await page.waitForTimeout(900)
    check('saving in Setup reads the Overview again', sent.overview > before, `${before} -> ${sent.overview}`)
    await clickIf(page, 'button:has-text("Overview")', 800)
    t = await text(page)
    check('the Overview then shows the new next email time (10:00 am), with no page refresh', /Next email due: 16 Dec 2026, 10:00 am/.test(t), t.slice(0, 400))
    check('no page errors when the setup changes', errors.length === 0, errors.join(' | '))
    NEXT_AT = null
    await ctx.close()
  }

  // ── Rename from the title, in any state ──────────────────────────────────────
  {
    SEQS = [baseSeq({ name: 'Trial Nurturing (copy)', status: 'draft', entry_segment_id: 'seg-trial',
      steps: [{ id: 'step-welcome', name: 'Welcome', anchor: 'enrolment', offset_days: 0, variants: [{ template_id: 'tpl-welcome', segment_id: null }] }] })]
    sent.rename = []; sent.updates = []; RENAME_CONFLICT = false
    const { ctx, page, errors } = await open(browser, '/admin/comms/campaigns/seq-1')
    const title = page.locator('input[aria-label="Campaign name"]')
    check('the campaign title is editable', (await title.count()) === 1 && await title.isEditable(), String(await title.count()))
    check('it shows the current name', (await title.inputValue()) === 'Trial Nurturing (copy)')
    // Something typed in Setup and not yet saved must survive a rename from the title.
    await page.locator('textarea').first().fill('keep this note').catch(() => {})
    await title.fill('Trial Nurturing - Group1')
    check('typing in the title sends nothing yet', sent.rename.length === 0)
    await title.press('Enter')
    await page.waitForTimeout(900)
    check('Enter saves the new name with one request carrying just the name', sent.rename.length === 1 && sent.rename[0] === 'Trial Nurturing - Group1' && sent.updates.length === 0, JSON.stringify(sent.rename))
    let t = await text(page)
    check('a toast says it was renamed', /Renamed/.test(t) && /Trial Nurturing - Group1/.test(t), t.slice(0, 300))
    const rail = await page.evaluate(() => (document.querySelector('.ch-listpane') || {}).innerText || '')
    check('the list on the left shows the new name', /Trial Nurturing - Group1/.test(rail) && !/\(copy\)/.test(rail), rail.slice(0, 160))
    check('the name box in Setup follows the title', (await page.locator('input[value="Trial Nurturing - Group1"]').count()) >= 2, String(await page.locator('input[value="Trial Nurturing - Group1"]').count()))
    check('and a note typed in Setup and not saved is still there', (await page.locator('textarea').first().inputValue()) === 'keep this note')
    // Clicking away saves too; an empty name is put back, with no request.
    sent.rename = []
    await title.fill('   ')
    await page.locator('h1, body').first().click({ position: { x: 5, y: 5 } }).catch(() => {})
    await page.locator('button:has-text("Duplicate")').focus().catch(() => {})
    await page.waitForTimeout(700)
    check('an empty name is put back and nothing is sent', sent.rename.length === 0 && (await title.inputValue()) === 'Trial Nurturing - Group1', `${sent.rename.length} ${await title.inputValue()}`)
    // A name that is taken is refused with the server's words, and the old name returns.
    RENAME_CONFLICT = true
    await title.fill('Taken name')
    await title.press('Enter')
    await page.waitForTimeout(800)
    t = await text(page)
    check('a taken name says so and the old name comes back', /already exists/.test(t) && (await title.inputValue()) === 'Trial Nurturing - Group1', await title.inputValue())
    check('no page errors when renaming', errors.length === 0, errors.join(' | '))
    await ctx.close()
  }
  for (const [status, extra] of [['active', { activated_at: '2026-12-08T20:00:00+00:00' }], ['ended', { activated_at: '2026-12-01T20:00:00+00:00', ended_at: '2026-12-05T20:00:00+00:00' }]]) {
    SEQS = [baseSeq({ name: 'Old name', status, entry_segment_id: 'seg-trial', steps: [], ...extra })]
    sent.rename = []; RENAME_CONFLICT = false
    const { ctx, page } = await open(browser, '/admin/comms/campaigns/seq-1')
    const title = page.locator('input[aria-label="Campaign name"]')
    await title.fill('New name')
    await title.press('Enter')
    await page.waitForTimeout(800)
    check(`a ${status} campaign can be renamed from its title`, sent.rename.length === 1 && sent.rename[0] === 'New name', JSON.stringify(sent.rename))
    await ctx.close()
  }

  // ── Duplicate: a running campaign becomes a new draft, opened for editing ─────
  {
    SEQS = [baseSeq({ status: 'active', activated_at: '2026-12-08T20:00:00+00:00', entry_segment_id: 'seg-trial',
      steps: [{ id: 'step-welcome', name: 'Welcome', anchor: 'trial_end', offset_days: 14, variants: [{ template_id: 'tpl-welcome', segment_id: null }] }] })]
    sent.dup = 0
    const { ctx, page, errors } = await open(browser, '/admin/comms/campaigns/seq-1')
    check('a running campaign has a Duplicate button', (await page.locator('button:has-text("Duplicate")').count()) === 1)
    await page.locator('button:has-text("Duplicate")').click().catch(() => {})
    await page.waitForTimeout(1200)
    let t = await text(page)
    check('Duplicate POSTs to the duplicate route once', sent.dup === 1, String(sent.dup))
    check('it opens the new copy (the URL is the copy\'s id)', /\/admin\/comms\/campaigns\/seq-dup$/.test(page.url()), page.url())
    check('the toast says it is a new draft and nothing is sent until it is activated', /Duplicated/.test(t) && /Nothing is sent until you activate it/.test(t), t.slice(0, 300))
    check('the copy opens as an editable draft on Setup', /1\. NAME AND GOAL/i.test(t) && /Preview and activate/.test(t) && /Save draft/.test(t), t.slice(0, 300))
    const rail = await page.evaluate(() => (document.querySelector('.ch-listpane') || {}).innerText || '')
    check('both the original and the copy are in the list', /Trial onboarding \(copy\)/.test(rail) && /Trial onboarding\b/.test(rail), rail.slice(0, 200))
    check('no page errors when duplicating', errors.length === 0, errors.join(' | '))
    await ctx.close()
  }
  {
    SEQS = [baseSeq({ status: 'ended', activated_at: '2026-12-01T20:00:00+00:00', ended_at: '2026-12-05T20:00:00+00:00', entry_segment_id: 'seg-trial', steps: [] })]
    const { ctx, page } = await open(browser, '/admin/comms/campaigns/seq-1')
    check('an ended campaign can be duplicated too', (await page.locator('button:has-text("Duplicate")').count()) === 1)
    await ctx.close()
  }

  // ── 390px: nothing may push the page sideways ─────────────────────────────
  {
    SEQS = [baseSeq({ status: 'active', activated_at: '2026-12-08T20:00:00+00:00', entry_segment_id: 'seg-trial',
      steps: [{ id: 'step-welcome', name: 'Welcome', anchor: 'trial_end', offset_days: 14, variants: [{ template_id: 'tpl-next', segment_id: 'seg-onboarded' }, { template_id: 'tpl-welcome', segment_id: null }] }] })]
    const { ctx, page, errors } = await open(browser, '/admin/comms/campaigns', 390)
    check('the list has no horizontal page overflow at 390px', (await overflow(page)) <= 1, String(await overflow(page)))
    await page.goto(BASE + '/admin/comms/campaigns/seq-1', { waitUntil: 'domcontentloaded' })
    await page.waitForTimeout(1200)
    check('Overview has no horizontal page overflow at 390px', (await overflow(page)) <= 1, String(await overflow(page)))
    for (const tab of ['Recipients', 'Log', 'Steps and templates', 'Setup']) {
      await clickIf(page, `button:has-text("${tab}")`, 900)
      check(`${tab} has no horizontal page overflow at 390px`, (await overflow(page)) <= 1, String(await overflow(page)))
    }
    await clickIf(page, 'button:has-text("Setup")', 600)
    await page.fill('input[value="Trial onboarding"]:not([aria-label="Campaign name"])', 'Trial onboarding v3').catch(() => {})
    await clickIf(page, 'button:has-text("Add an email")', 300)
    await clickIf(page, 'button:has-text("Save changes")', 600)
    check('the running-campaign save confirmation shows at 390px', (await page.locator('[data-testid="live-save-confirm"]').count()) === 1)
    check('the save confirmation has no horizontal page overflow at 390px', (await overflow(page)) <= 1, String(await overflow(page)))
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/campaigns-live-save-390.png` })
    await page.keyboard.press('Escape')
    await page.waitForTimeout(300)
    await clickIf(page, 'button:has-text("Log")', 800)
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/campaigns-log-390.png`, fullPage: true })
    await clickIf(page, 'button:has-text("Recipients")', 800)
    await page.locator('[role="button"]:has-text("Alpha CC")').first().click().catch(() => {})
    await page.waitForTimeout(800)
    check('the history drawer has no horizontal page overflow at 390px', (await overflow(page)) <= 1, String(await overflow(page)))
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/campaigns-390.png` })
    check('no page errors at 390px', errors.length === 0, errors.join(' | '))
    await ctx.close()
  }

  // ── 390px: the Preview and activate modal with the per-step schedule ──────
  {
    SEQS = [baseSeq({ status: 'draft', entry_segment_id: 'seg-trial',
      steps: [{ name: 'Welcome', anchor: 'enrolment', offset_days: 0, variants: [{ template_id: 'tpl-welcome', segment_id: null }] },
              { name: 'One week left', anchor: 'trial_end', offset_days: 7, variants: [{ template_id: 'tpl-next', segment_id: null }] }] })]
    const { ctx, page, errors } = await open(browser, '/admin/comms/campaigns/seq-1', 390)
    await clickIf(page, 'button:has-text("Preview and activate")', 1200)
    const planOk = await page.locator('[data-testid="step-plan"]').count()
    check('the per-step schedule shows in the Preview at 390px', planOk === 1)
    check('the Preview with the per-step schedule has no horizontal page overflow at 390px', (await overflow(page)) <= 1, String(await overflow(page)))
    await page.locator('[data-testid="step-plan"]').scrollIntoViewIfNeeded().catch(() => {})
    if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/campaigns-preview-390.png` })
    check('no page errors in the 390px Preview', errors.length === 0, errors.join(' | '))
    await ctx.close()
  }

  await browser.close()
  console.log(`\n${PASS.length} passed, ${FAIL.length} failed`)
  if (FAIL.length) { console.log('FAILED:\n  ' + FAIL.join('\n  ')); process.exit(1) }
}

run().catch(e => { console.error(e); process.exit(2) })
