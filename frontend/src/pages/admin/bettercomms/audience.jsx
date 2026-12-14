// Shared building blocks for the BetterComms contact-audience UI — used by both
// Lists (manual membership) and Segments (saved-filter preview): the field set a
// contact is searched on, the directory facet filters, a searchable multi-select
// dropdown, a client-side CSV export, and a read-only audience preview panel.
import { useState, useEffect, useMemo, useRef } from 'react'

// Fields a contact is searched on (contains, OR across all of them).
export const SEARCH_FIELDS = ['name', 'email', 'role', 'club', 'association', 'country', 'utm_code', 'state', 'website']
// The Clubs Directory facets offered as multi-select filters.
export const FACETS = [
  // Role is the committee role the Clubs Directory last knew a contact by
  // (migration 295) — what makes "email every Secretary" a list you can build.
  // Blank for a club's own members, and facetOptionsFrom only offers a facet
  // that actually has values, so it never appears for them.
  { key: 'role', label: 'Role' },
  { key: 'club', label: 'Club' },
  { key: 'association', label: 'Association' },
  { key: 'country', label: 'Country' },
  { key: 'utm_code', label: 'UTM code' },
  { key: 'state', label: 'State' },
]

export function matchesQuery(c, q) {
  if (!q) return true
  return SEARCH_FIELDS.some(f => (c[f] || '').toLowerCase().includes(q))
}

// The search box hint. The club/association/UTM/etc. fields only carry data for
// BetterCricket outreach (directory) contacts, so a normal club is told it's
// searching name or email. `hasDirectory` = the contacts carry directory data.
export const SEARCH_HINT_FULL = 'Search name, email, role, club, association, country, UTM code, state or website…'
export const SEARCH_HINT_BASIC = 'Search on name or email address'
export function searchHint(hasDirectory) {
  return hasDirectory ? SEARCH_HINT_FULL : SEARCH_HINT_BASIC
}
export function matchesFilters(c, filters) {
  return FACETS.every(f => {
    const sel = filters[f.key]
    return !sel || !sel.length || sel.includes(c[f.key] || '')
  })
}
export function emptyFilters() {
  // Derived from `FACETS` for the same reason, mirroring `emptyModes` below.
  return Object.fromEntries(FACETS.map(f => [f.key, []]))
}

// ─── Clubs Directory include/exclude filters (super-admin outreach) ───────────
// The same tri-state categorical filters the Club Directory offers, matched
// against derived booleans the backend puts on each contact (is_junior,
// is_carnival, is_school, is_rep, is_cricket_au, emailed). Each chip is Off,
// Include (keep only matching) or Exclude (drop matching).
export const MODE_FILTERS = [
  { key: 'junior', flag: 'is_junior', label: 'Juniors', title: 'Club name contains "junior"' },
  { key: 'carnival', flag: 'is_carnival', label: 'Carnivals', title: 'Club name contains "carnival"' },
  { key: 'school', flag: 'is_school', label: 'Schools', title: 'Club name contains "school"' },
  { key: 'rep', flag: 'is_rep', label: 'Rep orgs', title: 'Club is a representative team (Rep / Representative)' },
  { key: 'cricket_au', flag: 'is_cricket_au', label: 'Cricket Australia orgs', title: 'Contact or club email is on a Cricket Australia / state-body domain' },
  { key: 'emailed', flag: 'emailed', label: 'Already-emailed', title: 'The contact\'s club has an outreach send recorded' },
]
const MODE_CYCLE = { '': 'exclude', exclude: 'include', include: '' }
const MODE_STYLE = {
  '': 'border-pb-hairline text-pb-faint hover:text-pb-text',
  exclude: 'border-red-500/50 text-red-300 bg-red-500/10',
  include: 'border-emerald-500/50 text-emerald-300 bg-emerald-500/10',
}
const MODE_PREFIX = { '': '', exclude: '✕ ', include: '✓ ' }

