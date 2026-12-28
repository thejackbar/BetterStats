import { Fragment, useEffect, useMemo, useState } from 'react'
import { api } from '../../lib/api'
import {
  addDays, barKind, clubsInPeriod, dayNumber, dayOfMonth, daysInMonth, emailTitle, fmtDay, fmtFull, fmtMonth, fmtWeekday,
  perthToday, range, startOfMonth, statusLine, stepCursor, toneOf, trialLength, viewWindow, isWeekend,
} from '../../lib/trialCalendar'

// Better HQ > Reporting > Trial Summary, Calendar view. The clubs are the list's own (same chips, same
// search, same order); this screen adds when things happened, read from /trial-summary/calendar
// (services/trial_calendar.py). Every day is a Perth day. Month opens as a timeline (one row per club)
// because a month grid repeats each trial across several week rows and stops reading well past a
// dozen trials; the grid is one click away.

const RGB = { running: '56,189,248', soon: '251,191,36', ended: '248,113,113', paid: '52,211,153', muted: '148,163,184' }

function barStyle(kind, tone, startCap, endCap) {
  const rgb = RGB[tone] || RGB.running
  const radius = { borderTopLeftRadius: startCap ? 6 : 0, borderBottomLeftRadius: startCap ? 6 : 0,
    borderTopRightRadius: endCap ? 6 : 0, borderBottomRightRadius: endCap ? 6 : 0,
    marginLeft: startCap ? 3 : 0, marginRight: endCap ? 3 : 0 }
  if (kind === 'after') return { ...radius, border: '1px dotted rgba(148,163,184,.55)', marginLeft: 3, marginRight: 3, borderRadius: 6 }
  if (kind === 'left') {
    return { ...radius, background: `repeating-linear-gradient(135deg, rgba(${rgb},.13) 0 5px, transparent 5px 10px)`,
      borderTop: `1px dashed rgba(${rgb},.5)`, borderBottom: `1px dashed rgba(${rgb},.5)`,
      borderRight: endCap ? `1px dashed rgba(${rgb},.5)` : undefined }
  }
  return { ...radius, background: `rgba(${rgb},.24)`, borderTop: `1px solid rgba(${rgb},.55)`, borderBottom: `1px solid rgba(${rgb},.55)`,
    borderLeft: startCap ? `1px solid rgba(${rgb},.55)` : undefined, borderRight: endCap ? `1px solid rgba(${rgb},.55)` : undefined }
}

const MARK = {
  sign: 'bg-pb-accent text-white',
  campaign: 'bg-indigo-950 text-indigo-200 border border-indigo-500',
  one_off: 'bg-pink-950 text-pink-200 border border-pink-500',
  step: 'bg-emerald-950 text-emerald-300 border border-emerald-500',
  end: 'bg-amber-950 text-amber-300 border border-amber-600',
  ended: 'bg-red-950 text-red-300 border border-red-600',
  paid_end: 'bg-emerald-950 text-emerald-300 border border-emerald-600',
}

function Mark({ kind, children, size = 'sm' }) {
  return (
    <span className={`inline-flex items-center justify-center gap-px rounded font-bold leading-none ${MARK[kind]} ${
      size === 'xs' ? 'h-3 min-w-[12px] px-0.5 text-[8px]' : 'h-3.5 min-w-[14px] px-0.5 text-[9px]'}`}>{children}</span>
  )
}

const DOT = { campaign: 'bg-indigo-400', one_off: 'bg-pink-400', step: 'bg-emerald-400' }

