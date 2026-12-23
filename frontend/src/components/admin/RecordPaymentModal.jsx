import { useState } from 'react'
import { api } from '../../lib/api'

// A payment a club made outside Stripe, recorded on the Revenues page
// (services/manual_payments.py). `data` is the Revenues payload.

const FIELD = 'w-full min-w-0 bg-pb-surface2 border border-pb-hairline rounded px-2.5 py-2 text-[13px] text-pb-text focus:outline-none focus:border-pb-accent'
const LABEL = 'block text-[12px] text-pb-dim mb-1'

const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
const yearAfter = (day) => {
  const [y, m, d] = day.split('-').map(Number)
  return y ? iso(new Date(y + 1, m - 1, m === 2 && d === 29 ? 28 : d)) : ''
}
const dollars = (cents) => (cents / 100).toLocaleString('en-AU', { style: 'currency', currency: 'AUD' })
const toCents = (text) => {
  const clean = text.replace(/[$,\s]/g, '')
  return /^\d+(\.\d{1,2})?$/.test(clean) ? Math.round(Number(clean) * 100) : 0
}

export default function RecordPaymentModal({ data, orgId, onClose, onSaved }) {
  const today = iso(new Date())
  const heldBy = (id) => data.all_clubs.find((c) => c.id === id)?.held || []
  const [club, setClub] = useState(orgId || '')
  const [amount, setAmount] = useState('')
  const [gst, setGst] = useState(true)
  const [paidOn, setPaidOn] = useState(today)
  const [method, setMethod] = useState(data.methods[0].key)
  const [modules, setModules] = useState(() => new Set(heldBy(orgId)))
  const [until, setUntil] = useState(yearAfter(today))
  const [untilTouched, setUntilTouched] = useState(false)
  const [reference, setReference] = useState('')
  const [note, setNote] = useState('')
  const [setActive, setSetActive] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null) // { text, duplicate }

  const cents = toCents(amount)
  const ready = club && cents > 0 && paidOn && until && modules.size > 0
  const row = data.clubs.find((c) => c.org_id === club)
  const runsOut = until && until <= today

  const pickClub = (id) => { setClub(id); setModules(new Set(heldBy(id))) }
  const pickDay = (day) => { setPaidOn(day); if (!untilTouched) setUntil(yearAfter(day)) }
  const toggle = (key) => setModules((prev) => {
    const next = new Set(prev)
    if (!next.delete(key)) next.add(key)
    return next
  })

  const save = async (allowDuplicate) => {
    setBusy(true)
    setError(null)
    try {
      await api.superRecordPayment({
        organisation_id: club, paid_on: paidOn, amount_cents: cents, gst_included: gst, method,
        modules: [...modules], covers_until: until, reference: reference.trim() || null, note: note.trim() || null,
        set_active: setActive && !runsOut, allow_duplicate: allowDuplicate,
      })
      onSaved()
    } catch (e) {
      setError({ text: e.message || 'Could not record the payment', duplicate: e.status === 409 })
      setBusy(false)
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center bg-black/50 p-4 overflow-y-auto" onClick={onClose}>
      <form onClick={(e) => e.stopPropagation()} onSubmit={(e) => { e.preventDefault(); if (ready && !busy) save(false) }}
        role="dialog" aria-label="Record a payment" data-testid="payment-form"
        className="pb-card w-full max-w-xl bg-pb-surface my-6 p-5">
        <div className="flex items-center justify-between gap-3 mb-1">
          <h2 className="font-display font-bold text-lg text-pb-text">Record a payment</h2>
          <button type="button" onClick={onClose} className="text-[12px] text-pb-faint hover:text-pb-text">Close</button>
        </div>
        <p className="text-[12px] text-pb-faint mb-4">For money that did not come through Stripe. Stripe payments are recorded on their own.</p>

        <div className="grid gap-4 sm:grid-cols-2">
          <div className="sm:col-span-2">
            <label className={LABEL} htmlFor="pay-club">Club</label>
            <select id="pay-club" className={FIELD} value={club} onChange={(e) => pickClub(e.target.value)}>
              <option value="">Pick a club</option>
              {data.all_clubs.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
            {row?.unpaid.length > 0 && (
              <p className="text-[12px] text-amber-300 mt-1">
                This club has an unpaid Stripe invoice for {row.unpaid.map((u) => dollars(u.inc_cents)).join(' and ')}. If this
                payment settles it, void that invoice as well so it can&rsquo;t be paid twice.
              </p>
            )}
          </div>
          <div>
            <label className={LABEL} htmlFor="pay-amount">Amount received ($)</label>
            <input id="pay-amount" className={FIELD} inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} placeholder="438.90" />
            <label className="flex items-center gap-2 mt-1.5 text-[12px] text-pb-dim">
              <input type="checkbox" checked={gst} onChange={(e) => setGst(e.target.checked)} />
              Includes GST{gst && cents > 0 && ` (${dollars(Math.round(cents / 1.1))} before)`}
            </label>
          </div>
          <div>
            <label className={LABEL} htmlFor="pay-method">Paid by</label>
            <select id="pay-method" className={FIELD} value={method} onChange={(e) => setMethod(e.target.value)}>
              {data.methods.map((m) => <option key={m.key} value={m.key}>{m.label}</option>)}
            </select>
          </div>
          <div>
            <label className={LABEL} htmlFor="pay-date">Date received</label>
            <input id="pay-date" type="date" className={FIELD} max={today} value={paidOn} onChange={(e) => pickDay(e.target.value)} />
          </div>
          <div>
            <label className={LABEL} htmlFor="pay-until">Covers until</label>
            <input id="pay-until" type="date" className={FIELD} min={paidOn} value={until} onChange={(e) => { setUntilTouched(true); setUntil(e.target.value) }} />
          </div>
          <fieldset className="sm:col-span-2">
            <legend className={LABEL}>Paid for</legend>
            <div className="grid gap-1.5 sm:grid-cols-2">
              {data.prices.map((m) => (
                <label key={m.key} className="flex items-center gap-2 text-[13px] text-pb-text">
                  <input type="checkbox" checked={modules.has(m.key)} onChange={() => toggle(m.key)} />
                  {m.name} <span className="text-pb-faint">{dollars(m.cents).replace('.00', '')}</span>
                </label>
              ))}
            </div>
            {modules.size > 1 && <p className="text-[12px] text-pb-faint mt-1">The amount is shared across these by list price.</p>}
          </fieldset>
          <div>
            <label className={LABEL} htmlFor="pay-ref">Reference (optional)</label>
            <input id="pay-ref" className={FIELD} maxLength={200} value={reference} onChange={(e) => setReference(e.target.value)} />
          </div>
          <div>
            <label className={LABEL} htmlFor="pay-note">Note (optional)</label>
            <input id="pay-note" className={FIELD} maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} />
          </div>
          <div className="sm:col-span-2">
            <label className="flex items-start gap-2 text-[13px] text-pb-text">
              <input type="checkbox" className="mt-1" checked={setActive && !runsOut} disabled={!!runsOut} onChange={(e) => setSetActive(e.target.checked)} />
              <span>
                Set these modules to Active, renewing on the date above
                <span className="block text-[12px] text-pb-faint">
                  {runsOut ? 'That date has passed, so the payment is recorded and the modules are left as they are.'
                    : 'Any module Stripe already bills keeps its own status and renewal date.'}
                </span>
              </span>
            </label>
          </div>
        </div>

        {error && (
          <p className="text-[13px] text-red-400 mt-4" role="alert">
            {error.text}.{' '}
            {error.duplicate && <button type="button" disabled={busy} onClick={() => save(true)} className="underline">Record it anyway</button>}
          </p>
        )}
        <button type="submit" disabled={!ready || busy}
          className="mt-5 px-4 py-2 rounded bg-pb-accent text-pb-bg font-semibold text-[13px] disabled:opacity-40">
          {busy ? 'Saving…' : 'Record payment'}
        </button>
      </form>
    </div>
  )
}