export function emptyModes() {
  return Object.fromEntries(MODE_FILTERS.map(f => [f.key, '']))
}
export function matchesModes(c, modes) {
  return MODE_FILTERS.every(f => {
    const m = modes[f.key]
    if (!m) return true
    const has = !!c[f.flag]
    return m === 'include' ? has : !has
  })
}
export function anyMode(modes) {
  return MODE_FILTERS.some(f => modes[f.key])
}
// A filter chip whose click cycles Off → Exclude → Include → Off.
export function FilterChip({ label, title, mode, onChange }) {
  const m = mode || ''
  return (
    <button type="button" title={title} onClick={() => onChange(MODE_CYCLE[m])}
      className={`px-2 py-1 rounded border text-xs transition ${MODE_STYLE[m]}`}>
      {MODE_PREFIX[m]}{label}
    </button>
  )
}
// The full chip row — renders only when contacts carry directory data.
export function DirectoryFilterChips({ modes, onChange }) {
  return (
    <>
      {MODE_FILTERS.map(f => (
        <FilterChip key={f.key} label={f.label} title={f.title} mode={modes[f.key]}
          onChange={(v) => onChange({ ...modes, [f.key]: v })} />
      ))}
    </>
  )
}

// Suppressed is a derived boolean the backend sets on a contact when its address
// is globally suppressed (bounce / complaint / unsubscribe) or excluded by
// BetterCricket. Mode is 'all' | 'active' | 'suppressed'.
export function matchesSuppressed(c, mode) {
  if (mode === 'suppressed') return !!c.suppressed
  if (mode === 'active') return !c.suppressed
  return true
}
export function SuppressedToggle({ value, onChange }) {
  const opts = [['all', 'All'], ['active', 'Active'], ['suppressed', 'Suppressed']]
  return (
    <div className="inline-flex rounded border pb-hairline overflow-hidden shrink-0">
      {opts.map(([v, label], i) => (
        <button key={v} type="button" onClick={() => onChange(v)}
          className={`px-2.5 py-1.5 text-xs ${i > 0 ? 'pb-hairline-l' : ''} ${value === v ? 'text-white' : 'text-pb-faint hover:text-pb-text'}`}
          style={value === v ? { background: 'var(--pb-accent)' } : undefined}>
          {label}
        </button>
      ))}
    </div>
  )
}
// Unsubscribed is its own axis, separate from Suppressed: clicking the
// one-click unsubscribe link only flips CommsContact.subscribed (see
// routers/public_comms.py _unsubscribe) — it does NOT set bounced/complained/
// excluded or land the address on the global suppression list, so a
// plain unsubscribe is invisible to the Suppressed toggle. A spam complaint
// sets BOTH (complained AND subscribed=false), so it shows under both toggles.
export function matchesUnsubscribed(c, mode) {
  if (mode === 'unsubscribed') return c.subscribed === false
  if (mode === 'subscribed') return c.subscribed !== false
  return true
}
// Hover text for an unsubscribed contact's badge. Prefers the unsubscribe moment
// ("Unsubscribed on …"); if we don't have that but the address hard-bounced, show
// the bounce moment instead ("Bounced on …"). Returns '' when we know neither, so
// callers can leave the title off rather than show an empty tooltip.
export function unsubscribedTitle(c) {
  if (c.unsubscribed_at) {
    return `Unsubscribed on ${formatDateTime(c.unsubscribed_at)}${c.unsubscribe_reason ? `. ${c.unsubscribe_reason}${c.unsubscribed_by ? ` (${c.unsubscribed_by})` : ''}` : ''}`
  }
  if (c.bounced && c.bounced_at) return `Bounced on ${formatDateTime(c.bounced_at)}`
  return ''
}