// What happened on one club's day, as small marks. The timeline's day columns are too narrow for
// symbols, so there each kind is a dot and the bar's own rounded ends show where the trial starts and
// ends; the hover has the detail either way.
function Marks({ club, cal, iso, kind, size }) {
  const d = cal?.days?.[iso] || {}
  const emails = d.emails || []
  const campaigns = emails.filter((e) => e.kind === 'campaign').length
  const oneOffs = emails.length - campaigns
  const steps = (d.steps || []).length
  const t = cal?.trial || {}
  const tone = toneOf(club)
  if (size === 'dot') {
    return (
      <span className="flex items-center gap-px" data-testid="cal-dots">
        {campaigns > 0 && <span className={`w-1.5 h-1.5 rounded-sm ${DOT.campaign}`} />}
        {oneOffs > 0 && <span className={`w-1.5 h-1.5 rounded-sm ${DOT.one_off}`} />}
        {steps > 0 && <span className={`w-1.5 h-1.5 rounded-sm ${DOT.step}`} />}
      </span>
    )
  }
  return (
    <span className="flex items-center gap-0.5">
      {iso === t.start && <Mark kind="sign" size={size}>▶</Mark>}
      {campaigns > 0 && <Mark kind="campaign" size={size}>✉{campaigns > 1 ? campaigns : ''}</Mark>}
      {oneOffs > 0 && <Mark kind="one_off" size={size}>✉{oneOffs > 1 ? oneOffs : ''}</Mark>}
      {steps > 0 && <Mark kind="step" size={size}>✓{steps > 1 ? steps : ''}</Mark>}
      {kind !== 'after' && iso === t.end && (
        <Mark kind={tone === 'ended' ? 'ended' : tone === 'paid' ? 'paid_end' : 'end'} size={size}>⚑</Mark>
      )}
    </span>
  )
}

// One club's bar on one day. `label` draws the club's name at the start of a run.
function Bar({ club, cal, iso, prevIso, nextIso, today, label, size }) {
  const kind = barKind(cal, iso, today)
  if (!kind) return null
  const prev = prevIso ? barKind(cal, prevIso, today) : null
  const next = nextIso ? barKind(cal, nextIso, today) : null
  const startCap = kind === 'after' || iso === cal.trial.start || !prev || prev === 'after'
  const endCap = kind === 'after' || iso === cal.trial.end || !next || next === 'after'
  const act = cal?.days?.[iso]?.activity
  const glow = act ? Math.min(1, 0.3 + act.views / 25) : 0
  return (
    <div data-testid="cal-bar" data-org={club.org_id} data-day={iso} data-kind={kind}
      className="relative h-full w-full flex items-center cursor-pointer min-w-0">
      <div className="absolute inset-0" style={barStyle(kind, toneOf(club), startCap, endCap)} />
      {label && <span className="relative z-[1] pl-2 pr-1 text-[10.5px] font-semibold text-pb-text truncate min-w-0">{club.name}</span>}
      <span className={`absolute z-[2] ${size === 'dot' ? 'right-0.5 top-0.5' : 'right-1'}`}><Marks club={club} cal={cal} iso={iso} kind={kind} size={size} /></span>
      {act && <span data-testid="cal-activity" className="absolute left-1.5 right-1.5 bottom-0.5 h-0.5 rounded bg-pb-text" style={{ opacity: glow }} />}
    </div>
  )
}

