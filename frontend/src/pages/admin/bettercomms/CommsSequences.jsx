import { useState, useEffect, useCallback, useRef } from 'react'
import { useParams, useNavigate } from 'react-router-dom'
import { api } from '../../../lib/api'
import BetterCommsLayout from '../../../components/admin/BetterCommsLayout'
import {
  Button, Badge, Note, Empty, Toast, Modal, Drawer, Field, TextInput, TextArea, Select,
  SearchInput, FilterPill, SegButtons, StatCard, TableWrap, TableHead, TableRow, Cell, SectionHeading, Caption,
} from '../../../components/admin/ui'
import { CrudPanes, RecordListPane, DetailPane, RecordTitleRow } from '../clubhouse/crudShell'

// Campaigns: automated email sequences, BetterCricket internal for now.
//
// A campaign joins three things the Comms section already has: a Segment (who),
// Templates (what) and Email (how it is sent and recorded). The server owns every
// rule about timing and stopping; this screen sets the definition and reports on
// what happened. The URL says "campaigns" and the API says "sequences", because
// /admin/comms/:id and /club-admin/comms/campaigns are the Emails screen's single sends.

const DEFAULT_TZ = 'Australia/Perth'
// Send times are picked from these. A campaign saved with another zone keeps it and still lists it.
const ZONES = [
  ['Australia/Perth', 'Perth'], ['Australia/Adelaide', 'Adelaide'], ['Australia/Darwin', 'Darwin'],
  ['Australia/Brisbane', 'Brisbane'], ['Australia/Sydney', 'Sydney and Canberra'],
  ['Australia/Melbourne', 'Melbourne'], ['Australia/Hobart', 'Hobart'],
]

const STATUS_TONE = { draft: 'calm', active: 'ok', paused: 'warn', ended: 'calm' }
const STATUS_LABEL = { draft: 'Draft', active: 'Running', paused: 'Paused', ended: 'Ended' }
// In the campaign list the state word is coloured, so a live campaign is not mistaken for a draft: green while it is running,
// amber while it is paused. Draft and ended stay quiet.
const STATUS_LEAD_COLOR = { active: 'var(--pb-positive-ink)', paused: '#f5b542' }

const GOAL_OPTIONS = [
  { key: 'none', label: 'No goal. The sequence just runs to the end.' },
  { key: 'paid_module', label: 'The club subscribes to a paid module' },
  { key: 'segment', label: 'The club joins a chosen segment' },
]
const RECIPIENT_OPTIONS = [
  { key: 'primary_admin', label: 'The Primary Club Admin' },
  { key: 'club_admins', label: 'All Club Admins (every admin at the club)' },
  { key: 'all_contacts', label: 'Every contact at the club' },
  { key: 'roles', label: 'Contacts with chosen roles' },
  { key: 'segment_contacts', label: 'Only contacts in the entry segment' },
]
const ANCHOR_OPTIONS = [
  { key: 'enrolment', label: 'days after the club joins the campaign' },
  { key: 'previous_step', label: 'days after the previous email' },
  { key: 'trial_end', label: 'days before the trial ends' },
  { key: 'trial_end_after', label: 'days after the trial ended' },
]
const FREQ_OPTIONS = [
  { key: 'daily', label: 'Every day' },
  { key: 'weekly', label: 'Every week' },
  { key: 'fortnightly', label: 'Every fortnight' },
  { key: 'monthly', label: 'Every month' },
]
const WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']

const EVENT_LABEL = {
  enrolled: 'Qualified and joined',
  queued: 'Queued to send',
  sent: 'Email sent',
  failed: 'Send failed',
  skipped: 'Skipped',
  cancelled: 'Cancelled',
  goal_reached: 'Goal reached',
  completed: 'Finished the sequence',
  stopped: 'Stopped',
}
const EVENT_TONE = {
  enrolled: 'accent', queued: 'calm', sent: 'ok', failed: 'block', skipped: 'warn',
  cancelled: 'warn', goal_reached: 'ok', completed: 'calm', stopped: 'calm',
}
const STATE_TONE = { sent: 'ok', waiting: 'calm', skipped: 'warn', failed: 'block', goal_reached: 'accent' }
const STATE_LABEL = { sent: 'Sent', waiting: 'Waiting', skipped: 'Skipped', failed: 'Failed', goal_reached: 'Goal reached' }
const DELIVERY_TONE = { sent: 'calm', delivered: 'ok', bounced: 'block', complained: 'block', rejected: 'block' }
const DELIVERY_LABEL = { sent: 'Sent', delivered: 'Delivered', bounced: 'Bounced', complained: 'Marked as spam', rejected: 'Rejected' }

const RECIPIENT_FILTERS = [
  { key: '', label: 'All' },
  { key: 'sent', label: 'Sent' },
  { key: 'waiting', label: 'Waiting' },
  { key: 'skipped', label: 'Skipped' },
  { key: 'failed', label: 'Failed' },
  { key: 'goal_reached', label: 'Goal reached' },
]

function fmtWhen(iso, tz = DEFAULT_TZ) {
  if (!iso) return ''
  try {
    return new Date(iso).toLocaleString('en-AU', {
      timeZone: tz, day: 'numeric', month: 'short', year: 'numeric', hour: 'numeric', minute: '2-digit',
    })
  } catch {
    return new Date(iso).toLocaleString('en-AU')
  }
}

function fmtDay(iso, tz = DEFAULT_TZ) {
  if (!iso) return ''
  try {
    return new Date(iso).toLocaleString('en-AU', { timeZone: tz, weekday: 'short', day: 'numeric', month: 'short', year: 'numeric', hour: 'numeric', minute: '2-digit' })
  } catch {
    return new Date(iso).toLocaleString('en-AU')
  }
}

function emptyStep(n) {
  return { name: `Email ${n}`, anchor: n === 1 ? 'enrolment' : 'previous_step', offset_days: n === 1 ? 0 : 7, recipient_mode: '', recipient_roles: [], variants: [{ template_id: '', segment_id: '' }] }
}

// What the form edits. Everything the server wants back is in here, so a PUT is this object as it stands.
function formFrom(seq) {
  return {
    name: seq.name || '',
    category: seq.category || 'marketing',
    description: seq.description || '',
    goal_kind: seq.goal_kind || 'none',
    goal_label: seq.goal_label || '',
    goal_segment_id: seq.goal_segment_id || '',
    leave_segment_id: seq.leave_segment_id || '',
    entry_segment_id: seq.entry_segment_id || '',
    recipient_mode: seq.recipient_mode || 'primary_admin',
    recipient_roles: seq.recipient_roles || [],
    schedule_mode: seq.schedule_mode || 'rolling',
    recurrence: seq.recurrence || {},
    send_time: seq.send_time || '09:00',
    timezone: seq.timezone || DEFAULT_TZ,
    steps: (seq.steps || []).map(s => ({
      id: s.id, // a step keeps its id, so a running campaign knows which step is which
      name: s.name || '',
      anchor: s.anchor || 'enrolment',
      offset_days: s.offset_days ?? 0,
      // '' means "use the campaign default", which is what a campaign saved before steps had their own rule does.
      recipient_mode: s.recipient_mode || '',
      recipient_roles: s.recipient_roles || [],
      variants: withDefaultRow((s.variants && s.variants.length ? s.variants : [{}]).map(v => ({
        template_id: v.template_id || '', segment_id: v.segment_id || '',
      }))),
    })),
  }
}

// The form always ends a step with a default row (no segment): the template every club gets when no
// segment row above it matches. A saved step that only had segment rows gets an empty one back.
function withDefaultRow(variants) {
  const last = variants[variants.length - 1]
  return last && last.segment_id ? [...variants, { template_id: '', segment_id: '' }] : variants
}

// A segment row with no segment would be read as a default row and shadow everything beneath it.
function formProblems(f) {
  const out = []
  f.steps.forEach((s, i) => {
    s.variants.forEach((v, vi) => {
      if (vi < s.variants.length - 1 && !v.segment_id) out.push(`${s.name || `Step ${i + 1}`}: pick the segment for each segment row.`)
    })
    if (s.recipient_mode === 'roles' && !(s.recipient_roles || []).length) out.push(`${s.name || `Step ${i + 1}`}: pick at least one contact role.`)
  })
  return out
}

// The body the API takes. Empty strings become null so "not picked" is never a bogus id.
function bodyFrom(f) {
  return {
    ...f,
    goal_segment_id: f.goal_kind === 'segment' ? (f.goal_segment_id || null) : null,
    // Always sent: null clears the rule, an id sets it.
    leave_segment_id: f.leave_segment_id || null,
    entry_segment_id: f.entry_segment_id || null,
    steps: f.steps.map(s => ({
      ...s,
      offset_days: Number.parseInt(s.offset_days, 10) || 0,
      recipient_mode: s.recipient_mode || null,
      recipient_roles: s.recipient_mode === 'roles' ? s.recipient_roles : [],
      // An empty default row beside segment rows means "only those clubs", so it is not sent.
      variants: s.variants
        .filter((v, vi) => !(vi === s.variants.length - 1 && s.variants.length > 1 && !v.segment_id && !v.template_id))
        .map(v => ({ template_id: v.template_id || null, segment_id: v.segment_id || null })),
    })),
  }
}

function describeStepTiming(step, i) {
  const n = Number.parseInt(step.offset_days, 10) || 0
  const days = `${n} day${n === 1 ? '' : 's'}`
  if (step.anchor === 'trial_end') return n === 0 ? 'On the day the trial ends' : `${days} before the trial ends`
  if (step.anchor === 'trial_end_after') return n === 0 ? 'On the day the trial ended' : `${days} after the trial ended`
  if (step.anchor === 'previous_step') return i === 0 ? 'After the previous email' : `${days} after the previous email`
  return n === 0 ? 'At the send time on the day the club joins, or straight away if that time has passed' : `${days} after the club joins`
}

/* ── The campaign list ───────────────────────────────────────────────── */

function NewCampaignModal({ options, onClose, onCreated }) {
  const [name, setName] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const create = async () => {
    setBusy(true)
    setErr('')
    try {
      const seq = await api.commsSeqCreate({
        name: name.trim(), goal_kind: 'none', recipient_mode: 'primary_admin', schedule_mode: 'rolling',
        send_time: '09:00', timezone: options?.timezone || DEFAULT_TZ, steps: [emptyStep(1)].map(s => ({ ...s, variants: [] })),
      })
      onCreated(seq)
    } catch (e) {
      setErr(e.message)
      setBusy(false)
    }
  }
  return (
    <Modal
      onClose={onClose} title="New campaign"
      subtitle="Name it now. Who it goes to, what it sends and when are set on the next screen, and nothing is sent until you activate it."
      footer={<>
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="primary" disabled={!name.trim() || busy} onClick={create}>{busy ? 'Creating…' : 'Create draft'}</Button>
      </>}
    >
      <Field label="Campaign name">
        <TextInput autoFocus value={name} onChange={e => setName(e.target.value)} placeholder="Trial onboarding"
          onKeyDown={e => { if (e.key === 'Enter' && name.trim() && !busy) create() }} />
      </Field>
      {err && <div className="text-[12.5px] text-pb-red mt-2">{err}</div>}
    </Modal>
  )
}

