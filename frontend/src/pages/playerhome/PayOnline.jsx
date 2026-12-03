import { useState } from 'react'
import { api } from '../../lib/api'
import { Muted, Section, money } from './ui'

// Pay what you owe the club by card, from the Club admin section of the player's page. The club's own
// Stripe or Square account takes the money (BetterAdmin > Payments); the server works out the amounts, so
// this only says WHICH lines to pay. Shown only when the player owes something and the club has a merchant.


// After the payment page sends the player back (`?paid=stripe&payment=<id>`): read the payment back until the
// provider has settled it, then say what happened. Resolves to 'paid', 'open' (still waiting) or 'expired'.
export async function watchPayment(token, paymentId, { tries = 8, wait = 2500 } = {}) {
  let last = 'open'
  for (let i = 0; i < tries; i += 1) {
    try {
      const r = await api.availPublicPayStatus(token, paymentId)
      last = r.status
      if (last !== 'open') return last
    } catch { return 'open' }
    await new Promise((res) => setTimeout(res, wait))
  }
  return last
}

// What the player typed, as a number of dollars to the cent, or null if it is not an amount.
const toAmount = (text) => {
  const t = String(text).trim().replace(/^\$/, '')
  if (!/^\d+(\.\d{1,2})?$/.test(t)) return null
  return Math.round(parseFloat(t) * 100) / 100
}

// A caret that turns when its section opens.
function Caret({ open }) {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"
      aria-hidden="true" style={{ transform: open ? 'rotate(90deg)' : 'none', transition: 'transform .15s' }}>
      <path d="M9 6l6 6-6 6" />
    </svg>
  )
}