// The hover hint for one club's day.
function Hint({ club, cal, iso, today }) {
  const d = cal?.days?.[iso] || {}
  const t = cal?.trial || {}
  const len = trialLength(cal)
  const n = dayNumber(cal, iso)
  return (
    <div data-testid="cal-hint" className="text-xs space-y-1.5">
      <div>
        <span className="font-semibold text-pb-text">{club.name}</span>
        {club.admin?.name && <span className="text-pb-faint"> · {club.admin.name}</span>}
      </div>
      <div className="text-pb-dim">
        {fmtDay(iso)}{n && (!t.end || iso <= t.end) ? ` · day ${n}${len ? ` of ${len}` : ''}` : ''}
      </div>
      <div className="text-[11px] text-pb-faint">{statusLine(club, cal, today)}</div>
      {iso === t.start && <div className="border-t border-pb-hairline pt-1.5">▶ Trial started{club.signup_channel ? ` (${club.signup_channel.toLowerCase()})` : ''}</div>}
      {(d.emails || []).map((e, i) => (
        <div key={i} className="border-t border-pb-hairline pt-1.5">
          <div>
            ✉ {e.kind === 'campaign' ? 'Campaign step' : 'BetterComms email'}: <span className="font-semibold text-pb-text">{emailTitle(e)}</span>
          </div>
          <div className="text-pb-dim">
            {e.recipients} {e.recipients === 1 ? 'recipient' : 'recipients'}
            {e.kind === 'campaign' && e.template_name && emailTitle(e) !== e.template_name ? ` · template "${e.template_name}"` : ''}
            {e.kind === 'campaign' && e.sequence_name ? ` · ${e.sequence_name}` : ''}
          </div>
        </div>
      ))}
      {(d.steps || []).length > 0 && (
        <div className="border-t border-pb-hairline pt-1.5">
          {d.steps.map((s) => (
            <div key={s.key}>✓ {s.title}{s.how === 'found' ? <span className="text-pb-faint"> (found done when the Setup page was opened)</span> : ''}</div>
          ))}
        </div>
      )}
      {d.activity ? (
        <div className="border-t border-pb-hairline pt-1.5 text-pb-dim">
          {d.activity.views} page {d.activity.views === 1 ? 'view' : 'views'} by {d.activity.people} {d.activity.people === 1 ? 'person' : 'people'}
          {d.activity.areas?.length ? ` · ${d.activity.areas.map(areaName).join(', ')}` : ''}
        </div>
      ) : iso <= today ? (
        <div className="border-t border-pb-hairline pt-1.5 text-pb-faint">Nobody at the club used the admin</div>
      ) : null}
    </div>
  )
}

const areaName = (a) => a.replace(/[-_]/g, ' ').replace(/^\w/, (ch) => ch.toUpperCase())

function Legend({ readable }) {
  const sw = (style) => <span className="inline-block w-5 h-2 rounded-sm" style={style} />
  return (
    <div className="mb-3 space-y-1">
      <div data-testid="cal-legend" className="flex flex-wrap gap-x-4 gap-y-1.5 text-[11px] text-pb-dim">
        <span className="inline-flex items-center gap-1.5"><Mark kind="sign">▶</Mark>Trial started</span>
        <span className="inline-flex items-center gap-1.5">{sw({ background: `rgba(${RGB.running},.35)` })}Days on trial so far</span>
        <span className="inline-flex items-center gap-1.5">{sw({ background: `repeating-linear-gradient(135deg, rgba(${RGB.running},.35) 0 4px, transparent 4px 8px)`, border: `1px dashed rgba(${RGB.running},.6)` })}Days still to run</span>
        <span className="inline-flex items-center gap-1.5">{sw({ background: `rgba(${RGB.soon},.4)` })}Ending within 3 days</span>
        <span className="inline-flex items-center gap-1.5">{sw({ background: `rgba(${RGB.ended},.32)` })}Trial ended</span>
        <span className="inline-flex items-center gap-1.5">{sw({ background: `rgba(${RGB.paid},.35)` })}Paying</span>
        <span className="inline-flex items-center gap-1.5"><Mark kind="end">⚑</Mark>Trial end</span>
        <span className="inline-flex items-center gap-1.5"><Mark kind="campaign">✉</Mark><span className={`w-1.5 h-1.5 rounded-sm ${DOT.campaign}`} />Campaign step email</span>
        <span className="inline-flex items-center gap-1.5"><Mark kind="one_off">✉</Mark><span className={`w-1.5 h-1.5 rounded-sm ${DOT.one_off}`} />One-off BetterComms email</span>
        <span className="inline-flex items-center gap-1.5"><Mark kind="step">✓</Mark><span className={`w-1.5 h-1.5 rounded-sm ${DOT.step}`} />Setup step done</span>
        <span className="inline-flex items-center gap-1.5"><span className="inline-block w-5 h-0.5 bg-pb-text" />Club used the admin (brighter is more)</span>
      </div>
      <p className="text-[11px] text-pb-faint max-w-4xl">
        Days are Perth days. The timeline draws emails and steps as dots and each trial's start and end as the bar's rounded ends. Hover a day for the detail; click a bar to keep that club picked out, and its name to open its row in the list.
        Setup steps our team ticked are left out. A step the Setup page found done is dated the day it noticed, and one found before that
        was recorded has no date. A paying club&rsquo;s first paid day is not on record, so its bar covers its trial only.
        {!readable && ' No outreach org is set up in BetterComms, so one-off emails cannot be shown.'}
      </p>
    </div>
  )
}