/* ── Setup form ──────────────────────────────────────────────────────── */

function SegmentSelect({ value, onChange, segments, disabled, placeholder = 'Choose a segment' }) {
  return (
    <Select value={value || ''} onChange={e => onChange(e.target.value)} disabled={disabled}>
      <option value="">{placeholder}</option>
      {segments.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}
    </Select>
  )
}

function TemplateSelect({ value, onChange, templates, disabled }) {
  return (
    <Select value={value || ''} onChange={e => onChange(e.target.value)} disabled={disabled}>
      <option value="">Choose a template</option>
      {templates.map(t => <option key={t.id} value={t.id}>{t.name}</option>)}
    </Select>
  )
}

function StepEditor({ step, index, count, options, editable, onChange, onMove, onRemove, defaultRecipient }) {
  const set = patch => onChange({ ...step, ...patch })
  const setVariant = (vi, patch) => set({ variants: step.variants.map((v, i) => (i === vi ? { ...v, ...patch } : v)) })
  // Segment rows come first and are tried in order; the default row is always last.
  const defaultIdx = step.variants.length - 1
  const segRows = step.variants.slice(0, defaultIdx).map((v, i) => ({ v, i }))
  const addSegmentRow = () => {
    const vs = step.variants.slice()
    vs.splice(defaultIdx, 0, { template_id: '', segment_id: '' })
    set({ variants: vs })
  }
  const removeVariant = vi => set({ variants: step.variants.filter((_, i) => i !== vi) })
  const toggleStepRole = role => set({
    recipient_roles: (step.recipient_roles || []).includes(role) ? step.recipient_roles.filter(r => r !== role) : [...(step.recipient_roles || []), role],
  })
  return (
    <div className="border border-pb-hairline rounded-[10px] bg-pb-surface p-4">
      <div className="flex items-center gap-2 mb-3">
        <span className="font-mono text-[10px] tracking-wide2 uppercase text-pb-faint shrink-0">Step {index + 1}</span>
        <div className="min-w-0 flex-1">
          <TextInput value={step.name} onChange={e => set({ name: e.target.value })} disabled={!editable} aria-label={`Step ${index + 1} name`} />
        </div>
        {editable && (
          <div className="flex items-center gap-1 shrink-0">
            <Button variant="quiet" size="sm" disabled={index === 0} onClick={() => onMove(-1)} title="Move up">Up</Button>
            <Button variant="quiet" size="sm" disabled={index === count - 1} onClick={() => onMove(1)} title="Move down">Down</Button>
            <Button variant="quiet-danger" size="sm" onClick={onRemove}>Remove</Button>
          </div>
        )}
      </div>

      <div className="space-y-2 mb-3">
        {segRows.map(({ v, i }) => (
          <div key={i} className="flex flex-wrap items-center gap-2">
            <span className="text-[12.5px] text-pb-faint shrink-0">If the club is in</span>
            <div className="min-w-0" style={{ width: 220, maxWidth: '100%' }}>
              <SegmentSelect value={v.segment_id} onChange={val => setVariant(i, { segment_id: val })} segments={options.segments} disabled={!editable} />
            </div>
            <span className="text-[12.5px] text-pb-faint shrink-0">send</span>
            <div className="min-w-0" style={{ width: 240, maxWidth: '100%' }}>
              <TemplateSelect value={v.template_id} onChange={val => setVariant(i, { template_id: val })} templates={options.templates} disabled={!editable} />
            </div>
            {editable && <Button variant="quiet-danger" size="sm" onClick={() => removeVariant(i)}>Remove</Button>}
          </div>
        ))}
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-[12.5px] text-pb-faint shrink-0">{step.variants.length > 1 ? 'Every other club gets' : 'Send'}</span>
          <div className="min-w-0" style={{ width: 280, maxWidth: '100%' }}>
            <TemplateSelect value={step.variants[defaultIdx]?.template_id} onChange={val => setVariant(defaultIdx, { template_id: val, segment_id: '' })}
              templates={options.templates} disabled={!editable} />
          </div>
        </div>
      </div>
      {editable && (
        <div className="-mt-1 mb-3">
          <Button variant="quiet" size="sm" onClick={addSegmentRow}>Use a different template for a segment</Button>
        </div>
      )}
      <div className="flex flex-wrap items-center gap-2 mb-3">
        <span className="text-[12.5px] text-pb-faint shrink-0">Sent to</span>
        <div className="min-w-0" style={{ width: 340, maxWidth: '100%' }}>
          <Select value={step.recipient_mode || ''} onChange={e => set({ recipient_mode: e.target.value })} disabled={!editable} aria-label={`Step ${index + 1} recipients`}>
            <option value="">{`Campaign default: ${defaultRecipient}`}</option>
            {RECIPIENT_OPTIONS.map(g => <option key={g.key} value={g.key}>{g.label}</option>)}
          </Select>
        </div>
      </div>
      {step.recipient_mode === 'roles' && (
        <div className="flex flex-wrap gap-2 mb-3" data-testid={`step-roles-${index}`}>
          {options.roles.length === 0 && <span className="text-[12.5px] text-pb-faint">No contact has a role set yet.</span>}
          {options.roles.map(r => (
            <FilterPill key={r.role} active={(step.recipient_roles || []).includes(r.role)}
              onClick={() => editable && toggleStepRole(r.role)} count={r.contacts}>{r.role}</FilterPill>
          ))}
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <div style={{ width: 84 }}>
          <TextInput type="number" min={0} max={365} value={step.offset_days}
            onChange={e => set({ offset_days: e.target.value })} disabled={!editable} aria-label={`Step ${index + 1} days`} />
        </div>
        <div className="min-w-0" style={{ width: 300, maxWidth: '100%' }}>
          <Select value={step.anchor} onChange={e => set({ anchor: e.target.value })} disabled={!editable} aria-label={`Step ${index + 1} timing`}>
            {ANCHOR_OPTIONS.filter(a => !(index === 0 && a.key === 'previous_step')).map(a => <option key={a.key} value={a.key}>{a.label}</option>)}
          </Select>
        </div>
      </div>
    </div>
  )
}

function SetupForm({ seq, options, editable, live, onSaved, onPreview, onToast }) {
  const [form, setForm] = useState(() => formFrom(seq))
  const [busy, setBusy] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const [includeExisting, setIncludeExisting] = useState(false) // the safe default, same as activating
  const [err, setErr] = useState('')
  const base = useRef(JSON.stringify(formFrom(seq)))
  const dirty = JSON.stringify(form) !== base.current
  const set = patch => setForm(f => ({ ...f, ...patch }))
  // The name can also be changed from the title above. Follow it here, but only if this box has not been edited, and
  // never restart the form: that would drop whatever else has been typed and not saved.
  const shownName = useRef(seq.name)
  useEffect(() => {
    if (seq.name === shownName.current) return
    const was = shownName.current
    shownName.current = seq.name
    setForm(f => (f.name === was ? { ...f, name: seq.name } : f))
    base.current = JSON.stringify({ ...JSON.parse(base.current), name: seq.name })
  }, [seq.name])

  // What the chosen entry segment qualifies right now, so the choice is never made blind.
  const [entrySummary, setEntrySummary] = useState(null)
  useEffect(() => {
    setEntrySummary(null)
    if (!form.entry_segment_id) return undefined
    let live = true
    api.commsSeqSegmentSummary(form.entry_segment_id, form.category).then(r => { if (live) setEntrySummary(r) }).catch(() => {})
    return () => { live = false }
  }, [form.entry_segment_id, form.category])

  const setStep = (i, step) => setForm(f => ({ ...f, steps: f.steps.map((s, j) => (j === i ? step : s)) }))
  const moveStep = (i, d) => setForm(f => {
    const steps = f.steps.slice()
    const [x] = steps.splice(i, 1)
    steps.splice(i + d, 0, x)
    return { ...f, steps }
  })
  const removeStep = i => setForm(f => ({ ...f, steps: f.steps.filter((_, j) => j !== i) }))
  const addStep = () => setForm(f => ({ ...f, steps: [...f.steps, emptyStep(f.steps.length + 1)] }))
  const toggleRole = role => set({
    recipient_roles: form.recipient_roles.includes(role) ? form.recipient_roles.filter(r => r !== role) : [...form.recipient_roles, role],
  })
  const setRec = patch => set({ recurrence: { ...form.recurrence, ...patch } })

  // A running campaign: what this save changes, in plain words, so nothing is done blind.
  const liveChanges = (() => {
    if (!live) return null
    const was = formFrom(seq)
    const oldIds = was.steps.map(x => x.id)
    const newIds = form.steps.map(x => x.id).filter(Boolean)
    const added = form.steps.filter(x => !x.id).length
    const removed = oldIds.filter(id => !newIds.includes(id)).length
    const kept = oldIds.filter(id => newIds.includes(id))
    const reordered = JSON.stringify(kept) !== JSON.stringify(newIds.filter(id => oldIds.includes(id)))
    const entryChanged = form.entry_segment_id !== was.entry_segment_id
    const toRolling = was.schedule_mode !== 'rolling' && form.schedule_mode === 'rolling'
    const lines = []
    if (form.category !== was.category) lines.push(form.category === 'service'
      ? 'The campaign is now a Service campaign. It will email people who unsubscribed from marketing, so every email in it must be about their account or trial, with no promotion. This change is recorded.'
      : 'The campaign is now a Marketing campaign. People who unsubscribed from marketing will no longer be emailed by it.')
    if (added) lines.push(`${added} new email${added === 1 ? '' : 's'} added. Clubs already past that point are not sent it.`)
    if (removed) lines.push(`${removed} email${removed === 1 ? '' : 's'} removed. Its past results stay in the report.`)
    if (reordered) lines.push('The order of the emails changed. Each club follows the email it is waiting for, and never gets one it already had.')
    if (form.goal_kind !== was.goal_kind || form.goal_segment_id !== was.goal_segment_id) lines.push('The goal changed. Clubs that already meet it leave the campaign at the next pass.')
    if ((form.leave_segment_id || '') !== (was.leave_segment_id || '')) lines.push(form.leave_segment_id
      ? 'The "Leave when" rule changed. Clubs that already match it leave the campaign at the next pass, and their remaining emails are cancelled.'
      : 'The "Leave when" rule was cleared. Clubs that already left because of it are not brought back.')
    if (form.schedule_mode !== was.schedule_mode) lines.push(form.schedule_mode === 'recurring'
      ? 'The campaign now picks its audience on a schedule. Clubs already in it finish their sequence. A run that was already due is skipped.'
      : 'The campaign now enrols clubs as they qualify. Clubs from earlier scheduled runs finish their sequence.')
    return { lines, enrolChoice: (entryChanged || toRolling) && form.schedule_mode === 'rolling', entryChanged }
  })()

  const save = async () => {
    const problems = formProblems(form)
    if (problems.length) {
      setErr(problems.join(' '))
      return null
    }
    setBusy(true)
    setErr('')
    try {
      const payload = bodyFrom(form)
      if (live && liveChanges?.enrolChoice) payload.include_existing = includeExisting
      const saved = await api.commsSeqUpdate(seq.id, payload)
      base.current = JSON.stringify(formFrom(saved))
      setForm(formFrom(saved))
      onSaved(saved)
      const im = saved.impact
      onToast({
        title: 'Saved',
        body: im
          ? [`${im.clubs_in_campaign} club${im.clubs_in_campaign === 1 ? ' is' : 's are'} in the campaign${im.clubs_moved ? `, ${im.clubs_moved} moved to follow their email.` : '. None needed moving.'}`, ...(im.notes || [])].join(' ')
          : 'The campaign has been updated.',
      })
      return saved
    } catch (e) {
      setErr(e.message)
      return null
    } finally {
      setBusy(false)
      setConfirming(false)
    }
  }
  const askToSave = () => {
    const problems = formProblems(form)
    if (problems.length) { setErr(problems.join(' ')); return }
    setErr('')
    setConfirming(true)
  }
  const saveAndPreview = async () => {
    if (dirty) {
      const ok = await save()
      if (!ok) return
    }
    onPreview()
  }

  const rec = form.recurrence || {}
  return (
    <div className="max-w-3xl space-y-6">
      {!editable && (
        <Note toneKey="warn">An ended campaign cannot be edited. It stays as a record of what it did.</Note>
      )}
      {live && (
        <Note toneKey="calm">
          This campaign has clubs in it, and you can change any part of it. Clubs carry on from where they are: nobody is sent an
          email twice, and nothing here sends an email by itself. Timing, templates, who receives each email and the goal apply from each
          club's next email.
        </Note>
      )}

      <section className="space-y-3">
        <SectionHeading>1. Name and goal</SectionHeading>
        <Field label="Campaign name">
          <TextInput value={form.name} onChange={e => set({ name: e.target.value })} disabled={!editable} />
        </Field>
        <Field label="Campaign type" hint="Marketing respects the marketing unsubscribe. Service is for functional email about a person's own account or trial.">
          <Select value={form.category} onChange={e => set({ category: e.target.value })} disabled={!editable} data-testid="campaign-type">
            <option value="marketing">Marketing (never emails someone who unsubscribed)</option>
            <option value="service">Service (account and trial help, no promotion)</option>
          </Select>
        </Field>
        {form.category === 'service' ? (
          <div data-testid="service-warning"><Note toneKey="warn" title="No promotion in a Service campaign">
            A Service campaign still emails people who unsubscribed from marketing, because it only helps them use their account or trial.
            Keep every email functional: no offers, no news, no upgrade pitches. It still stops for a bounce, a complaint, an exclusion or a
            suppressed address. Choosing Service is recorded with your name and the time.
          </Note></div>
        ) : (
          <div className="text-[12px] text-pb-faint -mt-1">
            If the person an email is meant for (for example the Primary Club Admin) has unsubscribed, it goes to the club's other Club
            Admins instead, then to the club's other contacts. The Log says why. The person who unsubscribed is never emailed.
          </div>
        )}
        <Field label="Notes" hint="Only your team sees this.">
          <TextArea value={form.description} onChange={e => set({ description: e.target.value })} disabled={!editable} rows={2} />
        </Field>
        <Field label="What counts as success for a club">
          <Select value={form.goal_kind} onChange={e => set({ goal_kind: e.target.value })} disabled={!editable}>
            {GOAL_OPTIONS.map(g => <option key={g.key} value={g.key}>{g.label}</option>)}
          </Select>
        </Field>
        {form.goal_kind === 'segment' && (
          <Field label="Segment that means the goal is reached">
            <SegmentSelect value={form.goal_segment_id} onChange={v => set({ goal_segment_id: v })} segments={options.segments} disabled={!editable} />
          </Field>
        )}
        {form.goal_kind !== 'none' && (
          <Field label="Goal wording" hint="Shown in reports, for example “Club subscribes to its first paid module”.">
            <TextInput value={form.goal_label} onChange={e => set({ goal_label: e.target.value })} disabled={!editable} />
          </Field>
        )}
        <div className="text-[12px] text-pb-faint">
          Before every email the campaign checks whether the club has reached the goal. If it has, the remaining emails are cancelled
          and the club is marked Goal reached.
        </div>
        <Field label="Leave when (optional)" hint="A club in this segment is taken out of the campaign. Choose No rule to have none.">
          <SegmentSelect value={form.leave_segment_id} onChange={v => set({ leave_segment_id: v })} segments={options.segments}
            disabled={!editable} placeholder="No rule" />
        </Field>
        <div className="text-[12px] text-pb-faint">
          Checked before every email, for every club in the campaign. A club that matches is not enrolled, and one already in the
          campaign leaves with its remaining emails cancelled. It is not counted as reaching the goal. A club that is archived always
          leaves, whatever is set here.
        </div>
      </section>

      <section className="space-y-3">
        <SectionHeading>2. Who qualifies and who receives</SectionHeading>
        <Field label="Entry segment" hint="Clubs in this segment qualify. Build it in Segments first.">
          <SegmentSelect value={form.entry_segment_id} onChange={v => set({ entry_segment_id: v })} segments={options.segments} disabled={!editable} />
        </Field>
        {entrySummary && !entrySummary.problem && (
          <div className="text-[12.5px] text-pb-dim -mt-1" data-testid="entry-summary">
            Right now this segment qualifies <strong className="text-pb-text">{entrySummary.clubs}</strong> {entrySummary.clubs === 1 ? 'club' : 'clubs'} and{' '}
            <strong className="text-pb-text">{entrySummary.contacts}</strong> {entrySummary.contacts === 1 ? 'contact' : 'contacts'} reachable by email.
            {' '}{entrySummary.clubs_in_trial} {entrySummary.clubs_in_trial === 1 ? 'club is' : 'clubs are'} in a running trial.
            {entrySummary.clubs_trial_ended > 0 && (
              <Note toneKey="warn" className="mt-2">
                {entrySummary.clubs_trial_ended} of these {entrySummary.clubs_trial_ended === 1 ? 'club has' : 'clubs have'} a trial that has already ended.
                Clubs join the campaign once, whenever they match, so those clubs would get the first email too.
                If this campaign is for clubs that are trialling now, add a rule such as Trial status is in trial to the segment.
              </Note>
            )}
          </div>
        )}
        <Field label="Who gets the email by default" hint="Each email step can pick its own recipients instead, so the welcome can go to one person and a later email to everyone.">
          <Select value={form.recipient_mode} onChange={e => set({ recipient_mode: e.target.value })} disabled={!editable}>
            {RECIPIENT_OPTIONS.map(g => <option key={g.key} value={g.key}>{g.label}</option>)}
          </Select>
        </Field>
        {form.recipient_mode === 'roles' && (
          <Field label="Roles" composite>
            <div className="flex flex-wrap gap-2 mt-1">
              {options.roles.length === 0 && <span className="text-[12.5px] text-pb-faint">No contact has a role set yet.</span>}
              {options.roles.map(r => (
                <FilterPill key={r.role} active={form.recipient_roles.includes(r.role)}
                  onClick={() => editable && toggleRole(r.role)} count={r.contacts}>{r.role}</FilterPill>
              ))}
            </div>
          </Field>
        )}
        <div className="text-[12px] text-pb-faint">
          Recipients are worked out again before each send, so a new Primary Club Admin receives the next email, not the old one.
          All Club Admins is every admin account at the club, which may be just the Primary Club Admin.
          Anyone who has unsubscribed, bounced or been suppressed is left out.
        </div>
      </section>

      <section className="space-y-3">
        <SectionHeading>3. Schedule</SectionHeading>
        <Field label="How clubs are picked up" composite>
          <SegButtons
            tabs={[{ key: 'rolling', label: 'Keep enrolling clubs as they qualify' }, { key: 'recurring', label: 'Pick the audience again on a schedule' }]}
            value={form.schedule_mode} onChange={v => editable && set({ schedule_mode: v })} />
        </Field>
        {form.schedule_mode === 'rolling' ? (
          <div className="text-[12px] text-pb-faint">
            Enrolment stays open. A club that starts to qualify tomorrow is added tomorrow and follows its own timeline.
            A club is enrolled once.
          </div>
        ) : (
          <div className="space-y-3">
            <Field label="How often">
              <Select value={rec.frequency || ''} onChange={e => setRec({ frequency: e.target.value })} disabled={!editable}>
                <option value="">Choose how often</option>
                {FREQ_OPTIONS.map(g => <option key={g.key} value={g.key}>{g.label}</option>)}
              </Select>
            </Field>
            {(rec.frequency === 'weekly' || rec.frequency === 'fortnightly') && (
              <Field label="On">
                <Select value={rec.weekday ?? ''} onChange={e => setRec({ weekday: e.target.value === '' ? undefined : Number(e.target.value) })} disabled={!editable}>
                  <option value="">Choose a day</option>
                  {WEEKDAYS.map((d, i) => <option key={d} value={i}>{d}</option>)}
                </Select>
              </Field>
            )}
            {rec.frequency === 'monthly' && (
              <Field label="Day of the month" hint="1 to 28, so every month has one.">
                <TextInput type="number" min={1} max={28} value={rec.day_of_month ?? ''} disabled={!editable}
                  onChange={e => setRec({ day_of_month: e.target.value === '' ? undefined : Number(e.target.value) })} />
              </Field>
            )}
            <div className="text-[12px] text-pb-faint">
              Each run picks the audience afresh and gives every club its own run of the steps. Runs repeat until you end the campaign.
              For a monthly newsletter use a single step.
            </div>
          </div>
        )}
        <div className="flex flex-wrap gap-3">
          <Field label="Send time" className="w-32">
            <TextInput value={form.send_time} onChange={e => set({ send_time: e.target.value })} placeholder="09:00" disabled={!editable} />
          </Field>
          <Field label="Time zone" className="min-w-0">
            <Select value={form.timezone} onChange={e => set({ timezone: e.target.value })} disabled={!editable} style={{ width: 240, maxWidth: '100%' }}>
              {!ZONES.some(([k]) => k === form.timezone) && <option value={form.timezone}>{form.timezone}</option>}
              {ZONES.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
            </Select>
          </Field>
        </div>
      </section>

      <section className="space-y-3">
        <SectionHeading>4. The emails</SectionHeading>
        {form.steps.length === 0 && <Empty>No emails yet. Add the first step.</Empty>}
        {form.steps.map((st, i) => (
          <StepEditor key={i} step={st} index={i} count={form.steps.length} options={options} editable={editable}
            onChange={s => setStep(i, s)} onMove={d => moveStep(i, d)} onRemove={() => removeStep(i)}
            defaultRecipient={form.recipient_mode === 'roles' && form.recipient_roles.length ? `contacts with the role ${form.recipient_roles.join(', ')}` : (RECIPIENT_OPTIONS.find(g => g.key === form.recipient_mode)?.label || '')} />
        ))}
        {editable && <Button icon="plus" onClick={addStep}>Add an email</Button>}
        <div className="text-[12px] text-pb-faint">
          A trial-based step follows each club's current trial end date. If a trial is extended, emails that have not been sent move with it.
          If the day for a step has already passed when a club joins, that step is skipped and the history says why.
        </div>
      </section>

      <section className="space-y-3">
        <SectionHeading>5. When it stops</SectionHeading>
        <ul className="text-[13px] text-pb-dim list-disc pl-5 space-y-1">
          <li>The club has had every email in the sequence.</li>
          <li>The club reaches the goal.</li>
          <li>You end the campaign.</li>
          <li>A contact unsubscribes: they get no more campaign emails, and the rest of the club carries on.</li>
        </ul>
      </section>

      {err && <div className="text-[13px] text-pb-red">{err}</div>}
      {editable && (
        <div className="flex flex-wrap items-center gap-2 pt-1 pb-6">
          {live ? (
            <Button variant="primary" disabled={!dirty || busy} onClick={askToSave}>{busy ? 'Saving…' : 'Save changes'}</Button>
          ) : (
            <>
              <Button disabled={!dirty || busy} onClick={save}>{busy ? 'Saving…' : 'Save draft'}</Button>
              <Button variant="primary" disabled={busy} onClick={saveAndPreview}>Preview and activate</Button>
            </>
          )}
          {dirty && <span className="text-[12px] text-pb-faint">Unsaved changes</span>}
        </div>
      )}
      {confirming && (
        <Modal onClose={() => setConfirming(false)} title="Save changes to a running campaign?"
          subtitle="Clubs already in the campaign carry on from where they are. Nobody is sent an email twice, and saving sends nothing by itself."
          footer={<>
            <Button onClick={() => setConfirming(false)}>Keep editing</Button>
            <Button variant="primary" disabled={busy} onClick={save}>{busy ? 'Saving…' : 'Save changes'}</Button>
          </>}>
          <div className="space-y-3 text-[13px] text-pb-dim" data-testid="live-save-confirm">
            {liveChanges.lines.length > 0 && (
              <ul className="list-disc pl-5 space-y-1">{liveChanges.lines.map(l => <li key={l}>{l}</li>)}</ul>
            )}
            {liveChanges.enrolChoice && (
              <div className="space-y-2" role="radiogroup" aria-label="Who to enrol">
                <Caption>Clubs that already qualify</Caption>
                <label className="flex items-start gap-2.5 cursor-pointer">
                  <input type="radio" name="live-existing" checked={!includeExisting} onChange={() => setIncludeExisting(false)} className="mt-1" />
                  <span><strong className="text-pb-text font-semibold">Only new clubs meeting the criteria.</strong> Clubs that started qualifying today join. Clubs already qualifying at the start of today are left alone (when the entry segment has just been changed, every club that qualifies now is left alone).</span>
                </label>
                <label className="flex items-start gap-2.5 cursor-pointer">
                  <input type="radio" name="live-existing" checked={includeExisting} onChange={() => setIncludeExisting(true)} className="mt-1" />
                  <span><strong className="text-pb-text font-semibold">Any club which has ever met the criteria.</strong> Clubs that qualify now are enrolled at the next pass.</span>
                </label>
              </div>
            )}
            {liveChanges.lines.length === 0 && !liveChanges.enrolChoice && <p>Timing, wording, templates and recipients change from each club's next email.</p>}
          </div>
        </Modal>
      )}
    </div>
  )
}

/* ── Preview and activate ────────────────────────────────────────────── */

const PREVIEW_COLS = 'minmax(180px,1.2fr) minmax(220px,1.6fr) minmax(150px,1fr) minmax(160px,1fr)'
const PREVIEW_MIN = 760

function PreviewModal({ seq, onClose, onActivated }) {
  // Two views of the same campaign: every club that qualifies now ("any club"), and only the clubs that started
  // qualifying today ("only new"). The screen shows the one that is chosen and quotes both in the choices.
  const [views, setViews] = useState({ all: null, only: null })
  const [error, setError] = useState('')
  const [includeExisting, setIncludeExisting] = useState(false) // the default: only new clubs meeting the criteria
  const [busy, setBusy] = useState(false)
  const rolling = seq.schedule_mode === 'rolling'
  useEffect(() => {
    let live = true
    const all = api.commsSeqPreview(seq.id)
    const only = rolling ? api.commsSeqPreview(seq.id, { onlyNew: true }) : Promise.resolve(null)
    Promise.all([all, only])
      .then(([a, o]) => { if (live) setViews({ all: a, only: o }) })
      .catch(e => { if (live) setError(e.message) })
    return () => { live = false }
  }, [seq.id, rolling])

  const data = rolling && !includeExisting ? (views.only || views.all) : views.all
  const blocking = data?.blocking || []
  const activate = async () => {
    setBusy(true)
    setError('')
    try {
      await api.commsSeqActivate(seq.id, rolling ? includeExisting : true)
      onActivated()
    } catch (e) {
      setError(e.message)
      setBusy(false)
    }
  }
  // Whether any club would start today under the chosen option. "Only new" can legitimately enrol nobody today.
  const enrolNow = !rolling || (data?.clubs_to_enrol || 0) > 0
  const onlyView = views.only
  const everyone = views.all ? Math.max(0, (views.all.clubs_qualify || 0) - (views.all.already_at_goal || 0)) : 0
  const canActivate = !!data && !data.problem && blocking.length === 0 && !busy
  return (
    <Modal
      width={900} onClose={onClose} title="Preview and activate"
      subtitle="This is what activating would do right now. Nothing has been sent."
      footer={<>
        <Button onClick={onClose}>Back</Button>
        <Button variant="primary" disabled={!canActivate} onClick={activate}>{busy ? 'Activating…' : 'Activate campaign'}</Button>
      </>}
    >
      {!data && !error && <Empty>Working it out…</Empty>}
      {error && <div className="text-[13px] text-pb-red mb-2">{error}</div>}
      {data?.problem && <Note toneKey="warn" className="mb-3">{data.problem}</Note>}
      {blocking.length > 0 && (
        <Note toneKey="block" title="Fix before activating" className="mb-3">
          <ul className="list-disc pl-4">{blocking.map((b, i) => <li key={i}>{b}</li>)}</ul>
        </Note>
      )}
      {data && !data.problem && (
        <>
          {data.trial_ended_clubs > 0 && (
            <Note toneKey="warn" className="mb-3">
              {data.trial_ended_clubs} of the clubs that qualify today have a trial that has already ended. {includeExisting || !rolling
                ? 'If you activate with them included, they get the first email.'
                : 'Under only new clubs, a club that started qualifying today would still join even if its trial has ended.'}
              {' '}If this campaign is for clubs trialling now, add a rule such as Trial status is in trial to the entry segment.
            </Note>
          )}
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 mb-4">
            <StatCard value={data.clubs_qualify} label="Clubs qualify" />
            <StatCard value={data.clubs_to_enrol} label="Would be enrolled now"
              detail={data.only_new && data.left_alone > 0 ? `${data.left_alone} already qualifying before today left alone` : (data.already_at_goal ? `${data.already_at_goal} already at the goal` : undefined)} />
            <StatCard value={data.contacts_first_email} label="Contacts get the first email" />
            <StatCard value={data.clubs_without_recipients} label="Clubs with nobody to email" ink={data.clubs_without_recipients ? '#f5b542' : undefined} />
          </div>
          {rolling && (
            <div className="mb-4 space-y-2" role="radiogroup" aria-label="Who to enrol">
              <Caption>Clubs that already qualify</Caption>
              <label className="flex items-start gap-2.5 text-[13px] text-pb-dim cursor-pointer">
                <input type="radio" name="existing" checked={includeExisting} onChange={() => setIncludeExisting(true)} className="mt-1" />
                <span><strong className="text-pb-text font-semibold">Any club which has ever met the criteria.</strong> The {everyone} {everyone === 1 ? 'club that qualifies' : 'clubs that qualify'} now start the sequence, then newly qualifying clubs are added.</span>
              </label>
              <label className="flex items-start gap-2.5 text-[13px] text-pb-dim cursor-pointer">
                <input type="radio" name="existing" checked={!includeExisting} onChange={() => setIncludeExisting(false)} className="mt-1" />
                <span data-testid="only-new-text"><strong className="text-pb-text font-semibold">Only new clubs meeting the criteria.</strong>{' '}
                  {onlyView?.enrol_basis === 'start_of_today'
                    ? <>The {onlyView.clubs_to_enrol} {onlyView.clubs_to_enrol === 1 ? 'club' : 'clubs'} that started qualifying today {onlyView.clubs_to_enrol === 1 ? 'starts' : 'start'} the sequence. The {onlyView.left_alone} already qualifying at the start of today {onlyView.left_alone === 1 ? 'is' : 'are'} left alone.</>
                    : 'There is no start-of-day record for this segment yet, so the clubs that qualify now are left alone. Only clubs that qualify from now on join.'}
                </span>
              </label>
            </div>
          )}
          {rolling && data.step_plan && data.step_plan.length > 0 && (
            <div className="mb-4" data-testid="step-plan">
              <Caption>Who gets each email, and when</Caption>
              <div className="text-[12px] text-pb-faint mb-2">
                Each club is timed from its own start, so these dates are for the clubs that qualify today. A club that joins later gets its own
                dates, moved by the day it joins. Steps counted from the trial end follow that club's trial end.
              </div>
              <div className="space-y-2">
                {data.step_plan.map(p => {
                  return (
                    <div key={p.step} className="rounded-lg border border-pb-hairline px-3.5 py-3" data-testid={`plan-step-${p.step}`}>
                      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
                        <div className="min-w-0">
                          <div className="font-semibold text-pb-text text-[13.5px]">{p.step + 1}. {p.name}</div>
                          {p.templates.length > 0 && <div className="text-[11.5px] text-pb-faint">{p.templates.map(t => t.template).join(', ')}</div>}
                          <div className="text-[11.5px] text-pb-faint" data-testid={`plan-to-${p.step}`}>
                            To: {p.recipient_mode === 'roles' && (p.recipient_roles || []).length
                              ? `contacts with the role ${p.recipient_roles.join(', ')}`
                              : (RECIPIENT_OPTIONS.find(g => g.key === p.recipient_mode)?.label || p.recipient_mode)}
                          </div>
                        </div>
                        <div className="text-[13px] text-pb-text shrink-0 text-right" data-testid={`plan-when-${p.step}`}>
                          {describeStepTiming(p, p.step)}
                        </div>
                      </div>
                      <div className={`mt-2 space-y-0.5 text-[12.5px] ${enrolNow ? '' : 'opacity-50'}`}>
                        {enrolNow ? (
                          <>
                            <div className="text-[11.5px] text-pb-faint">
                              {p.clubs > 0 ? (data.only_new ? 'For the clubs that started qualifying today:' : 'For the clubs that qualify today:') : ''}{' '}
                              <strong className="text-pb-text" data-testid={`plan-clubs-${p.step}`}>{p.clubs}</strong> {p.clubs === 1 ? 'club' : 'clubs'}
                              {' · '}
                              <strong className="text-pb-text" data-testid={`plan-contacts-${p.step}`}>{p.contacts}</strong> {p.contacts === 1 ? 'contact' : 'contacts'}
                            </div>
                            {p.dates.length === 0 && <div className="text-pb-faint">No email would go out for this step today.</div>}
                            {p.dates.slice(0, 4).map(d => (
                              <div key={d.date} className="flex flex-wrap justify-between gap-x-4 text-pb-dim">
                                <span>{fmtDay(d.first_at, seq.timezone)}</span>
                                <span className="text-pb-faint">{d.clubs} {d.clubs === 1 ? 'club' : 'clubs'}, {d.contacts} {d.contacts === 1 ? 'contact' : 'contacts'}</span>
                              </div>
                            ))}
                            {p.dates.length > 4 && <div className="text-[11.5px] text-pb-faint">and {p.dates.length - 4} more dates, up to {fmtDay(p.dates[p.dates.length - 1].first_at, seq.timezone)}</div>}
                          </>
                        ) : (
                          <div className="text-[11.5px] text-pb-faint">
                            No club is enrolled today. Each club that qualifies later gets this email on its own date: at the send time that day if it is still ahead, otherwise straight away that day.
                          </div>
                        )}
                        {enrolNow && p.clubs_skipped > 0 && (
                          <div className="text-[11.5px]" style={{ color: '#f5b542' }}>
                            {p.clubs_skipped} {p.clubs_skipped === 1 ? 'club skips' : 'clubs skip'} this step: {p.skip_reasons[0].reason}{p.skip_reasons.length > 1 ? ` (and ${p.skip_reasons.length - 1} other ${p.skip_reasons.length === 2 ? 'reason' : 'reasons'})` : ''}
                          </div>
                        )}
                        {enrolNow && p.clubs_no_template > 0 && <div className="text-[11.5px] text-pb-faint">{p.clubs_no_template} {p.clubs_no_template === 1 ? 'club has' : 'clubs have'} no template row that matches.</div>}
                      </div>
                    </div>
                  )
                })}
              </div>
            </div>
          )}
          {!rolling && (
            <Note className="mb-4">This campaign picks its audience afresh on each scheduled run. The table shows who would be picked today.</Note>
          )}
          {data.rows.length === 0 ? <Empty>{data.only_new && data.left_alone > 0 ? `No club started qualifying today. The ${data.left_alone} already qualifying are left alone.` : 'No club qualifies today.'}</Empty> : (
            <>
              {data.only_new && data.left_alone > 0 && (
                <Note className="mb-2" toneKey="calm">
                  {data.left_alone} {data.left_alone === 1 ? 'club was' : 'clubs were'} already qualifying at the start of today and {data.left_alone === 1 ? 'is' : 'are'} left alone. They are not listed.
                </Note>
              )}
              <div data-testid="preview-rows">
              <TableWrap>
                <TableHead cols={PREVIEW_COLS} minWidth={PREVIEW_MIN}>
                  <Cell head first>Club</Cell>
                  <Cell head>Would email</Cell>
                  <Cell head>First send</Cell>
                  <Cell head last>Template</Cell>
                </TableHead>
                {data.rows.map(r => (
                  <TableRow key={r.unit_key} cols={PREVIEW_COLS} minWidth={PREVIEW_MIN}>
                    <Cell first>
                      <div className="font-semibold text-pb-text truncate">{r.club}</div>
                      {r.trial_days_left != null && <div className="text-[11.5px] text-pb-faint">{r.trial_days_left} days left on trial</div>}
                    </Cell>
                    <Cell>
                      {r.recipients.length === 0
                        ? <span className="text-pb-faint">{r.note || 'Nobody to email'}</span>
                        : r.recipients.map(c => <div key={c.email} className="truncate text-pb-dim">{c.name ? `${c.name} · ` : ''}{c.email}</div>)}
                      {r.not_emailable.length > 0 && (
                        <div className="text-[11.5px] text-pb-faint">Left out: {r.not_emailable.map(c => `${c.email} (${c.reason})`).join(', ')}</div>
                      )}
                      {r.fallback && <div className="text-[11.5px]" style={{ color: '#f5b542' }}>{r.fallback}</div>}
                    </Cell>
                    <Cell className="text-pb-dim">
                      {r.send_at ? fmtWhen(r.send_at, seq.timezone) : <span className="text-pb-faint">{r.note || 'Not scheduled'}</span>}
                      {r.step && <div className="text-[11.5px] text-pb-faint truncate">{r.step}</div>}
                    </Cell>
                    <Cell last className="text-pb-dim">
                      <div className="truncate">{r.template || 'None'}</div>
                      {r.matched_segment && <div className="text-[11.5px] text-pb-faint truncate">Because in {r.matched_segment}</div>}
                    </Cell>
                  </TableRow>
                ))}
              </TableWrap>
              </div>
              {data.shown < data.clubs_to_enrol && (
                <div className="text-[12px] text-pb-faint mt-2">Showing the first {data.shown} of {data.clubs_to_enrol}.</div>
              )}
            </>
          )}
        </>
      )}
    </Modal>
  )
}

/* ── Clubs the campaign cannot reach ─────────────────────────────────── */

// A club whose only matching contacts have unsubscribed (or cannot be emailed) never enters the campaign, and nothing
// is logged against it. This reads the entry rule without the send gate so those clubs are not invisible.
function useCannotBeEmailed(seq) {
  const [data, setData] = useState(null)
  useEffect(() => {
    let live = true
    setData(null)
    api.commsSeqCannotBeEmailed(seq.id).then(r => { if (live) setData(r) }).catch(() => { if (live) setData({ count: 0, rows: [], failed: true }) })
    return () => { live = false }
  }, [seq.id, seq.entry_segment_id, seq.category, seq.updated_at])
  return data
}

function UnreachableLine({ seq }) {
  const d = useCannotBeEmailed(seq)
  if (!d || d.failed || !d.count) return null
  return (
    <div className="text-[12.5px]" style={{ color: '#f5b542' }} data-testid="unreachable-line">
      {d.count} {d.count === 1 ? 'club matches' : 'clubs match'} the entry criteria but {d.count === 1 ? 'has' : 'have'} nobody who can be emailed, so
      {d.count === 1 ? ' it is' : ' they are'} not in this campaign. Open Recipients to see why.
    </div>
  )
}

function UnreachablePanel({ seq }) {
  const d = useCannotBeEmailed(seq)
  if (!d || d.failed || !d.count) return null
  return (
    <details className="mb-4 rounded-xl border border-pb-hairline px-3 py-2.5" data-testid="unreachable-panel">
      <summary className="cursor-pointer text-[13px] font-semibold text-pb-text">
        {d.count} {d.count === 1 ? 'club matches' : 'clubs match'} the entry criteria but cannot be emailed
      </summary>
      <div className="mt-2 text-[12.5px] text-pb-faint">
        {seq.category === 'service'
          ? 'Every contact at these clubs is bounced, suppressed or excluded.'
          : 'Everyone who could receive this campaign at these clubs has unsubscribed or cannot be emailed, so they never enter it and nothing is logged for them. '
            + 'If the person registers for a trial and leaves the tips tick empty, a Service campaign can still reach them.'}
      </div>
      <div className="mt-2 divide-y divide-pb-hairline">
        {d.rows.map(r => (
          <div key={r.unit_key} className="py-2" data-testid="unreachable-row">
            <div className="font-semibold text-pb-text break-words">{r.club}</div>
            <div className="text-[12.5px] text-pb-dim break-words">{r.reason}</div>
            <div className="text-[11.5px] text-pb-faint break-words">
              {r.contacts.map(c => `${c.email || 'No email'} (${c.why.replace(/\.$/, '')})`).join(', ')}
            </div>
          </div>
        ))}
      </div>
      {d.count > d.rows.length && <div className="mt-2 text-[11.5px] text-pb-faint">Showing the first {d.rows.length} of {d.count}.</div>}
    </details>
  )
}

/* ── Overview ────────────────────────────────────────────────────────── */

function Overview({ seq, ov }) {
  if (!ov) return <Empty>Loading…</Empty>
  return (
    <div className="space-y-5 max-w-5xl">
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <StatCard value={STATUS_LABEL[ov.status] || ov.status} label="Status" accent={ov.status === 'active'}
          detail={ov.next_activity_at ? `${ov.next_activity_label}: ${fmtWhen(ov.next_activity_at, seq.timezone)}` : 'Nothing scheduled'} />
        <StatCard value={ov.enrolled} label="Clubs enrolled" detail={`${ov.active} active`} />
        <StatCard value={ov.completed} label="Completed the sequence" />
        <StatCard value={ov.goal_reached} label="Goal reached" accent />
      </div>
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <StatCard value={ov.unique_contacts_emailed} label="People emailed" detail="Counted once however many emails they got" />
        <StatCard value={ov.emails_sent} label="Emails sent" detail="Every send counted" />
        <StatCard value={ov.delivered} label="Confirmed delivered" detail={ov.bounced ? `${ov.bounced} bounced` : 'Where the mail service has confirmed'} />
        <StatCard value={ov.emails_failed + ov.emails_skipped} label="Failed or skipped" detail={`${ov.emails_failed} failed · ${ov.emails_skipped} skipped`}
          ink={ov.emails_failed ? '#ef5b5b' : undefined} />
      </div>
      {ov.held > 0 && (
        <Note toneKey="warn" title="Held back">
          {ov.held} club{ov.held === 1 ? ' is' : 's are'} waiting because a send was held (the daily sending limit, or email not set up to send for real).
          They go out on a later run. Open Recipients to see the reason for each.
        </Note>
      )}
      {ov.last_run_at && (
        <div className="text-[12.5px] text-pb-faint">Last run {fmtWhen(ov.last_run_at, seq.timezone)}{ov.last_run_note ? `. ${ov.last_run_note}` : ''}</div>
      )}
      {ov.stopped > 0 && <div className="text-[12.5px] text-pb-faint">{ov.stopped} club{ov.stopped === 1 ? ' was' : 's were'} stopped: the campaign was ended, the club was archived, or it met the "Leave when" rule. Recipients shows which.</div>}
      {ov.removed > 0 && <div className="text-[12.5px] text-pb-faint">{ov.removed} club{ov.removed === 1 ? ' was' : 's were'} removed by hand.</div>}
      <UnreachableLine seq={seq} />
    </div>
  )
}

/* ── Recipients and the individual history ───────────────────────────── */

const REC_COLS = 'minmax(170px,1.1fr) minmax(190px,1.2fr) minmax(150px,1fr) 100px minmax(170px,1fr) minmax(150px,1fr)'
const REC_MIN = 980
const PAGE = 50

function DeliveryBadge({ value }) {
  if (!value) return null
  return <Badge toneKey={DELIVERY_TONE[value] || 'calm'}>{DELIVERY_LABEL[value] || value}</Badge>
}

function Recipients({ seq, onOpen }) {
  const [q, setQ] = useState('')
  const [state, setState] = useState('')
  const [offset, setOffset] = useState(0)
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const seqRef = useRef(0)

  const load = useCallback(() => {
    const n = ++seqRef.current
    api.commsSeqRecipients(seq.id, { q, state, limit: PAGE, offset })
      .then(r => { if (n === seqRef.current) { setData(r); setError('') } })
      .catch(e => { if (n === seqRef.current) setError(e.message) })
  }, [seq.id, q, state, offset])

  // Typing waits a beat so every keystroke is not a request.
  useEffect(() => {
    const t = setTimeout(load, q ? 250 : 0)
    return () => clearTimeout(t)
  }, [load, q])

  return (
    <div>
      <div className="flex flex-wrap items-center gap-2 mb-3">
        <SearchInput value={q} onChange={v => { setQ(v); setOffset(0) }} placeholder="Search club, name or email" />
        <div className="flex flex-wrap gap-1.5">
          {RECIPIENT_FILTERS.map(f => (
            <FilterPill key={f.key || 'all'} active={state === f.key} onClick={() => { setState(f.key); setOffset(0) }}>{f.label}</FilterPill>
          ))}
        </div>
      </div>
      <UnreachablePanel seq={seq} />
      {error && <div className="text-pb-red text-sm mb-2">{error}</div>}
      {!data && !error && <Empty>Loading…</Empty>}
      {data && data.rows.length === 0 && <Empty>{q || state ? 'Nobody matches that.' : 'No club has been enrolled yet.'}</Empty>}
      {data && data.rows.length > 0 && (
        <>
          <TableWrap>
            <TableHead cols={REC_COLS} minWidth={REC_MIN}>
              <Cell head first>Club</Cell>
              <Cell head>Contact</Cell>
              <Cell head>Last email</Cell>
              <Cell head>Delivery</Cell>
              <Cell head>Current step</Cell>
              <Cell head last>Next scheduled</Cell>
            </TableHead>
            {data.rows.map(r => (
              <TableRow key={r.enrolment_id} cols={REC_COLS} minWidth={REC_MIN} onClick={() => onOpen(r.enrolment_id)}
                attention={r.state === 'failed'}>
                <Cell first>
                  <div className="font-semibold text-pb-text truncate">{r.club}</div>
                  <div className="mt-0.5"><Badge toneKey={STATE_TONE[r.state]}>{STATE_LABEL[r.state] || r.state}</Badge></div>
                </Cell>
                <Cell>
                  {r.email
                    ? <><div className="truncate text-pb-dim">{r.contact_name || r.email}</div>{r.contact_name && <div className="text-[11.5px] text-pb-faint truncate">{r.email}</div>}</>
                    : <span className="text-pb-faint">No email yet</span>}
                </Cell>
                <Cell className="text-pb-dim">
                  {r.last_email
                    ? <><div>{fmtWhen(r.last_email.at, seq.timezone)}</div><div className="text-[11.5px] text-pb-faint truncate">{r.last_email.template}</div></>
                    : <span className="text-pb-faint">Nothing sent</span>}
                </Cell>
                <Cell><DeliveryBadge value={r.delivery} /></Cell>
                <Cell className="text-pb-dim"><div className="truncate">{r.current_step}</div>{r.end_reason && <div className="text-[11.5px] text-pb-faint truncate">{r.end_reason}</div>}</Cell>
                <Cell last className="text-pb-dim">
                  {r.next_email_at ? fmtWhen(r.next_email_at, seq.timezone) : <span className="text-pb-faint">None</span>}
                  {r.hold_reason && <div className="text-[11.5px] truncate" style={{ color: '#f5b542' }}>{r.hold_reason}</div>}
                </Cell>
              </TableRow>
            ))}
          </TableWrap>
          <div className="flex items-center justify-between mt-3 text-[12.5px] text-pb-faint">
            <span>{offset + 1} to {Math.min(offset + PAGE, data.total)} of {data.total}</span>
            <span className="flex gap-2">
              <Button size="sm" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>Previous</Button>
              <Button size="sm" disabled={offset + PAGE >= data.total} onClick={() => setOffset(offset + PAGE)}>Next</Button>
            </span>
          </div>
        </>
      )}
    </div>
  )
}

/* ── The campaign log ────────────────────────────────────────────────── */

const LOG_TZ = 'Australia/Perth'
const LOG_PAGE = 50
const LOG_RESULT_TONE = { sent: 'ok', sending: 'calm', failed: 'block', skipped: 'warn' }
const LOG_RESULT_LABEL = { sent: 'Sent', sending: 'Sending', failed: 'Failed', skipped: 'Skipped' }
const NO_FILTERS = { date_from: '', date_to: '', club: '', contact: '', template: '', segment: '', step: '', result: '' }

// A calendar day (yyyy-mm-dd) in Perth time, so "today", the filters and the day headings all agree.
function dayKey(iso, tz = DEFAULT_TZ) {
  try { return new Date(iso).toLocaleDateString('en-CA', { timeZone: tz }) } catch { return new Date(iso).toISOString().slice(0, 10) }
}

function dayHeading(key) {
  const [y, m, d] = key.split('-').map(Number)
  return new Date(Date.UTC(y, m - 1, d)).toLocaleDateString('en-AU', { timeZone: 'UTC', weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })
}

// hh:mm on a 24 hour clock, Perth time.
function timeOf(iso, tz = DEFAULT_TZ) {
  try { return new Date(iso).toLocaleTimeString('en-GB', { timeZone: tz, hour: '2-digit', minute: '2-digit', hour12: false }) } catch { return '' }
}

// "9 Dec 2026" in Perth time, shown on every row so a line read on its own still carries its date.
function shortDate(iso, tz = DEFAULT_TZ) {
  try { return new Date(iso).toLocaleDateString('en-AU', { timeZone: tz, day: 'numeric', month: 'short', year: 'numeric' }) } catch { return '' }
}

function CampaignLog({ seq, onOpen }) {
  const tz = LOG_TZ // the log is always Perth, WA time, whatever the campaign's send time zone is
  const [f, setF] = useState(NO_FILTERS)
  const [offset, setOffset] = useState(0)
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const seqRef = useRef(0)
  const set = patch => { setF(prev => ({ ...prev, ...patch })); setOffset(0) }

  const load = useCallback(() => {
    const n = ++seqRef.current
    api.commsSeqLog(seq.id, f, { limit: LOG_PAGE, offset })
      .then(r => { if (n === seqRef.current) { setData(r); setError('') } })
      .catch(e => { if (n === seqRef.current) setError(e.message) })
  }, [seq.id, f, offset])

  // Typing waits a beat so every keystroke is not a request.
  useEffect(() => {
    const t = setTimeout(load, f.club || f.contact ? 250 : 0)
    return () => clearTimeout(t)
  }, [load, f.club, f.contact])

  const preset = days => {
    const today = dayKey(new Date().toISOString(), tz)
    if (days == null) return set({ date_from: '', date_to: '' })
    const [y, m, d] = today.split('-').map(Number)
    const from = new Date(Date.UTC(y, m - 1, d - days)).toISOString().slice(0, 10)
    set({ date_from: from, date_to: today })
  }
  const filtered = Object.values(f).some(Boolean)
  const facets = data?.facets || { templates: [], steps: [], segments: [] }
  const rows = data?.rows || []
  const groups = []
  for (const r of rows) {
    const k = dayKey(r.at, tz)
    if (!groups.length || groups[groups.length - 1].key !== k) groups.push({ key: k, rows: [] })
    groups[groups.length - 1].rows.push(r)
  }

  return (
    <div data-testid="campaign-log">
      <div className="flex flex-wrap items-center gap-1.5 mb-3">
        <span className="text-[12.5px] text-pb-faint mr-1">Dates</span>
        <FilterPill active={!f.date_from && !f.date_to} onClick={() => preset(null)}>All time</FilterPill>
        <FilterPill active={false} onClick={() => preset(0)}>Today</FilterPill>
        <FilterPill active={false} onClick={() => preset(6)}>Last 7 days</FilterPill>
        <FilterPill active={false} onClick={() => preset(29)}>Last 30 days</FilterPill>
      </div>
      <div className="grid gap-3 mb-3" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(160px, 1fr))' }}>
        <Field label="From date"><TextInput type="date" value={f.date_from} max={f.date_to || undefined} onChange={e => set({ date_from: e.target.value })} aria-label="Log from date" /></Field>
        <Field label="To date"><TextInput type="date" value={f.date_to} min={f.date_from || undefined} onChange={e => set({ date_to: e.target.value })} aria-label="Log to date" /></Field>
        <Field label="Club"><SearchInput value={f.club} onChange={v => set({ club: v })} placeholder="Club name" aria-label="Log club" /></Field>
        <Field label="Contact"><SearchInput value={f.contact} onChange={v => set({ contact: v })} placeholder="Name or email" aria-label="Log contact" /></Field>
        <Field label="Template">
          <Select value={f.template} onChange={e => set({ template: e.target.value })} aria-label="Log template">
            <option value="">Any template</option>
            {facets.templates.map(t => <option key={t} value={t}>{t}</option>)}
          </Select>
        </Field>
        <Field label="Segment">
          <Select value={f.segment} onChange={e => set({ segment: e.target.value })} aria-label="Log segment">
            <option value="">Any segment</option>
            {facets.segments.map(t => <option key={t} value={t}>{t}</option>)}
          </Select>
        </Field>
        <Field label="Step">
          <Select value={f.step} onChange={e => set({ step: e.target.value })} aria-label="Log step">
            <option value="">Any step</option>
            {facets.steps.map(t => <option key={t} value={t}>{t}</option>)}
          </Select>
        </Field>
        <Field label="Result">
          <Select value={f.result} onChange={e => set({ result: e.target.value })} aria-label="Log result">
            <option value="">Any result</option>
            <option value="sent">Sent</option>
            <option value="failed">Failed</option>
            <option value="skipped">Skipped</option>
          </Select>
        </Field>
      </div>
      <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
        <div className="text-[12.5px] text-pb-dim" data-testid="log-summary">
          {data
            ? <>
                <b className="text-pb-text">{data.total}</b> email{data.total === 1 ? '' : 's'}
                {' '}to <b className="text-pb-text">{data.totals.contacts}</b> contact{data.totals.contacts === 1 ? '' : 's'}
                {' '}at <b className="text-pb-text">{data.totals.clubs}</b> club{data.totals.clubs === 1 ? '' : 's'}
                {data.totals.failed > 0 && <> · {data.totals.failed} failed</>}
                {data.totals.skipped > 0 && <> · {data.totals.skipped} skipped</>}
                <span className="text-pb-faint"> · all times are Perth time</span>
              </>
            : ' '}
        </div>
        <span className="flex gap-2">
          {filtered && <Button size="sm" onClick={() => { setF(NO_FILTERS); setOffset(0) }}>Clear filters</Button>}
          <Button size="sm" disabled={busy || !data || data.total === 0} onClick={async () => {
            setBusy(true)
            try { await api.commsSeqLogCsv(seq.id, f) } catch (e) { setError(e.message) } finally { setBusy(false) }
          }}>{busy ? 'Preparing…' : 'Export CSV'}</Button>
        </span>
      </div>
      {error && <div className="text-pb-red text-sm mb-2">{error}</div>}
      {!data && !error && <Empty>Loading…</Empty>}
      {data && rows.length === 0 && <Empty>{filtered ? 'No email matches those filters.' : 'This campaign has not sent or skipped any email yet.'}</Empty>}
      {groups.map(g => (
        <div key={g.key} className="mb-4" data-testid="log-day">
          <div className="text-[12px] font-semibold uppercase tracking-wide text-pb-faint mb-1.5">{dayHeading(g.key)}</div>
          <div className="rounded-xl border border-pb-hairline divide-y divide-pb-hairline">
            {g.rows.map(r => (
              <button type="button" key={r.id} data-testid="log-row" onClick={() => onOpen(r.enrolment_id)}
                className="w-full text-left px-3 py-2.5 flex flex-wrap items-start gap-x-4 gap-y-1 hover:bg-white/[0.03]">
                <div className="w-[92px] shrink-0 text-[12.5px] pt-0.5" data-testid="log-when">
                  <div className="text-pb-text font-semibold tabular-nums">{timeOf(r.at, tz)}</div>
                  <div className="text-pb-faint">{shortDate(r.at, tz)}</div>
                </div>
                <div className="min-w-0 flex-1 basis-[200px]">
                  <div className="font-semibold text-pb-text break-words">{r.club}</div>
                  <div className="text-[12.5px] text-pb-dim break-words">
                    {r.contact_name ? `${r.contact_name} · ` : ''}{r.email || 'No contact'}
                  </div>
                </div>
                <div className="min-w-0 flex-1 basis-[220px] text-[12.5px]">
                  <div className="text-pb-text break-words">{r.template || <span className="text-pb-faint">No template</span>}</div>
                  <div className="text-pb-faint break-words">
                    {r.step_name}
                    {' · '}{r.segment ? `Segment: ${r.segment}` : 'Default template'}
                    {r.entry_segment ? ` · Entered via ${r.entry_segment}` : ''}
                  </div>
                  {r.reason && r.result !== 'sent' && <div className="text-pb-faint break-words">{r.reason}</div>}
                  {r.recipient_fallback && <div className="break-words" style={{ color: '#f5b542' }} data-testid="log-fallback">{r.recipient_fallback}</div>}
                </div>
                <div className="flex flex-wrap gap-1.5 shrink-0">
                  <Badge toneKey="calm">{r.campaign_type === 'service' ? 'Service' : 'Marketing'}</Badge>
                  <Badge toneKey={LOG_RESULT_TONE[r.result] || 'calm'}>{LOG_RESULT_LABEL[r.result] || r.result}</Badge>
                  {r.delivery && r.delivery !== 'sent' && <DeliveryBadge value={r.delivery} />}
                </div>
              </button>
            ))}
          </div>
        </div>
      ))}
      {data && data.total > LOG_PAGE && (
        <div className="flex items-center justify-between mt-3 text-[12.5px] text-pb-faint">
          <span>{offset + 1} to {Math.min(offset + LOG_PAGE, data.total)} of {data.total}</span>
          <span className="flex gap-2">
            <Button size="sm" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - LOG_PAGE))}>Previous</Button>
            <Button size="sm" disabled={offset + LOG_PAGE >= data.total} onClick={() => setOffset(offset + LOG_PAGE)}>Next</Button>
          </span>
        </div>
      )}
    </div>
  )
}

