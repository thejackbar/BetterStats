// BetterPosts Data step for the Mid Season Review carousel (social/season-review-templates.jsx).
// The period and grades are the review's (the same reading as the review page,
// pages/admin/AdminSeasonReview.jsx); the rows per slide and which slides go in the
// carousel are the post's. Module level: a component declared in render remounts.
import { Link } from 'react-router-dom'
import { SLIDES, ROWS_MIN, ROWS_MAX, ROW_SLIDES, LOOKS, GRADE_SORTS, periodChoices, slideHasData, slideByKey } from '../../../social/seasonReviewPost'

const INPUT = 'bg-pb-surface2 border pb-hairline rounded px-2 py-1.5 text-sm text-pb-text'
const CHIP = (on) => `px-2.5 py-1 rounded-full border text-xs ${on ? 'border-pb-accent text-pb-accent bg-pb-surface2' : 'pb-hairline text-pb-dim'}`

// One slide's own settings: its look, its heading, its rows (a list) or its order
// (grades). Saved with the period's notes, so the review page shows the same.
// Shared by the editor's Data step and the review page.
export function SlideSettings({ slideKey, cfg, rowsDefault, onSlide, testid = 'slide-settings' }) {
  if (!cfg) return null
  const looks = LOOKS[slideKey] || []
  const name = slideByKey(slideKey)?.name || slideKey
  return (
    <div className="flex flex-col gap-2.5" data-testid={testid}>
      {looks.length > 1 ? (
        <div className="flex flex-wrap items-center gap-1" role="group" aria-label={`${name} design`}>
          <span className="font-mono text-[10px] tracking-wide2 uppercase text-pb-faint mr-1">Design</span>
          {looks.map(([k, label]) => (
            <button key={k} type="button" aria-pressed={cfg.look === k} onClick={() => onSlide(slideKey, { look: k === looks[0][0] ? null : k })} className={CHIP(cfg.look === k)}>{label}</button>
          ))}
        </div>
      ) : null}
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono text-[10px] tracking-wide2 uppercase text-pb-faint">Heading</span>
        <input className={`${INPUT} w-36`} aria-label={`${name} heading, first part`} value={cfg.t1} placeholder={cfg.d1}
          onChange={e => onSlide(slideKey, { t1: e.target.value })} data-testid={`${testid}-t1`} />
        <input className={`${INPUT} w-36`} aria-label={`${name} heading, second part`} value={cfg.t2} placeholder={cfg.d2}
          onChange={e => onSlide(slideKey, { t2: e.target.value })} data-testid={`${testid}-t2`} />
        {cfg.t1 !== cfg.d1 || cfg.t2 !== cfg.d2 ? (
          <button type="button" className="text-xs underline text-pb-dim" onClick={() => onSlide(slideKey, { t1: null, t2: null })}>Back to {`"${[cfg.d1, cfg.d2].filter(Boolean).join(' ')}"`}</button>
        ) : null}
      </div>
      {ROW_SLIDES.includes(slideKey) ? (
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-mono text-[10px] tracking-wide2 uppercase text-pb-faint">Rows on this slide</span>
          <button type="button" aria-label={`Fewer rows on ${name}`} onClick={() => onSlide(slideKey, { rows: Math.max(ROWS_MIN, cfg.rows - 1) })} disabled={cfg.rows <= ROWS_MIN} className="w-7 h-7 rounded border pb-hairline text-pb-text disabled:opacity-40">−</button>
          <span className="font-mono text-sm text-pb-text w-5 text-center" data-testid={`${testid}-rows`}>{cfg.rows}</span>
          <button type="button" aria-label={`More rows on ${name}`} onClick={() => onSlide(slideKey, { rows: Math.min(ROWS_MAX, cfg.rows + 1) })} disabled={cfg.rows >= ROWS_MAX} className="w-7 h-7 rounded border pb-hairline text-pb-text disabled:opacity-40">+</button>
          {cfg.ownRows ? (
            <button type="button" className="text-xs underline text-pb-dim" onClick={() => onSlide(slideKey, { rows: null })}>Same as the other lists ({rowsDefault})</button>
          ) : <span className="text-xs text-pb-faint">Same as the other lists</span>}
        </div>
      ) : null}
      {slideKey === 'grades' ? (
        <div className="flex flex-wrap items-center gap-1" role="group" aria-label="Grade order">
          <span className="font-mono text-[10px] tracking-wide2 uppercase text-pb-faint mr-1">Order</span>
          {GRADE_SORTS.map(([k, label]) => (
            <button key={k} type="button" aria-pressed={cfg.sort === k} onClick={() => onSlide(slideKey, { sort: k === 'grade' ? null : k })} className={CHIP(cfg.sort === k)}>{label}</button>
          ))}
        </div>
      ) : null}
    </div>
  )
}
SlideSettings.displayName = 'SeasonSlideSettings'