function NameCell({ club, cal, today, onOpen }) {
  return (
    <button type="button" data-org={club.org_id} data-testid="cal-name" onClick={() => onOpen(club.org_id)}
      title="Open this club's row in the list"
      className="h-full w-full text-left px-2.5 flex items-center gap-1.5 min-w-0 border-r border-pb-hairline hover:bg-pb-surface2">
      <span className="text-[11.5px] font-semibold text-pb-text whitespace-nowrap">{club.name}</span>
      <span className="text-[10.5px] text-pb-faint truncate min-w-0">{statusLine(club, cal, today)}</span>
    </button>
  )
}

function MonthTimeline({ clubs, calendar, cursor, today, dim, onOpen }) {
  const first = startOfMonth(cursor)
  const days = range(first, addDays(first, daysInMonth(first) - 1))
  const rows = clubsInPeriod(clubs, calendar, days, today)
  if (!rows.length) return <Empty />
  return (
    <div className="pb-card overflow-x-auto" data-testid="cal-timeline">
      <div className="grid min-w-[980px]" style={{ gridTemplateColumns: `250px repeat(${days.length}, minmax(22px, 1fr))` }}>
        <div className="sticky left-0 z-10 bg-pb-surface px-2.5 py-2 font-mono text-[10px] text-pb-faint border-b border-pb-hairline">CLUB ({rows.length})</div>
        {days.map((d) => (
          <div key={d} className={`py-1.5 text-center border-b border-pb-hairline ${isWeekend(d) ? 'bg-white/[.02]' : ''}`}>
            <span className="block font-mono text-[9px] text-pb-faint">{fmtWeekday(d).slice(0, 1)}</span>
            <span className={`inline-flex items-center justify-center w-5 h-5 text-[11px] ${d === today ? 'rounded-full bg-pb-accent text-white font-bold' : 'text-pb-dim'}`}>{dayOfMonth(d)}</span>
          </div>
        ))}
        {rows.map((c) => {
          const cal = calendar.clubs[c.org_id]
          const faded = dim && dim !== c.org_id
          return (
            <Fragment key={c.org_id}>
              <div data-testid="cal-row" data-org={c.org_id} className={`sticky left-0 z-10 bg-pb-surface h-6 ${faded ? 'opacity-20' : ''}`}>
                <NameCell club={c} cal={cal} today={today} onOpen={onOpen} />
              </div>
              {days.map((d, i) => (
                <div key={d} className={`h-6 py-[3px] border-r border-pb-hairline ${d === today ? 'bg-violet-500/10' : isWeekend(d) ? 'bg-white/[.02]' : ''} ${faded ? 'opacity-20' : ''}`}>
                  <Bar club={c} cal={cal} iso={d} prevIso={i > 0 ? days[i - 1] : addDays(d, -1)} nextIso={i < days.length - 1 ? days[i + 1] : addDays(d, 1)} today={today} size="dot" />
                </div>
              ))}
            </Fragment>
          )
        })}
      </div>
    </div>
  )
}

