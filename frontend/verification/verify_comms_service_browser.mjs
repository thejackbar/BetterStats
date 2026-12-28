// BetterComms Campaigns, Marketing and Service types, against the REAL screens with the API stubbed at the network layer.
//
// What is asserted:
//   * Setup shows a Campaign type, Marketing by default with no warning; choosing Service shows the "no promotion" warning,
//     and the type reaches the wire on Save (PUT body category) and in the entry-segment summary request;
//   * the list and the title line say which type each campaign is;
//   * Log: a row sent to the club's other contacts shows why (the fallback sentence), every row carries its type, and a
//     normal row has no fallback line (a PAIR);
//   * Overview and Recipients say how many clubs match the entry criteria but cannot be emailed, and the Recipients
//     panel lists each with its reason; with none, neither appears (a PAIR);
//   * the contact record says an unsubscribed person still receives account and service emails;
//   * no page errors, and no horizontal overflow at 390px on Setup, Log and Recipients.
//
//   node verify_comms_service_browser.mjs                (preview server on :4199)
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
const sent = { contactPatch: [], summaryCats: [], summary: [], create: null, update: null, activate: null, pause: 0, end: 0, preview: 0, recipients: [], enrolment: 0, steps: 0, log: [], csv: [], updates: [], dup: 0, rename: [], previewModes: [], overview: 0 }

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

