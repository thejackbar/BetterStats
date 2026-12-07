import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api } from '../../../lib/api'
import { useToast } from '../../../contexts/ToastContext'
import BetterClubhouseLayout from '../../../components/admin/BetterClubhouseLayout'
import {
  Badge, Button, Cell, Drawer, Empty, Note, SegButtons, StatCard, TableHead, TableRow, TableWrap, TextInput,
} from '../../../components/admin/ui'

// Card deposits: what each Stripe or Square deposit to the club's bank was made of. A processor pays card payments
// out in batches a few days later, less its fees, so a deposit never matches the payments the club recorded one for
// one. Open a deposit to see each BetterCricket payment in it, whoever paid (a player, a member who does not play, a
// shop customer, an event guest) and what for (fees and fines, teamwear, merchandise, events), with gross, fee and
// net; anything else it carried (a refund, a fee, a sale taken outside BetterCricket); and that the lines add up to
// what reached the bank.

const PERIODS = [
  { key: 'this_week', label: 'This week' },
  { key: 'last_week', label: 'Last week' },
  { key: 'this_month', label: 'This month' },
  { key: 'last_month', label: 'Last month' },
  { key: 'this_season', label: 'This season' },
  { key: 'custom', label: 'Date range' },
]
const PROVIDERS = [{ key: '', label: 'Stripe and Square' }, { key: 'stripe', label: 'Stripe' }, { key: 'square', label: 'Square' }]
const PROVIDER_NAME = { stripe: 'Stripe', square: 'Square' }
const STATUS = {
  paid: { tone: 'ok', label: 'Paid' },
  in_transit: { tone: 'warn', label: 'In transit' },
  failed: { tone: 'block', label: 'Failed' },
  canceled: { tone: 'calm', label: 'Cancelled' },
}