function HistoryDrawer({ seq, enrolmentId, onClose, onChanged }) {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [asking, setAsking] = useState(false)
  const [removing, setRemoving] = useState(false)
  const [reload, setReload] = useState(0)
  useEffect(() => {
    let live = true
    api.commsSeqEnrolment(seq.id, enrolmentId).then(r => { if (live) setData(r) }).catch(e => { if (live) setError(e.message) })
    return () => { live = false }
  }, [seq.id, enrolmentId, reload])

  const remove = async () => {
    setRemoving(true)
    setError('')
    try {
      await api.commsSeqRemoveClub(seq.id, enrolmentId)
      setAsking(false)
      setReload(n => n + 1)
      if (onChanged) onChanged()
    } catch (e) {
      setError(e.message)
    } finally {
      setRemoving(false)
    }
  }

  const tz = seq.timezone
  return (
    <Drawer width={560} onClose={onClose}>
      <div className="p-5">
        <div className="flex items-start gap-3 mb-4">
          <div className="min-w-0 flex-1">
            <Caption>Individual history</Caption>
            <h2 className="font-display font-bold text-[18px] text-pb-text leading-snug">{data?.enrolment?.club || 'Loading…'}</h2>
            {data && (
              <div className="text-[12.5px] text-pb-faint mt-1">
                Joined {fmtWhen(data.enrolment.enrolled_at, tz)}
                {data.enrolment.status !== 'active' && ` · ${data.enrolment.end_reason || data.enrolment.status}`}
              </div>
            )}
          </div>
          <button type="button" onClick={onClose} aria-label="Close" className="shrink-0 p-1.5 rounded-lg text-pb-faint hover:text-pb-text hover:bg-pb-surface2">✕</button>
        </div>
        {error && <div className="text-pb-red text-sm">{error}</div>}
        {data && (
          <div className="space-y-6">
            {data.enrolment.status === 'active' && !asking && (
              <div><Button size="sm" variant="danger" onClick={() => setAsking(true)}>Remove from campaign</Button></div>
            )}
            {data.enrolment.status === 'active' && asking && (
              <Note>
                <div>Remove {data.enrolment.club} from this campaign? Its remaining emails are cancelled and it will not be enrolled in this campaign again. Its trial, its contacts and its other campaigns are not changed. This cannot be undone.</div>
                <div className="flex flex-wrap gap-2 mt-2">
                  <Button size="sm" onClick={() => setAsking(false)} disabled={removing}>Keep it in</Button>
                  <Button size="sm" variant="danger" onClick={remove} disabled={removing}>{removing ? 'Removing…' : 'Remove club'}</Button>
                </div>
              </Note>
            )}
            {data.enrolment.entry_criteria?.matched_segment && (
              <Note>Qualified through {data.enrolment.entry_criteria.matched_segment}.</Note>
            )}
            <div>
              <SectionHeading>What has happened</SectionHeading>
              {data.events.length === 0 && <Empty>Nothing yet.</Empty>}
              <ol className="mt-3 space-y-3">
                {data.events.map(ev => (
                  <li key={ev.id} className="border-l-2 pl-3" style={{ borderColor: 'var(--pb-hairline2)' }}>
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge toneKey={EVENT_TONE[ev.type] || 'calm'}>{EVENT_LABEL[ev.type] || ev.type}</Badge>
                      {ev.type === 'sent' && <DeliveryBadge value={ev.delivery} />}
                      <span className="text-[12px] text-pb-faint">{fmtWhen(ev.at, tz)}</span>
                    </div>
                    {ev.step_name && <div className="text-[13px] text-pb-text mt-1">{ev.step_name}</div>}
                    {ev.email && <div className="text-[12.5px] text-pb-dim">To {ev.contact_name ? `${ev.contact_name} · ` : ''}{ev.email}</div>}
                    {ev.template && <div className="text-[12.5px] text-pb-dim">Template: {ev.template}{ev.criteria?.matched_segment ? ` (because in ${ev.criteria.matched_segment})` : ''}</div>}
                    {ev.reason && <div className="text-[12.5px] text-pb-faint">{ev.reason}</div>}
                    {ev.type === 'sent' && ev.contact_id && (
                      <div className="text-[12px] text-pb-faint mt-0.5">The message is also in this contact's Email history.</div>
                    )}
                  </li>
                ))}
              </ol>
            </div>
            {data.enrolment.status === 'active' && (
              <div>
                <SectionHeading>Due next</SectionHeading>
                {data.upcoming.length === 0 && <Empty>No more emails in the sequence.</Empty>}
                <ol className="mt-3 space-y-3">
                  {data.upcoming.map(u => (
                    <li key={u.step} className="border border-pb-hairline rounded-lg p-3">
                      <div className="text-[13px] font-semibold text-pb-text">{u.step_name}</div>
                      <div className="text-[12.5px] text-pb-dim">
                        {u.due_at ? fmtWhen(u.due_at, tz) : <span style={{ color: '#f5b542' }}>{u.skip_reason || 'Will be skipped'}</span>}
                      </div>
                      <div className="text-[12.5px] text-pb-faint">
                        Template: {u.template || 'none matches'}{u.matched_segment ? ` (in ${u.matched_segment})` : ''}
                      </div>
                      <div className="text-[12.5px] text-pb-faint">
                        {u.to.length > 0 ? `To ${u.to.map(c => c.email).join(', ')}` : (u.to_note || 'Nobody to email right now')}
                      </div>
                    </li>
                  ))}
                </ol>
                {data.enrolment.hold_reason && <div className="text-[12.5px] mt-2" style={{ color: '#f5b542' }}>Held: {data.enrolment.hold_reason}</div>}
              </div>
            )}
          </div>
        )}
      </div>
    </Drawer>
  )
}

