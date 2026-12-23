import { useEffect, useState } from 'react'
import { Navigate } from 'react-router-dom'
import { api } from '../../lib/api'
import { useAuth } from '../../contexts/AuthContext'
import AdminLayout from '../../components/admin/AdminLayout'
import RecordPaymentModal from '../../components/admin/RecordPaymentModal'

// Better HQ > CRM > Revenues. What clubs have paid, by year, module and club
// (services/revenues.py). Named people only: the server refuses anyone else, and this
// page sends them back to the CRM hub.

const TH = 'px-3 py-2.5 font-mono text-[10px] tracking-wide2 uppercase font-normal whitespace-nowrap'
const TD = 'px-3 py-2 text-right font-mono whitespace-nowrap'

const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`
const dollars = (cents) => {
  const v = (cents || 0) / 100
  return v.toLocaleString('en-AU', { style: 'currency', currency: 'AUD', minimumFractionDigits: v % 1 ? 2 : 0, maximumFractionDigits: 2 })
}
const fmtDate = (iso) => new Date(`${iso}T00:00:00`).toLocaleDateString('en-AU', { day: 'numeric', month: 'short', year: 'numeric' })

function Card({ label, value, sub, testid }) {
  return (
    <div className="pb-card p-4" data-testid={testid}>
      <p className="font-mono text-[10px] tracking-wide2 uppercase text-pb-faint">{label}</p>
      <p className="text-2xl font-display font-bold text-pb-text mt-1 tabular-nums">{value}</p>
      <p className="text-[11px] text-pb-faint mt-1">{sub}</p>
    </div>
  )
}

function Section({ title, note, testid, children }) {
  return (
    <section className="mb-7" data-testid={testid}>
      <h2 className="font-display font-bold text-pb-text">{title}</h2>
      {note && <p className="text-[12px] text-pb-faint mt-0.5">{note}</p>}
      <div className="pb-card overflow-x-auto mt-2">{children}</div>
    </section>
  )
}

function PeriodCells({ periods, values, total, bold }) {
  const cls = `${TD} ${bold ? 'text-pb-text font-semibold' : 'text-pb-dim'}`
  return (
    <>
      {periods.map((p) => <td key={p.key} className={cls}>{values[p.key] ? dollars(values[p.key]) : '–'}</td>)}
      <td className={`${TD} text-pb-text font-semibold`}>{dollars(total)}</td>
    </>
  )
}

function ClubNote({ c }) {
  const bits = []
  c.unpaid.forEach((u) => bits.push(`${dollars(u.inc_cents)} unpaid since ${fmtDate(u.date)}`))
  if (!c.payments.length) bits.push('no payment recorded')
  if (c.past_due) bits.push('past due')
  if (c.past_due_by_hand) bits.push('marked Past due by hand')
  if (c.lapsed_on) bits.push(`last payment covered to ${fmtDate(c.lapsed_on)}`)
  if (!bits.length) return null
  return <span className="block text-[11px] text-amber-300 whitespace-normal">{bits.join(' · ')}</span>
}

function ClubRows({ c, periods, open, onToggle, onRecord, onVoid }) {
  return (
    <>
      <tr className="border-b border-pb-hairline hover:bg-pb-surface2/40" data-testid="revenue-club">
        <td className="px-3 py-2 min-w-[190px]">
          <button type="button" onClick={onToggle} aria-expanded={open} className="text-left text-pb-text hover:text-pb-accent-ink">
            <span className="inline-block w-4 text-pb-faint">{open ? '▾' : '▸'}</span>{c.name}
          </button>
          <span className="block pl-4"><ClubNote c={c} /></span>
        </td>
        <PeriodCells periods={periods} values={c.by_period} total={c.total_cents} />
        <td className={`${TD} text-pb-dim`}>
          {c.arr_cents ? dollars(c.arr_cents) : '–'}
          {c.hand_arr_cents > 0 && <span className="block text-[10px] text-pb-faint">{dollars(c.hand_arr_cents)} set by hand</span>}
        </td>
        <td className={`${TD} text-pb-dim`}>{c.renews ? fmtDate(c.renews) : '–'}</td>
      </tr>
      {open && c.modules.map((m) => (
        <tr key={m.key} className="bg-pb-surface2/30 text-[12px]" data-testid="revenue-club-module">
          <td className="pl-10 pr-3 py-1.5 text-pb-dim">
            {m.name}
            {m.held === 'direct' && <span className="text-pb-faint"> (paid outside Stripe)</span>}
            {m.held === 'hand' && <span className="text-pb-faint"> (set by hand)</span>}
            {!m.held && <span className="text-pb-faint"> (not held now)</span>}
          </td>
          <PeriodCells periods={periods} values={m.by_period} total={m.total_cents} />
          <td className={`${TD} text-pb-faint`}>{m.arr_cents ? dollars(m.arr_cents) : '–'}</td>
          <td />
        </tr>
      ))}
      {open && (
        <tr className="bg-pb-surface2/30 border-b border-pb-hairline">
          <td colSpan={periods.length + 4} className="pl-10 pr-3 pt-1 pb-3 text-[12px] text-pb-faint">
            {c.payments.length === 0 ? 'No payment recorded.' : c.payments.map((p) => (
              <div key={p.id} className="py-0.5" data-testid="revenue-payment">
                <span className="text-pb-dim">{fmtDate(p.date)}</span>
                {' · '}{dollars(p.ex_cents)} ({dollars(p.inc_cents)} with GST) · {p.reason} · {p.modules.join(', ')} · {p.method}
                {p.coupon && ` · code ${p.coupon}`}
                {p.reference && ` · ref ${p.reference}`}
                {p.recorded && ` · covers to ${fmtDate(p.covers_until)}`}
                {p.recorded_by && ` · by ${p.recorded_by}`}
                {p.recorded && (
                  <button type="button" onClick={() => onVoid(p, c)} className="ml-2 underline hover:text-pb-text">Remove</button>
                )}
                {p.note && <span className="block pl-3">{p.note}</span>}
              </div>
            ))}
            <button type="button" onClick={() => onRecord(c.org_id)} className="mt-2 px-2.5 py-1 rounded border border-pb-hairline text-pb-dim hover:text-pb-text">
              Record a payment
            </button>
          </td>
        </tr>
      )}
    </>
  )
}

function Revenues() {
  const [basis, setBasis] = useState('fy')
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [open, setOpen] = useState(() => new Set())
  const [reload, setReload] = useState(0)
  const [recording, setRecording] = useState(null) // null | { orgId }

  useEffect(() => {
    let alive = true
    setError('')
    api.superRevenues(basis)
      .then((d) => { if (alive) setData(d) })
      .catch((e) => { if (alive) setError(e.message || 'Could not load revenues') })
    return () => { alive = false }
  }, [basis, reload])

  const toggle = (id) => setOpen((prev) => {
    const next = new Set(prev)
    if (!next.delete(id)) next.add(id)
    return next
  })

  const voidPayment = async (p, c) => {
    if (!window.confirm(`Remove the ${dollars(p.inc_cents)} payment recorded for ${c.name} on ${fmtDate(p.date)}? The club's modules stay as they are.`)) return
    try {
      await api.superVoidPayment(p.id)
      setReload((n) => n + 1)
    } catch (e) {
      setError(e.message || 'Could not remove the payment')
    }
  }

  const periods = data?.periods || []
  const all = data?.all_time
  const rec = data?.recurring
  const now = periods.find((p) => p.key === data?.current_period)
  const season = data?.basis === 'season'

  return (
    <AdminLayout>
      <div className="max-w-[1200px] mx-auto">
        <div className="flex flex-wrap items-end justify-between gap-3 mb-5">
          <div>
            <h1 className="font-display font-bold text-2xl text-pb-text">Revenues</h1>
            <p className="text-sm text-pb-faint mt-1 max-w-2xl">
              Money received through Stripe, plus payments recorded here by hand, on the day they were paid. Figures
              are before GST unless they say otherwise. Refunds and Stripe&rsquo;s fees are not taken off.
            </p>
          </div>
          <div className="flex flex-wrap gap-1" role="group" aria-label="Year">
            <button type="button" onClick={() => setRecording({ orgId: '' })} disabled={!data} data-testid="record-payment"
              className="px-3 py-1.5 mr-2 rounded border border-pb-accent text-pb-accent-ink text-[12px] disabled:opacity-50">
              Record a payment
            </button>
            {[['fy', 'Tax year'], ['season', 'Season']].map(([k, label]) => (
              <button key={k} type="button" onClick={() => setBasis(k)} aria-pressed={basis === k} data-testid={`basis-${k}`}
                className={`px-3 py-1.5 rounded border text-[12px] ${basis === k ? 'border-pb-accent text-pb-text' : 'border-pb-hairline text-pb-faint hover:text-pb-text'}`}>
                {label}
              </button>
            ))}
          </div>
        </div>

        {error && <p className="text-sm text-red-400 bg-red-500/10 border border-red-500/20 rounded-lg px-4 py-3 mb-4">{error}</p>}
        {!data && !error && <p className="text-sm text-pb-dim">Loading…</p>}

        {data && (
          <>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 mb-7">
              <Card testid="card-all-time" label="All time" value={dollars(all.ex_cents)}
                sub={`${dollars(all.inc_cents)} with GST, ${plural(all.payments, 'payment')} from ${plural(all.clubs, 'club')}`} />
              <Card testid="card-current" label={`${season ? '' : 'Tax year '}${now.label}${season && now.key === now.label ? ' season' : ''}`} value={dollars(now.ex_cents)}
                sub={`${dollars(now.inc_cents)} with GST, ${plural(now.payments, 'payment')}`} />
              <Card testid="card-arr" label="ARR" value={dollars(rec.arr_cents)}
                sub={`${plural(rec.clubs, 'paying club')}${rec.direct_arr_cents ? `, ${dollars(rec.direct_arr_cents)} paid outside Stripe` : ''}${rec.past_due_arr_cents ? `, ${dollars(rec.past_due_arr_cents)} past due` : ''}`} />
              <Card testid="card-mrr" label="MRR" value={dollars(rec.mrr_cents)} sub="ARR divided by 12. Every plan is billed yearly." />
            </div>

            <Section title="By year" testid="by-year"
              note={season ? 'A season runs September to April. May to August is shown on its own so the total covers everything.' : 'July to June.'}>
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-pb-faint border-b border-pb-hairline text-right">
                    <th className={`${TH} text-left`}>{season ? 'Season' : 'Tax year'}</th>
                    <th className={TH}>Payments</th><th className={TH}>Clubs</th>
                    <th className={TH}>Before GST</th><th className={TH}>With GST</th>
                  </tr>
                </thead>
                <tbody>
                  {periods.map((p) => (
                    <tr key={p.key} className="border-b border-pb-hairline">
                      <td className="px-3 py-2 text-pb-text whitespace-nowrap">{p.label}{p.key === data.current_period && <span className="text-pb-faint"> to date</span>}</td>
                      <td className={`${TD} text-pb-dim`}>{p.payments}</td><td className={`${TD} text-pb-dim`}>{p.clubs}</td>
                      <td className={`${TD} text-pb-text`}>{dollars(p.ex_cents)}</td><td className={`${TD} text-pb-dim`}>{dollars(p.inc_cents)}</td>
                    </tr>
                  ))}
                </tbody>
                <tfoot>
                  <tr className="font-semibold text-pb-text">
                    <td className="px-3 py-2">All time</td>
                    <td className={TD}>{all.payments}</td><td className={TD}>{all.clubs}</td>
                    <td className={TD}>{dollars(all.ex_cents)}</td><td className={TD}>{dollars(all.inc_cents)}</td>
                  </tr>
                </tfoot>
              </table>
            </Section>

            <Section title="By module" testid="by-module"
              note="A discount is shared across everything on the invoice. ARR is the list price each module renews at.">
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-pb-faint border-b border-pb-hairline text-right">
                    <th className={`${TH} text-left`}>Module</th>
                    {periods.map((p) => <th key={p.key} className={TH}>{p.label}</th>)}
                    <th className={TH}>All time</th><th className={TH}>Clubs</th><th className={TH}>ARR</th><th className={TH}>MRR</th>
                    <th className={TH}>Set by hand</th>
                  </tr>
                </thead>
                <tbody>
                  {data.modules.map((m) => (
                    <tr key={m.key} className="border-b border-pb-hairline" data-testid={`module-${m.key}`}>
                      <td className="px-3 py-2 text-pb-text whitespace-nowrap">{m.name}</td>
                      <PeriodCells periods={periods} values={m.by_period} total={m.total_cents} />
                      <td className={`${TD} text-pb-dim`}>{m.clubs}</td>
                      <td className={`${TD} text-pb-text`}>{dollars(m.arr_cents)}</td>
                      <td className={`${TD} text-pb-dim`}>{dollars(m.mrr_cents)}</td>
                      <td className={`${TD} text-pb-faint`}>{m.hand_clubs ? `${plural(m.hand_clubs, 'club')}, ${dollars(m.hand_arr_cents)}` : '–'}</td>
                    </tr>
                  ))}
                </tbody>
                <tfoot>
                  <tr className="font-semibold text-pb-text">
                    <td className="px-3 py-2">All modules</td>
                    <PeriodCells bold periods={periods} values={Object.fromEntries(periods.map((p) => [p.key, p.ex_cents]))} total={all.ex_cents} />
                    <td className={TD}>{rec.clubs}</td><td className={TD}>{dollars(rec.arr_cents)}</td><td className={TD}>{dollars(rec.mrr_cents)}</td>
                    <td className={`${TD} text-pb-faint`}>{plural(rec.hand_clubs, 'club')}, {dollars(rec.hand_arr_cents)}</td>
                  </tr>
                </tfoot>
              </table>
            </Section>

            <Section title="By club" testid="by-club"
              note="Open a club for its modules and payments. “Set by hand” means a super admin made it Active: nothing here says whether the club paid, so it is left out of ARR until a payment is recorded.">
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-pb-faint border-b border-pb-hairline text-right">
                    <th className={`${TH} text-left`}>Club</th>
                    {periods.map((p) => <th key={p.key} className={TH}>{p.label}</th>)}
                    <th className={TH}>All time</th><th className={TH}>ARR</th><th className={TH}>Renews</th>
                  </tr>
                </thead>
                <tbody>
                  {data.clubs.map((c) => (
                    <ClubRows key={c.org_id} c={c} periods={periods} open={open.has(c.org_id)} onToggle={() => toggle(c.org_id)}
                      onRecord={(orgId) => setRecording({ orgId })} onVoid={voidPayment} />
                  ))}
                  {data.clubs.length === 0 && <tr><td colSpan={periods.length + 4} className="px-3 py-4 text-pb-faint">No club has paid or holds a paid module yet.</td></tr>}
                </tbody>
                <tfoot>
                  <tr className="font-semibold text-pb-text">
                    <td className="px-3 py-2">All clubs</td>
                    <PeriodCells bold periods={periods} values={Object.fromEntries(periods.map((p) => [p.key, p.ex_cents]))} total={all.ex_cents} />
                    <td className={TD}>{dollars(rec.arr_cents)}</td><td />
                  </tr>
                </tfoot>
              </table>
            </Section>

            {all.estimated_payments > 0 && (
              <p className="text-[12px] text-pb-faint" data-testid="estimated-note">
                {plural(all.estimated_payments, 'early payment has', 'early payments have')} no before-GST figure on record, so GST was worked out at 10%.
              </p>
            )}
          </>
        )}
        {recording && data && (
          <RecordPaymentModal data={data} orgId={recording.orgId} onClose={() => setRecording(null)}
            onSaved={() => { setRecording(null); setReload((n) => n + 1) }} />
        )}
      </div>
    </AdminLayout>
  )
}

export default function SuperRevenues() {
  const { user } = useAuth()
  if (!user?.can_view_revenues) return <Navigate to="/admin/super/hub/crm" replace />
  return <Revenues />
}