// dd Mmm yyyy hh:mm in the browser's local time, e.g. "3 Aug 2026 14:07".
function formatDateTime(iso) {
  const d = new Date(iso)
  if (isNaN(d)) return ''
  const day = d.getDate()
  const month = d.toLocaleString('en-AU', { month: 'short' })
  const hh = String(d.getHours()).padStart(2, '0')
  const mm = String(d.getMinutes()).padStart(2, '0')
  return `${day} ${month} ${d.getFullYear()} ${hh}:${mm}`
}
export function UnsubscribedToggle({ value, onChange }) {
  const opts = [['all', 'All'], ['subscribed', 'Subscribed'], ['unsubscribed', 'Unsubscribed']]
  return (
    <div className="inline-flex rounded border pb-hairline overflow-hidden shrink-0">
      {opts.map(([v, label], i) => (
        <button key={v} type="button" onClick={() => onChange(v)}
          className={`px-2.5 py-1.5 text-xs ${i > 0 ? 'pb-hairline-l' : ''} ${value === v ? 'text-white' : 'text-pb-faint hover:text-pb-text'}`}
          style={value === v ? { background: 'var(--pb-accent)' } : undefined}>
          {label}
        </button>
      ))}
    </div>
  )
}
// ─── Engagement score + Top-N (directory contacts only) ───────────────────────
// club_engagement_score/_views/_visitors are only populated on a directory-
// linked contact (marketing_club_id set — the marketing-outreach org context;
// null for an ordinary club's own members, see routers/comms.py _contact_out).
export function emptyEngagementFilter() {
  return { gte: '', lte: '', topN: '', topNMetric: 'views' }
}
export function matchesEngagementScore(c, gte, lte) {
  if (!gte && !lte) return true
  const score = c.club_engagement_score
  if (score == null) return false
  if (gte && score < Number(gte)) return false
  if (lte && score > Number(lte)) return false
  return true
}
// Ranks the DISTINCT clubs represented in `contacts` by page views or distinct
// visitors and returns the top N club ids as a Set — null when topN isn't set
// (caller should treat null as "no restriction", not "matches nothing").
export function topClubIds(contacts, metric, topN) {
  if (!topN) return null
  const n = Number(topN)
  if (!n || n <= 0) return null
  const byClub = new Map()
  for (const c of contacts || []) {
    if (!c.marketing_club_id) continue
    if (!byClub.has(c.marketing_club_id)) {
      byClub.set(c.marketing_club_id, {
        views: c.club_views || 0,
        visitors: c.club_visitors || 0,
      })
    }
  }
  const ranked = [...byClub.entries()]
    .sort((a, b) => (b[1][metric] || 0) - (a[1][metric] || 0))
    .slice(0, n)
    .map(([id]) => id)
  return new Set(ranked)
}
export function matchesTopClubs(c, idSet) {
  if (!idSet) return true
  return !!c.marketing_club_id && idSet.has(c.marketing_club_id)
}

// Renders only when at least one visible contact carries directory club data
// (mirrors DirectoryFilterChips' own gating) — an ordinary club's own members
// have no club_engagement_score/_views to filter on.
export function EngagementFilterControls({ value, onChange, hasDirectory }) {
  if (!hasDirectory) return null
  return (
    <div className="flex items-center gap-1 flex-wrap">
      <input value={value.gte} onChange={e => onChange({ ...value, gte: e.target.value })}
        placeholder="score min" inputMode="numeric"
        title="Cached engagement score — can lag the live value"
        className="w-20 bg-pb-surface2 border pb-hairline rounded px-2 py-1.5 text-pb-text text-xs focus:outline-none focus:border-pb-accent" />
      <input value={value.lte} onChange={e => onChange({ ...value, lte: e.target.value })}
        placeholder="score max" inputMode="numeric"
        className="w-20 bg-pb-surface2 border pb-hairline rounded px-2 py-1.5 text-pb-text text-xs focus:outline-none focus:border-pb-accent" />
      <input value={value.topN} onChange={e => onChange({ ...value, topN: e.target.value })}
        placeholder="top N" inputMode="numeric"
        title="Keep only the top N clubs by the chosen metric among the currently-visible contacts"
        className="w-16 bg-pb-surface2 border pb-hairline rounded px-2 py-1.5 text-pb-text text-xs focus:outline-none focus:border-pb-accent" />
      <select value={value.topNMetric} onChange={e => onChange({ ...value, topNMetric: e.target.value })}
        className="bg-pb-surface2 border pb-hairline rounded px-2 py-1.5 text-pb-text text-xs focus:outline-none focus:border-pb-accent">
        <option value="views">page views</option>
        <option value="visitors">users viewing</option>
      </select>
    </div>
  )
}