/* ── Step and template results ───────────────────────────────────────── */

const STEP_COLS = 'minmax(200px,1.4fr) 80px 80px 80px 80px 90px 90px'
const STEP_MIN = 780

function StepResults({ seq }) {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => {
    let live = true
    api.commsSeqSteps(seq.id).then(r => { if (live) setData(r) }).catch(e => { if (live) setError(e.message) })
    return () => { live = false }
  }, [seq.id])
  if (error) return <div className="text-pb-red text-sm">{error}</div>
  if (!data) return <Empty>Loading…</Empty>
  if (data.steps.length === 0) return <Empty>This campaign has no steps.</Empty>
  return (
    <div className="space-y-4">
      <TableWrap>
        <TableHead cols={STEP_COLS} minWidth={STEP_MIN}>
          <Cell head first>Step and template</Cell>
          <Cell head num>Clubs</Cell>
          <Cell head num>Sent</Cell>
          <Cell head num>Skipped</Cell>
          <Cell head num>Failed</Cell>
          <Cell head num>Delivered</Cell>
          <Cell head num last>Bounced</Cell>
        </TableHead>
        {data.steps.map(st => (
          <div key={st.step}>
            <TableRow cols={STEP_COLS} minWidth={STEP_MIN} selected>
              <Cell first>
                <div className="font-semibold text-pb-text truncate">{st.step + 1}. {st.name}</div>
                <div className="text-[11.5px] text-pb-faint truncate">{st.removed ? 'No longer in the campaign' : describeStepTiming({ anchor: st.anchor, offset_days: st.offset_days }, st.step)}</div>
              </Cell>
              <Cell num>{st.clubs_reached}</Cell>
              <Cell num>{st.sent}</Cell>
              <Cell num>{st.skipped}</Cell>
              <Cell num>{st.failed}</Cell>
              <Cell num>{st.templates.reduce((a, t) => a + t.delivered, 0)}</Cell>
              <Cell num last>{st.templates.reduce((a, t) => a + t.bounced, 0)}</Cell>
            </TableRow>
            {st.templates.map(t => (
              <TableRow key={t.template_id || t.template || 'none'} cols={STEP_COLS} minWidth={STEP_MIN}>
                <Cell first className="pl-8 text-pb-dim"><div className="truncate">{t.template || 'No template'}</div></Cell>
                <Cell num>{t.unique_contacts}</Cell>
                <Cell num>{t.sent}</Cell>
                <Cell num>{t.skipped}</Cell>
                <Cell num>{t.failed}</Cell>
                <Cell num>{t.delivered}</Cell>
                <Cell num last>{t.bounced}</Cell>
              </TableRow>
            ))}
          </div>
        ))}
      </TableWrap>
      <div className="text-[12px] text-pb-faint">
        Sent counts every email. Delivered and bounced only count what the mail service has confirmed, so a recent send can show as sent for a while.
        On a template row, the first figure counts people rather than clubs.
      </div>
    </div>
  )
}

