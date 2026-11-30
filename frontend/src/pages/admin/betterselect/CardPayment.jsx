// Fines: take a card payment for one player through the club's own Stripe or Square account (set up in
// BetterAdmin > Payments). The Fines master starts it, the player scans the QR code or opens the link on
// their phone and pays, and this reads it back until it lands. The server records it as a fine payment, once.
// Drawn only while the club has a merchant ready: with none, the Fines screens look exactly as they did.
import { useEffect, useRef, useState } from 'react'
import QRCode from 'qrcode'
import { api } from '../../../lib/api'
import { Btn } from './ui'
import { money } from './finesUi'

const POLL_MS = 3000
const GIVE_UP_MS = 20 * 60 * 1000
const LABEL = { stripe: 'Card', square: 'Square' }

export default function CardPayment({ teamId, player, amount, onPaid, onToast }) {
  const [opts, setOpts] = useState(null)
  const [busy, setBusy] = useState(null)
  const [error, setError] = useState('')
  const [pay, setPay] = useState(null) // {id, url, amount, provider}
  const [qr, setQr] = useState('')
  const [state, setState] = useState('') // '' | paid | expired
  const alive = useRef(true)
  const done = useRef(onPaid)
  done.current = onPaid
  const toast = useRef(onToast)
  toast.current = onToast

  useEffect(() => {
    alive.current = true
    api.bsFinesOnlineOptions().then((o) => { if (alive.current) setOpts(o) }).catch(() => { if (alive.current) setOpts({ available: false }) })
    return () => { alive.current = false }
  }, [])

  useEffect(() => {
    if (!pay?.url) { setQr(''); return undefined }
    let live = true
    QRCode.toDataURL(pay.url, { margin: 2, width: 512, errorCorrectionLevel: 'M' }).then((d) => { if (live) setQr(d) }).catch(() => {})
    return () => { live = false }
  }, [pay])

  // Wait for the payment to land.
  useEffect(() => {
    if (!pay || state) return undefined
    const started = Date.now()
    const timer = setInterval(async () => {
      if (Date.now() - started > GIVE_UP_MS) { clearInterval(timer); setState('expired'); return }
      try {
        const r = await api.bsFinesOnlineStatus(pay.id)
        if (!alive.current) return
        if (r.status === 'paid') {
          clearInterval(timer); setState('paid')
          toast.current?.(`${money(r.amount)} paid by card for ${player.name}`)
          // Leave the confirmation up long enough to read, then let the tracker reload and the modal close.
          setTimeout(() => done.current?.(), 1500)
        } else if (r.status === 'expired') { clearInterval(timer); setState('expired') }
      } catch { /* a missed poll is fine, the next one asks again */ }
    }, POLL_MS)
    return () => clearInterval(timer)
  }, [pay, state, player.name])

  if (!opts?.available) return null
  const providers = ['stripe', 'square'].filter((p) => opts[p])

  const start = async (provider) => {
    setBusy(provider); setError(''); setState('')
    try {
      const body = { player_id: player.player_id, provider }
      if (amount) body.amount = amount
      const r = await api.bsFinesStartOnline(teamId, body)
      if (alive.current) setPay(r)
    } catch (e) { if (alive.current) setError(e.message || 'Could not open the card payment') } finally { if (alive.current) setBusy(null) }
  }

  return (
    <div className="rounded-lg p-3 mb-3 border pb-hairline" data-card-payment>
      <div className="font-mono text-[10px] uppercase tracking-wide2 text-pb-faint mb-1.5">Take a card payment</div>
      {!pay && (
        <>
          <p className="text-[12.5px] text-pb-dim mb-2">
            {player.name} scans a code and pays {amount ? money(amount) : 'what they owe'} on their phone. It goes to the club's own account
            and is recorded here by itself. Change the amount below first to take a different amount, from {money(opts.minimum || 1)}.
          </p>
          <div className="flex flex-wrap gap-2">
            {providers.map((p) => (
              <Btn key={p} variant="primary" data-card-start={p} disabled={!!busy} onClick={() => start(p)}>
                {busy === p ? 'Opening…' : providers.length > 1 ? `Take payment: ${LABEL[p]}` : 'Take card payment'}
              </Btn>
            ))}
          </div>
        </>
      )}
      {pay && (
        <div className="flex flex-col items-center text-center gap-2" data-card-open>
          {state === 'paid' ? (
            <div className="text-sm font-semibold" style={{ color: 'var(--pb-positive)' }} data-card-paid>Paid. {money(pay.amount)} recorded for {player.name}.</div>
          ) : state === 'expired' ? (
            <>
              <div className="text-sm text-pb-dim" data-card-expired>This payment page has expired. Nothing was charged.</div>
              <Btn onClick={() => { setPay(null); setState('') }}>Start again</Btn>
            </>
          ) : (
            <>
              <div className="text-sm font-semibold">{money(pay.amount)} for {player.name}</div>
              {qr && <img src={qr} alt="QR code to pay by card" width={192} height={192} className="rounded bg-white p-1" data-card-qr />}
              <a href={pay.url} target="_blank" rel="noopener noreferrer" className="text-[12.5px] underline break-all" data-card-link>Open the payment page on this device</a>
              <div className="text-[12px] text-pb-faint" data-card-waiting>Waiting for the payment…</div>
              <Btn onClick={() => { setPay(null); setState('') }}>Cancel and start again</Btn>
            </>
          )}
        </div>
      )}
      {error && <div role="alert" data-card-error className="text-[12.5px] mt-2" style={{ color: 'var(--pb-danger, #b91c1c)' }}>{error}</div>}
    </div>
  )
}