function MonthGrid({ clubs, calendar, cursor, today, dim }) {
  const { start, end } = viewWindow('month', cursor)
  const month = cursor.slice(0, 7)
  const weeks = []
  for (let w = start; w <= end; w = addDays(w, 7)) weeks.push(range(w, addDays(w, 6)))
  if (!clubsInPeriod(clubs, calendar, range(start, end), today).length) return <Empty />
  return (
    <div className="pb-card overflow-x-auto" data-testid="cal-grid">
      <div className="min-w-[760px]">
        <div className="grid grid-cols-7 border-b border-pb-hairline">
          {['MON', 'TUE', 'WED', 'THU', 'FRI', 'SAT', 'SUN'].map((x) => (
            <div key={x} className="py-2 text-center font-mono text-[10px] tracking-widest text-pb-faint">{x}</div>
          ))}
        </div>
        {weeks.map((days) => {
          const rows = clubsInPeriod(clubs, calendar, days, today)
          return (
            <div key={days[0]} className="relative grid grid-cols-7 border-b border-pb-hairline last:border-b-0"
              style={{ minHeight: Math.max(70, 32 + rows.length * 18 + 8) }}>
              {days.map((d) => (
                <div key={d} className={`border-r border-pb-hairline last:border-r-0 px-1.5 pt-1 ${d === today ? 'bg-violet-500/5' : ''}`}>
                  <span className={`inline-flex items-center justify-center w-5 h-5 text-[11px] ${
                    d === today ? 'rounded-full bg-pb-accent text-white font-bold' : d.slice(0, 7) === month ? 'text-pb-text' : 'text-pb-faintest'}`}>{dayOfMonth(d)}</span>
                </div>
              ))}
              <div className="absolute inset-x-0 top-8 grid grid-cols-7 gap-y-0.5">
                {rows.map((c, r) => {
                  const cal = calendar.clubs[c.org_id]
                  return days.map((d, i) => {
                    if (!barKind(cal, d, today)) return null
                    const prev = i > 0 ? barKind(cal, days[i - 1], today) : null
                    return (
                      <div key={`${c.org_id}-${d}`} className={`h-4 ${dim && dim !== c.org_id ? 'opacity-20' : ''}`} style={{ gridRow: r + 1, gridColumn: i + 1 }}>
                        <Bar club={c} cal={cal} iso={d} prevIso={addDays(d, -1)} nextIso={addDays(d, 1)} today={today}
                          label={!prev || prev === 'after' || barKind(cal, d, today) === 'after'} size="xs" />
                      </div>
                    )
                  })
                })}
              </div>
            </div>
          )
        })}
      </div>
    </div>
  )
}