/* ── One campaign, in the detail pane ───────────────────────────────── */

function CampaignDetail({ id, options, onChanged, onDeleted, onDuplicated, setToast }) {
  const [seq, setSeq] = useState(null)
  const [ov, setOv] = useState(null)
  const [tab, setTab] = useState(null)
  const [error, setError] = useState('')
  const [previewing, setPreviewing] = useState(false)
  const [openEnrolment, setOpenEnrolment] = useState(null)
  const [listKey, setListKey] = useState(0)
  const [confirmEnd, setConfirmEnd] = useState(false)
  const [busy, setBusy] = useState(false)
  const [title, setTitle] = useState('')   // the editable heading; saved when you press Enter or click away

  const loadSeq = useCallback(async () => {
    const s = await api.commsSeqGet(id)
    setSeq(s)
    return s
  }, [id])
  const loadOverview = useCallback(() => {
    api.commsSeqOverview(id).then(setOv).catch(() => {})
  }, [id])

  useEffect(() => {
    let live = true
    api.commsSeqGet(id)
      .then(s => { if (!live) return; setSeq(s); setTab(t => t || (s.status === 'draft' ? 'setup' : 'overview')) })
      .catch(e => { if (live) setError(e.message) })
    loadOverview()
    return () => { live = false }
  }, [id, loadOverview])

  useEffect(() => { if (seq) setTitle(seq.name) }, [seq?.name])   // eslint-disable-line react-hooks/exhaustive-deps
  // The Overview's figures (next email due, clubs enrolled) change as the campaign runs and as its setup is edited, so they are read
  // again each time the tab is opened, not only when the page loads.
  useEffect(() => { if (tab === 'overview') loadOverview() }, [tab, loadOverview])
  const commitTitle = async () => {
    if (!seq) return
    const next = title.trim()
    if (next === seq.name) { setTitle(seq.name); return }
    if (!next) { setTitle(seq.name); setToast({ title: 'Give the campaign a name', body: 'The name was left as it was.' }); return }
    try {
      const saved = await api.commsSeqRename(id, next)
      setSeq(saved)
      onChanged()
      setToast({ title: 'Renamed', body: `The campaign is now called "${saved.name}".` })
    } catch (e) {
      setTitle(seq.name)
      setToast({ title: 'Could not rename', body: e.message })
    }
  }

  const act = async (fn, done) => {
    setBusy(true)
    try {
      await fn()
      await loadSeq()
      loadOverview()
      onChanged()
      if (done) setToast(done)
    } catch (e) {
      setToast({ title: 'That did not work', body: e.message })
    } finally {
      setBusy(false)
    }
  }

  if (error) return <Note toneKey="block">{error}</Note>
  if (!seq || !options) return <Empty>Loading…</Empty>

  const status = seq.status
  const editable = status !== 'ended'
  const live = status === 'active' || status === 'paused'
  const everRan = !!seq.activated_at
  const actions = (
    <>
      {status === 'active' && <Button size="sm" disabled={busy} onClick={() => act(() => api.commsSeqRunNow(id), { title: 'Checking now', body: 'The campaign is looking for anything due.' })}>Run now</Button>}
      {status === 'active' && <Button size="sm" disabled={busy} icon="pause" onClick={() => act(() => api.commsSeqPause(id), { title: 'Paused', body: 'Nothing will send until you resume.' })}>Pause</Button>}
      {status === 'paused' && <Button size="sm" variant="primary" disabled={busy} icon="play" onClick={() => act(() => api.commsSeqResume(id), { title: 'Resumed', body: 'The campaign picks up where it left off.' })}>Resume</Button>}
      {(status === 'active' || status === 'paused') && <Button size="sm" variant="danger" disabled={busy} onClick={() => setConfirmEnd(true)}>End campaign</Button>}
      <Button size="sm" disabled={busy} title="A new draft with the same setup. It starts with no clubs and no history."
        onClick={async () => {
          setBusy(true)
          try {
            const copy = await api.commsSeqDuplicate(id)
            setToast({ title: 'Duplicated', body: `"${copy.name}" is a new draft with the same setup. Nothing is sent until you activate it.` })
            onDuplicated(copy)
          } catch (e) {
            setToast({ title: 'Could not duplicate', body: e.message })
            setBusy(false)
          }
        }}>Duplicate</Button>
      {status === 'draft' && !everRan && (
        <Button size="sm" variant="quiet-danger" disabled={busy} onClick={async () => {
          if (!window.confirm('Delete this draft campaign?')) return
          try { await api.commsSeqDelete(id); onDeleted() } catch (e) { setToast({ title: 'Could not delete', body: e.message }) }
        }}>Delete draft</Button>
      )}
    </>
  )

  const tabs = [
    { key: 'overview', label: 'Overview' },
    { key: 'recipients', label: 'Recipients' },
    { key: 'log', label: 'Log' },
    { key: 'steps', label: 'Steps and templates' },
    { key: 'setup', label: editable ? 'Setup' : 'Setup (read only)' },
  ]
  return (
    <>
      <RecordTitleRow
        name={title} onName={setTitle} placeholder="Name this campaign" ariaLabel="Campaign name"
        onSubmit={() => document.activeElement?.blur()} onBlur={commitTitle}
        blurb={`${STATUS_LABEL[status] || status} · ${seq.category === 'service' ? 'Service' : 'Marketing'} · ${seq.schedule_mode === 'recurring' ? 'Recurring' : 'Rolling'} · ${seq.steps?.length || 0} step${(seq.steps?.length || 0) === 1 ? '' : 's'}`}
        actions={actions}
      />
      <div className="mt-4 mb-5 overflow-x-auto pb-scroll">
        <SegButtons tabs={tabs} value={tab} onChange={setTab} />
      </div>
      {tab === 'overview' && <Overview seq={seq} ov={ov} />}
      {tab === 'recipients' && <Recipients key={`r${listKey}`} seq={seq} onOpen={setOpenEnrolment} />}
      {tab === 'log' && <CampaignLog seq={seq} onOpen={setOpenEnrolment} />}
      {tab === 'steps' && <StepResults seq={seq} />}
      {tab === 'setup' && (
        <SetupForm key={`${seq.id}:${seq.updated_at}:${seq.status}`} seq={seq} options={options} editable={editable} live={live}
          onSaved={s => { setSeq(s); onChanged(); loadOverview() }} onPreview={() => setPreviewing(true)} onToast={setToast} />
      )}

      {previewing && (
        <PreviewModal seq={seq} onClose={() => setPreviewing(false)}
          onActivated={async () => {
            setPreviewing(false)
            await loadSeq()
            loadOverview()
            onChanged()
            setTab('overview')
            setToast({ title: 'Activated', body: 'The first emails go out at their scheduled time.' })
          }} />
      )}
      {openEnrolment && <HistoryDrawer seq={seq} enrolmentId={openEnrolment} onClose={() => setOpenEnrolment(null)}
        onChanged={() => { setListKey(n => n + 1); loadOverview() }} />}
      {confirmEnd && (
        <Modal onClose={() => setConfirmEnd(false)} title="End this campaign?"
          subtitle="Every club still in the sequence is stopped and its remaining emails are cancelled. This cannot be undone, and an ended campaign cannot be started again."
          footer={<>
            <Button onClick={() => setConfirmEnd(false)}>Keep it running</Button>
            <Button variant="danger" disabled={busy} onClick={() => { setConfirmEnd(false); act(() => api.commsSeqEnd(id), { title: 'Campaign ended', body: 'Remaining emails were cancelled.' }) }}>End campaign</Button>
          </>}
        />
      )}
    </>
  )
}

