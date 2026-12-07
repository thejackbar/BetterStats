import { useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../../../lib/api'
import { useToast } from '../../../contexts/ToastContext'
import BetterClubhouseLayout from '../../../components/admin/BetterClubhouseLayout'
import {
  Button, Cell, Checkbox, Empty, Note, SearchInput, SegButtons, Select, StatCard, TableHead, TableRow, TableWrap, TextInput,
} from '../../../components/admin/ui'

// Payments report: every payment the club received in a period, for the treasurer, whoever paid (a player, a member
// who does not play, a shop customer, an event guest) and whatever it was for (fees and fines, events, merchandise,
// teamwear). Card payments show the processor's reference, the merchant fee it took and the net the club kept;
// payments the club recorded by hand (cash, bank transfer) are listed beside them with no merchant fee. The balance
// owing is the payer's balance NOW, read from the same fee and fines records the rest of BetterAdmin reads; someone
// the club has no player or member record for has none.

const PERIODS = [
  { key: 'this_week', label: 'This week' },
  { key: 'last_week', label: 'Last week' },
  { key: 'this_month', label: 'This month' },
  { key: 'last_month', label: 'Last month' },
  { key: 'this_season', label: 'This season' },
  { key: 'custom', label: 'Date range' },
]

const money = (n) => `${n < 0 ? '-' : ''}$${Math.abs(Number(n) || 0).toLocaleString('en-AU', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
const day = (iso) => {
  try { return new Date(`${iso}T00:00:00`).toLocaleDateString('en-AU', { day: 'numeric', month: 'short', year: 'numeric' }) } catch { return iso }
}
const COLS = '100px minmax(150px, 1.1fr) minmax(190px, 1.5fr) 84px 84px 88px 76px 88px 128px'
const owes = (r) => (r.balance_owing === null || r.balance_owing === undefined ? '-' : money(r.balance_owing))
const MIN_W = 1010

// A spreadsheet reads a cell that starts with = + - or @ as a formula, so those are quoted as text.
const csvCell = (v) => {
  let s = String(v ?? '')
  if (/^[=+\-@\t\r]/.test(s)) s = `'${s}`
  return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s
}

function exportCsv(report) {
  const head = ['Date', 'Type', 'Paid by', 'Teams', 'Description', 'Reference', 'Method', 'Membership tier', 'Balance owing now', 'Amount', 'Merchant fee', 'Net received', 'Deposit', 'Deposit reference']
  const lines = [
    [`Payments report: ${report.period.label}, ${report.period.start} to ${report.period.end}`],
    [],
    head,
    ...report.rows.map((r) => [
      r.date, r.category_label || '', r.player, r.teams.join('; '), r.description, r.reference, r.method, r.tier || '',
      r.balance_owing === null || r.balance_owing === undefined ? '' : r.balance_owing.toFixed(2),
      r.amount.toFixed(2), r.fee === null ? 'pending' : r.fee.toFixed(2), r.net === null ? 'pending' : r.net.toFixed(2),
      depositWords(r), (r.deposits || []).map((d) => d.reference).join('; '),
    ]),
    [],
    ['Total', '', '', '', '', '', '', '', '', report.totals.gross.toFixed(2), report.totals.fees.toFixed(2), report.totals.net.toFixed(2)],
  ]
  const csv = '﻿' + lines.map((l) => l.map(csvCell).join(',')).join('\r\n')
  const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }))
  const a = document.createElement('a')
  a.href = url; a.download = `payments-${report.period.start}-to-${report.period.end}.csv`
  document.body.appendChild(a); a.click(); a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 2000)
}

// Where a card payment's money is: in a deposit (its date), on its way, or not paid out yet. A payment recorded by
// hand never went through Stripe or Square, so it has none.
function depositWords(r) {
  if (!r.card) return ''
  const charge = (r.deposits || []).filter((d) => d.kind === 'charge')
  if (r.deposit_status === 'awaiting' || !charge.length) return 'Awaiting deposit'
  const when = charge.map((d) => day(d.arrival_date)).join(', ')
  return r.deposit_status === 'in_transit' ? `In transit, arrives ${when}` : `Deposited ${when}`
}

function DepositCell({ r }) {
  if (!r.card) return <span className="text-pb-faint">-</span>
  const charge = (r.deposits || []).filter((d) => d.kind === 'charge')
  if (r.deposit_status === 'awaiting' || !charge.length) return <span className="text-pb-faint" data-deposit-status="awaiting">Awaiting deposit</span>
  return (
    <span data-deposit-status={r.deposit_status}>
      {charge.map((d) => (
        <Link key={d.id} to={`/admin/clubhouse/payments/deposits?deposit=${d.id}`} className="underline block">
          {r.deposit_status === 'in_transit' ? 'Arrives ' : ''}{day(d.arrival_date)}
        </Link>
      ))}
    </span>
  )
}