function WeekView({ clubs, calendar, cursor, today, dim, onOpen }) {
  const { start, end } = viewWindow('week', cursor)
  const days = range(start, end)
  const rows = clubsInPeriod(clubs, calendar, days, today)
  if (!rows.length) return <Empty />
  return (
    <div className="pb-card overflow-x-auto" data-testid="cal-week">
      <div className="grid min-w-[900px]" style={{ gridTemplateColumns: '200px repeat(7, minmax(0, 1fr))' }}>
        <div className="px-2.5 py-2 font-mono text-[10px] text-pb-faint border-b border-pb-hairline">CLUB ({rows.length})</div>
        {days.map((d) => (
          <div key={d} className={`py-2 text-center font-mono text-[10px] border-b border-pb-hairline ${d === today ? 'text-pb-text' : 'text-pb-faint'}`}>
            {fmtWeekday(d).toUpperCase()} {dayOfMonth(d)}
          </div>
        ))}
        {rows.map((c) => {
          const cal = calendar.clubs[c.org_id]
          const faded = dim && dim !== c.org_id ? 'opacity-20' : ''
          return (
            <Fragment key={c.org_id}>
              <button type="button" data-org={c.org_id} data-testid="cal-name" onClick={() => onOpen(c.org_id)}
                className={`text-left px-2.5 py-2 border-b border-r border-pb-hairline hover:bg-pb-surface2 ${faded}`}>
                <span className="block text-xs font-semibold text-pb-text">{c.name}</span>
                <span className="block text-[11px] text-pb-faint">{statusLine(c, cal, today)}</span>
              </button>
              {days.map((d) => {
                const kind = barKind(cal, d, today)
                const ev = cal.days?.[d] || {}
                const n = dayNumber(cal, d)
                return (
                  <div key={d} data-testid="cal-cell" data-org={kind ? c.org_id : undefined} data-day={kind ? d : undefined}
                    className={`relative min-h-[72px] p-1.5 pb-4 border-b border-r border-pb-hairline text-[11px] ${d === today ? 'ring-1 ring-inset ring-pb-accent' : ''} ${faded}`}
                    style={kind && kind !== 'after' ? { background: kind === 'left'
                      ? `repeating-linear-gradient(135deg, rgba(${RGB[toneOf(c)]},.06) 0 6px, transparent 6px 12px)`
                      : `rgba(${RGB[toneOf(c)]},.08)` } : undefined}>
                    {d === cal.trial?.start && <Ev mark="sign" sym="▶">Trial started</Ev>}
                    {(ev.emails || []).map((e, i) => (
                      <Ev key={i} mark={e.kind} sym="✉">{emailTitle(e)} · {e.recipients}</Ev>
                    ))}
                    {(ev.steps || []).map((s) => <Ev key={s.key} mark="step" sym="✓">{s.title}</Ev>)}
                    {ev.activity && <div className="text-pb-faint">{ev.activity.views} views{ev.activity.areas?.[0] ? ` · ${areaName(ev.activity.areas[0])}` : ''}</div>}
                    {kind !== 'after' && d === cal.trial?.end && (
                      <Ev mark={toneOf(c) === 'ended' ? 'ended' : toneOf(c) === 'paid' ? 'paid_end' : 'end'} sym="⚑">
                        Trial {d <= today ? 'ended' : 'ends'}
                      </Ev>
                    )}
                    {kind && kind !== 'after' && d !== cal.trial?.end && <span className="absolute right-1.5 bottom-1 font-mono text-[9px] text-pb-faint">day {n}</span>}
                  </div>
                )
              })}
            </Fragment>
          )
        })}
      </div>
    </div>
  )
}

function Ev({ mark, sym, children }) {
  return <div className="flex items-start gap-1 mb-0.5 text-pb-dim"><Mark kind={mark}>{sym}</Mark><span className="min-w-0">{children}</span></div>
}

