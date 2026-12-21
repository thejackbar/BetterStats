import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../../lib/api'
import BetterSocialsLayout from '../../components/admin/BetterSocialsLayout'
import { SlideSettings } from '../../components/admin/socialpost/SeasonReviewControls'
import {
  SLIDES, LISTS, ROWS_MIN, ROWS_MAX, ROWS_DEFAULT, IMPACT_RULE, periodChoices, periodKey, seasonStart,
  seasonPost, impactRanking, postLink, fmt, monthLabel, dayText, milestoneText,
} from '../../social/seasonReviewPost'

// Mid Season Review (BetterSocials, clubs). The club's season so far, read live from
// its own games (routers/season_review.py): results by grade, leaders, best knocks and
// spells, the month-by-month pulse, a standout player and the milestones reached.
// Built like the Round Tracker: one period and one grade filter that every section
// follows, each section folds away, and each has a Make post button that opens the
// matching Mid Season Review slide in BetterPosts on this period and these grades.
// "Make the carousel" opens the whole deck.
//
// Only the club's words are saved (headline, notes, the featured player, rows taken
// off a list), per period. Every figure is read again each time, so a corrected
// scorecard shows straight away. Lists and the posts read the same
// social/seasonReviewPost.seasonPost, so the page and a post cannot disagree.

const INPUT = 'w-full min-w-0 bg-pb-surface2 border pb-hairline rounded px-3 py-2 text-sm text-pb-text'
const FOLD_KEY = 'bs_season_review_folded'

function readFolded() {
  try { return JSON.parse(localStorage.getItem(FOLD_KEY) || '{}') || {} } catch { return {} }
}

// ── Pieces (module level: a component declared in render remounts) ───────────

function Section({ id, title, summary, folded, onFold, slide, onPost, children, note, settings }) {
  const open = !folded
  return (
    <section className="mb-3 rounded border pb-hairline bg-pb-surface" data-testid={`section-${id}`}>
      <header className="flex flex-wrap items-center gap-2 px-4 py-2.5">
        <button type="button" onClick={onFold} aria-expanded={open} className="flex items-center gap-2 min-w-0 text-left flex-1 basis-full sm:basis-auto">
          <span className={`text-pb-faint text-xs transition-transform ${open ? 'rotate-90' : ''}`} aria-hidden="true">▶</span>
          <h2 className="text-base font-semibold text-pb-text whitespace-nowrap">{title}</h2>
          {summary ? <span className="text-xs text-pb-dim truncate min-w-0">{summary}</span> : null}
        </button>
        {slide ? (
          <button type="button" className="btn-ghost border pb-hairline !px-3 !py-1.5 !text-xs" onClick={() => onPost(slide)} data-testid={`post-${slide}`}>Make post</button>
        ) : null}
      </header>
      {open && (
        <div className="px-4 pb-4 border-t pb-hairline">
          {note ? <p className="text-xs text-pb-faint pt-3">{note}</p> : <div className="h-3" />}
          {settings ? (
            <div className="mb-3 p-3 rounded border pb-hairline">
              <div className="font-mono text-[10px] tracking-wide2 uppercase text-pb-faint mb-2">On the post</div>
              {settings}
            </div>
          ) : null}
          {children}
        </div>
      )}
    </section>
  )
}

function Tile({ label, value, accent }) {
  return (
    <div className={`rounded border pb-hairline p-3 min-w-0 ${accent ? 'bg-pb-surface2' : ''}`}>
      <div className={`text-2xl font-semibold tabular-nums ${accent ? 'text-pb-accent' : 'text-pb-text'}`}>{value}</div>
      <div className="text-[11px] uppercase tracking-wide text-pb-dim">{label}</div>
    </div>
  )
}