/* ── The screen: campaigns on the left, the one in hand on the right ──── */

// The same shape as Templates and Segments (crudShell): the saved campaigns in the rail, the
// selected one beside it. The selected campaign is the URL, so /admin/comms/campaigns/<id>
// stays a deep link.
export default function CommsSequences() {
  const { id } = useParams()
  const navigate = useNavigate()
  const [rows, setRows] = useState(null)
  const [options, setOptions] = useState(null)
  const [error, setError] = useState('')
  const [q, setQ] = useState('')
  const [toast, setToast] = useState(null)
  const [creating, setCreating] = useState(false)

  const reload = useCallback(() => {
    api.commsSeqList().then(r => { setRows(r); setError('') }).catch(e => setError(e.message))
  }, [])
  useEffect(() => {
    reload()
    api.commsSeqOptions().then(setOptions).catch(() => {})
  }, [reload])

  // Opening the screen shows a campaign, not an empty pane.
  useEffect(() => {
    if (!id && rows && rows.length) navigate(`/admin/comms/campaigns/${rows[0].id}`, { replace: true })
  }, [id, rows, navigate])

  const items = (rows || []).map(r => ({
    id: r.id,
    name: r.name,
    lead: STATUS_LABEL[r.status] || r.status,
    leadColor: STATUS_LEAD_COLOR[r.status],
    sub: `${r.category === 'service' ? 'Service' : 'Marketing'} · ${r.schedule_mode === 'recurring' ? 'Recurring' : 'Rolling'} · ${r.steps?.length || 0} step${(r.steps?.length || 0) === 1 ? '' : 's'}`,
  }))
  const running = (rows || []).filter(r => r.status === 'active').length

  return (
    <BetterCommsLayout
      title="Campaigns"
      caption={rows ? `Automated email sequences · ${rows.length} saved · ${running} running` : 'Automated email sequences'}
      twoRow
      filters={<SearchInput wide value={q} onChange={setQ} placeholder="Search campaigns…" />}
      actions={<Button variant="primary" onClick={() => setCreating(true)}>New campaign</Button>}
      bare
    >
      <CrudPanes>
        <RecordListPane
          items={items} loading={rows == null && !error} selId={id} query={q}
          onSelect={cid => navigate(`/admin/comms/campaigns/${cid}`)}
          emptyText="No campaigns yet. Start one with New campaign."
        >
          <Note toneKey="calm">
            A campaign sends a planned run of emails to the clubs in a segment, using the templates you pick,
            and stops for a club when it reaches the goal. Only super admins see this screen for now.
          </Note>
        </RecordListPane>

        <DetailPane>
          {error && <Note toneKey="block" className="mb-4">{error}</Note>}
          {id
            ? <CampaignDetail key={id} id={id} options={options} setToast={setToast} onChanged={reload}
                onDeleted={() => { reload(); navigate('/admin/comms/campaigns', { replace: true }) }}
                onDuplicated={copy => { reload(); navigate(`/admin/comms/campaigns/${copy.id}`) }} />
            : <Empty>{rows && rows.length === 0 ? 'No campaigns yet. Start one with New campaign.' : 'Pick a campaign, or start a new one.'}</Empty>}
        </DetailPane>
      </CrudPanes>
      {creating && (
        <NewCampaignModal options={options} onClose={() => setCreating(false)}
          onCreated={seq => { setCreating(false); reload(); navigate(`/admin/comms/campaigns/${seq.id}`) }} />
      )}
      <Toast toast={toast} onClose={() => setToast(null)} />
    </BetterCommsLayout>
  )
}