function FeeText({ r }) {
  return r.fee === null
    ? <span className="text-pb-faint" title="The processor has not posted its fee yet">pending</span>
    : money(r.fee)
}

function PaymentCard({ r }) {
  return (
    <div className="bg-pb-surface border border-pb-hairline rounded-[10px] px-3.5 py-3" data-payment-row={r.id}>
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="font-semibold text-[14px] break-words">{r.player}</div>
          <div className="text-[12px] text-pb-faint">{day(r.date)}{r.teams.length ? ` · ${r.teams.join(', ')}` : ''}</div>
        </div>
        <div className="shrink-0 text-right">
          <div className="font-semibold text-[15px]">{money(r.amount)}</div>
          <div className="text-[11.5px] text-pb-faint">net {r.net === null ? 'pending' : money(r.net)}</div>
        </div>
      </div>
      <div className="text-[12.5px] text-pb-dim mt-1.5 break-words">{r.method}{r.description ? ` · ${r.description}` : ''}</div>
      {r.category_label && <div className="text-[11.5px] text-pb-faint mt-0.5" data-row-category>{r.category_label}</div>}
      {r.reference && <div className="text-[11.5px] text-pb-faint font-mono mt-0.5 break-all">{r.reference}</div>}
      <div className="flex flex-wrap gap-x-4 gap-y-0.5 text-[12px] text-pb-dim mt-1.5">
        {r.balance_owing !== null && r.balance_owing !== undefined && <span>Tier: {r.tier || 'none'}</span>}
        <span>Fee: <FeeText r={r} /></span>
        {r.balance_owing !== null && r.balance_owing !== undefined && <span>Owes now: {money(r.balance_owing)}</span>}
        {r.card && <span>Deposit: <DepositCell r={r} /></span>}
      </div>
    </div>
  )
}

