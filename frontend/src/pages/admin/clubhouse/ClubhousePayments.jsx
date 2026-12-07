import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../../../lib/api'
import { useToast } from '../../../contexts/ToastContext'
import BetterClubhouseLayout from '../../../components/admin/BetterClubhouseLayout'
import { Badge, Button, Caption, Note, Select, SectionHeading } from '../../../components/admin/ui'

// Card payments: the club's merchant account for taking card payments. Link the club's own Stripe account (it logs
// in at Stripe and approves), Square, or both. Whatever is
// connected here takes what players pay from their own page. The money goes straight to the club's own account.

function Panel({ name, badge, tone, children, detail }) {
  return (
    <div className="bg-pb-surface border border-pb-hairline rounded-[10px] px-4 py-3.5" data-merchant={name.toLowerCase()}>
      <div className="flex items-center gap-2.5 flex-wrap">
        <span className="font-display font-semibold text-[14.5px] text-pb-text">{name}</span>
        <Badge toneKey={tone}>{badge}</Badge>
      </div>
      {detail && <div className="text-[12.5px] text-pb-dim mt-1 leading-[1.6] max-w-[60ch]">{detail}</div>}
      <div className="flex flex-wrap gap-2 mt-3">{children}</div>
    </div>
  )
}

function stripeView(s) {
  if (!s.configured) return { tone: 'calm', badge: 'Unavailable', detail: 'Logging in to Stripe is not set up on this platform yet. Ask BetterSports support.' }
  if (!s.connected) return { tone: 'warn', badge: 'Not connected', detail: 'Link the club\'s own Stripe account. You log in to Stripe and approve it. Card payments go straight to the club\'s Stripe balance and bank account, less the fees Stripe charges under the club\'s own agreement with it.' }
  if (!s.details_submitted) return { tone: 'warn', badge: 'Finish setup', detail: 'Linked, but Stripe says the account still needs details before it can take payments. Open your Stripe dashboard to finish, then check status here.' }
  if (!s.charges_enabled) return { tone: 'warn', badge: 'Under review', detail: 'Stripe has not turned card payments on for this account yet. Check your Stripe dashboard for anything it is waiting on, then check status here.' }
  return { tone: 'ok', badge: 'Ready', detail: s.payouts_enabled ? 'Taking card payments into the club\'s own Stripe account. Payouts are on.' : 'Taking card payments. Stripe has not turned payouts on for the account yet.' }
}

function squareView(s) {
  if (!s.configured) return { tone: 'calm', badge: 'Unavailable', detail: 'Square is not set up on this platform yet. Ask BetterSports support.' }
  if (!s.connected) return { tone: 'warn', badge: 'Not connected', detail: 'Connect the club\'s Square account. Payments land in the club\'s Square balance, less the fees Square charges under the club\'s own agreement with it.' }
  if (s.needs_reconnect) return { tone: 'warn', badge: 'Reconnect', detail: 'This connection was made before card payments were offered, so it can read sales but cannot take a payment. Reconnect to allow it.' }
  if (s.needs_location) return { tone: 'warn', badge: 'Pick a location', detail: 'Choose which Square location card payments are taken at.' }
  const where = `Taking card payments at ${s.location_name || s.location_id}${s.environment === 'sandbox' ? ' (sandbox)' : ''}.`
  if (s.can_read_deposits === false) return { tone: 'ok', badge: 'Ready', detail: `${where} Reconnect Square to see what each deposit to the club's bank contained.` }
  return { tone: 'ok', badge: 'Ready', detail: where }
}