const money = (n) => `${n < 0 ? '-' : ''}$${Math.abs(Number(n) || 0).toLocaleString('en-AU', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
const day = (iso) => {
  if (!iso) return '-'
  try { return new Date(`${iso.slice(0, 10)}T00:00:00`).toLocaleDateString('en-AU', { day: 'numeric', month: 'short', year: 'numeric' }) } catch { return iso }
}
const COLS = '110px minmax(170px, 1.3fr) 96px minmax(150px, 1fr) 90px 96px 110px 92px'
const MIN_W = 960

// {"Fees and fines": 2, "Events": 1} as "Fees and fines 2, Events 1".
const categoryWords = (by) => Object.entries(by || {}).map(([k, v]) => `${k} ${typeof v === 'object' ? v.count : v}`).join(', ')
const paymentCount = (d) => `${d.bc_payments} payment${d.bc_payments === 1 ? '' : 's'}${d.other_charges ? `, ${d.other_charges} other` : ''}`

function StatusBadge({ status }) {
  const s = STATUS[status] || { tone: 'calm', label: status || 'Unknown' }
  return <Badge toneKey={s.tone}>{s.label}</Badge>
}

// Whether a deposit's lines add up to what reached the bank, in a word.
function TieText({ d }) {
  if (d.lines_status === 'unavailable') return <span className="text-pb-faint" title="The processor cannot itemise this deposit">Not itemised</span>
  if (d.lines_status !== 'complete') return <span className="text-pb-faint">Not read yet</span>
  return d.ties
    ? <span style={{ color: 'var(--pb-positive)' }} data-tie="yes">Adds up</span>
    : <span style={{ color: 'var(--pb-red, #ef5b5b)' }} data-tie="no">Check</span>
}

function DepositCard({ d, onOpen }) {
  return (
    <button type="button" onClick={() => onOpen(d.id)} className="w-full text-left bg-pb-surface border border-pb-hairline rounded-[10px] px-3.5 py-3" data-deposit-row={d.reference}>
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="font-semibold text-[14px]">{day(d.arrival_date)}</div>
          <div className="text-[12px] text-pb-faint break-all">{PROVIDER_NAME[d.provider]} · {d.reference}</div>
        </div>
        <div className="shrink-0 text-right">
          <div className="font-semibold text-[15px]">{money(d.amount)}</div>
          <StatusBadge status={d.status} />
        </div>
      </div>
      <div className="flex flex-wrap gap-x-4 gap-y-0.5 text-[12px] text-pb-dim mt-2">
        <span data-deposit-count>{paymentCount(d)}{d.bc_payments ? ` (${categoryWords(d.by_category)})` : ''}</span>
        <span>Card payments {money(d.charges)}</span>
        <span>Fees {money(d.fees)}</span>
        {d.refunds !== 0 && <span>Refunds {money(d.refunds)}</span>}
        <span><TieText d={d} /></span>
      </div>
    </button>
  )
}

function LineRow({ l }) {
  return (
    <div className="py-2.5 border-t border-pb-hairline first:border-t-0" data-line={l.reference || l.id}>
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="text-[13px] font-semibold break-words">
            {l.ours ? (l.payer || 'Unknown') : (l.kind === 'charge' ? 'Not from BetterCricket' : l.kind_label)}{' '}
            {l.ours && l.category && <span className="ml-2 font-normal text-[11px] text-pb-faint" data-line-category>{l.category}</span>}
          </div>
          <div className="text-[12px] text-pb-dim break-words">
            {l.ours ? `${l.kind_label}${l.what ? ` · ${l.what}` : ''}` : (l.description || l.kind_label)}
          </div>
          {l.reference && <div className="text-[11px] text-pb-faint font-mono break-all">{l.reference}</div>}
        </div>
        <div className="shrink-0 text-right text-[12px]">
          <div className="font-semibold text-[13px]">{money(l.net)}</div>
          {l.fee !== 0 && <div className="text-pb-faint">{money(l.gross)} less {money(l.fee)}</div>}
        </div>
      </div>
    </div>
  )
}

function DepositDetail({ id, onClose }) {
  const [d, setD] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => {
    let alive = true
    setD(null); setError('')
    api.clubPaymentsDeposit(id).then((r) => { if (alive) setD(r) }).catch((e) => { if (alive) setError(e.message || 'The deposit could not be loaded.') })
    return () => { alive = false }
  }, [id])
  return (
    <Drawer width={560} onClose={onClose}>
      <div className="p-5" data-deposit-detail>
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="font-mono text-[10px] uppercase tracking-wide2 text-pb-faint">Deposit</div>
            <div className="font-display font-bold text-[20px] mt-0.5">{d ? money(d.amount) : '…'}</div>
            {d && <div className="text-[12.5px] text-pb-dim mt-0.5 break-all">{day(d.arrival_date)} · {PROVIDER_NAME[d.provider]} · {d.reference}</div>}
          </div>
          <div className="flex items-center gap-2 shrink-0">
            {d && <StatusBadge status={d.status} />}
            <Button size="inline" variant="quiet" onClick={onClose} aria-label="Close">Close</Button>
          </div>
        </div>
        {error && <Note toneKey="warn" className="mt-3">{error}</Note>}
        {d && d.lines_status === 'unavailable' && (
          <Note toneKey="calm" className="mt-3">
            {PROVIDER_NAME[d.provider]} does not list what this deposit contained. For Stripe this happens when the club pays out by hand
            rather than on Stripe's automatic schedule. Each card payment is still recorded against the player, member or order it paid for.
          </Note>
        )}
        {d && d.lines_status === 'complete' && (
          <>
            <div className="grid grid-cols-2 gap-x-4 gap-y-1 text-[12.5px] mt-4" data-deposit-totals>
              <span className="text-pb-dim">Card payments</span><span className="text-right">{money(d.charges)}</span>
              <span className="text-pb-dim">Fees</span><span className="text-right">-{money(d.fees)}</span>
              {d.refunds !== 0 && <><span className="text-pb-dim">Refunds</span><span className="text-right">{money(d.refunds)}</span></>}
              {d.other !== 0 && <><span className="text-pb-dim">Adjustments</span><span className="text-right">{money(d.other)}</span></>}
              <span className="font-semibold">Lines add up to</span><span className="text-right font-semibold">{money(d.net)}</span>
              <span className="font-semibold">Paid into the bank</span><span className="text-right font-semibold">{money(d.amount)}</span>
            </div>
            {!d.ties && (
              <Note toneKey="warn" className="mt-3">
                The lines differ from the deposit by {money(d.difference)}. Check the deposit in your {PROVIDER_NAME[d.provider]} dashboard.
              </Note>
            )}
            <div className="font-mono text-[10px] uppercase tracking-wide2 text-pb-faint mt-5 mb-1">What it contained</div>
            {d.lines.length === 0 ? <Empty>No lines.</Empty> : d.lines.map((l) => <LineRow key={l.id} l={l} />)}
          </>
        )}
        {d && d.lines_status !== 'complete' && d.lines_status !== 'unavailable' && (
          <Note toneKey="calm" className="mt-3">What this deposit contained has not been read yet. Use Refresh on the deposits list.</Note>
        )}
      </div>
    </Drawer>
  )
}

export default function ClubhouseDeposits() {
  const toast = useToast()
  const toastRef = useRef(toast)
  toastRef.current = toast
  const [params, setParams] = useSearchParams()
  const [period, setPeriod] = useState('this_month')
  const [start, setStart] = useState('')
  const [end, setEnd] = useState('')
  const [provider, setProvider] = useState('')
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [refreshing, setRefreshing] = useState(false)
  const autoRead = useRef(false)
  const openId = params.get('deposit')

  const ready = period !== 'custom' || (start && end)
  const load = useCallback(async () => {
    if (!ready) return null
    setLoading(true)
    try {
      const r = await api.clubPaymentsDeposits({ period, start: period === 'custom' ? start : '', end: period === 'custom' ? end : '', provider })
      setData(r); setError('')
      return r
    } catch (e) { setError(e.message || 'The deposits could not be loaded.'); return null } finally { setLoading(false) }
  }, [period, start, end, provider, ready])

  const refresh = useCallback(async () => {
    setRefreshing(true)
    try {
      const { result } = await api.clubPaymentsDepositsRefresh()
      const problems = ['stripe', 'square'].map((p) => result?.[p]?.error && `${PROVIDER_NAME[p]}: ${result[p].error}`).filter(Boolean)
      if (problems.length) toastRef.current.error(problems.join(' '))
      await load()
    } catch (e) { toastRef.current.error(e.message || 'The deposits could not be refreshed.') } finally { setRefreshing(false) }
  }, [load])

  useEffect(() => {
    load().then((r) => {
      // The first time the screen opens for a club, read the deposits straight away rather than show an empty list.
      const c = r?.connections
      if (c && c.never_read && !autoRead.current && (c.stripe.connected || c.square.can_read)) { autoRead.current = true; refresh() }
    })
  }, [load, refresh])

  const open = (id) => { const n = new URLSearchParams(params); n.set('deposit', id); setParams(n, { replace: false }) }
  const close = () => { const n = new URLSearchParams(params); n.delete('deposit'); setParams(n, { replace: false }) }

  const deps = data?.deposits || []
  const c = data?.connections
  const lastRead = c ? [c.stripe.last_read, c.square.last_read].filter(Boolean).sort().pop() : null
  const caption = data ? `${data.period.label} · ${day(data.period.start)} to ${day(data.period.end)}` : (loading ? 'Loading' : '')

  return (
    <BetterClubhouseLayout title="Card deposits" caption={caption}
      actions={<Button size="inline" onClick={refresh} disabled={refreshing} data-refresh>{refreshing ? 'Reading…' : 'Refresh'}</Button>}>
      <div className="max-w-[78rem]" data-deposits>
        <p className="text-[13px] text-pb-dim leading-[1.65] max-w-[66ch] mb-2">
          Stripe and Square pay card payments into the club's bank in batches, a few days later, less their fees. Each deposit
          below shows the BetterCricket payments it carried, whoever paid them: fees and fines from players and members,
          teamwear, merch shop orders and event tickets. It also shows the fees taken and anything else in it, and checks that
          it adds up to what reached the bank. To see which deposit carried a particular payment, use
          the <Link to="/admin/clubhouse/payments/report" className="underline">Payments report</Link>.
        </p>
        <div className="text-[12px] text-pb-faint mb-4" data-last-read>
          {lastRead ? `Last read from the processors ${new Date(lastRead).toLocaleString('en-AU', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' })}. Read again every morning, or press Refresh.` : 'Not read from the processors yet.'}
        </div>
        {c && !c.stripe.connected && !c.square.connected && (
          <Note toneKey="calm" className="mb-3">No Stripe or Square account is connected. Connect one on <Link to="/admin/clubhouse/payments" className="underline">Card payments</Link>.</Note>
        )}
        {c && c.square.connected && !c.square.can_read && (
          <div data-square-reconnect>
          <Note toneKey="warn" className="mb-3">
            Square was connected before deposits were available, so its deposits cannot be read yet.
            Reconnect Square on <Link to="/admin/clubhouse/payments" className="underline">Card payments</Link> to see them. Card payments keep working either way.
          </Note>
          </div>
        )}

        <div className="flex flex-wrap items-center gap-2.5 mb-3">
          <SegButtons tabs={PERIODS} value={period} onChange={setPeriod} />
          <SegButtons tabs={PROVIDERS} value={provider} onChange={setProvider} />
        </div>
        {period === 'custom' && (
          <div className="flex flex-wrap items-end gap-3 mb-3">
            <label className="text-[12px] text-pb-faint">From
              <TextInput type="date" aria-label="From date" value={start} max={end || undefined} onChange={(e) => setStart(e.target.value)} style={{ width: 160 }} />
            </label>
            <label className="text-[12px] text-pb-faint">To
              <TextInput type="date" aria-label="To date" value={end} min={start || undefined} onChange={(e) => setEnd(e.target.value)} style={{ width: 160 }} />
            </label>
            {!ready && <span className="text-[12.5px] text-pb-dim pb-2">Pick both dates to see the deposits.</span>}
          </div>
        )}

        {error && <Note toneKey="warn" className="mb-3">{error}</Note>}
        {data && (
          <div className="grid grid-cols-2 md:grid-cols-4 gap-2.5 mb-2" data-deposit-stats>
            <StatCard value={String(data.totals.count)} label={data.totals.count === 1 ? 'Deposit' : 'Deposits'} />
            <StatCard value={money(data.totals.amount)} label="Paid into the bank" accent />
            <StatCard value={money(data.totals.charges)} label="Card payments" />
            <StatCard value={money(data.totals.fees)} label="Fees" />
          </div>
        )}
        {data?.awaiting?.count > 0 && (
          <div className="text-[12.5px] text-pb-dim mb-3" data-awaiting>
            {data.awaiting.count} card payment{data.awaiting.count === 1 ? '' : 's'} ({money(data.awaiting.amount)}) not paid out in a deposit
            yet{data.awaiting.by_category && Object.keys(data.awaiting.by_category).length > 1 ? ` (${categoryWords(data.awaiting.by_category)})` : ''}.
            They show as awaiting deposit in the Payments report.
          </div>
        )}

        {loading && !data && <div className="text-[13px] text-pb-faint py-6">Loading the deposits…</div>}
        {data && deps.length === 0 && <Empty>No deposits arrived in this period.</Empty>}
        {deps.length > 0 && (
          <>
            <div className="hidden md:block" data-deposits-table>
              <TableWrap>
                <TableHead cols={COLS} minWidth={MIN_W}>
                  <Cell head first>Arrives</Cell><Cell head>Deposit</Cell><Cell head>Status</Cell><Cell head>Payments</Cell>
                  <Cell head num>Card payments</Cell><Cell head num>Fees</Cell><Cell head num>Paid in</Cell><Cell head last>Check</Cell>
                </TableHead>
                {deps.map((d) => (
                  <TableRow key={d.id} cols={COLS} minWidth={MIN_W} onClick={() => open(d.id)}>
                    <Cell first>{day(d.arrival_date)}</Cell>
                    <Cell><div data-deposit-row={d.reference}>{PROVIDER_NAME[d.provider]}</div><div className="text-[11px] text-pb-faint font-mono break-all">{d.reference}</div></Cell>
                    <Cell><StatusBadge status={d.status} /></Cell>
                    <Cell className="text-[12.5px]">
                      <div data-deposit-count>{d.bc_payments}{d.other_charges ? ` + ${d.other_charges} other` : ''}</div>
                      {d.bc_payments > 0 && <div className="text-[11px] text-pb-faint break-words">{categoryWords(d.by_category)}</div>}
                    </Cell>
                    <Cell num>{money(d.charges)}</Cell>
                    <Cell num>{money(d.fees)}</Cell>
                    <Cell num><b>{money(d.amount)}</b></Cell>
                    <Cell last className="text-[12.5px]"><TieText d={d} /></Cell>
                  </TableRow>
                ))}
              </TableWrap>
            </div>
            <div className="md:hidden flex flex-col gap-2" data-deposits-cards>
              {deps.map((d) => <DepositCard key={d.id} d={d} onOpen={open} />)}
            </div>
          </>
        )}
      </div>
      {openId && <DepositDetail id={openId} onClose={close} />}
    </BetterClubhouseLayout>
  )
}