export default function ClubhousePaymentsReport() {
  const toast = useToast()
  const toastRef = useRef(toast)
  toastRef.current = toast
  const [period, setPeriod] = useState('this_month')
  const [start, setStart] = useState('')
  const [end, setEnd] = useState('')
  const [search, setSearch] = useState('')
  const [q, setQ] = useState('')
  const [teamId, setTeamId] = useState('')
  const [cardOnly, setCardOnly] = useState(false)
  const [category, setCategory] = useState('')
  const [categories, setCategories] = useState([])
  const [report, setReport] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [teams, setTeams] = useState([])

  // The name filter waits for a pause in typing, so one request is not sent per letter.
  useEffect(() => {
    const t = setTimeout(() => setQ(search.trim()), 300)
    return () => clearTimeout(t)
  }, [search])

  const ready = period !== 'custom' || (start && end)
  useEffect(() => {
    if (!ready) return undefined
    let alive = true
    setLoading(true)
    api.clubPaymentsReport({ period, start: period === 'custom' ? start : '', end: period === 'custom' ? end : '', q, team_id: teamId, card_only: cardOnly, category })
      .then((r) => { if (!alive) return; setReport(r); setTeams(r.teams || []); setCategories(r.categories || []); setError('') })
      .catch((e) => { if (alive) { setError(e.message || 'The report could not be loaded.'); setReport(null) } })
      .finally(() => { if (alive) setLoading(false) })
    return () => { alive = false }
  }, [period, start, end, q, teamId, cardOnly, category, ready])

  const rows = report?.rows || []
  const totals = report?.totals
  const caption = useMemo(() => {
    if (!report) return loading ? 'Loading' : ''
    return `${report.period.label} · ${day(report.period.start)} to ${day(report.period.end)}`
  }, [report, loading])

  return (
    <BetterClubhouseLayout title="Payments report" caption={caption}
      actions={report && rows.length > 0 ? <Button size="inline" onClick={() => exportCsv(report)} data-export-csv>Export CSV</Button> : null}>
      <div className="max-w-[78rem]" data-payments-report>
        <p className="text-[13px] text-pb-dim leading-[1.65] max-w-[66ch] mb-4">
          Every payment the club received in the period, whoever paid: players, members who do not play and people from
          outside the club, for fees and fines, events, merchandise and teamwear. Card payments through Stripe or Square show
          the fee the processor took; payments recorded by hand are listed beside them. The Deposit column shows which Stripe or Square deposit carried each
          card payment (see <Link to="/admin/clubhouse/payments/deposits" className="underline">Card deposits</Link>). Set up the merchant account on{' '}
          <Link to="/admin/clubhouse/payments" className="underline">Card payments</Link>.
        </p>

        <div className="flex flex-wrap items-center gap-2.5 mb-3">
          <SegButtons tabs={PERIODS} value={period} onChange={setPeriod} />
        </div>
        {categories.length > 0 && (
          <div className="flex flex-wrap items-center gap-2.5 mb-3" data-filter-category>
            <SegButtons tabs={[{ key: '', label: 'Everything' }, ...categories]} value={category} onChange={setCategory} />
          </div>
        )}
        {period === 'custom' && (
          <div className="flex flex-wrap items-end gap-3 mb-3" data-custom-range>
            <label className="text-[12px] text-pb-faint">From
              <TextInput type="date" aria-label="From date" value={start} max={end || undefined} onChange={(e) => setStart(e.target.value)} style={{ width: 160 }} />
            </label>
            <label className="text-[12px] text-pb-faint">To
              <TextInput type="date" aria-label="To date" value={end} min={start || undefined} onChange={(e) => setEnd(e.target.value)} style={{ width: 160 }} />
            </label>
            {!ready && <span className="text-[12.5px] text-pb-dim pb-2">Pick both dates to see the report.</span>}
          </div>
        )}

        <div className="flex flex-wrap items-center gap-2.5 mb-4">
          <SearchInput value={search} onChange={setSearch} placeholder="Search by name" aria-label="Search by name" data-filter-name />
          <Select aria-label="Team" value={teamId} onChange={(e) => setTeamId(e.target.value)} style={{ width: 200 }} data-filter-team>
            <option value="">All teams</option>
            {teams.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
          </Select>
          <Checkbox checked={cardOnly} onChange={setCardOnly}>Card payments only</Checkbox>
        </div>

        {error && <Note toneKey="warn" className="mb-3">{error}</Note>}

        {totals && (
          <div className="grid grid-cols-2 md:grid-cols-4 gap-2.5 mb-2" data-report-totals>
            <StatCard value={String(totals.count)} label={totals.count === 1 ? 'Payment' : 'Payments'} />
            <StatCard value={money(totals.gross)} label="Received" />
            <StatCard value={money(totals.fees)} label="Merchant fees" />
            <StatCard value={money(totals.net)} label="Net to the club" accent />
          </div>
        )}
        {totals && totals.pending_count > 0 && (
          <div className="text-[12px] text-pb-dim mb-3" data-fees-pending>
            {totals.pending_count} card payment{totals.pending_count === 1 ? '' : 's'} ({money(totals.pending_amount)}) still waiting
            for the processor to post the fee. Net leaves {totals.pending_count === 1 ? 'it' : 'them'} out until then.
          </div>
        )}
        {report?.truncated && <Note toneKey="warn" className="mb-3">Showing the first 5,000 payments. Narrow the period or filter to see the rest.</Note>}

        {loading && !report && <div className="text-[13px] text-pb-faint py-6">Loading the report…</div>}
        {report && rows.length === 0 && <Empty>No payments in this period{q || teamId || cardOnly || category ? ' with those filters' : ''}.</Empty>}

        {rows.length > 0 && (
          <>
            <div className="hidden md:block" data-report-table>
              <TableWrap>
                <TableHead cols={COLS} minWidth={MIN_W}>
                  <Cell head first>Date</Cell><Cell head>Paid by</Cell><Cell head>Payment</Cell><Cell head>Tier</Cell>
                  <Cell head num>Owes now</Cell><Cell head num>Amount</Cell><Cell head num>Fee</Cell><Cell head num>Net</Cell><Cell head last>Deposit</Cell>
                </TableHead>
                {rows.map((r) => (
                  <TableRow key={r.id} cols={COLS} minWidth={MIN_W}>
                    <Cell first>{day(r.date)}</Cell>
                    <Cell>
                      <div className="font-semibold break-words">{r.player}</div>
                      {r.teams.length > 0 && <div className="text-[11.5px] text-pb-faint break-words">{r.teams.join(', ')}</div>}
                    </Cell>
                    <Cell>
                      <div className="break-words" data-payment-row={r.id}>{r.method}{r.description ? ` · ${r.description}` : ''}</div>
                      {r.category_label && <div className="text-[11px] text-pb-faint" data-row-category>{r.category_label}</div>}
                      {r.reference && <div className="text-[11px] text-pb-faint font-mono break-all">{r.reference}</div>}
                    </Cell>
                    <Cell className="text-pb-dim">{r.tier || '-'}</Cell>
                    <Cell num>{owes(r)}</Cell>
                    <Cell num>{money(r.amount)}</Cell>
                    <Cell num><FeeText r={r} /></Cell>
                    <Cell num>{r.net === null ? <span className="text-pb-faint">pending</span> : money(r.net)}</Cell>
                    <Cell last className="text-[12.5px]"><DepositCell r={r} /></Cell>
                  </TableRow>
                ))}
              </TableWrap>
            </div>
            <div className="md:hidden flex flex-col gap-2" data-report-cards>
              {rows.map((r) => <PaymentCard key={r.id} r={r} />)}
            </div>
          </>
        )}
      </div>
    </BetterClubhouseLayout>
  )
}
