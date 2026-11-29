import { useState } from 'react'
import { api } from '../../lib/api'
import { Muted, Section, money } from './ui'

// Pay what you owe the club by card, from the Club admin section of the player's page. The club's own
// Stripe or Square account takes the money (BetterAdmin > Payments); the server works out the amounts, so
// this only says WHICH lines to pay. Shown only when the player owes something and the club has a merchant.

const PROVIDER_LABEL = { stripe: 'Pay by card', square: 'Pay with Square' }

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

export default function PayOnline({ token, offer }) {
  const [skipped, setSkipped] = useState(() => new Set())
  const [busy, setBusy] = useState(null)
  const [error, setError] = useState('')
  if (!offer || !offer.lines?.length) return null

  const picked = offer.lines.filter((l) => !skipped.has(l.key))
  const total = picked.reduce((a, l) => a + l.amount, 0)
  const tooSmall = total < (offer.minimum || 1)
  const providers = ['stripe', 'square'].filter((p) => offer.providers?.[p])
  const toggle = (key) => setSkipped((s) => { const n = new Set(s); if (n.has(key)) n.delete(key); else n.add(key); return n })

  const pay = async (provider) => {
    setBusy(provider); setError('')
    try {
      const r = await api.availPublicPay(token, { provider, keys: picked.map((l) => l.key) })
      if (r.url) window.location.assign(r.url)
      else setError('The payment page did not open. Try again.')
    } catch (e) {
      setError(e.message || 'The payment page could not be opened. Try again, or pay the club directly.')
    } finally { setBusy(null) }
  }

  return (
    <Section title="Pay online">
      <div data-pay-online>
        <div className="text-[12.5px] text-pb-dim mb-2">Settle what you owe by card. It goes straight to the club.</div>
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
          <span>Total</span><span>{money(total)}</span>
        </div>
        {tooSmall && picked.length > 0 && <Muted>Card payments start at {money(offer.minimum || 1)}. Pay this one to the club directly.</Muted>}
        {picked.length === 0 && <Muted>Tick what you want to pay.</Muted>}
        <div className="flex flex-wrap gap-2 mt-3">
          {providers.map((p) => (
            <button key={p} type="button" data-pay-provider={p} disabled={!!busy || tooSmall || picked.length === 0}
              onClick={() => pay(p)}
              className="rounded-lg px-4 py-2.5 text-[14px] font-semibold disabled:opacity-50"
              style={{ background: 'var(--pb-accent)', color: '#0a0d14' }}>
              {busy === p ? 'Opening…' : `${providers.length > 1 ? PROVIDER_LABEL[p] : 'Pay by card'} ${money(total)}`}
            </button>
          ))}
        </div>
        {error && <div role="alert" data-pay-error className="text-[12.5px] mt-2" style={{ color: 'var(--pb-danger, #b91c1c)' }}>{error}</div>}
      </div>
    </Section>
  )
}