export default function SeasonReviewControls({ sr, post, slideKey, onSlide, saveError, onPeriod, onGrades, onRows, onDeck, onCarousel, onReload }) {
  const choices = periodChoices()
  const which = choices.find(c => c.key !== 'custom' && c.start === sr.start && !sr.end)?.key || 'custom'
  const grades = sr.data?.grades || []
  const deck = sr.deck || []
  const toggleSlide = (key) => onDeck(deck.includes(key) ? deck.filter(k => k !== key) : SLIDES.map(s => s.key).filter(k => k === key || deck.includes(k)))
  const move = (key, d) => {
    const i = deck.indexOf(key)
    const j = i + d
    if (i < 0 || j < 0 || j >= deck.length) return
    const next = deck.slice()
    ;[next[i], next[j]] = [next[j], next[i]]
    onDeck(next)
  }
  return (
    <div className="flex flex-col gap-4" data-testid="season-controls">
      <div>
        <div className="font-mono text-[10px] tracking-wide2 uppercase text-pb-faint mb-1.5">Period</div>
        <div className="flex flex-wrap gap-1" role="group" aria-label="Review period">
          {choices.map(c => (
            <button key={c.key} type="button" aria-pressed={which === c.key}
              onClick={() => (c.key === 'custom' ? onPeriod({ start: sr.start, end: sr.end, custom: true }) : onPeriod({ start: c.start, end: '' }))}
              className={`px-2.5 py-1 rounded-full border text-xs ${which === c.key ? 'border-pb-accent text-pb-accent bg-pb-surface2' : 'pb-hairline text-pb-dim'}`}>{c.label}</button>
          ))}
        </div>
        {which === 'custom' || sr.custom ? (
          <div className="flex flex-wrap items-center gap-2 mt-2 text-xs text-pb-dim">
            <label className="flex items-center gap-1.5">From <input type="date" className={INPUT} value={sr.start} onChange={e => e.target.value && onPeriod({ start: e.target.value, end: sr.end, custom: true })} /></label>
            <label className="flex items-center gap-1.5">To <input type="date" className={INPUT} value={sr.end} onChange={e => onPeriod({ start: sr.start, end: e.target.value, custom: true })} /></label>
            <span className="text-pb-faint">{sr.end ? '' : 'Leave To empty for up to today.'}</span>
          </div>
        ) : null}
      </div>

      {grades.length > 1 ? (
        <div>
          <div className="font-mono text-[10px] tracking-wide2 uppercase text-pb-faint mb-1.5">Grades <span className="normal-case tracking-normal">(none ticked is every grade)</span></div>
          <div className="flex flex-wrap gap-1" role="group" aria-label="Grades">
            {grades.map(g => {
              const on = sr.grades.includes(g.key)
              return (
                <button key={g.key} type="button" aria-pressed={on} onClick={() => onGrades(on ? sr.grades.filter(k => k !== g.key) : [...sr.grades, g.key])}
                  className={`px-2.5 py-1 rounded-full border text-xs ${on ? 'border-pb-accent text-pb-accent bg-pb-surface2' : 'pb-hairline text-pb-dim'}`}>
                  {g.name}<span className="ml-1 font-mono text-[10px] opacity-70">{g.played}</span>
                </button>
              )
            })}
          </div>
        </div>
      ) : null}

      <div className="flex items-center gap-3">
        <div className="font-mono text-[10px] tracking-wide2 uppercase text-pb-faint">Rows per list</div>
        <button type="button" aria-label="Fewer rows" onClick={() => onRows(sr.rows - 1)} disabled={sr.rows <= ROWS_MIN} className="w-7 h-7 rounded border pb-hairline text-pb-text disabled:opacity-40">−</button>
        <span className="font-mono text-sm text-pb-text w-5 text-center" data-testid="season-rows">{sr.rows}</span>
        <button type="button" aria-label="More rows" onClick={() => onRows(sr.rows + 1)} disabled={sr.rows >= ROWS_MAX} className="w-7 h-7 rounded border pb-hairline text-pb-text disabled:opacity-40">+</button>
        <span className="text-xs text-pb-faint">Every list slide fits its rows. A slide can have its own count below.</span>
      </div>

      {post && post.slides && slideKey ? (
        <div className="rounded border pb-hairline p-3">
          <div className="font-mono text-[10px] tracking-wide2 uppercase text-pb-faint mb-2">This slide: <span className="text-pb-text normal-case tracking-normal text-xs">{slideByKey(slideKey)?.name}</span></div>
          <SlideSettings slideKey={slideKey} cfg={post.slides[slideKey]} rowsDefault={sr.rows} onSlide={onSlide} />
          {saveError ? <p className="text-xs text-red-400 mt-2">{saveError}</p> : <p className="text-xs text-pb-faint mt-2">Saved for this period, so the review page and other admins see it too.</p>}
        </div>
      ) : null}

      <div>
        <div className="flex items-center justify-between gap-2 mb-1.5">
          <div className="font-mono text-[10px] tracking-wide2 uppercase text-pb-faint">Slides in the carousel</div>
          <label className="flex items-center gap-1.5 text-xs text-pb-dim">
            <input type="checkbox" checked={sr.carousel} onChange={e => onCarousel(e.target.checked)} /> Carousel
          </label>
        </div>
        {!sr.carousel ? <p className="text-xs text-pb-faint mb-2">Carousel off: the post is just the slide picked under Design.</p> : null}
        <ul className="flex flex-col gap-1">
          {SLIDES.map(s => {
            const on = deck.includes(s.key)
            const has = slideHasData(post, s.key)
            const pos = deck.indexOf(s.key)
            return (
              <li key={s.key} className="flex items-center gap-2 text-sm min-w-0">
                <input type="checkbox" checked={on} onChange={() => toggleSlide(s.key)} aria-label={`Include ${s.name}`} disabled={!sr.carousel} />
                <span className={`flex-1 min-w-0 truncate ${on ? 'text-pb-text' : 'text-pb-faint'}`}>{on ? `${pos + 1}. ` : ''}{s.name}</span>
                {!has ? <span className="text-[10px] font-mono uppercase text-pb-faint">nothing yet</span> : null}
                {on ? (
                  <span className="flex gap-1">
                    <button type="button" aria-label={`Move ${s.name} up`} onClick={() => move(s.key, -1)} className="w-6 h-6 rounded border pb-hairline text-xs">↑</button>
                    <button type="button" aria-label={`Move ${s.name} down`} onClick={() => move(s.key, 1)} className="w-6 h-6 rounded border pb-hairline text-xs">↓</button>
                  </span>
                ) : null}
              </li>
            )
          })}
        </ul>
      </div>

      <div className="text-xs text-pb-dim flex flex-wrap items-center gap-3">
        {sr.status === 'loading' ? <span>Reading the season…</span> : null}
        {sr.status && sr.status !== 'loading' && sr.status !== 'ok' ? <span className="text-red-400">{sr.status} <button type="button" className="underline" onClick={onReload}>Try again</button></span> : null}
        <Link to="/admin/season-review" className="underline">Open the Mid Season Review page</Link>
        <span className="text-pb-faint">The headline, notes, hidden rows and featured player are set there.</span>
      </div>
    </div>
  )
}
SeasonReviewControls.displayName = 'SeasonReviewControls'
