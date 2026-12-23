import { useEffect, useState } from 'react'
import { api } from '../lib/api'
import { categoriesParam } from '../lib/gradeCategories'

/**
 * Which grade categories a stats page is counting, and which it can offer.
 *
 * Seeded from the club's own default (`GET /organisations/{id}/grade-categories`)
 * rather than a hardcoded list, so a junior club that has set its default to
 * count juniors opens that way instead of flicking to it after first paint.
 * Selection is per visitor and per page — it is a way of reading the numbers,
 * not a setting, so it deliberately does not persist.
 *
 * `param` is what goes on the wire: null while the default is still loading, so
 * a page's first fetch does not race ahead with a guess and then correct itself.
 */
export function useGradeCategories(orgId) {
  const [available, setAvailable] = useState([])
  const [availableFormats, setAvailableFormats] = useState([])
  const [availableCompetitions, setAvailableCompetitions] = useState([])
  const [categories, setCategories] = useState(null)
  const [competition, setCompetition] = useState(null)

  useEffect(() => {
    if (!orgId) return
    let cancelled = false
    api.orgGradeCategories(orgId)
      .then(({ available: av, default: def, available_formats: fmts,
              available_competitions: comps }) => {
        if (cancelled) return
        setAvailable(av || [])
        setAvailableFormats(fmts || [])
        setAvailableCompetitions(comps || [])
        setCategories(def || [])
      })
      .catch(() => {
        if (cancelled) return
        // No categories offered means no toggles drawn, which is the same
        // outcome as a club with only senior grades — a safe place to fail to.
        setAvailable([])
        setAvailableFormats([])
        setAvailableCompetitions([])
        setCategories([])
      })
    return () => { cancelled = true }
  }, [orgId])

  return {
    available,
    availableFormats,
    availableCompetitions,
    categories,
    setCategories,
    competition,
    setCompetition,
    competitionsParam: competition || null,
    param: categories == null ? null : categoriesParam(categories),
    ready: categories != null,
  }
}

/**
 * The club dashboard's two pick-one grade filters.
 *
 * Deliberately NOT seeded from the club default the way `useGradeCategories`
 * is. "All" here means the club's own default — whatever it counts normally —
 * so the dashboard's opening numbers are the ones it has always shown, and
 * picking a grade type is a narrowing from there. Passing the default back as
 * an explicit selection would instead pin the page to a list that the club
 * could later change without the page noticing.
 */
export function useGradeFilters(orgId, { competitionFilter = false } = {}) {
  const [available, setAvailable] = useState([])
  const [availableFormats, setAvailableFormats] = useState([])
  const [availableCompetitions, setAvailableCompetitions] = useState([])
  // Whether THIS club has switched the Competition filter row on. Off by
  // default; a page still only draws the row where it also asks for it
  // (`competitionFilter`) and there is more than one competition to choose from.
  const [showCompetitionFilters, setShowCompetitionFilters] = useState(false)
  const [defaultCategories, setDefaultCategories] = useState(null)
  // What the club leaves out of its senior tally, for the note under the filters.
  const [notSenior, setNotSenior] = useState(null)
  const [gradeType, setGradeType] = useState(null)
  const [matchFormat, setMatchFormat] = useState(null)
  const [competition, setCompetition] = useState(null)
  // True once the club's options have come back (or failed). The Competition "All" selection
  // sends every competition id, which is only known then, so a page that fetches before this
  // asks twice on load and can show the first, differently-scoped answer last.
  const [ready, setReady] = useState(false)

  useEffect(() => {
    if (!orgId) return
    let cancelled = false
    setReady(false)
    api.orgGradeCategories(orgId)
      .then(({ available: av, default: def, available_formats: fmts,
              available_competitions: comps,
              show_competition_filters: showComps, not_senior: left }) => {
        if (cancelled) return
        setAvailable(av || [])
        setAvailableFormats(fmts || [])
        setAvailableCompetitions(comps || [])
        setShowCompetitionFilters(!!showComps)
        setDefaultCategories(def || [])
        setNotSenior(left || null)
        setReady(true)
      })
      .catch(() => {
        if (cancelled) return
        setAvailable([])
        setAvailableFormats([])
        setAvailableCompetitions([])
        setShowCompetitionFilters(false)
        setDefaultCategories(null)
        setNotSenior(null)
        setReady(true)
      })
    return () => { cancelled = true }
  }, [orgId])

  // The Competition filter is live only where the page asks for it, the club
  // has switched it on, and there is more than one competition to pick between
  // (matching SeasonSelector's own row-render rule, so the two never disagree).
  const competitionFilterOn =
    competitionFilter && showCompetitionFilters && availableCompetitions.length > 1

  return {
    available,
    availableFormats,
    availableCompetitions,
    // Whether the Competition pill row should be drawn — passed straight to
    // SeasonSelector's `showCompetitionFilter` prop.
    showCompetitionFilter: competitionFilterOn,
    ready,
    defaultCategories,
    notSenior,
    gradeType,
    setGradeType,
    matchFormat,
    setMatchFormat,
    competition,
    setCompetition,
    // These go on the wire as the same comma-separated params every stats
    // endpoint already takes; null means "no filter", which for categories is
    // the club's own default and for formats every format.
    categoriesParam: gradeType || null,
    formatsParam: matchFormat || null,
    // For competitions, "All" is NOT the absence of a competition dimension —
    // it is the sum of every competition the filter lists, so the null (All)
    // selection sends the whole set of competition ids rather than nothing.
    // Sending nothing would fall back to Cricket Australia's own lifetime
    // totals, which include ungrouped grades and so do not equal the sum of
    // the per-competition figures shown beside them. Where the filter is not
    // shown, a null selection stays null — that lifetime reading is correct.
    competitionsParam: competition
      ? competition
      : (competitionFilterOn
          ? availableCompetitions.map(c => String(c.id)).join(',')
          : null),
  }
}