let UNREACHABLE = { count: 0, shown: 0, rows: [], service: false, problem: null }
const LOG = {
  total: 3, limit: 50, offset: 0, timezone: 'Australia/Perth',
  totals: { sent: 2, failed: 0, skipped: 1, clubs: 2, contacts: 2 },
  facets: { templates: ['Trial welcome', 'Next steps'], steps: ['Welcome', 'One week left'], segments: ['Onboarding complete', 'Trialling now'] },
  rows: [
    { id: 'ev3', at: '2026-12-10T01:00:00+00:00', enrolment_id: 'enr-1', club: 'Alpha CC', contact_name: 'Ann Admin', email: 'ann@alpha.test', step: 1, step_name: 'One week left',
      template: 'Next steps', segment: 'Onboarding complete', entry_segment: 'Trialling now', result: 'sent', reason: 'Sent. The Primary Club Admin (ann@alpha.test) has unsubscribed, so this went to the club\'s other Club Admins.', delivery: 'delivered',
      campaign_type: 'marketing', recipient_fallback: 'The Primary Club Admin (ann@alpha.test) has unsubscribed, so this went to the club\'s other Club Admins.' },
    { id: 'ev2', at: '2026-12-09T01:00:00+00:00', enrolment_id: 'enr-2', club: 'Bravo CC', contact_name: null, email: 'bob@bravo.test', step: 0, step_name: 'Welcome',
      template: 'Trial welcome', segment: null, entry_segment: 'Trialling now', result: 'skipped', reason: 'The club has no Primary Club Admin', delivery: null, campaign_type: 'marketing', recipient_fallback: null },
    { id: 'ev1', at: '2026-12-09T01:00:00+00:00', enrolment_id: 'enr-1', club: 'Alpha CC', contact_name: 'Ann Admin', email: 'ann@alpha.test', step: 0, step_name: 'Welcome',
      template: 'Trial welcome', segment: null, entry_segment: 'Trialling now', result: 'sent', reason: 'Sent.', delivery: 'sent', campaign_type: 'service', recipient_fallback: null },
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
      sent.summaryCats.push(new URL(url).searchParams.get('category'))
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
    if (/\/cannot-be-emailed$/.test(path)) return json(UNREACHABLE)
    if (/\/recipients$/.test(path)) {
      const u = new URL(url)
      sent.recipients.push({ q: u.searchParams.get('q') || '', state: u.searchParams.get('state') || '' })
      return json({ total: RECIPIENTS.length, rows: RECIPIENTS, limit: 50, offset: 0 })
    }
    if (/\/enrolments\//.test(path)) { sent.enrolment++; return json(HISTORY) }
    if (/\/steps$/.test(path)) { sent.steps++; return json(STEPS) }
    return json({})
  }
  if (/\/comms\/contacts\/c-1$/.test(url) && method === 'PATCH') { sent.contactPatch.push(JSON.parse(body)); return json({ ok: true }) }
  if (/\/comms\/contacts(\?|$)/.test(url) && method === 'GET') {
    return json({ stats: { total: 1, subscribed: 0, unsubscribed: 1 }, contacts: [{ id: 'c-1', email: 'ann@alpha.test', name: 'Ann Admin', subscribed: false, unsubscribed_at: '2026-12-01T00:00:00+00:00', club: 'Alpha CC', tags: [], source: 'admin' }] })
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
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM_PATH || undefined })
  ROLE = 'super_admin'; INTERNAL = true

  // ── Setup: the type, its warning, and what reaches the wire ───────────────
  SEQS = [baseSeq({ id: 'seq-1', name: 'Trial Nurturing', category: 'marketing', entry_segment_id: 'seg-trial',
    steps: [{ id: 's1', name: 'Welcome', anchor: 'enrolment', offset_days: 0, recipient_mode: null, recipient_roles: [], variants: [{ template_id: 'tpl-welcome', segment_id: null }] }] }),
    baseSeq({ id: 'seq-2', name: 'Service Only', category: 'service', entry_segment_id: 'seg-trial', steps: [] })]
  {
    const { ctx, page, errors } = await open(browser, '/admin/comms/campaigns/seq-1')
    await clickIf(page, 'button:has-text("Setup")', 800)
    let t = await text(page)
    const sel = page.locator('[data-testid="campaign-type"]')
    check('Setup shows a Campaign type, Marketing by default', (await sel.inputValue().catch(() => '')) === 'marketing', await sel.inputValue().catch(() => 'absent'))
    check('Marketing has no "no promotion" warning', (await page.locator('[data-testid="service-warning"]').count()) === 0)
    check('Marketing explains the fallback for an unsubscribed admin', /goes to the club's other Club\s+Admins instead, then to the club's other contacts/i.test(t.replace(/\n/g, ' ')), t.slice(0, 200))
    check('the list says which type each campaign is', /marketing\s*·\s*rolling/i.test(t) && /service\s*·\s*rolling/i.test(t), t.slice(300, 700))
    await sel.selectOption('service')
    await page.waitForTimeout(500)
    t = await text(page)
    check('choosing Service shows the "no promotion" warning', (await page.locator('[data-testid="service-warning"]').count()) === 1 && /No promotion in a Service campaign/i.test(t) && /recorded/i.test(t), t.slice(0, 200))
    check('the entry-segment summary is asked again under the Service gate', sent.summaryCats.includes('service') && sent.summaryCats.includes('marketing'), sent.summaryCats.join(','))
    check('the title line carries the type', /marketing\s*·\s*rolling/i.test(t))
    // Save (a draft saves straight away)
    await clickIf(page, 'button:has-text("Save")', 800)
    check('the type reaches the wire on Save', sent.update && sent.update.category === 'service', JSON.stringify(sent.update && sent.update.category))
    check('no horizontal overflow on Setup at 1400px', (await overflow(page)) <= 1, String(await overflow(page)))
    check('no page errors on Setup', errors.length === 0, errors.join(' | '))
    await ctx.close()
  }
  {
    const { ctx, page } = await open(browser, '/admin/comms/campaigns/seq-1', 390)
    await clickIf(page, 'button:has-text("Setup")', 800)
    await page.locator('[data-testid="campaign-type"]').selectOption('service').catch(() => {})
    check('no horizontal overflow on Setup (Service) at 390px', (await overflow(page)) <= 1, String(await overflow(page)))
    await ctx.close()
  }

  // ── Log: the fallback sentence and the type on every row ──────────────────
  {
    const { ctx, page, errors } = await open(browser, '/admin/comms/campaigns/seq-1')
    await clickIf(page, 'button:has-text("Log")', 900)
    const t = await text(page)
    const fb = page.locator('[data-testid="log-fallback"]')
    check('a row sent to the other contacts shows why', (await fb.count()) === 1 && /has unsubscribed, so this went to the club's other Club Admins/.test(await fb.first().innerText()), t.slice(0, 300))
    check('a normal row has no fallback line (only the one row has it)', (await page.locator('[data-testid="log-row"]').count()) === 3 && (await fb.count()) === 1)
    check('every row carries its type', (t.match(/marketing/gi) || []).length >= 2 && /service/i.test(t), t.slice(0, 300))
    check('no page errors on Log', errors.length === 0, errors.join(' | '))
    await ctx.close()
  }
  {
    const { ctx, page } = await open(browser, '/admin/comms/campaigns/seq-1', 390)
    await clickIf(page, 'button:has-text("Log")', 900)
    check('no horizontal overflow on Log at 390px', (await overflow(page)) <= 1, String(await overflow(page)))
    await ctx.close()
  }

  // ── Cannot be emailed: a PAIR ─────────────────────────────────────────────
  UNREACHABLE = { count: 0, shown: 0, rows: [], service: false, problem: null }
  {
    const { ctx, page } = await open(browser, '/admin/comms/campaigns/seq-1')
    await clickIf(page, 'button:has-text("Overview")', 800)
    check('with nobody missing, Overview has no cannot-be-emailed line', (await page.locator('[data-testid="unreachable-line"]').count()) === 0)
    await clickIf(page, 'button:has-text("Recipients")', 800)
    check('...and Recipients has no panel', (await page.locator('[data-testid="unreachable-panel"]').count()) === 0)
    await ctx.close()
  }
  UNREACHABLE = { count: 2, shown: 2, service: false, problem: null, rows: [
    { unit_key: 'club:c', club: 'Charlie CC', marketing_club_id: 'c', reason_code: 'only_contact_unsubscribed', reason: 'The only contact has unsubscribed, so there is nobody else to email.',
      contacts: [{ name: 'Charlie', email: 'charlie@club.test', why: 'Unsubscribed.' }] },
    { unit_key: 'club:d', club: 'Delta CC', marketing_club_id: 'd', reason_code: 'nobody_reachable', reason: 'Every contact has unsubscribed or cannot be emailed.',
      contacts: [{ name: 'D1', email: 'd1@club.test', why: 'Unsubscribed.' }, { name: 'D2', email: 'd2@club.test', why: 'The address has bounced.' }] } ] }
  {
    const { ctx, page, errors } = await open(browser, '/admin/comms/campaigns/seq-1')
    await clickIf(page, 'button:has-text("Overview")', 900)
    let line = page.locator('[data-testid="unreachable-line"]')
    check('Overview says how many clubs match but cannot be emailed', (await line.count()) === 1 && /2 clubs match the entry criteria but have nobody who can be emailed/.test(await line.innerText()), await line.count() ? await line.innerText() : 'absent')
    await clickIf(page, 'button:has-text("Recipients")', 900)
    const panel = page.locator('[data-testid="unreachable-panel"]')
    check('Recipients has the panel with a count', (await panel.count()) === 1 && /2 clubs match the entry criteria but cannot be emailed/.test(await panel.innerText()), await panel.count() ? await panel.innerText() : 'absent')
    await panel.locator('summary').click()
    const pt = await panel.innerText()
    check('each club is listed with its reason and its people', (await panel.locator('[data-testid="unreachable-row"]').count()) === 2
      && /Charlie CC/.test(pt) && /The only contact has unsubscribed/.test(pt) && /Every contact has unsubscribed or cannot be emailed/.test(pt) && /d2@club.test \(The address has bounced\)/.test(pt), pt)
    check('no horizontal overflow on Recipients at 1400px', (await overflow(page)) <= 1, String(await overflow(page)))
    check('no page errors on Overview and Recipients', errors.length === 0, errors.join(' | '))
    await ctx.close()
  }
  {
    const { ctx, page } = await open(browser, '/admin/comms/campaigns/seq-1', 390)
    await clickIf(page, 'button:has-text("Recipients")', 900)
    await page.locator('[data-testid="unreachable-panel"] summary').click().catch(() => {})
    check('no horizontal overflow on Recipients (panel open) at 390px', (await overflow(page)) <= 1, String(await overflow(page)))
    await ctx.close()
  }

  // ── Contacts in the Comms menu, below Campaigns ───────────────────────────
  {
    const { ctx, page, errors } = await open(browser, '/admin/comms/campaigns')
    const labels = await page.evaluate(() => [...document.querySelectorAll('a')].map(a => (a.textContent || '').trim()))
    const i = labels.indexOf('Campaigns')
    check('the internal Comms menu has Contacts directly below Campaigns', i >= 0 && labels[i + 1] === 'Contacts', labels.join('|'))
    await page.click('a:has-text("Contacts")')
    await page.waitForTimeout(1200)
    check('Contacts opens the contact screen', /\/admin\/comms\/contacts$/.test(page.url()) && /ann@alpha\.test/.test(await text(page)), page.url())
    await page.locator('button', { hasText: /^unsubscribed$/i }).last().click()
    await page.waitForTimeout(500)
    check('the pill resubscribes through PATCH on that contact', sent.contactPatch.length === 1 && sent.contactPatch[0].subscribed === true, JSON.stringify(sent.contactPatch))
    check('no page errors on Contacts', errors.length === 0, errors.join(' | '))
    check('no horizontal overflow on Contacts at 1400px', (await overflow(page)) <= 1, String(await overflow(page)))
    await ctx.close()
  }
  {
    const { ctx, page } = await open(browser, '/admin/comms/contacts', 390)
    check('no horizontal overflow on Contacts at 390px', (await overflow(page)) <= 1, String(await overflow(page)))
    await ctx.close()
  }
  ROLE = 'club_admin'; INTERNAL = false
  {
    const { ctx, page } = await open(browser, '/admin/comms')
    const labels = await page.evaluate(() => [...document.querySelectorAll('a')].map(a => (a.textContent || '').trim()))
    check('a club admin with Comms also sees Contacts in the menu', labels.includes('Contacts'), labels.join('|'))
    await ctx.close()
  }

  await browser.close()
  console.log(`\n${PASS.length} passed, ${FAIL.length} failed`)
  process.exit(FAIL.length ? 1 : 0)
}
run().catch(e => { console.error(e); process.exit(1) })