// "How to pay" has two ways in. Pay online by card (the club's Stripe or Square) comes first. Manual transfer,
// the club's bank details to copy, sits below it closed: the caret opens it and closes it again. `manual` is the
// bank details, drawn by the page (it already holds the club's fees and fines payment details).
export default function PayOnline({ token, offer, manual }) {
  const [skipped, setSkipped] = useState(() => new Set())
  // null means untouched: the amount is then the whole of what is ticked and follows the ticks and the server's
  // figure. '' is a player who has cleared the box to type a new amount, which is an edit, not a reset.
  const [typed, setTyped] = useState(null)
  const [busy, setBusy] = useState(null)
  const [error, setError] = useState('')
  const [manualOpen, setManualOpen] = useState(false)
  if (!offer || !offer.lines?.length) return null

  const several = offer.lines.length > 1
  const picked = offer.lines.filter((l) => !skipped.has(l.key))
  const owed = Math.round(picked.reduce((a, l) => a + l.amount, 0) * 100) / 100
  const min = offer.minimum || 1
  const edited = typed !== null
  const amount = edited ? toAmount(typed) : owed
  const problem = picked.length === 0 ? 'Tick what you want to pay.'
    : amount === null ? 'Enter an amount like 25 or 12.50.'
      : amount < min ? `Card payments start at ${money(min)}.`
        : amount > owed ? `That is more than the ${money(owed)} you owe.` : ''
  const providers = ['stripe', 'square'].filter((p) => offer.providers?.[p])
  const toggle = (key) => setSkipped((s) => { const n = new Set(s); if (n.has(key)) n.delete(key); else n.add(key); return n })
  // With both merchants the buttons name them, so a player knows which one they are tapping. With one, it is
  // just "by card".
  const label = (p) => (providers.length > 1 && p === 'square' ? `Pay ${money(amount)} with Square` : `Pay ${money(amount)} by card`)

  const pay = async (provider) => {
    setBusy(provider); setError('')
    try {
      // The amount goes only when the player changed it, so an untouched page always pays what the server says is owing.
      const body = { provider, keys: picked.map((l) => l.key) }
      if (edited) body.amount = amount
      const r = await api.availPublicPay(token, body)
      if (r.url) window.location.assign(r.url)
      else setError('The payment page did not open. Try again.')
    } catch (e) {
      setError(e.message || 'The payment page could not be opened. Try again, or pay the club directly.')
    } finally { setBusy(null) }
  }

  return (
    <Section title="How to pay">
      <div data-pay-online>
        <div className="text-[14px] font-semibold">Pay online by card</div>
        <div className="text-[12.5px] text-pb-dim mt-0.5 mb-2">It goes straight to the club.</div>
        {several ? (
          <>
            <div className="flex flex-col gap-1.5">
              {offer.lines.map((l) => (
                <label key={l.key} className="flex items-center gap-2.5 text-sm min-h-[36px] cursor-pointer" data-pay-line={l.key}>
                  <input type="checkbox" checked={!skipped.has(l.key)} onChange={() => toggle(l.key)} className="h-4 w-4 shrink-0" />
                  <span className="min-w-0 flex-1 break-words">{l.label}</span>
                  <span className="shrink-0 font-semibold">{money(l.amount)}</span>
                </label>
              ))}
            </div>
            <div className="flex justify-between gap-3 mt-2 pt-2 border-t pb-hairline text-sm font-semibold" data-pay-total>
              <span>Total owing</span><span>{money(owed)}</span>
            </div>
          </>
        ) : (
          // One thing owing: nothing to choose between, so no tick box. It is named once, with its figure.
          <div className="flex justify-between gap-3 text-sm" data-pay-line={offer.lines[0].key} data-pay-total>
            <span className="min-w-0 break-words">{offer.lines[0].label}</span><span className="shrink-0 font-semibold">{money(owed)}</span>
          </div>
        )}
        <label className="block mt-3 text-[12.5px] text-pb-dim" htmlFor="pay-amount">Amount to pay now</label>
        <div className="flex items-center gap-2 mt-1">
          <span className="text-sm font-semibold">$</span>
          <input id="pay-amount" data-pay-amount inputMode="decimal" autoComplete="off"
            value={edited ? typed : owed.toFixed(2)} onChange={(e) => setTyped(e.target.value.replace(/[^0-9.]/g, ''))}
            onFocus={(e) => e.target.select()}
            className="bg-pb-surface2 border pb-hairline rounded-lg px-2.5 py-2 text-[15px] font-semibold w-[8.5rem] min-w-0 focus:outline-none focus:border-pb-accent" />
          {edited && (
            <button type="button" data-pay-full onClick={() => setTyped(null)} className="text-[12px] text-pb-faint underline">Pay it all</button>
          )}
        </div>
        <div className="text-[11.5px] text-pb-faint mt-1">
          {edited && !problem && amount < owed
            ? `You will still owe ${money(owed - amount)}.${several ? ' It goes to membership first, then match fees, then fines.' : ''}`
            : `Pay the lot, or less: any amount from ${money(min)}.`}
        </div>
        {problem && <Muted data-pay-problem>{problem}</Muted>}
        {/* Full width, tall, one under the other with room between them (and "or" when there are two), so a thumb
            cannot land on the wrong merchant. */}
        <div className="flex flex-col items-stretch gap-3 mt-4" data-pay-buttons>
          {providers.map((p, i) => (
            <div key={p} className="contents">
              {i > 0 && <div className="text-center text-[12px] text-pb-faint leading-none py-1" aria-hidden="true">or</div>}
              <button type="button" data-pay-provider={p} disabled={!!busy || !!problem} onClick={() => pay(p)}
                className="w-full min-h-[52px] rounded-xl px-4 text-[15px] font-semibold disabled:opacity-50"
                style={i === 0
                  ? { background: 'var(--pb-accent)', color: '#0a0d14' }
                  : { background: 'transparent', color: 'var(--pb-accent)', border: '2px solid var(--pb-accent)' }}>
                {busy === p ? 'Opening…' : label(p)}
              </button>
            </div>
          ))}
        </div>
        {error && <div role="alert" data-pay-error className="text-[12.5px] mt-2" style={{ color: 'var(--pb-danger, #b91c1c)' }}>{error}</div>}
      </div>

      {manual && (
        <div className="mt-5 pt-3 border-t pb-hairline" data-manual-transfer>
          <button type="button" data-manual-toggle aria-expanded={manualOpen} aria-controls="manual-transfer-panel"
            onClick={() => setManualOpen((o) => !o)}
            className="w-full min-h-[44px] flex items-center justify-between gap-3 text-left">
            <span className="text-[14px] font-semibold">Pay by manual bank transfer</span>
            <span className="text-pb-faint"><Caret open={manualOpen} /></span>
          </button>
          <div id="manual-transfer-panel" hidden={!manualOpen} data-manual-panel>{manual}</div>
        </div>
      )}
    </Section>
  )
}