function DayView({ clubs, calendar, cursor, today, onOpen }) {
  const on = clubsInPeriod(clubs, calendar, [cursor], today)
  const cal = (c) => calendar.clubs[c.org_id]
  const emails = on.flatMap((c) => (cal(c).days?.[cursor]?.emails || []).map((e, i) => ({ c, e, i })))
  const steps = on.flatMap((c) => (cal(c).days?.[cursor]?.steps || []).map((s) => ({ c, s })))
  return (
    <div className="grid gap-3 md:grid-cols-3" data-testid="cal-day">
      <div className="pb-card p-3">
        <h3 className="font-mono text-[10px] text-pb-faint mb-2">EMAILS SENT ({emails.length})</h3>
        {emails.length ? emails.map(({ c, e, i }) => (
          <div key={`${c.org_id}-${i}`} className="py-1.5 border-t border-pb-hairline first:border-t-0 text-xs text-pb-dim">
            <ClubLink c={c} onOpen={onOpen} />
            <div className="flex items-start gap-1 mt-0.5"><Mark kind={e.kind}>✉</Mark><span>{emailTitle(e)} · {e.recipients} {e.recipients === 1 ? 'recipient' : 'recipients'}</span></div>
          </div>
        )) : <p className="text-xs text-pb-faint">None</p>}
      </div>
      <div className="pb-card p-3">
        <h3 className="font-mono text-[10px] text-pb-faint mb-2">SETUP STEPS DONE ({steps.length})</h3>
        {steps.length ? steps.map(({ c, s }) => (
          <div key={`${c.org_id}-${s.key}`} className="py-1.5 border-t border-pb-hairline first:border-t-0 text-xs text-pb-dim">
            <ClubLink c={c} onOpen={onOpen} />
            <div>{s.title}{s.how === 'found' ? ' (found done)' : ''}</div>
          </div>
        )) : <p className="text-xs text-pb-faint">None</p>}
      </div>
      <div className="pb-card p-3">
        <h3 className="font-mono text-[10px] text-pb-faint mb-2">CLUBS ON TRIAL THIS DAY ({on.length})</h3>
        {on.length ? on.map((c) => {
          const a = cal(c).days?.[cursor]?.activity
          const n = dayNumber(cal(c), cursor)
          const len = trialLength(cal(c))
          return (
            <div key={c.org_id} className="py-1.5 border-t border-pb-hairline first:border-t-0 text-xs text-pb-dim">
              <ClubLink c={c} onOpen={onOpen} />
              <span className="text-pb-faint"> · day {n}{len ? ` of ${len}` : ''}</span>
              <div>{a ? `${a.views} page views${a.areas?.length ? ` · ${a.areas.map(areaName).join(', ')}` : ''}` : <span className="text-pb-faint">No admin use</span>}</div>
            </div>
          )
        }) : <p className="text-xs text-pb-faint">None</p>}
      </div>
    </div>
  )
}

function ClubLink({ c, onOpen }) {
  return <button type="button" onClick={() => onOpen(c.org_id)} className="font-semibold text-pb-text hover:underline">{c.name}</button>
}

function Empty() {
  return (
    <div className="pb-card p-6 text-center text-sm text-pb-dim" data-testid="cal-empty">
      No trial among the clubs these filters leave runs in this period.
    </div>
  )
}

const VIEWS = [['month', 'Month'], ['week', 'Week'], ['day', 'Day']]
const LAYOUTS = [['timeline', 'Timeline'], ['grid', 'Grid']]