export default function ClubhousePayments() {
  const toast = useToast()
  const [st, setSt] = useState(null)
  const [failed, setFailed] = useState(false)
  const [busy, setBusy] = useState('')
  const [locations, setLocations] = useState(null)

  const load = useCallback(async () => {
    try { setSt(await api.clubPaymentsStatus()); setFailed(false) } catch { setFailed(true) }
  }, [])

  // Back from Stripe's hosted setup or Square's authorise page.
  useEffect(() => {
    let cancelled = false
    ;(async () => {
      let q
      try { q = new URLSearchParams(window.location.search) } catch { q = new URLSearchParams() }
      const stripeBack = q.get('stripe')
      const squareErr = q.get('error')
      const stripeErr = q.get('stripe_error')
      if (stripeBack) {
        try { const s = await api.clubPaymentsStripeRefresh(); if (!cancelled) setSt(s) } catch { /* status below */ }
      }
      if (q.get('connected')) toast.success('Square connected')
      if (squareErr) toast.error(`Square did not connect (${squareErr.replace(/_/g, ' ')}). Try again.`)
      if (stripeErr) toast.error(`Stripe did not link your account: ${stripeErr}`)
      if (stripeBack || q.get('connected') || squareErr || stripeErr) {
        try { window.history.replaceState(null, '', window.location.pathname) } catch { /* cosmetic */ }
      }
      if (!stripeBack && !cancelled) await load()
    })()
    return () => { cancelled = true }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // Pick a Square location when a connection is made but has none.
  useEffect(() => {
    if (!st?.square?.needs_location || locations) return
    api.clubPaymentsSquareLocations().then((r) => setLocations(r.locations || [])).catch(() => setLocations([]))
  }, [st, locations])

  const run = async (key, fn, okMsg) => {
    setBusy(key)
    try {
      const r = await fn()
      if (r?.url) { window.location.assign(r.url); return }
      if (r?.stripe) setSt(r)
      if (okMsg) toast.success(okMsg)
    } catch (e) { toast.error(e.message || 'That did not work. Try again.') } finally { setBusy('') }
  }

  const disconnectStripe = () => {
    const open = st?.open_links?.stripe || 0
    const warn = open ? `\n\n${open} card payment link${open === 1 ? ' is' : 's are'} still waiting to be paid and will stop working.` : ''
    if (window.confirm(`Disconnect Stripe? Players can no longer pay by card through it. Your Stripe account itself is not touched.${warn}`)) {
      run('stripe-off', api.clubPaymentsStripeDisconnect, 'Stripe disconnected')
    }
  }
  const disconnectSquare = () => {
    const open = st?.open_links?.square || 0
    const warn = open ? `\n\n${open} card payment link${open === 1 ? ' is' : 's are'} still waiting to be paid and will stop working.` : ''
    if (window.confirm(`Disconnect Square? The same connection feeds the BetterMerch till mirror and the fee import from Square, so those stop too.${warn}`)) {
      run('square-off', api.clubPaymentsSquareDisconnect, 'Square disconnected')
    }
  }
  const connectSquare = () => run('square-on', api.clubPaymentsSquareConnectUrl)

  const stripe = st ? stripeView(st.stripe) : null
  const square = st ? squareView(st.square) : null
  const ready = st?.ready
  const caption = !st ? 'Checking' : ready.available
    ? `Taking card payments: ${[ready.stripe && 'Stripe', ready.square && 'Square'].filter(Boolean).join(' and ')}`
    : 'No merchant connected'

  return (
    <BetterClubhouseLayout title="Card payments" caption={caption}>
      <div className="max-w-[52rem]" data-payments>
        {failed && <Note toneKey="warn" className="mb-3">The payment settings could not be loaded. Reload to try again.</Note>}
        <p className="text-[13px] text-pb-dim leading-[1.65] max-w-[62ch] mb-5">
          Connect the club's own merchant account and anyone who owes the club money can pay it by card from their own
          player page. The money goes straight to the club.
          You can connect Stripe, Square or both. When both are on, the person paying picks.
        </p>
        <p className="text-[12.5px] text-pb-dim leading-[1.65] max-w-[62ch] mb-5" data-payments-notes>
          Fees may apply under the club's own agreement with Stripe or Square, and are deducted from the payments they
          process for you. When you connect Stripe, its page mentions BetterSports, which is the brand name behind
          BetterCricket. The payments themselves go to your account, not to BetterSports.
        </p>

        <Caption>Merchant accounts</Caption>
        <div className="flex flex-col gap-2 mt-2.5">
          {st && (
            <Panel name="Stripe" badge={stripe.badge} tone={stripe.tone} detail={stripe.detail}>
              {st.stripe.configured && !st.stripe.connected && (
                <Button variant="primary" size="inline" disabled={!!busy} onClick={() => run('stripe-on', api.clubPaymentsStripeConnect)}>
                  {busy === 'stripe-on' ? 'Opening Stripe…' : 'Connect Stripe'}
                </Button>
              )}
              {st.stripe.connected && (
                <Button size="inline" disabled={!!busy} onClick={() => run('stripe-refresh', api.clubPaymentsStripeRefresh, 'Status updated')}>Check status</Button>
              )}
              {st.stripe.connected && (
                <Button size="inline" disabled={!!busy} onClick={() => run('stripe-dash', api.clubPaymentsStripeDashboard)}>Open Stripe dashboard</Button>
              )}
              {st.stripe.connected && (
                <Button variant="quiet-danger" size="inline" disabled={!!busy} onClick={disconnectStripe}>Disconnect</Button>
              )}
            </Panel>
          )}
          {st && (
            <Panel name="Square" badge={square.badge} tone={square.tone} detail={square.detail}>
              {st.square.configured && (!st.square.connected || st.square.needs_reconnect || (st.square.can_take_payments && st.square.can_read_deposits === false)) && (
                <Button variant="primary" size="inline" disabled={!!busy} onClick={connectSquare}>
                  {busy === 'square-on' ? 'Opening…' : st.square.connected ? 'Reconnect Square' : 'Connect Square'}
                </Button>
              )}
              {st.square.needs_location && locations && (
                locations.length === 0
                  ? <span className="text-[12.5px] text-pb-dim">Square has no locations on this account to pick.</span>
                  : (
                    <Select aria-label="Square location" defaultValue="" style={{ width: 240 }} disabled={!!busy}
                      onChange={(e) => {
                        const l = locations.find((x) => x.id === e.target.value)
                        if (l) run('square-loc', () => api.clubPaymentsSquareSetLocation(l.id, l.name), 'Location saved')
                      }}>
                      <option value="" disabled>Choose a location…</option>
                      {locations.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
                    </Select>
                  )
              )}
              {st.square.connected && (
                <Button variant="quiet-danger" size="inline" disabled={!!busy} onClick={disconnectSquare}>Disconnect</Button>
              )}
            </Panel>
          )}
        </div>

        <div className="mt-6">
          <Button as={Link} to="/admin/clubhouse/payments/report" size="inline" variant="soft" data-open-report>See the payments report</Button>
          <Button as={Link} to="/admin/clubhouse/payments/deposits" size="inline" variant="soft" className="ml-2" data-open-deposits>See card deposits</Button>
        </div>

        <SectionHeading className="mt-8 mb-2">Where it is used</SectionHeading>
        <ul className="text-[13px] text-pb-dim leading-[1.8] list-disc pl-5 max-w-[62ch]" data-payments-uses>
          <li>A player's own page: a Pay online button under Club admin when they owe fees or fines.</li>
          <li>Teamwear orders, the merch shop and event registrations, as before.</li>
        </ul>
        <Note toneKey="calm" className="max-w-[56ch] mt-5">
          Payments are recorded for you. A card payment lands in the player's fees or fines by
          itself, so there is nothing to key in. It shows as a payment you can see and void in the usual place.
          Square is one connection for the club, shared with the BetterMerch till mirror and the fee import.
        </Note>
      </div>
    </BetterClubhouseLayout>
  )
}
