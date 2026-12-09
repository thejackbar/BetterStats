// Events/Ticketing — public event view + registration (no login).
//
// Reached via a link shared by the club (/events/:eventId — the event's own
// UUID is the "token", same unguessable-id posture the rest of this codebase
// uses for public views keyed off a random id). A priced event redirects to
// a Stripe Connect checkout when the club has connected Stripe (same
// per-club account the member portal/merch storefront use); otherwise the
// registration lands `awaiting_payment` for the club to follow up by hand.
import { useState, useEffect, useCallback } from 'react'
import { useParams, useSearchParams } from 'react-router-dom'
import { api } from '../lib/api'

function money(cents) {
  return `$${(cents / 100).toFixed(2)}`
}

const URL_RE = /(https?:\/\/[^\s]+)/g

function linkify(text) {
  return text.split(URL_RE).map((part, i) => (i % 2 === 1
    ? <a key={i} href={part} target="_blank" rel="noopener noreferrer" className="underline" style={{ color: 'var(--pb-accent)' }}>{part}</a>
    : part))
}

export default function PublicEventRegister() {
  const { eventId } = useParams()
  const [searchParams] = useSearchParams()
  const [event, setEvent] = useState(null)
  const [error, setError] = useState('')
  const [form, setForm] = useState({ full_name: '', email: '', phone: '', adults: 1, kids: 0 })
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState(null)
  const paidParam = searchParams.get('paid')

  const load = useCallback(() => {
    api.publicEventGet(eventId).then(setEvent).catch(e => setError(e.message || 'Event not found'))
  }, [eventId])
  useEffect(() => { load() }, [load])

  const people = form.adults + form.kids

  async function submit() {
    if (!form.full_name.trim()) { setError('Name is required'); return }
    if (people < 1) { setError('Add at least one adult or kid'); return }
    setBusy(true); setError('')
    try {
      const r = await api.publicEventRegister(eventId, { ...form, quantity: people })
      if (r.checkout_url) { window.location.assign(r.checkout_url); return }
      setDone(r)
    } catch (e) { setError(e.message) } finally { setBusy(false) }
  }

  if (error && !event) {
    return (
      <div className="min-h-screen bg-pb-bg flex items-center justify-center px-4">
        <div className="max-w-sm text-center">
          <div className="font-display font-bold text-lg text-pb-text mb-1">Event not found</div>
          <div className="font-mono text-[11px] text-pb-faint">{error}</div>
        </div>
      </div>
    )
  }
  if (!event) {
    return <div className="min-h-screen bg-pb-bg flex items-center justify-center"><div className="font-mono text-[11px] text-pb-faint">Loading…</div></div>
  }

  return (
    <div className="min-h-screen bg-pb-bg flex items-center justify-center px-4 py-10">
      <div className="max-w-md w-full">
        <div className="text-center mb-6">
          {event.club_name && <div className="font-mono text-[10px] tracking-wide2 text-pb-faint mb-1">{event.club_name.toUpperCase()}</div>}
          <div className="font-display font-bold text-2xl text-pb-text">{event.title}</div>
          <div className="font-mono text-[11px] text-pb-faint mt-1">
            {new Date(event.starts_at).toLocaleString()}{event.location ? ` · ${event.location}` : ''}
          </div>
          {event.is_ticketed && event.ticket_price_cents > 0 && (
            <div className="font-mono text-[12px] mt-1" style={{ color: 'var(--pb-accent)' }}>{money(event.ticket_price_cents)} per person</div>
          )}
          {event.spots_left != null && (
            <div className="font-mono text-[10px] text-pb-faintest mt-1">{event.sold_out ? 'Fully booked' : `${event.spots_left} spot${event.spots_left === 1 ? '' : 's'} left`}</div>
          )}
        </div>
        {event.description && (
          // The club types these details like an email: line breaks, blank
          // lines between sections, emoji bullets. Keep them as typed, left
          // aligned so a list reads as a list, and make bare links clickable.
          <div className="pb-card p-5 mb-6 text-pb-dim text-sm leading-relaxed text-left whitespace-pre-line break-words">
            {linkify(event.description)}
          </div>
        )}

        {paidParam === '1' && (
          <div className="rounded-lg px-3.5 py-2.5 mb-4 text-sm text-center" style={{ background: 'color-mix(in srgb, var(--pb-positive) 12%, transparent)', color: 'var(--pb-positive)', border: '1px solid color-mix(in srgb, var(--pb-positive) 35%, transparent)' }}>
            Payment received — thanks, see you there!
          </div>
        )}
        {paidParam === '0' && (
          <div className="rounded-lg px-3.5 py-2.5 mb-4 text-sm text-center" style={{ background: 'color-mix(in srgb, var(--pb-amber) 12%, transparent)', color: 'var(--pb-amber)', border: '1px solid color-mix(in srgb, var(--pb-amber) 35%, transparent)' }}>
            Checkout cancelled — nothing was charged. You can register again below.
          </div>
        )}

        {done ? (
          <div className="pb-card p-5 text-center">
            <div className="text-pb-text font-semibold mb-1">You're registered, {done.full_name}!</div>
            <div className="font-mono text-[11px] text-pb-faint">
              {done.payment_status === 'awaiting_payment'
                ? `The club will follow up to collect payment (${money(done.amount_cents)}).`
                : "See you there."}
            </div>
          </div>
        ) : !event.registration_open || event.sold_out ? (
          <div className="pb-card p-5 text-center text-pb-dim text-sm">
            {event.sold_out ? 'This event is fully booked.' : 'Registration is closed for this event.'}
          </div>
        ) : (
          <div className="pb-card p-5">
            {error && <div className="text-pb-red text-sm mb-3">{error}</div>}
            <div className="space-y-2.5">
              <input className="w-full bg-pb-surface2 border pb-hairline rounded px-3 py-2 text-pb-text text-sm focus:outline-none focus:border-pb-accent"
                placeholder="Full name" value={form.full_name} onChange={e => setForm(f => ({ ...f, full_name: e.target.value }))} />
              <input className="w-full bg-pb-surface2 border pb-hairline rounded px-3 py-2 text-pb-text text-sm focus:outline-none focus:border-pb-accent"
                placeholder="Email (optional)" value={form.email} onChange={e => setForm(f => ({ ...f, email: e.target.value }))} />
              <input className="w-full bg-pb-surface2 border pb-hairline rounded px-3 py-2 text-pb-text text-sm focus:outline-none focus:border-pb-accent"
                placeholder="Phone (optional)" value={form.phone} onChange={e => setForm(f => ({ ...f, phone: e.target.value }))} />
              {/* Adults and kids separately, so the club knows who is coming
                  (a Santa visit needs the kids count). Price is per person either way. */}
              <div className="grid grid-cols-2 gap-2.5">
                {[['adults', 'Adults'], ['kids', 'Kids']].map(([key, text]) => (
                  <label key={key} className="flex items-center gap-2">
                    <span className="font-mono text-[11px] text-pb-faint">{text}</span>
                    <input type="number" min="0" inputMode="numeric"
                      className="w-20 bg-pb-surface2 border pb-hairline rounded px-2 py-1.5 text-pb-text text-sm focus:outline-none focus:border-pb-accent"
                      value={form[key]} onChange={e => setForm(f => ({ ...f, [key]: Math.max(0, Math.floor(Number(e.target.value)) || 0) }))} />
                  </label>
                ))}
              </div>
              {event.is_ticketed && event.ticket_price_cents > 0 && people > 0 && (
                <div className="font-mono text-[11px] text-pb-faint">
                  {people} {people === 1 ? 'person' : 'people'} · {money(event.ticket_price_cents * people)}
                </div>
              )}
              <button onClick={submit} disabled={busy || !form.full_name.trim() || people < 1}
                className="w-full py-2.5 rounded font-mono text-[11px] tracking-wide2 font-semibold text-pb-bg disabled:opacity-50"
                style={{ background: 'var(--pb-accent)' }}>
                {busy ? 'REGISTERING…' : 'REGISTER'}
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