export default function TrialSummaryCalendar({ clubs, view, layout, cursor, onChange, onOpenClub }) {
  const [state, setState] = useState({ key: '', data: null, error: '' })
  const [hover, setHover] = useState(null)
  const [pinned, setPinned] = useState(null)
  const date = cursor || perthToday()
  const { start, end } = viewWindow(view, date)
  const key = `${start}:${end}`

  useEffect(() => {
    let live = true
    setState((s) => ({ ...s, error: '' }))
    api.superTrialCalendar(start, end)
      .then((data) => { if (live) setState({ key, data, error: '' }) })
      .catch((e) => { if (live) setState({ key, data: null, error: e.message || 'Could not load the calendar.' }) })
    return () => { live = false }
  }, [start, end, key])

  const calendar = state.key === key ? state.data : null
  const today = calendar?.today || perthToday()
  const byId = useMemo(() => Object.fromEntries(clubs.map((c) => [c.org_id, c])), [clubs])

  const title = view === 'month' ? fmtMonth(date)
    : view === 'week' ? `${fmtDay(start)} to ${fmtDay(end)} ${end.slice(0, 4)}` : fmtFull(date)

  const onMove = (e) => {
    const el = e.target.closest('[data-org]')
    if (!el) { if (hover) setHover(null); return }
    const next = { org: el.dataset.org, day: el.dataset.day || null, x: e.clientX, y: e.clientY }
    setHover(next)
  }
  const onClick = (e) => {
    const el = e.target.closest('[data-testid="cal-bar"]')
    if (el) setPinned((p) => (p === el.dataset.org ? null : el.dataset.org))
  }
  const dim = pinned || hover?.org || null
  const hintClub = hover?.day ? byId[hover.org] : null
  const hintCal = hintClub ? calendar?.clubs?.[hover.org] : null

  const pill = (on) => `px-3 py-1 rounded-full border text-xs ${on ? 'border-pb-text text-emerald-300' : 'border-pb-hairline text-pb-dim hover:border-pb-dim'}`
  return (
    <div data-testid="trial-calendar">
      <div className="flex flex-wrap items-center gap-2 mb-3">
        <button type="button" data-testid="cal-prev" aria-label="Previous" onClick={() => onChange({ date: stepCursor(view, date, -1) })}
          className="px-2.5 py-1 rounded border border-pb-hairline text-pb-dim hover:text-pb-text">‹</button>
        <button type="button" data-testid="cal-today" onClick={() => onChange({ date: null })} className={pill(false)}>Today</button>
        <button type="button" data-testid="cal-next" aria-label="Next" onClick={() => onChange({ date: stepCursor(view, date, 1) })}
          className="px-2.5 py-1 rounded border border-pb-hairline text-pb-dim hover:text-pb-text">›</button>
        <h2 data-testid="cal-title" className="text-base sm:text-lg font-semibold text-pb-text mx-1">{title}</h2>
        <span className="flex-1" />
        {view === 'month' && (
          <span className="inline-flex rounded-full border border-pb-hairline overflow-hidden mr-1">
            {LAYOUTS.map(([k, label]) => (
              <button key={k} type="button" data-testid={`cal-layout-${k}`} aria-pressed={layout === k} onClick={() => onChange({ layout: k })}
                className={`px-3 py-1 text-xs ${layout === k ? 'bg-pb-surface2 text-pb-text' : 'text-pb-dim hover:text-pb-text'}`}>{label}</button>
            ))}
          </span>
        )}
        {VIEWS.map(([k, label]) => (
          <button key={k} type="button" data-testid={`cal-view-${k}`} aria-pressed={view === k} onClick={() => onChange({ cal: k })} className={pill(view === k)}>{label}</button>
        ))}
      </div>
      <Legend readable={calendar ? calendar.one_off_emails_readable !== false : true} />

      {state.error && <p className="text-sm text-red-400 bg-red-500/10 border border-red-500/20 rounded-lg px-4 py-3 mb-3">{state.error}</p>}
      {!calendar && !state.error && <p className="text-sm text-pb-dim" data-testid="cal-loading">Loading the calendar&hellip;</p>}
      {calendar && (
        <div onMouseMove={onMove} onMouseLeave={() => setHover(null)} onClick={onClick}>
          {view === 'month' && layout !== 'grid' && <MonthTimeline clubs={clubs} calendar={calendar} cursor={date} today={today} dim={dim} onOpen={onOpenClub} />}
          {view === 'month' && layout === 'grid' && <MonthGrid clubs={clubs} calendar={calendar} cursor={date} today={today} dim={dim} />}
          {view === 'week' && <WeekView clubs={clubs} calendar={calendar} cursor={date} today={today} dim={dim} onOpen={onOpenClub} />}
          {view === 'day' && <DayView clubs={clubs} calendar={calendar} cursor={date} today={today} onOpen={onOpenClub} />}
        </div>
      )}
      {pinned && byId[pinned] && (
        <p className="mt-2 text-[11px] text-pb-faint">
          Showing {byId[pinned].name}. <button type="button" className="underline hover:text-pb-text" onClick={() => setPinned(null)}>Show every club</button>
        </p>
      )}
      {hintClub && hintCal && (
        <div className="fixed z-50 pointer-events-none max-w-[320px] rounded-lg border border-pb-hairline bg-pb-surface shadow-xl p-2.5"
          style={{ left: Math.min(hover.x + 14, window.innerWidth - 330), top: Math.min(hover.y + 14, window.innerHeight - 220) }}>
          <Hint club={hintClub} cal={hintCal} iso={hover.day} today={today} />
        </div>
      )}
    </div>
  )
}