export function facetOptionsFrom(contacts) {
  // Built FROM `FACETS`, never a second hand-written list: a hardcoded literal
  // here silently misses any facet added to the kit, and the spread below then
  // throws on an undefined Set — taking Lists, Contacts and Segments down on
  // load, with no contact needing to carry the new facet for it to fire.
  const opts = Object.fromEntries(FACETS.map(f => [f.key, new Set()]))
  for (const c of contacts || []) for (const f of FACETS) { if (c[f.key]) opts[f.key].add(c[f.key]) }
  return Object.fromEntries(FACETS.map(f => [f.key, [...opts[f.key]].sort((a, b) => a.localeCompare(b))]))
}

// ─── CSV ─────────────────────────────────────────────────────────────────────
const CSV_COLS = [
  ['name', 'Name'], ['email', 'Email'], ['club', 'Club'], ['association', 'Association'],
  ['country', 'Country'], ['utm_code', 'UTM code'], ['state', 'State'], ['website', 'Website'],
]
function csvCell(v) {
  const s = v == null ? '' : String(v)
  return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s
}
export function contactsToCsv(rows) {
  const header = [...CSV_COLS.map(([, l]) => l), 'Subscribed']
  const lines = [header.map(csvCell).join(',')]
  for (const c of rows) {
    const cells = CSV_COLS.map(([k]) => csvCell(c[k]))
    cells.push(c.subscribed === false ? 'no' : 'yes')
    lines.push(cells.join(','))
  }
  return lines.join('\n')
}
export function downloadCsv(filename, text) {
  const blob = new Blob([text], { type: 'text/csv;charset=utf-8;' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
export function safeFilename(name) {
  const slug = (name || 'audience').trim().replace(/[^A-Za-z0-9._-]+/g, '-').replace(/^-+|-+$/g, '')
  return `${(slug || 'audience').toLowerCase()}.csv`
}

// ─── Searchable multi-select (mirrors the Club Directory association picker) ──
export function MultiSelect({ label, options, selected, onChange }) {
  const [open, setOpen] = useState(false)
  const [q, setQ] = useState('')
  const ref = useRef(null)
  useEffect(() => {
    const h = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false) }
    const k = (e) => { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('mousedown', h)
    document.addEventListener('keydown', k)
    return () => { document.removeEventListener('mousedown', h); document.removeEventListener('keydown', k) }
  }, [])
  const ql = q.toLowerCase()
  const filtered = options.filter(o => o.toLowerCase().includes(ql)).slice(0, 800)
  const toggle = (v) => onChange(selected.includes(v) ? selected.filter(x => x !== v) : [...selected, v])
  return (
    <div className="relative" ref={ref}>
      <button type="button"
        className="flex items-center gap-1.5 bg-pb-surface2 border pb-hairline rounded px-2.5 py-1.5 text-pb-text text-xs focus:outline-none focus:border-pb-accent"
        onClick={() => setOpen(o => !o)}>
        <span>{selected.length ? `${label} (${selected.length})` : label}</span>
        {selected.length > 0 && (
          <span role="button" title="Clear" className="text-pb-faint hover:text-pb-red"
            onClick={(e) => { e.stopPropagation(); onChange([]) }}>✕</span>
        )}
        <span className="text-pb-faint">▾</span>
      </button>
      {open && (
        <div className="absolute z-30 mt-1 w-72 max-w-[92vw] max-h-80 overflow-auto rounded-lg border pb-hairline bg-pb-surface2 shadow-lg p-2">
          <input autoFocus value={q} onChange={e => setQ(e.target.value)} placeholder={`Search ${label.toLowerCase()}…`}
            className="w-full bg-pb-surface2 border pb-hairline rounded px-2 py-1.5 text-pb-text text-xs focus:outline-none focus:border-pb-accent mb-2" />
          {selected.length > 0 && (
            <button type="button" className="text-[11px] text-pb-faint hover:text-pb-accent mb-1" onClick={() => onChange([])}>clear selection</button>
          )}
          {!filtered.length && <div className="text-xs text-pb-faint px-1 py-2">No options.</div>}
          {filtered.map(o => (
            <label key={o} className="flex items-center gap-2 px-1 py-0.5 text-xs text-pb-text hover:bg-pb-surface rounded cursor-pointer">
              <input type="checkbox" className="accent-pb-accent" checked={selected.includes(o)} onChange={() => toggle(o)} />
              <span className="truncate" title={o}>{o}</span>
            </label>
          ))}
        </div>
      )}
    </div>
  )
}

// ─── Read-only audience preview (search + filters + CSV) ─────────────────────
// `contacts` is the resolved audience; the panel does its own client-side search
// and filtering, and exports exactly what's shown.
export function AudiencePanel({ contacts, total, loading, csvName = 'audience', onRowClick }) {
  const [query, setQuery] = useState('')
  const [filters, setFilters] = useState(emptyFilters)

  const facetOptions = useMemo(() => facetOptionsFrom(contacts), [contacts])
  const hasDirectory = useMemo(() => (contacts || []).some(c => c.club), [contacts])
  const q = query.trim().toLowerCase()
  const shown = useMemo(() =>
    (contacts || []).filter(c => matchesQuery(c, q) && matchesFilters(c, filters)),
    [contacts, q, filters])
  const activeFilters = !!q || FACETS.some(f => filters[f.key].length)

  return (
    <div>
      <input value={query} onChange={e => setQuery(e.target.value)}
        placeholder={searchHint(hasDirectory)}
        className="w-full px-3 py-2 rounded bg-pb-surface2 text-pb-text border pb-hairline text-sm mb-2" />
      <div className="flex flex-wrap items-center gap-2 mb-3">
        {FACETS.filter(f => facetOptions[f.key].length > 0).map(f => (
          <MultiSelect key={f.key} label={f.label} options={facetOptions[f.key]}
            selected={filters[f.key]} onChange={(v) => setFilters(s => ({ ...s, [f.key]: v }))} />
        ))}
        {activeFilters && (
          <button onClick={() => { setQuery(''); setFilters(emptyFilters()) }}
            className="text-xs text-pb-faint hover:text-pb-accent underline underline-offset-2">Clear filters</button>
        )}
        <button onClick={() => downloadCsv(safeFilename(csvName), contactsToCsv(shown))}
          disabled={!shown.length}
          className="ml-auto px-2.5 py-1.5 rounded text-xs font-medium border pb-hairline text-pb-text hover:border-pb-accent disabled:opacity-40">
          Export CSV ({shown.length})
        </button>
      </div>

      {loading ? (
        <div className="text-pb-faint text-sm">Loading audience…</div>
      ) : (contacts || []).length === 0 ? (
        <div className="text-pb-faintest text-sm">No contacts match this segment yet.</div>
      ) : (
        <>
          <div className="text-pb-faintest text-xs mb-1">
            {shown.length}{typeof total === 'number' && total > (contacts || []).length ? ` of ${total}` : ''} shown
            {typeof total === 'number' && total > (contacts || []).length && (
              <span className="ml-1">(preview capped at {(contacts || []).length})</span>
            )}
          </div>
          <div className="max-h-96 overflow-y-auto pb-hairline-t">
            {shown.map((c, i) => (
              <div key={c.id} className={`flex items-center gap-3 py-1.5 ${i === 0 ? '' : 'pb-hairline-t'}`}>
                <button onClick={() => onRowClick && onRowClick(c.id)} disabled={!onRowClick}
                  className="min-w-0 text-left flex-1 hover:opacity-80 disabled:hover:opacity-100" title={onRowClick ? 'View details' : undefined}>
                  <span className="text-sm text-pb-text truncate">{c.name || c.email}</span>
                  {c.name && <span className="text-pb-faintest text-xs ml-2 truncate">{c.email}</span>}
                  {(c.club || c.state) && (
                    <span className="text-pb-faintest text-[11px] ml-2 truncate">{[c.club, c.state].filter(Boolean).join(' · ')}</span>
                  )}
                </button>
              </div>
            ))}
            {shown.length === 0 && <div className="text-pb-faintest text-sm py-2">No contacts match your search.</div>}
          </div>
        </>
      )}
    </div>
  )
}
