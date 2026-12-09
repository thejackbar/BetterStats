// Player Cards, challenges: an admin sets a task for every player and says what finishing it pays. Two kinds.
// A SQUAD challenge (stored as `exchange`) is the squad-builder kind (11 Rares, a squad rated 70 or better, 11 different players): the player
// picks cards they hold that meet the rules and keeps every one. A COLLECTION is a list of cards to hold (everyone from a premiership side, every Century card): the
// cards stay with the player. Either way the reward is one or more packs from the club (services/player_card_challenges).
import { useMemo, useState } from 'react'
import { api } from '../../lib/api'
import { Btn, Card, Field, Select } from '../../lib/presskit'
import { useToast } from '../../contexts/ToastContext'
import { Switch } from './packDesignParts'

const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`
const inputCls = 'w-full bg-pb-surface2 border border-pb-hairline2 rounded px-2.5 py-1.5 text-sm'
const premKey = (p) => `${p.season}|${p.grade}`

const PICK = '__pick__' // "Only players I pick" in a squad challenge's who-can-count select

const BLANK = {
  kind: 'exchange', title: '', blurb: '',
  count: 11, kinds: 'any', tiersOnly: [], minTier: {}, minRating: '', maxPer: '', specialKinds: [], roles: [], minRole: {},
  premiership: '', exPlayers: [], exLabel: '',
  selType: 'premiership', selPremiership: '', selPlayers: [], selLabel: '', selTier: 'rare', selKind: '', need: '',
  quality: 'special', qty: 1, size: 5, packTitle: '',
  maxCompletions: 1, startsOn: '', endsOn: '', active: true, sortOrder: 0,
}

// A saved challenge, read back into the form.
function toForm(c) {
  const r = c.rules || {}
  const rw = c.reward || {}
  const f = {
    ...BLANK, kind: c.kind, title: c.title, blurb: c.blurb || '', maxCompletions: c.max_completions || 1, startsOn: c.starts_on || '', endsOn: c.ends_on || '',
    active: c.active, sortOrder: c.sort_order || 0, quality: rw.quality || 'special', qty: rw.qty || 1, size: rw.size || 5, packTitle: rw.title || '',
  }
  if (c.kind === 'exchange') {
    return {
      ...f, count: r.count || 11, kinds: r.kinds || 'any', tiersOnly: r.tiers_only || [], minTier: r.min_tier || {}, minRating: r.min_rating || '',
      maxPer: r.max_per_player || '', specialKinds: r.special_kinds || [], roles: r.roles || [], minRole: r.min_role || {},
      // A list of players (picked by hand, or a premiership side turned into its players when it was saved) opens as a picked list.
      ...(r.players?.length ? { premiership: PICK, exPlayers: r.players, exLabel: r.players_label || '' } : {}),
    }
  }
  const s = r.selector || {}
  return {
    ...f, selType: s.type || 'premiership', selPremiership: s.type === 'premiership' ? `${s.season || ''}|${s.grade || ''}` : '', selPlayers: s.player_ids || [], selLabel: s.label || '',
    selTier: s.tier || 'rare', selKind: s.kind || '', need: r.need && r.need < (r.card_keys || []).length ? r.need : '',
  }
}

// The form as the API wants it. An empty name takes the suggested one.
function toBody(f, suggested = '') {
  const body = {
    kind: f.kind, title: f.title.trim() || suggested, blurb: f.blurb || null, active: f.active, sort_order: Number(f.sortOrder) || 0,
    starts_on: f.startsOn || null, ends_on: f.endsOn || null,
    reward: { quality: f.quality, qty: Number(f.qty) || 1, size: Number(f.size) || 5, ...(f.packTitle.trim() ? { title: f.packTitle.trim() } : {}) },
  }
  if (f.kind === 'exchange') {
    const rules = { count: Number(f.count) || 1, kinds: f.kinds }
    if (f.tiersOnly.length) rules.tiers_only = f.tiersOnly
    const mt = Object.fromEntries(Object.entries(f.minTier).filter(([, n]) => Number(n) > 0).map(([k, n]) => [k, Number(n)]))
    if (Object.keys(mt).length) rules.min_tier = mt
    if (Number(f.minRating) > 0) rules.min_rating = Number(f.minRating)
    if (Number(f.maxPer) > 0) rules.max_per_player = Number(f.maxPer)
    if (f.specialKinds.length) rules.special_kinds = f.specialKinds
    if (f.roles.length) rules.roles = f.roles
    const mr = Object.fromEntries(Object.entries(f.minRole).filter(([, n]) => Number(n) > 0).map(([k, n]) => [k, Number(n)]))
    if (Object.keys(mr).length) rules.min_role = mr
    if (f.premiership === PICK) {
      if (f.exPlayers.length) { rules.players = f.exPlayers; if (f.exLabel.trim()) rules.players_label = f.exLabel.trim() }
    } else if (f.premiership) { const [season, grade] = f.premiership.split('|'); rules.premiership = { season, grade } }
    body.rules = rules
    body.max_completions = Number(f.maxCompletions) || 1
  } else {
    if (f.selType === 'premiership') { const [season, grade] = f.selPremiership.split('|'); body.selector = { type: 'premiership', season: season || '', grade: grade || '' } }
    else if (f.selType === 'players') body.selector = { type: 'players', player_ids: f.selPlayers, ...(f.selLabel.trim() ? { label: f.selLabel.trim() } : {}) }
    else if (f.selType === 'tier') body.selector = { type: 'tier', tier: f.selTier }
    else body.selector = { type: 'special_kind', kind: f.selKind }
    if (Number(f.need) > 0) body.need = Number(f.need)
  }
  return body
}

// Ready-made starting points. Each fills the form; everything stays editable.
const PRESETS = [
  { key: 'list', label: 'Collect some of a list', hint: 'Pick or paste the players (say 23 presidents) and how many to hold', patch: { kind: 'collection', selType: 'players' } },
  { key: 'premiers', label: 'A premiership side', hint: 'Hold every player from a premiers team', patch: { kind: 'collection', selType: 'premiership' } },
  { key: 'rares', label: '11 Rares', hint: 'A squad of 11 Rare cards', patch: { kind: 'exchange', title: 'Rare squad', count: 11, tiersOnly: ['rare'] } },
  { key: 'rated', label: 'Squad rated 70', hint: '11 player cards rated 70 or more on average', patch: { kind: 'exchange', title: 'Squad of 70', count: 11, kinds: 'players', minRating: 70 } },
  { key: 'different', label: '11 different players', hint: 'Any 11 cards, no player twice', patch: { kind: 'exchange', title: 'Eleven different', count: 11, maxPer: 1 } },
]

// Names are matched loosely: case, dots, hyphens and spacing are ignored, and "Smith, John" matches "John Smith" either way round.
const norm = (s) => String(s || '').toLowerCase().replace(/[.'’\-]/g, ' ').replace(/[^a-z0-9, ]/g, '').replace(/\s+/g, ' ').trim()
function nameForms(name) {
  const n = norm(name)
  const out = new Set([n.replace(/,/g, '').replace(/\s+/g, ' ')])
  if (n.includes(',')) {
    const [last, first] = n.split(',').map((x) => x.trim())
    out.add(`${first} ${last}`.trim())
  } else {
    const parts = n.split(' ')
    if (parts.length > 1) out.add(`${parts.slice(1).join(' ')} ${parts[0]}`)
  }
  return out
}
// Pasted lines to players: `{ found: [player], missing: [line], several: [line] }`. A line that fits two players picks neither.
function matchNames(text, players) {
  const index = new Map()
  for (const p of players) for (const k of nameForms(p.name)) index.set(k, [...(index.get(k) || []), p])
  const found = [], missing = [], several = []
  for (const line of String(text || '').split(/[\n;]+/).map((l) => l.trim()).filter(Boolean)) {
    const hits = new Map()
    for (const k of nameForms(line)) for (const p of index.get(k) || []) hits.set(p.id, p)
    if (hits.size === 1) found.push([...hits.values()][0])
    else if (hits.size > 1) several.push(line)
    else missing.push(line)
  }
  return { found, missing, several }
}

const titleCase = (s) => s.replace(/\b\w/g, (c) => c.toUpperCase())

// How many cards a collection will hold, where the screen can tell before it is saved.
function poolSize(f, payload) {
  if (f.selType === 'players') { const ok = new Set((payload.players || []).filter((p) => !p.no_card).map((p) => p.id)); return f.selPlayers.filter((id) => ok.has(id)).length }
  if (f.selType === 'premiership') return (payload.premierships || []).find((p) => premKey(p) === f.selPremiership)?.players ?? null
  return null
}

// A name for the challenge when the admin has not typed one.
function suggestTitle(f, payload) {
  if (f.kind !== 'collection') return ''
  const need = Number(f.need) || 0
  if (f.selType === 'players') {
    const label = f.selLabel.trim()
    if (!label) return ''
    return need ? `Collect ${need} ${titleCase(label)}` : `Collect the ${titleCase(label)}`
  }
  if (f.selType === 'premiership') return (payload.premierships || []).find((p) => premKey(p) === f.selPremiership)?.label || ''
  if (f.selType === 'tier') return `Every ${(payload.tiers || []).find((t) => t.key === f.selTier)?.label || ''}`.trim()
  const kind = (payload.special_kinds || []).find((k) => k.key === f.selKind)
  return kind ? `Every ${kind.label}` : ''
}

// One plain line saying what players will be asked to do and what they get.
function summarise(f, payload) {
  const q = (payload.qualities || []).find((x) => x.key === f.quality)?.label || f.quality
  const qty = Number(f.qty) || 1
  const pays = `Pays ${qty} ${q} ${qty === 1 ? 'pack' : 'packs'} of ${Number(f.size) || 5}.`
  if (f.kind === 'exchange') {
    const who = f.premiership === PICK ? (f.exPlayers.length ? ` from ${f.exLabel.trim() || plural(f.exPlayers.length, 'chosen player', 'chosen players')}` : '') : f.premiership ? ' from that premiership side' : ''
    return `Players pick ${plural(Number(f.count) || 1, 'card', 'cards')}${who} that meet the rules and keep them. ${pays}`
  }
  const total = poolSize(f, payload)
  const need = Number(f.need) || 0
  const group = f.selType === 'players' && f.selLabel.trim() ? f.selLabel.trim() : 'cards'
  if (f.selType === 'players' && !f.selPlayers.length) return `Pick the players to collect. ${pays}`
  if (total == null) return `${need ? `Players hold any ${need} of the cards` : 'Players hold every card'} in the list, fixed when you publish. ${pays}`
  if (total === 0) return `None of those players has a card yet, so there is nothing to collect. ${pays}`
  if (need && need > total) return `Only ${total} of those have a card, so ${need} cannot be reached. Lower the number needed. ${pays}`
  return `${need && need < total ? `Players collect any ${need} of these ${total} ${group}` : `Players collect all ${total} ${group}`}. ${pays}`
}

function Checks({ options, value, onChange, label, name }) {
  const toggle = (k) => onChange(value.includes(k) ? value.filter((x) => x !== k) : [...value, k])
  return (
    <div className="flex flex-wrap gap-1.5" role="group" aria-label={label} data-checks={name}>
      {options.map((o) => (
        <button key={o.key} type="button" aria-pressed={value.includes(o.key)} data-check={o.key} onClick={() => toggle(o.key)}
          className={`px-2.5 py-1 rounded-full text-[12px] border ${value.includes(o.key) ? 'bg-pb-accent text-pb-bg border-transparent font-semibold' : 'border-pb-hairline2 text-pb-text hover:bg-pb-surface2'}`}>{o.label}</button>
      ))}
    </div>
  )
}

// Pick a group of players: tick them, or paste a list of names (the club's presidents, a hall of fame). A player with no match played
// has no card yet, so they are shown but cannot be picked, and a pasted name that matches them says so.
function PlayerChoice({ players, value, onChange, label, onLabel, labelHint = 'Presidents' }) {
  const [q, setQ] = useState('')
  const [paste, setPaste] = useState('')
  const [result, setResult] = useState(null)
  const [onlyPicked, setOnlyPicked] = useState(false)
  const picked = useMemo(() => new Set(value), [value])
  const byId = useMemo(() => new Map(players.map((p) => [p.id, p])), [players])
  const rows = useMemo(() => players.filter((p) => (!onlyPicked || picked.has(p.id)) && (!q.trim() || p.name.toLowerCase().includes(q.trim().toLowerCase()))), [players, q, onlyPicked, picked])
  const toggle = (id) => onChange(picked.has(id) ? value.filter((x) => x !== id) : [...value, id])
  const addPasted = () => {
    const m = matchNames(paste, players)
    const ok = m.found.filter((p) => !p.no_card)
    const noCard = m.found.filter((p) => p.no_card)
    const fresh = ok.filter((p) => !picked.has(p.id)).map((p) => p.id)
    onChange([...value, ...new Set(fresh)])
    setResult({ added: new Set(fresh).size, already: ok.length - fresh.length, missing: m.missing, several: m.several, noCard: noCard.map((p) => p.name) })
    setPaste('')
  }
  const cardless = value.filter((id) => byId.get(id)?.no_card).length
  return (
    <div className="space-y-3" data-challenge-players>
      {onLabel && (
        <Field label="What are they? (optional, used in the name and on the players' screen)">
          <input value={label} maxLength={40} onChange={(e) => onLabel(e.target.value)} aria-label="Group name" placeholder={labelHint} className={inputCls} />
        </Field>
      )}
      <div className="rounded-lg border border-pb-hairline2 p-2.5 space-y-2" data-paste-names>
        <div className="text-[12.5px] text-pb-text font-semibold">Paste a list of names</div>
        <textarea value={paste} onChange={(e) => setPaste(e.target.value)} rows={4} aria-label="Paste names" placeholder={'One name per line, like\nJohn Smith\nBrown, Peter'} className={`${inputCls} font-mono text-[12.5px]`} />
        <div className="flex flex-wrap items-center gap-2">
          <span data-paste-add><Btn sm onClick={addPasted} disabled={!paste.trim()}>Add these players</Btn></span>
          <span className="text-[11.5px] text-pb-faint">Capitals and dots don&rsquo;t matter, and surname first works too.</span>
        </div>
        {result && (
          <div className="text-[12.5px] space-y-0.5" data-paste-result role="status">
            <div className="text-pb-text">Added {plural(result.added, 'player', 'players')}{result.already ? `, ${result.already} already picked` : ''}.</div>
            {result.noCard.length > 0 && <div className="text-pb-dim" data-paste-nocard>No card yet (no games played), so they can&rsquo;t be collected: {result.noCard.join(', ')}</div>}
            {result.several.length > 0 && <div className="text-pb-dim" data-paste-several>More than one player has this name, tick the right one below: {result.several.join(', ')}</div>}
            {result.missing.length > 0 && <div className="text-pb-red" data-paste-missing>Not found among the club&rsquo;s players: {result.missing.join(', ')}</div>}
          </div>
        )}
      </div>
      <div>
        <div className="flex flex-wrap items-center gap-2">
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find a player" aria-label="Find a player" className={`${inputCls} flex-1 min-w-0 sm:max-w-xs`} />
          <label className="inline-flex items-center gap-1.5 text-[12.5px] text-pb-text"><input type="checkbox" checked={onlyPicked} onChange={(e) => setOnlyPicked(e.target.checked)} data-only-picked /> Picked only</label>
          {value.length > 0 && <span data-players-clear><Btn sm onClick={() => onChange([])}>Clear all</Btn></span>}
        </div>
        <div className="mt-2 max-h-56 overflow-y-auto rounded border pb-hairline divide-y divide-pb-hairline2">
          {rows.length === 0 && <div className="p-3 text-[12.5px] text-pb-faint">No players match.</div>}
          {rows.map((p) => (
            <label key={p.id} className={`flex items-center gap-2 px-2.5 py-1.5 text-sm ${p.no_card ? 'opacity-60' : 'cursor-pointer hover:bg-pb-surface2'}`}>
              <input type="checkbox" checked={picked.has(p.id)} disabled={p.no_card && !picked.has(p.id)} onChange={() => toggle(p.id)} data-challenge-player={p.id} />
              <span className="min-w-0 truncate">{p.name}</span>
              {p.no_card && <span className="ml-auto shrink-0 text-[11px] text-pb-faint" data-no-card={p.id}>no card yet</span>}
            </label>
          ))}
        </div>
        <div className="text-[11.5px] text-pb-faint mt-1" data-players-count>
          {plural(value.length, 'player', 'players')} picked{cardless ? `, ${cardless} with no card yet (left out)` : ''}. Players with no games have no card in packs.
        </div>
      </div>
    </div>
  )
}

function ChallengeForm({ payload, initial, editingId, onSaved, onCancel }) {
  const toast = useToast()
  const [f, setF] = useState(initial)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const set = (patch) => setF((cur) => ({ ...cur, ...patch }))
  const tierOpts = (payload.tiers || [])
  const premiers = payload.premierships || []
  const lim = payload.limits || {}
  const isEx = f.kind === 'exchange'
  const quality = (payload.qualities || []).find((q) => q.key === f.quality)
  const suggested = suggestTitle(f, payload)
  const total = isEx ? null : poolSize(f, payload)
  const [preset, setPreset] = useState('')
  // Rarely needed settings start folded away, and open by themselves when a saved challenge uses them.
  const [moreRules, setMoreRules] = useState(() => !!(Object.keys(initial.minTier || {}).length || initial.roles?.length || Object.keys(initial.minRole || {}).length || initial.specialKinds?.length))
  const [moreOpts, setMoreOpts] = useState(() => !!(initial.startsOn || initial.endsOn || initial.packTitle || Number(initial.sortOrder) || initial.active === false))
  const applyPreset = (p) => { setPreset(p.key); setF({ ...BLANK, quality: f.quality, qty: f.qty, size: f.size, ...p.patch }); setErr('') }

  const save = async () => {
    setBusy(true); setErr('')
    try {
      const body = toBody(f, suggested)
      const out = editingId ? await api.updatePlayerCardChallenge(editingId, body) : await api.createPlayerCardChallenge(body)
      toast?.success?.(editingId ? 'Challenge saved' : 'Challenge published')
      onSaved(out)
    } catch (e) { setErr(e?.message || 'Could not save that.') } finally { setBusy(false) }
  }

  return (
    <Card title={editingId ? 'Change this challenge' : 'New challenge'}>
      <div className="space-y-4" data-challenge-form>
        {!editingId && (
          <div data-challenge-presets>
            <div className="font-mono text-[10.5px] tracking-wide2 uppercase text-pb-faint mb-1.5">Quick start</div>
            <div className="flex flex-wrap gap-1.5">
              {PRESETS.map((p) => (
                <button key={p.key} type="button" title={p.hint} aria-pressed={preset === p.key} data-challenge-preset={p.key} onClick={() => applyPreset(p)}
                  className={`px-3 py-1.5 rounded-full text-[12.5px] border ${preset === p.key ? 'bg-pb-accent text-pb-bg border-transparent font-semibold' : 'border-pb-hairline2 text-pb-text hover:bg-pb-surface2'}`}>{p.label}</button>
              ))}
            </div>
            <div className="text-[12px] text-pb-faint mt-1">{preset ? PRESETS.find((p) => p.key === preset)?.hint : 'Pick one to fill the form, or choose a kind below and set it up yourself.'}</div>
          </div>
        )}
        {!editingId && (
          <div role="radiogroup" aria-label="Kind of challenge" className="grid gap-2 sm:grid-cols-2">
            {[['exchange', 'Squad', 'Players pick cards they hold that meet your rules, like 11 Rares or a squad rated 70. They keep every card.'],
              ['collection', 'Collection', 'Players hold a list of cards you pick, like a premiership side. They keep the cards.']].map(([k, l, d]) => (
              <button key={k} type="button" role="radio" aria-checked={f.kind === k} data-challenge-kind={k} onClick={() => { set({ kind: k }); setPreset('') }}
                className={`text-left rounded-lg border px-3 py-2 ${f.kind === k ? 'border-pb-accent bg-pb-surface2' : 'border-pb-hairline2 hover:bg-pb-surface2'}`}>
                <span className="block text-sm font-semibold text-pb-text">{l}</span>
                <span className="block text-[12px] text-pb-faint">{d}</span>
              </button>
            ))}
          </div>
        )}
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Name">
            <input value={f.title} maxLength={60} onChange={(e) => set({ title: e.target.value })} aria-label="Challenge name" placeholder={suggested || (isEx ? 'Rare squad' : 'Collect 10 Presidents')} className={inputCls} />
            {!f.title.trim() && suggested && <span className="block text-[11.5px] text-pb-faint mt-1" data-title-suggested>Leave it empty to use &ldquo;{suggested}&rdquo;.</span>}
          </Field>
          <Field label="A line of detail (optional)"><input value={f.blurb} maxLength={200} onChange={(e) => set({ blurb: e.target.value })} aria-label="Challenge detail" className={inputCls} /></Field>
        </div>

        {isEx ? (
          <div className="space-y-3" data-exchange-rules>
            <div className="font-mono text-[10.5px] tracking-wide2 uppercase text-pb-faint">What the cards must be</div>
            <div className="grid gap-3 sm:grid-cols-3">
              <Field label="Cards in the squad"><input type="number" min="1" max={lim.count || 30} value={f.count} onChange={(e) => set({ count: e.target.value })} aria-label="Cards in the squad" className={inputCls} /></Field>
              <Field label="Kind of card">
                <Select value={f.kinds} aria-label="Kind of card" onChange={(e) => set({ kinds: e.target.value })}>
                  <option value="any">Any card</option><option value="players">Player cards only</option><option value="specials">Special cards only</option>
                </Select>
              </Field>
              <Field label="Squad rated at least"><input type="number" min="0" max="99" value={f.minRating} onChange={(e) => set({ minRating: e.target.value })} aria-label="Squad rating" placeholder="No minimum" className={inputCls} /></Field>
            </div>
            <Field label="Only these tiers (none picked means any)"><Checks name="tiers" label="Tiers allowed" options={tierOpts} value={f.tiersOnly} onChange={(v) => set({ tiersOnly: v })} /></Field>
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Cards of the same player, at most">
                <input type="number" min="1" value={f.maxPer} onChange={(e) => set({ maxPer: e.target.value })} aria-label="Cards of one player" placeholder="No limit (1 means all different players)" className={inputCls} />
              </Field>
              <Field label="Whose cards count">
                <Select value={f.premiership} aria-label="Premiership side" onChange={(e) => set({ premiership: e.target.value })}>
                  <option value="">Anyone</option>
                  <option value={PICK}>Only players I pick{f.exPlayers.length ? ` (${f.exLabel.trim() || plural(f.exPlayers.length, 'player', 'players')})` : ''}</option>
                  {premiers.map((p) => <option key={premKey(p)} value={premKey(p)}>{p.label} ({plural(p.players, 'player', 'players')})</option>)}
                </Select>
              </Field>
            </div>
            {f.premiership === PICK && <PlayerChoice players={payload.players || []} value={f.exPlayers} onChange={(v) => set({ exPlayers: v })} label={f.exLabel} onLabel={(v) => set({ exLabel: v })} />}
            <button type="button" className="text-[12.5px] underline text-pb-dim" aria-expanded={moreRules} onClick={() => setMoreRules((v) => !v)} data-more-rules>{moreRules ? 'Fewer rules' : 'More rules: tier minimums, roles, kinds of special card'}</button>
            {moreRules && (
              <div className="space-y-3" data-more-rules-panel>
            <Field label="At least this many of a tier">
              <div className="flex flex-wrap gap-3">
                {tierOpts.map((t) => (
                  <label key={t.key} className="flex items-center gap-1.5 text-[12.5px] text-pb-text">
                    <span className="w-16">{t.label}</span>
                    <input type="number" min="0" max={f.count || 30} value={f.minTier[t.key] || ''} aria-label={`Minimum ${t.label} cards`} data-min-tier={t.key}
                      onChange={(e) => set({ minTier: { ...f.minTier, [t.key]: e.target.value } })} className="w-16 bg-pb-surface2 border border-pb-hairline2 rounded px-2 py-1 text-sm" />
                  </label>
                ))}
              </div>
            </Field>
            {(payload.roles || []).length > 0 && (
              <>
                <Field label="Only these roles, from the club's own player records (none picked means any; a player with no role recorded does not count)"><Checks name="roles" label="Roles" options={payload.roles} value={f.roles} onChange={(v) => set({ roles: v })} /></Field>
                <Field label="At least this many of a role (0 means no minimum)">
                  <div className="flex flex-wrap gap-3" data-min-roles>
                    {payload.roles.map((r) => (
                      <label key={r.key} className="inline-flex items-center gap-1.5 text-sm">
                        <input type="number" min="0" max={f.count || 30} value={f.minRole[r.key] || ''} aria-label={`Minimum ${r.label} cards`} data-min-role={r.key}
                          onChange={(e) => set({ minRole: { ...f.minRole, [r.key]: e.target.value } })} className="w-16 bg-pb-surface2 border border-pb-hairline2 rounded px-2 py-1 text-sm" />
                        {r.label}
                      </label>
                    ))}
                  </div>
                </Field>
              </>
            )}
            {(payload.special_kinds || []).length > 0 && (
              <Field label="Special cards of these kinds only (none picked means any)"><Checks name="special-kinds" label="Special kinds" options={payload.special_kinds} value={f.specialKinds} onChange={(v) => set({ specialKinds: v })} /></Field>
            )}
              </div>
            )}
            <Field label="Times one player can complete it (with different cards each time)"><input type="number" min="1" max={lim.completions || 10} value={f.maxCompletions} onChange={(e) => set({ maxCompletions: e.target.value })} aria-label="Times it can be completed" className="w-24 bg-pb-surface2 border border-pb-hairline2 rounded px-2.5 py-1.5 text-sm" /></Field>
          </div>
        ) : (
          <div className="space-y-3" data-collection-rules>
            <div className="font-mono text-[10.5px] tracking-wide2 uppercase text-pb-faint">What players collect</div>
            <Field label="The cards are">
              <Select value={f.selType} aria-label="What to collect" onChange={(e) => set({ selType: e.target.value })}>
                <option value="premiership">Players from a premiership side</option><option value="players">Players I pick</option>
                <option value="tier">Every card of a tier</option><option value="special_kind">Every special card of a kind</option>
              </Select>
            </Field>
            {f.selType === 'premiership' && (
              <Field label="Which side">
                <Select value={f.selPremiership} aria-label="Premiership side" onChange={(e) => set({ selPremiership: e.target.value })}>
                  <option value="">Pick a premiership</option>
                  {premiers.map((p) => <option key={premKey(p)} value={premKey(p)}>{p.label} ({plural(p.players, 'player', 'players')})</option>)}
                </Select>
                {premiers.length === 0 && <span className="block text-[12px] text-pb-faint mt-1">No premierships are recorded for the club yet. Add them under the players' honours.</span>}
              </Field>
            )}
            {f.selType === 'players' && <PlayerChoice players={payload.players || []} value={f.selPlayers} onChange={(v) => set({ selPlayers: v })} label={f.selLabel} onLabel={(v) => set({ selLabel: v })} />}
            {f.selType === 'tier' && (
              <Field label="Which tier"><Select value={f.selTier} aria-label="Tier to collect" onChange={(e) => set({ selTier: e.target.value })}>{tierOpts.filter((t) => t.key !== 'special').map((t) => <option key={t.key} value={t.key}>{t.label}</option>)}</Select></Field>
            )}
            {f.selType === 'special_kind' && (
              <Field label="Which kind"><Select value={f.selKind} aria-label="Special card kind" onChange={(e) => set({ selKind: e.target.value })}><option value="">Pick a kind</option>{(payload.special_kinds || []).map((k) => <option key={k.key} value={k.key}>{k.label}</option>)}</Select></Field>
            )}
            <Field label="How many they need to hold">
              <div className="flex flex-wrap items-center gap-2 text-sm text-pb-text" data-need>
                <input type="number" min="1" max={total || undefined} value={f.need} onChange={(e) => set({ need: e.target.value })} aria-label="Cards needed" placeholder="All" className="w-24 bg-pb-surface2 border border-pb-hairline2 rounded px-2.5 py-1.5 text-sm" />
                <span>{total != null ? `of ${plural(total, 'card', 'cards')}` : 'of the cards'}</span>
                {f.need !== '' && <button type="button" className="text-[12px] underline text-pb-dim" onClick={() => set({ need: '' })} data-need-all>All of them</button>}
              </div>
              <span className="block text-[11.5px] text-pb-faint mt-1">Leave it empty and they need every card. Put 10 and any 10 from the list will do.</span>
            </Field>
            <p className="text-[12px] text-pb-faint">The list of cards is fixed when you publish.{f.selType === 'premiership' ? ' Players who join the side later are not added; make a new challenge for them.' : ''}</p>
          </div>
        )}

        <div className="space-y-3" data-challenge-reward>
          <div className="font-mono text-[10.5px] tracking-wide2 uppercase text-pb-faint">What it pays</div>
          <div className="grid gap-3 sm:grid-cols-3">
            <Field label="Quality of pack">
              <Select value={f.quality} aria-label="Reward pack quality" onChange={(e) => set({ quality: e.target.value })}>{(payload.qualities || []).map((q) => <option key={q.key} value={q.key}>{q.label}</option>)}</Select>
            </Field>
            <Field label="Packs"><input type="number" min="1" max={lim.reward_qty || 5} value={f.qty} onChange={(e) => set({ qty: e.target.value })} aria-label="Reward packs" className={inputCls} /></Field>
            <Field label="Cards in each"><input type="number" min={lim.pack_size?.min || 1} max={lim.pack_size?.max || 12} value={f.size} onChange={(e) => set({ size: e.target.value })} aria-label="Cards in each reward pack" className={inputCls} /></Field>
          </div>
          {quality && <div className="text-[12px] text-pb-faint">{quality.line}. At least {quality.rare_plus} of 5 Rare or better.</div>}
        </div>

        <div>
          <button type="button" className="text-[12.5px] underline text-pb-dim" aria-expanded={moreOpts} onClick={() => setMoreOpts((v) => !v)} data-more-options>{moreOpts ? 'Fewer options' : 'More options: dates, pack name, order, hide'}</button>
          {moreOpts && (
            <div className="space-y-3 mt-3" data-more-options-panel>
              <Field label="Name on the pack (optional)"><input value={f.packTitle} maxLength={40} onChange={(e) => set({ packTitle: e.target.value })} aria-label="Reward pack name" placeholder={f.title.trim() || suggested || 'Challenge reward'} className={inputCls} /></Field>
              <div className="grid gap-3 sm:grid-cols-3">
                <Field label="Opens (optional)"><input type="date" value={f.startsOn} onChange={(e) => set({ startsOn: e.target.value })} aria-label="Opens on" className={inputCls} /></Field>
                <Field label="Closes (optional)"><input type="date" value={f.endsOn} onChange={(e) => set({ endsOn: e.target.value })} aria-label="Closes on" className={inputCls} /></Field>
                <Field label="Order in the list"><input type="number" min="0" max="1000" value={f.sortOrder} onChange={(e) => set({ sortOrder: e.target.value })} aria-label="Order" className={inputCls} /></Field>
              </div>
              <Switch on={f.active} onChange={(v) => set({ active: v })} label="Shown to players" hint="Switch off to hide it without losing it." />
            </div>
          )}
        </div>

        <div className="rounded-lg bg-pb-surface2 px-3 py-2 text-[13px] text-pb-text" data-challenge-summary>{summarise(f, payload)}</div>

        {err && <div role="alert" className="text-sm text-pb-red" data-challenge-error>{err}</div>}
        <div className="flex flex-wrap gap-2">
          <span data-challenge-save><Btn primary onClick={save} disabled={busy || !(f.title.trim() || suggested)}>{busy ? 'Saving…' : editingId ? 'Save changes' : 'Publish challenge'}</Btn></span>
          <Btn onClick={onCancel} disabled={busy}>Cancel</Btn>
        </div>
      </div>
    </Card>
  )
}

function rewardLine(rw) {
  if (!rw) return ''
  return `${plural(rw.qty || 1, 'pack', 'packs')} of ${rw.size || 5} (${rw.quality || 'special'})`
}

export default function AdminChallenges({ payload, setPayload }) {
  const toast = useToast()
  const [form, setForm] = useState(null) // { initial, id }
  const [confirm, setConfirm] = useState(null)
  const [busy, setBusy] = useState('')

  const remove = async (id) => {
    setBusy(id)
    try { const out = await api.deletePlayerCardChallenge(id); setPayload(out); setConfirm(null); toast?.success?.('Challenge removed') } catch (e) { toast?.error?.(e?.message || 'Could not remove that.') } finally { setBusy('') }
  }
  const list = payload.challenges || []
  return (
    <div className="space-y-4" data-admin-challenges>
      <Card title="Challenges">
        <p className="text-[12.5px] text-pb-faint max-w-prose">Set players a task and pay them a pack for finishing it. A <strong>squad</strong> challenge asks them to pick cards they hold that meet your rules (11 Rares, a squad rated 70, 11 different players). A <strong>collection</strong> asks them to hold cards from a list you choose (everyone from a premiership side, or any 10 of the club&rsquo;s 23 presidents). In both, players keep every card. If a squad challenge can be done more than once, the cards used last time can't be used again. Players also make private sets of their own; those pay nothing.</p>
        {!form && <div className="mt-3"><span data-challenge-new><Btn primary onClick={() => setForm({ initial: BLANK, id: null })}>New challenge</Btn></span></div>}
      </Card>

      {form && (
        <ChallengeForm key={form.id || 'new'} payload={payload} initial={form.initial} editingId={form.id}
          onSaved={(out) => { setPayload(out); setForm(null) }} onCancel={() => setForm(null)} />
      )}

      <Card title={`Published (${list.length})`}>
        {list.length === 0 && <div className="text-sm text-pb-faint" data-challenge-empty>No challenges yet. Make one and players will see it under Challenges in their cards.</div>}
        <div className="divide-y divide-pb-hairline2">
          {list.map((c) => (
            <div key={c.id} className="py-3 first:pt-0 last:pb-0" data-challenge-row={c.id}>
              <div className="flex flex-wrap items-start gap-x-3 gap-y-1">
                <div className="min-w-0 flex-1">
                  <div className="text-sm font-semibold text-pb-text">{c.title} <span className="ml-1 text-[10.5px] font-mono uppercase tracking-wide2 text-pb-faint">{c.kind}</span>{!c.active && <span className="ml-2 text-[10.5px] font-mono uppercase text-pb-red">Hidden</span>}</div>
                  {c.blurb && <div className="text-[12.5px] text-pb-faint">{c.blurb}</div>}
                  <div className="text-[12.5px] text-pb-dim mt-0.5">{(c.requirements || []).join(' · ')}</div>
                  <div className="text-[12px] text-pb-faint mt-0.5">Pays {rewardLine(c.reward)} · done {plural(c.completions || 0, 'time', 'times')} by {plural(c.players_done || 0, 'player', 'players')}{c.starts_on || c.ends_on ? ` · ${c.starts_on || 'now'} to ${c.ends_on || 'no end'}` : ''}</div>
                </div>
                <div className="flex flex-wrap gap-1.5 shrink-0">
                  <span data-challenge-edit={c.id}><Btn sm onClick={() => setForm({ initial: toForm(c), id: c.id })} disabled={!!busy}>Change</Btn></span>
                  {confirm === c.id
                    ? <><span data-challenge-confirm-delete={c.id}><Btn sm danger onClick={() => remove(c.id)} disabled={busy === c.id}>Yes, remove</Btn></span><Btn sm onClick={() => setConfirm(null)}>Keep</Btn></>
                    : <span data-challenge-delete={c.id}><Btn sm onClick={() => setConfirm(c.id)} disabled={!!busy}>Remove</Btn></span>}
                </div>
              </div>
              {confirm === c.id && <div className="text-[12px] text-pb-faint mt-1">What players already completed stays on record and the packs they earned stay theirs.</div>}
            </div>
          ))}
        </div>
      </Card>
    </div>
  )
}