function Bar({ pct }) {
  return (
    <div className="h-2 rounded bg-pb-surface2 overflow-hidden min-w-[60px]">
      <div className="h-full rounded" style={{ width: `${Math.max(2, Math.round(pct * 100))}%`, background: 'var(--pb-accent)' }} />
    </div>
  )
}

const FORM_CLASS = { W: 'bg-pb-accent text-pb-bg', L: 'bg-pb-surface2 text-pb-dim', D: 'bg-pb-surface2 text-pb-text', T: 'bg-pb-surface2 text-pb-text' }
function Form({ form }) {
  return (
    <span className="inline-flex gap-0.5">
      {(form || []).map((f, i) => <span key={i} className={`w-5 h-5 grid place-items-center rounded text-[10px] font-mono ${FORM_CLASS[f] || ''}`}>{f}</span>)}
    </span>
  )
}

// A list with a Hide toggle per row. The first `rows` kept rows are on the post.
function RowList({ list, rows, hidden, onToggle, columns, inPost }) {
  if (!rows.length) return <p className="text-sm text-pb-dim">Nothing in this period yet.</p>
  let shown = 0
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="text-left text-[11px] uppercase tracking-wide text-pb-faint">
            <th className="py-1 pr-2 w-8">#</th>
            {columns.map(c => <th key={c.label} className={`py-1 pr-3 ${c.num ? 'text-right' : ''}`}>{c.label}</th>)}
            <th className="py-1 text-right">On the post</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => {
            const key = LISTS[list](r)
            const off = hidden.includes(key)
            const on = !off && shown < inPost
            if (!off) shown += 1
            return (
              <tr key={key + i} className={`border-t pb-hairline ${off ? 'opacity-50' : ''}`}>
                <td className="py-1.5 pr-2 font-mono text-xs text-pb-faint">{i + 1}</td>
                {columns.map(c => <td key={c.label} className={`py-1.5 pr-3 ${c.num ? 'text-right tabular-nums' : ''} ${c.wide ? 'min-w-[9rem]' : ''}`}>{c.get(r)}</td>)}
                <td className="py-1.5 text-right whitespace-nowrap">
                  <span className={`mr-2 text-[10px] font-mono uppercase ${on ? 'text-pb-accent' : 'text-pb-faint'}`}>{off ? 'hidden' : on ? 'yes' : 'below the cut'}</span>
                  <button type="button" className="text-xs underline text-pb-dim" onClick={() => onToggle(list, key)} aria-pressed={off}>{off ? 'Show' : 'Hide'}</button>
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

export default function AdminSeasonReview() {
  const navigate = useNavigate()
  const choices = useMemo(() => periodChoices(), [])
  const [period, setPeriod] = useState({ start: seasonStart(), end: '', custom: false })
  const [grades, setGrades] = useState([])
  const [rows, setRows] = useState(ROWS_DEFAULT)
  const [data, setData] = useState(null)
  const [status, setStatus] = useState('loading')
  const [notes, setNotes] = useState({})
  const [saved, setSaved] = useState('')
  const [folded, setFolded] = useState(readFolded)
  const key = periodKey(period.start, period.end)

  const load = useCallback(async () => {
    setStatus('loading')
    try {
      const d = await api.seasonReview({ start: period.start, end: period.end, grades })
      setData(d)
      setStatus('ok')
    } catch (e) {
      setStatus(e?.message || 'Could not read the season')
    }
  }, [period.start, period.end, grades])
  useEffect(() => { load() }, [load])
  useEffect(() => {
    let live = true
    setSaved('')
    api.seasonReviewNotes(key).then(n => { if (live) setNotes(n?.data || {}) }).catch(() => { if (live) setNotes({}) })
    return () => { live = false }
  }, [key])

  const save = async (patch) => {
    setNotes(n => {
      const next = { ...n }
      for (const [k, v] of Object.entries(patch)) { if (v === null) delete next[k]; else next[k] = v }
      return next
    })
    setSaved('Saving…')
    try {
      const r = await api.saveSeasonReviewNotes(key, patch)
      setNotes(r?.data || {})
      setSaved('Saved')
    } catch (e) {
      setSaved(e?.message || 'Could not save')
    }
  }
  // One slide's look, heading, rows or order, saved in the period's notes (the
  // editor's Data step edits the same). Typing saves after a pause.
  const slideTimer = useRef(null)
  const patchSlide = (slideKey, patch) => {
    const slides = { ...(notes.slides || {}) }
    const cur = { ...(slides[slideKey] || {}), ...patch }
    for (const k of Object.keys(cur)) if (cur[k] === null || cur[k] === undefined) delete cur[k]
    if (Object.keys(cur).length) slides[slideKey] = cur
    else delete slides[slideKey]
    setNotes(n => ({ ...n, slides }))
    setSaved('Saving…')
    clearTimeout(slideTimer.current)
    slideTimer.current = setTimeout(() => {
      api.saveSeasonReviewNotes(key, { slides: Object.keys(slides).length ? slides : null })
        .then(() => setSaved('Saved'))
        .catch(e => setSaved(`Not saved: ${e?.message || 'the server said no'}`))
    }, 600)
  }
  const settingsFor = (slideKey) => (post.slides ? <SlideSettings slideKey={slideKey} cfg={post.slides[slideKey]} rowsDefault={rows} onSlide={patchSlide} testid={`settings-${slideKey}`} /> : null)
  const inPost = (list) => (post.slides ? post.slides[list].rows : rows)
  const toggleRow = (list, rowKey) => {
    const hide = { ...(notes.hide || {}) }
    const cur = hide[list] || []
    hide[list] = cur.includes(rowKey) ? cur.filter(k => k !== rowKey) : [...cur, rowKey]
    save({ hide })
  }
  const fold = (id) => setFolded(f => {
    const next = { ...f, [id]: !f[id] }
    try { localStorage.setItem(FOLD_KEY, JSON.stringify(next)) } catch { /* private mode */ }
    return next
  })
  const makePost = (slide) => navigate(postLink({ slide, start: period.start, end: period.end, grades, rows }))

  const post = useMemo(() => seasonPost(data, notes, { rows }), [data, notes, rows])
  const ranking = useMemo(() => impactRanking(data), [data])
  const which = choices.find(c => c.key !== 'custom' && c.start === period.start && !period.end && !period.custom)?.key || 'custom'
  const hidden = (list) => ((notes.hide || {})[list] || [])
  const c = post.club || {}
  const allGrades = data?.grades || []

  const actions = (
    <button type="button" className="btn-primary !text-sm" onClick={() => makePost('cover')} data-testid="make-carousel" disabled={!data}>Make the carousel</button>
  )

  return (
    <BetterSocialsLayout title="Mid Season Review" actions={actions}>
      <div className="max-w-5xl mx-auto">
        <p className="text-sm text-pb-dim mb-3">
          Your club's season so far, read live from your games. Pick the period and grades, tidy the lists, then make the carousel or any one slide.
        </p>

        <div className="mb-3 rounded border pb-hairline bg-pb-surface p-4 flex flex-col gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs uppercase tracking-wide text-pb-faint mr-1">Period</span>
            {choices.map(ch => (
              <button key={ch.key} type="button" aria-pressed={which === ch.key}
                onClick={() => setPeriod(ch.key === 'custom' ? { ...period, custom: true } : { start: ch.start, end: '', custom: false })}
                className={`px-2.5 py-1 rounded-full border text-xs ${which === ch.key ? 'border-pb-accent text-pb-accent bg-pb-surface2' : 'pb-hairline text-pb-dim'}`}>{ch.label}</button>
            ))}
          </div>
          {which === 'custom' ? (
            <div className="flex flex-wrap items-center gap-3 text-sm text-pb-dim">
              <label className="flex items-center gap-2">From <input type="date" className={INPUT + ' !w-auto'} value={period.start} onChange={e => e.target.value && setPeriod(p => ({ ...p, start: e.target.value, custom: true }))} data-testid="period-start" /></label>
              <label className="flex items-center gap-2">To <input type="date" className={INPUT + ' !w-auto'} value={period.end} onChange={e => setPeriod(p => ({ ...p, end: e.target.value, custom: true }))} /></label>
              {!period.end ? <span className="text-xs text-pb-faint">Up to today</span> : null}
            </div>
          ) : null}
          {allGrades.length > 1 ? (
            <div className="flex flex-wrap items-center gap-1">
              <span className="text-xs uppercase tracking-wide text-pb-faint mr-1">Grades</span>
              <button type="button" aria-pressed={!grades.length} onClick={() => setGrades([])}
                className={`px-2.5 py-1 rounded-full border text-xs ${!grades.length ? 'border-pb-accent text-pb-accent bg-pb-surface2' : 'pb-hairline text-pb-dim'}`}>All</button>
              {allGrades.map(g => {
                const on = grades.includes(g.key)
                return (
                  <button key={g.key} type="button" aria-pressed={on} onClick={() => setGrades(on ? grades.filter(k => k !== g.key) : [...grades, g.key])}
                    className={`px-2.5 py-1 rounded-full border text-xs ${on ? 'border-pb-accent text-pb-accent bg-pb-surface2' : 'pb-hairline text-pb-dim'}`}>
                    {g.name}<span className="ml-1 font-mono text-[10px] opacity-70">{g.played}</span>
                  </button>
                )
              })}
            </div>
          ) : null}
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className="text-xs uppercase tracking-wide text-pb-faint mr-1">Rows per list on the posts</span>
            <button type="button" className="w-7 h-7 rounded border pb-hairline" onClick={() => setRows(r => Math.max(ROWS_MIN, r - 1))} disabled={rows <= ROWS_MIN} aria-label="Fewer rows">−</button>
            <span className="font-mono w-5 text-center" data-testid="rows">{rows}</span>
            <button type="button" className="w-7 h-7 rounded border pb-hairline" onClick={() => setRows(r => Math.min(ROWS_MAX, r + 1))} disabled={rows >= ROWS_MAX} aria-label="More rows">+</button>
          </div>
          {data?.juniors_hidden ? <p className="text-xs text-pb-faint">Your club hides its juniors, so junior grades are left out here and on the posts.</p> : null}
          <p className="text-xs text-pb-faint">Players hidden from your public site are left off every list. Figures are your own players' only, in games your club played.</p>
        </div>

        {status !== 'ok' && status !== 'loading' ? (
          <div className="mb-3 p-3 rounded border border-red-400 text-sm text-red-600" role="alert">{status} <button type="button" className="underline" onClick={load}>Try again</button></div>
        ) : null}
        {status === 'loading' && !data ? <p className="text-sm text-pb-dim">Reading the season…</p> : null}

        {data ? (
          <>
            <Section id="words" title="Cover, headline and notes" summary={saved} folded={folded.words} onFold={() => fold('words')} slide="cover" onPost={makePost}
              note="Saved for this period. The headline goes on the cover; the notes are for you (a caption, say)." settings={settingsFor('cover')}>
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="text-sm text-pb-dim flex flex-col gap-1">Headline on the cover
                  <input className={INPUT} defaultValue={notes.headline || ''} key={`h-${key}-${notes.headline || ''}`} onBlur={e => save({ headline: e.target.value.trim() || null })} placeholder="Top of the table in three grades" data-testid="headline-input" />
                </label>
                <label className="text-sm text-pb-dim flex flex-col gap-1 sm:col-span-2">Notes
                  <textarea className={INPUT} rows={3} defaultValue={notes.notes || ''} key={`n-${key}-${(notes.notes || '').length}`} onBlur={e => save({ notes: e.target.value.trim() || null })} />
                </label>
              </div>
            </Section>

            <Section id="numbers" title="By the numbers" summary={`${fmt(c.games)} games · ${post.scope}`} folded={folded.numbers} onFold={() => fold('numbers')} slide="numbers" onPost={makePost} settings={settingsFor('numbers')}>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                <Tile label="Games" value={fmt(c.games)} accent />
                <Tile label="Win rate" value={c.win_pct === null || c.win_pct === undefined ? '–' : `${c.win_pct}%`} accent />
                <Tile label="Won / lost" value={`${c.won || 0} / ${c.lost || 0}`} />
                <Tile label="Players used" value={fmt(post.players)} />
                <Tile label="Runs" value={fmt(c.runs)} />
                <Tile label="Wickets" value={fmt(c.wickets)} />
                <Tile label="Sixes" value={fmt(c.sixes)} />
                <Tile label="Fours" value={fmt(c.fours)} />
                <Tile label="Hundreds" value={fmt(c.hundreds)} />
                <Tile label="Fifties" value={fmt(c.fifties)} />
                <Tile label="Five-wicket hauls" value={fmt(c.five_fors)} />
                <Tile label="Catches" value={fmt(c.catches)} />
              </div>
              <p className="text-xs text-pb-faint mt-2">Win rate is wins out of games won or lost; draws, ties and no results are left out of it.</p>
            </Section>

            <Section id="grades" title="Results by grade" summary={`${post.grades.length} grades`} folded={folded.grades} onFold={() => fold('grades')} slide="grades" onPost={makePost} settings={settingsFor('grades')}>
              {post.grades.length ? (
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead><tr className="text-left text-[11px] uppercase tracking-wide text-pb-faint"><th className="py-1 pr-3">Grade</th><th className="py-1 pr-3 text-right">P</th><th className="py-1 pr-3 text-right">W</th><th className="py-1 pr-3 text-right">L</th><th className="py-1 pr-3 text-right">D/T/NR</th><th className="py-1 pr-3">Win rate</th><th className="py-1">Form</th></tr></thead>
                    <tbody>
                      {post.grades.map(g => (
                        <tr key={g.key} className="border-t pb-hairline">
                          <td className="py-1.5 pr-3 min-w-[8rem]">{g.name}{g.junior ? <span className="ml-1 text-[10px] text-pb-faint">junior</span> : null}</td>
                          <td className="py-1.5 pr-3 text-right tabular-nums">{g.played}</td>
                          <td className="py-1.5 pr-3 text-right tabular-nums">{g.won}</td>
                          <td className="py-1.5 pr-3 text-right tabular-nums">{g.lost}</td>
                          <td className="py-1.5 pr-3 text-right tabular-nums">{g.drawn + g.tied + g.no_result}</td>
                          <td className="py-1.5 pr-3 min-w-[7rem]"><div className="flex items-center gap-2"><Bar pct={(g.win_pct || 0) / 100} /><span className="tabular-nums text-xs">{g.win_pct === null || g.win_pct === undefined ? '–' : `${g.win_pct}%`}</span></div></td>
                          <td className="py-1.5"><Form form={g.form} /></td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  {post.grades.some(g => g.undecided) ? <p className="text-xs text-pb-faint mt-2">Some games have no winner on the card yet; they count as played only.</p> : null}
                </div>
              ) : <p className="text-sm text-pb-dim">No games in this period yet.</p>}
            </Section>

            <Section id="batting" title="Run makers" summary={data.batting[0] ? `${data.batting[0].name} ${fmt(data.batting[0].runs)}` : ''} folded={folded.batting} onFold={() => fold('batting')} slide="batting" onPost={makePost} settings={settingsFor('batting')}>
              <RowList list="batting" rows={data.batting.slice(0, 20)} hidden={hidden('batting')} onToggle={toggleRow} inPost={inPost('batting')}
                columns={[{ label: 'Player', get: r => r.name, wide: true }, { label: 'Inns', get: r => r.innings, num: true }, { label: 'Runs', get: r => fmt(r.runs), num: true },
                  { label: 'Avg', get: r => r.average ?? '–', num: true }, { label: 'SR', get: r => r.strike_rate ?? '–', num: true }, { label: 'HS', get: r => `${r.hs}${r.hs_not_out ? '*' : ''}`, num: true }]} />
            </Section>

            <Section id="bowling" title="Wicket takers" summary={data.bowling[0] ? `${data.bowling[0].name} ${data.bowling[0].wickets}` : ''} folded={folded.bowling} onFold={() => fold('bowling')} slide="bowling" onPost={makePost} settings={settingsFor('bowling')}>
              <RowList list="bowling" rows={data.bowling.slice(0, 20)} hidden={hidden('bowling')} onToggle={toggleRow} inPost={inPost('bowling')}
                columns={[{ label: 'Player', get: r => r.name, wide: true }, { label: 'Overs', get: r => r.overs, num: true }, { label: 'Wkts', get: r => r.wickets, num: true },
                  { label: 'Avg', get: r => r.average ?? '–', num: true }, { label: 'Econ', get: r => r.economy ?? '–', num: true }, { label: 'Best', get: r => r.best ?? '–', num: true }]} />
            </Section>

            <Section id="fielding" title="Safe hands" summary={data.fielding[0] ? `${data.fielding[0].name} ${data.fielding[0].dismissals}` : ''} folded={folded.fielding} onFold={() => fold('fielding')} slide="fielding" onPost={makePost} settings={settingsFor('fielding')}>
              <RowList list="fielding" rows={data.fielding.slice(0, 20)} hidden={hidden('fielding')} onToggle={toggleRow} inPost={inPost('fielding')}
                columns={[{ label: 'Player', get: r => r.name, wide: true }, { label: 'Ct', get: r => r.catches, num: true }, { label: 'St', get: r => r.stumpings, num: true },
                  { label: 'RO', get: r => r.run_outs, num: true }, { label: 'Total', get: r => r.dismissals, num: true }]} />
            </Section>

            <Section id="knocks" title="Best knocks" summary={data.top_scores[0] ? `${data.top_scores[0].name} ${data.top_scores[0].runs}${data.top_scores[0].not_out ? '*' : ''}` : ''} folded={folded.knocks} onFold={() => fold('knocks')} slide="knocks" onPost={makePost} settings={settingsFor('knocks')}>
              <RowList list="knocks" rows={data.top_scores} hidden={hidden('knocks')} onToggle={toggleRow} inPost={inPost('knocks')}
                columns={[{ label: 'Player', get: r => r.name, wide: true }, { label: 'Score', get: r => `${r.runs}${r.not_out ? '*' : ''}`, num: true }, { label: 'Balls', get: r => r.balls ?? '–', num: true },
                  { label: 'Against', get: r => r.opp || '–' }, { label: 'Grade', get: r => r.grade || '–' }, { label: 'Date', get: r => dayText(r.date) }]} />
            </Section>

            <Section id="spells" title="Best spells" summary={data.best_bowling[0] ? `${data.best_bowling[0].name} ${data.best_bowling[0].wickets}/${data.best_bowling[0].runs}` : ''} folded={folded.spells} onFold={() => fold('spells')} slide="spells" onPost={makePost} settings={settingsFor('spells')}>
              <RowList list="spells" rows={data.best_bowling} hidden={hidden('spells')} onToggle={toggleRow} inPost={inPost('spells')}
                columns={[{ label: 'Player', get: r => r.name, wide: true }, { label: 'Figures', get: r => `${r.wickets}/${r.runs}`, num: true }, { label: 'Overs', get: r => r.overs ?? '–', num: true },
                  { label: 'Against', get: r => r.opp || '–' }, { label: 'Grade', get: r => r.grade || '–' }, { label: 'Date', get: r => dayText(r.date) }]} />
            </Section>

            <Section id="pulse" title="Season pulse" summary={`${post.months.length} months`} folded={folded.pulse} onFold={() => fold('pulse')} slide="pulse" onPost={makePost} settings={settingsFor('pulse')}
              note="Runs and wickets by month. The columns design shows the last eight months of the period, the line up to twelve.">
              {post.months.length ? (
                <div className="flex items-end gap-3 h-40" data-testid="pulse-chart">
                  {post.months.map(m => {
                    const max = Math.max(1, ...post.months.map(x => x.runs))
                    return (
                      <div key={m.month} className="flex-1 min-w-0 flex flex-col items-center justify-end h-full gap-1">
                        <span className="text-xs tabular-nums text-pb-text">{fmt(m.runs)}</span>
                        <div className="w-full rounded-t" style={{ height: `${Math.max(3, Math.round(70 * m.runs / max))}%`, background: 'var(--pb-accent)' }} />
                        <span className="text-[11px] text-pb-dim">{monthLabel(m.month)} · {m.wickets} wkts</span>
                      </div>
                    )
                  })}
                </div>
              ) : <p className="text-sm text-pb-dim">No games in this period yet.</p>}
            </Section>

            <Section id="star" title="Standout player" summary={post.star ? `${post.star.name}${post.star.picked ? ' (your pick)' : ' (suggested)'}` : ''} folded={folded.star} onFold={() => fold('star')} slide="star" onPost={makePost} settings={settingsFor('star')}
              note={`Suggested from: ${IMPACT_RULE}. Pick whoever you like; your pick is saved for this period.`}>
              {ranking.length ? (
                <div className="flex flex-col gap-2">
                  <select className={INPUT + ' sm:max-w-sm'} value={notes.star || ''} onChange={e => save({ star: e.target.value || null })} data-testid="star-select">
                    <option value="">Suggested: {ranking[0].name}</option>
                    {ranking.slice(0, 30).map(p => <option key={p.player_id} value={p.player_id}>{p.name} ({fmt(p.runs)} runs, {p.wickets} wkts, {p.dismissals} dis)</option>)}
                  </select>
                  {post.star ? (
                    <p className="text-sm text-pb-dim">{post.star.name}: {fmt(post.star.runs)} runs ({Math.round(post.star.runShare * 100)}% of the club's), {post.star.wickets} wickets ({Math.round(post.star.wicketShare * 100)}% of the club's), {post.star.dismissals} dismissals.</p>
                  ) : null}
                </div>
              ) : <p className="text-sm text-pb-dim">No player figures in this period yet.</p>}
            </Section>

            <Section id="milestones" title="Milestones" summary={`${(data.milestones || []).length} reached`} folded={folded.milestones} onFold={() => fold('milestones')} slide="milestones" onPost={makePost} settings={settingsFor('milestones')}
              note="Career milestones your players reached in the period, as on Admin › Milestones. They are career marks, so the grade filter does not narrow them.">
              <RowList list="milestones" rows={data.milestones || []} hidden={hidden('milestones')} onToggle={toggleRow} inPost={inPost('milestones')}
                columns={[{ label: 'Player', get: r => r.name, wide: true }, { label: 'Milestone', get: r => { const t = milestoneText(r); return `${t.value} ${t.unit}` } }, { label: 'Date', get: r => dayText(r.date) }]} />
            </Section>

            <div className="flex flex-wrap gap-2 mt-4 mb-8">
              {SLIDES.map(s => (
                <button key={s.key} type="button" className="btn-ghost border pb-hairline !px-3 !py-1.5 !text-xs" onClick={() => makePost(s.key)}>{s.name}</button>
              ))}
            </div>
          </>
        ) : null}
      </div>
    </BetterSocialsLayout>
  )
}
