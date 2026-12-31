// BASE_URL is Vite's build base ('/' for cricket; '/afl/' for a silo built to
// live under a path prefix — see docs/afl-betterstats-plan.md's domain
// topology). '/' + 'api' keeps cricket byte-identical at '/api'.
import { registerSeasons } from './cricketFormat'

const BASE = import.meta.env.VITE_API_URL || (import.meta.env.BASE_URL + 'api')

// ?a=1&b=2 from an object, leaving out anything empty.
const auditQuery = (p) => {
  const q = Object.entries(p || {}).filter(([, v]) => v !== undefined && v !== null && v !== '').map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join('&')
  return q ? `?${q}` : ''
}

// Shown while the backend is briefly unavailable (e.g. during a deploy, when
// nginx can't reach the backend and would otherwise surface a raw
// "Bad Gateway"/"Service Unavailable"). Keep this friendly and reassuring.
// A few endpoints hand back an absolute "/api/..." URL for the browser to load
// (a media-library image, say). That is right for cricket, served at the root,
// and wrong for a silo built under a prefix: the football app lives at /afl/,
// where "/api" is the cricket backend. This re-roots such a URL on the build's
// own API base, and leaves anything else (an https URL, a data: URL, an already
// prefixed path) exactly as it was. On cricket BASE is "/api", so it is a no-op.
export function rebaseApiUrl(url) {
  if (typeof url !== 'string' || !url.startsWith('/api/') || BASE === '/api') return url
  return `${BASE}${url.slice(4)}`
}
const rebaseAsset = a => (a && typeof a === 'object' ? { ...a, url: rebaseApiUrl(a.url) } : a)

// Tell the season labels which seasons a club has (see cricketFormat.formatSeason)
// as the list passes through, and hand it on unchanged. A row from the season
// table names its season `season_name`, a season list says `name`.
function noteSeasons(list) {
  try {
    registerSeasons(Array.isArray(list) ? list.map(s => (s && typeof s === 'object' ? { name: s.name ?? s.season_name, year: s.year } : s)) : list)
  } catch { /* labels are cosmetic; never fail a request over them */ }
  return list
}

const BACKEND_DOWN_MESSAGE = 'System refreshing. Please wait a moment…'

// A gateway/unavailable status means the backend is down, not a real app error.
// Its statusText ("Bad Gateway" etc.) should never reach the user.
function statusMessage(res) {
  if (res.status === 502 || res.status === 503 || res.status === 504) {
    return BACKEND_DOWN_MESSAGE
  }
  return res.statusText
}

// BetterIQ's Grade Type / Match Type filter. Held here and appended to every
// /iq/ request rather than threaded through the ~37 iq* methods below, each of
// which hand-builds its own query string — adding two params to all of them by
// hand is how one quietly ships without them and the filter reads as working
// while doing nothing on that screen. Mirrors the backend, where the same
// filter is applied once at the router rather than on each endpoint.
let _iqScope = null

export function setIqScope(scope) {
  _iqScope = scope && (scope.categories || scope.formats) ? { ...scope } : null
}

function iqScopeQuery(path) {
  if (!_iqScope || !path.startsWith('/iq/')) return path
  const parts = []
  if (_iqScope.categories) parts.push(`categories=${encodeURIComponent(_iqScope.categories)}`)
  if (_iqScope.formats) parts.push(`formats=${encodeURIComponent(_iqScope.formats)}`)
  if (!parts.length) return path
  return path + (path.includes('?') ? '&' : '?') + parts.join('&')
}

// True while a screen that builds PUBLISHED output (BetterSocials posts) is open.
// Every request it makes then carries `X-Publishing: 1`, and the server removes
// anyone who asked to be taken off the public site from what it answers, even
// to a signed-in admin: the club is not the audience of a post. See
// backend/app/services/privacy_scrub.py.
let publishingContext = false
export function setPublishingContext(on) { publishingContext = !!on }

async function request(path, options = {}) {
  const headers = {
    'Content-Type': 'application/json',
    ...(publishingContext ? { 'X-Publishing': '1' } : {}),
    ...options.headers,
  }
  const res = await fetch(`${BASE}${iqScopeQuery(path)}`, { ...options, headers, credentials: 'include' })
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: statusMessage(res) }))
    let detail
    if (Array.isArray(err.detail)) {
      detail = err.detail.map(e => e.msg || JSON.stringify(e)).join(', ')
    } else if (typeof err.detail === 'string') {
      detail = err.detail
    } else if (err.detail && typeof err.detail === 'object') {
      // Structured errors: a validation list (e.g. squad build) or the
      // require_module 402 upsell payload.
      detail = Array.isArray(err.detail.errors)
        ? err.detail.errors.join(' ')
        : err.detail.message || err.detail.detail || `HTTP ${res.status}`
    } else {
      detail = `HTTP ${res.status}`
    }
    const error = new Error(detail)
    error.status = res.status
    if (err.detail && typeof err.detail === 'object' && !Array.isArray(err.detail)) {
      error.detail = err.detail
    }
    throw error
  }
  // 204 No Content (DELETE endpoints) and any empty 2xx body have nothing to
  // parse, so return null instead of letting res.json() throw "Unexpected end
  // of JSON input".
  if (res.status === 204) return null
  const text = await res.text()
  return text ? JSON.parse(text) : null
}

// Build a query string for the marketing directory filters. Skips empty / null /
// false, and appends array values as repeated params (e.g. ?associations=A&associations=B)
// so FastAPI List[str] params parse correctly.
function mktQS(params) {
  const qs = new URLSearchParams()
  for (const [k, v] of Object.entries(params || {})) {
    if (v === '' || v == null || v === false) continue
    if (Array.isArray(v)) v.forEach(i => { if (i != null && i !== '') qs.append(k, i) })
    else qs.append(k, v)
  }
  return qs.toString()
}

// POST a single file as multipart/form-data and return the parsed JSON.
// Used by the image-upload endpoints (logos, hero, news covers, gallery, etc.).
async function uploadFile(path, file, field = 'file') {
  const form = new FormData()
  form.append(field, file)
  return postForm(path, form)
}

// POST a FormData (a file or several, with fields) and read the JSON answer.
async function postForm(path, form) {
  const res = await fetch(`${BASE}${path}`, { method: 'POST', body: form, credentials: 'include' })
  if (!res.ok) {
    const e = await res.json().catch(() => ({}))
    throw new Error(typeof e.detail === 'string' ? e.detail : `HTTP ${res.status}`)
  }
  return res.json()
}

// Encode a StatLab context dict into URLSearchParams. Arrays are repeated
// (?key=a&key=b) so the backend's `qp.getlist(k)` reads them as a list.
// Scalars (string / number / true) become a single value; null / undefined /
// '' / false are dropped.
function _appendContext(params, context) {
  Object.entries(context || {}).forEach(([k, v]) => {
    if (v === undefined || v === null || v === '' || v === false) return
    if (Array.isArray(v)) {
      v.forEach(item => {
        if (item === undefined || item === null || item === '') return
        params.append(k, String(item))
      })
      return
    }
    params.set(k, v === true ? 'true' : String(v))
  })
}

// Grade-type / match-type / competition / grade scope as a query string. Takes
// {categories, formats, competitions, grades}, or a bare string meaning categories
// alone (what the pre-format callers passed). Returns '' when nothing is
// selected, so the URL is byte-identical to what it was before any of the
// three filters existed.
function scopeQuery(scope) {
  if (!scope) return ''
  const { categories, formats, competitions, grades } =
    typeof scope === 'string' ? { categories: scope } : scope
  const params = new URLSearchParams()
  if (categories) params.set('categories', categories)
  if (formats) params.set('formats', formats)
  if (competitions) params.set('competitions', competitions)
  // Grade NAMES, repeated rather than comma-joined: a grade can be called
  // "Division 1, North". One name or a list; null and [] send nothing.
  for (const g of [].concat(grades || [])) if (g) params.append('grades', g)
  const qs = params.toString()
  return qs ? `?${qs}` : ''
}

// Multipart write for the instructional video library: text fields plus an
// optional video and/or poster file, over POST (create) or PATCH (update).
// A field whose value is null/undefined is OMITTED rather than sent empty, so
// an edit that only changes the title cannot blank the description.
async function videoUpload(path, method, fields = {}, video = null, poster = null) {
  const form = new FormData()
  for (const [k, v] of Object.entries(fields)) {
    if (v === null || v === undefined) continue
    form.append(k, v)
  }
  if (video) form.append('video', video)
  if (poster) form.append('poster', poster)
  const res = await fetch(`${BASE}${path}`, { method, body: form, credentials: 'include' })
  if (!res.ok) {
    const e = await res.json().catch(() => ({}))
    throw new Error(typeof e.detail === 'string' ? e.detail : `HTTP ${res.status}`)
  }
  return res.json()
}

// The viewer's IANA timezone as a query string ("?tz=Australia/Perth"). The app
// holds no per-club timezone, and fixtures carry a local start time, so the
// availability reads send the browser's own to know which games have started.
// Empty when the browser will not say, which leaves the server on date only.
function browserTz() {
  try { return Intl.DateTimeFormat().resolvedOptions().timeZone || undefined } catch { return undefined }
}
function tzQuery() {
  const tz = browserTz()
  return tz ? `?tz=${encodeURIComponent(tz)}` : ''
}

// The campaign log's filters as a query string. Only the filters that are set are sent.
function commsSeqLogQuery(f, page) {
  const qs = new URLSearchParams()
  for (const k of ['date_from', 'date_to', 'club', 'contact', 'template', 'segment', 'step', 'result']) {
    if (f[k]) qs.set(k, f[k])
  }
  if (page) { qs.set('limit', String(page.limit)); qs.set('offset', String(page.offset)) }
  return qs.toString()
}

export const api = {
  // Set BetterIQ's Grade Type / Match Type filter. Lives on `api` (not just as
  // a bare export) because every caller already holds this object, and the
  // filter is an api-layer concern: it decides what goes on the wire, not what
  // any one screen renders.
  setIqScope,
  // Clubs (slug-based)
  getClubBySlug: (slug) => request(`/clubs/${slug}`),
  unlockClub: (slug, pin) => request(`/clubs/${slug}/unlock`, {
    method: 'POST', body: JSON.stringify({ pin }),
  }),
  requestClubUnpause: (slug, email, message) => request(`/clubs/${slug}/request-unpause`, {
    method: 'POST', body: JSON.stringify({ email, message }),
  }),
  superListUnpauseRequests: (status) => request(`/club-admin/super/unpause-requests${status ? `?status=${status}` : ''}`),
  superActionUnpauseRequest: (id, status) => request(`/club-admin/super/unpause-requests/${id}`, {
    method: 'PATCH', body: JSON.stringify({ status }),
  }),

  // Organisations (UUID-based, used internally once slug is resolved)
  searchOrgs: (q) => request(`/organisations/search?q=${encodeURIComponent(q)}`),
  getSocialScorecard: (matchId) => request(`/admin/social/scorecard/${matchId}`),
  socialMatchLookup: (q) => request(`/admin/social/match-lookup?q=${encodeURIComponent(q)}`),
  getSocialFixtures: (q) => request(`/admin/social/fixtures${q ? `?q=${encodeURIComponent(q)}` : ''}`),
  // Past results against several opponents at once (a roundup's rows): items [{ opponent, grade }].
  getSocialHeadToHeadBatch: (items = []) => {
    const qs = new URLSearchParams()
    items.forEach((it) => { qs.append('o', it.opponent || ''); qs.append('g', it.grade || '') })
    return request(`/admin/social/head-to-head/batch?${qs}`)
  },
  // Each roundup row's team form (last five in its grade, anyone): items [{ grade, on, opponent, outcome }].
  getSocialRecentFormBatch: (items = []) => {
    const qs = new URLSearchParams()
    items.forEach((it) => { qs.append('g', it.grade || ''); qs.append('on', it.on || ''); qs.append('o', it.opponent || ''); qs.append('r', it.outcome || '') })
    return request(`/admin/social/recent-form/batch?${qs}`)
  },
  // Our past results against one opponent (matched by club name), optionally one grade.
  getSocialHeadToHead: (opponent, grade = '') => request(`/admin/social/head-to-head?opponent=${encodeURIComponent(opponent || '')}${grade ? `&grade=${encodeURIComponent(grade)}` : ''}`),
  getSocialResults: (q, { live = false } = {}) => {
    const p = new URLSearchParams()
    if (q) p.set('q', q)
    if (live) p.set('live', 'true')
    const qs = p.toString()
    return request(`/admin/social/results${qs ? `?${qs}` : ''}`)
  },
  getSocialPotm: (matchId) => request(`/admin/social/potm/${matchId}`),
  // Association workspace: both sides of every match in a linked grade round, and
  // the round's matches as a pick list (services/social_competition.py).
  getSocialCompetitionLineups: (q) => request(`/admin/social/competition/lineups?q=${encodeURIComponent(q || '')}`),
  // An association workspace's crest library (services/association_crests.py).
  getSocialCrests: () => request('/admin/social/crests'),
  // Only the keys given change: use_cleaned, colour (null hands it back to the crest), drop_upload.
  patchSocialCrest: (caOrgId, fields) => request(`/admin/social/crests/${encodeURIComponent(caOrgId)}`, { method: 'PATCH', body: JSON.stringify(fields) }),
  uploadSocialCrest: (caOrgId, file) => uploadFile(`/admin/social/crests/${encodeURIComponent(caOrgId)}/upload`, file),
  getSocialCompetitionMatches: (q) => request(`/admin/social/competition/matches?q=${encodeURIComponent(q || '')}`),
  // Performance Tracker (routers/performance.py): one competition's round from a
  // match link, and the tracked rounds. A PATCH changes only the keys sent.
  performancePull: (q) => request(`/admin/performance/pull?q=${encodeURIComponent(q || '')}`),
  // BetterAssociation (routers/association.py): saved association pages, their grades, the weekends they play.
  associationSources: () => request('/admin/association/sources'),
  associationAddSource: (url, name) => request('/admin/association/sources', { method: 'POST', body: JSON.stringify({ url, ...(name ? { name } : null) }) }),
  associationUpdateSource: (id, fields) => request(`/admin/association/sources/${id}`, { method: 'PATCH', body: JSON.stringify(fields) }),
  associationArchiveSource: (id) => request(`/admin/association/sources/${id}/archive`, { method: 'POST' }),
  associationGrades: (id, season) => request(`/admin/association/sources/${id}/grades${season ? `?season=${encodeURIComponent(season)}` : ''}`),
  // Player spotlight (services/association_players.py): clubs in the saved associations, a club's
  // players, and one player from one or more profiles (several = a temporary merge, never saved).
  associationClubs: () => request('/admin/association/clubs'),
  associationClubPlayers: (clubId) => request(`/admin/association/clubs/${encodeURIComponent(clubId)}/players`),
  associationPlayer: (profiles, year) => request(`/admin/association/player?p=${encodeURIComponent(profiles)}${year ? `&year=${encodeURIComponent(year)}` : ''}`),
  associationPlayerElsewhere: (profiles, read = false) => request(`/admin/association/player/elsewhere?p=${encodeURIComponent(profiles)}${read ? '&read=true' : ''}`),
  associationWeeks: (gradeIds) => request(`/admin/association/weeks?grades=${encodeURIComponent((gradeIds || []).join(','))}`),
  performanceRounds: () => request('/admin/performance/rounds'),
  // Mid Season Review (clubs): the season so far, read live, and the club's saved words.
  seasonReview: ({ start, end, grades = [] } = {}) => {
    const q = new URLSearchParams()
    if (start) q.set('start', start)
    if (end) q.set('end', end)
    for (const g of grades) q.append('g', g)
    return request(`/admin/season-review?${q.toString()}`)
  },
  seasonReviewNotes: (key) => request(`/admin/season-review/notes?key=${encodeURIComponent(key)}`),
  saveSeasonReviewNotes: (key, patch) => request(`/admin/season-review/notes?key=${encodeURIComponent(key)}`, { method: 'PUT', body: JSON.stringify(patch) }),
  performanceCreateRound: () => request('/admin/performance/rounds', { method: 'POST' }),
  performanceRound: (id) => request(`/admin/performance/rounds/${id}`),
  performanceSaveRound: (id, fields) => request(`/admin/performance/rounds/${id}`, { method: 'PATCH', body: JSON.stringify(fields) }),
  performanceArchiveRound: (id) => request(`/admin/performance/rounds/${id}/archive`, { method: 'POST' }),
  // Leaderboards and season and career milestones for a tracked round (services/performance_season.py).
  performanceSeason: (id) => request(`/admin/performance/rounds/${id}/season`),
  getSocialTotw: (q, { dateFrom = '', dateTo = '', scope = 'all', basis = 'week', cap = 0 } = {}) => {
    const p = new URLSearchParams()
    if (q) p.set('q', q)
    // Association workspace only: the most players one club may have in the team.
    if (cap > 0) p.set('cap', String(cap))
    if (dateFrom) p.set('date_from', dateFrom)
    if (dateTo) p.set('date_to', dateTo)
    if (scope && scope !== 'all') p.set('scope', scope)
    if (basis === 'round') p.set('mode', 'round')
    const qs = p.toString()
    return request(`/admin/social/totw${qs ? `?${qs}` : ''}`)
  },
  // Which of these players have no earlier game on the club's record (debuts).
  // `before` is the match day as an ISO date; absent means today.
  getSocialDebuts: (ids, before) => request(`/admin/social/debuts?player_ids=${encodeURIComponent((ids || []).join(','))}${before ? `&before=${encodeURIComponent(String(before).slice(0, 10))}` : ''}`),
  // Upcoming club milestones for a lineup's players (a badge per player, up to three on the strip), with a freshness verdict.
  getSocialMilestoneWatch: (ids, on) => request(`/admin/social/milestone-watch?player_ids=${encodeURIComponent((ids || []).join(','))}${on ? `&on=${encodeURIComponent(String(on).slice(0, 10))}` : ''}`),

  // BetterSocials — media library. `kind` is undefined for the ordinary Photos
  // pool, or 'background' for the small reusable post-background library —
  // same table, same upload endpoint, just tagged differently on the way in.
  listSocialMedia: (kind) => request(`/admin/social/media${kind ? `?kind=${encodeURIComponent(kind)}` : ''}`)
    .then(rows => (Array.isArray(rows) ? rows.map(rebaseAsset) : rows)),
  // Online icon library, searched and fetched through our own server (open
  // licences only). The data URI is what a post stores, so it never depends on
  // the library being up again and always exports.
  searchIcons: (q) => request(`/admin/social/icons/search?q=${encodeURIComponent(q)}&limit=48`),
  iconUrl: (id, color) => `${BASE}/admin/social/icons/svg?id=${encodeURIComponent(id)}${color ? `&color=${encodeURIComponent(color)}` : ''}`,
  iconDataUri: async (id, color) => {
    const r = await fetch(`${BASE}/admin/social/icons/svg?id=${encodeURIComponent(id)}${color ? `&color=${encodeURIComponent(color)}` : ''}`, { credentials: 'include' })
    if (!r.ok) {
      const e = await r.json().catch(() => ({}))
      throw new Error(typeof e.detail === 'string' ? e.detail : `HTTP ${r.status}`)
    }
    return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(await r.text())}`
  },
  uploadSocialMedia: (file, kind) => {
    const form = new FormData()
    form.append('file', file)
    if (kind) form.append('kind', kind)
    return fetch(`${BASE}/admin/social/media`, { method: 'POST', body: form, credentials: 'include' })
      .then(async r => {
        if (!r.ok) {
          const e = await r.json().catch(() => ({}))
          throw new Error(typeof e.detail === 'string' ? e.detail : `HTTP ${r.status}`)
        }
        return r.json().then(rebaseAsset)
      })
  },
  deleteSocialMedia: (id) => request(`/admin/social/media/${id}`, { method: 'DELETE' }),
  // BetterSocials — saved templates, one server row each. Saving a key that
  // exists updates it in place; import only adds keys the club does not hold.
  listSocialTemplates: () => request('/admin/social/templates'),
  saveSocialTemplate: (key, tpl) =>
    request(`/admin/social/templates/${encodeURIComponent(key)}`, { method: 'PUT', body: JSON.stringify(tpl) }),
  deleteSocialTemplate: (key) =>
    request(`/admin/social/templates/${encodeURIComponent(key)}`, { method: 'DELETE' }),
  importSocialTemplates: (templates) =>
    request('/admin/social/templates/import', { method: 'POST', body: JSON.stringify({ templates }) }),
  // BetterSocials — brand kit
  getSocialBrandKit: () => request('/admin/social/brand-kit'),
  saveSocialBrandKit: (kit) =>
    request('/admin/social/brand-kit', { method: 'PUT', body: JSON.stringify(kit) }),
  onboard: (orgId, orgName = '') =>
    request('/organisations/onboard', { method: 'POST', body: JSON.stringify({ org_id: orgId, org_name: orgName }) }),
  listOrgs: () => request('/organisations'),
  getOrg: (orgId) => request(`/organisations/${orgId}`),
  getOrgSeasons: (orgId) => request(`/organisations/${orgId}/seasons`).then(noteSeasons),
  orgGradeCategories: (orgId) => request(`/organisations/${orgId}/grade-categories`),
  // The club's record in each competition it has played, plus every grade
  // listed under its own competition. One request for both halves.
  orgCompetitions: (orgId, seasonId) =>
    request(`/organisations/${orgId}/competitions${seasonId ? `?season_id=${seasonId}` : ''}`),
  playerCompetitions: (playerId, seasonId) =>
    request(`/players/${playerId}/competitions${seasonId ? `?season_id=${seasonId}` : ''}`),

  // Manage Grades -> Competitions. A competition is the club's own named group
  // of grades; see services/competitions.py for why it cannot be synced.
  adminCompetitions: () => request('/admin/competitions'),
  adminCreateCompetition: (name, associationId = null) =>
    request('/admin/competitions', {
      method: 'POST',
      body: JSON.stringify({ name, association_id: associationId }),
    }),
  adminRenameCompetition: (id, name) =>
    request(`/admin/competitions/${id}`, {
      method: 'PATCH', body: JSON.stringify({ name }),
    }),
  adminDeleteCompetition: (id) =>
    request(`/admin/competitions/${id}`, { method: 'DELETE' }),
  adminAssignGradeToCompetition: (gradeName, competitionId) =>
    request('/admin/competitions/assign', {
      method: 'POST',
      body: JSON.stringify({ grade_name: gradeName, competition_id: competitionId }),
    }),
  adminReorderCompetitions: (ids) =>
    request('/admin/competitions/reorder', {
      method: 'POST', body: JSON.stringify({ competition_ids: ids }),
    }),
  adminSeedCompetitions: () =>
    request('/admin/competitions/seed', { method: 'POST' }),
  // Junior or senior cricket, per competition (migration 315). true = junior,
  // false = senior, null = back to the guess from the competition's name.
  adminTagCompetitionJunior: (id, isJunior) =>
    request(`/admin/competitions/${id}/junior`, {
      method: 'PATCH', body: JSON.stringify({ is_junior: isJunior }),
    }),
  // Whether games in a competition count towards the club's senior tally (migration 429).
  adminSetCompetitionCountsSenior: (id, countsSenior) =>
    request(`/admin/competitions/${id}/counts-senior`, {
      method: 'PATCH', body: JSON.stringify({ counts_senior: countsSenior }),
    }),
  // What "hide juniors" would hide right now, whether or not it is switched on.
  adminJuniorsPreview: () => request('/admin/juniors/preview'),
  // Is anything still outside the club's competitions, and is a job running.
  // Read on every visit to Manage Grades, so the prompt appears the moment an
  // admin finishes naming their competitions.
  adminCompetitionGrouping: () => request('/admin/competitions/grouping'),
  // Starts the background job and hands back a run id to poll through
  // adminGetSyncRun. A club that already has one in flight gets THAT run.
  adminStartCompetitionGrouping: () =>
    request('/admin/competitions/grouping', { method: 'POST' }),
  getOrgGrades: (orgId, seasonId) => {
    const params = new URLSearchParams()
    if (seasonId) params.set('season_id', seasonId)
    const qs = params.toString()
    return request(`/organisations/${orgId}/grades${qs ? `?${qs}` : ''}`)
  },
  getSeasonGrades: (orgId, seasonId) => request(`/organisations/${orgId}/seasons/${seasonId}/grades`),
  triggerSync: (orgId) => request(`/organisations/${orgId}/sync`, { method: 'POST' }),
  triggerQuickSync: (orgId) => request(`/organisations/${orgId}/sync/quick`, { method: 'POST' }),
  getSyncLogs: (orgId) => request(`/organisations/${orgId}/sync-logs`),
  getOrgSummary: (orgId, { seasonId, gradeId, categories, formats, competitions } = {}) => {
    const params = new URLSearchParams()
    if (seasonId) params.set('season_id', seasonId)
    if (gradeId) params.set('grade_id', gradeId)
    if (categories) params.set('categories', categories)
    if (formats) params.set('formats', formats)
    if (competitions) params.set('competitions', competitions)
    return request(`/organisations/${orgId}/summary?${params}`)
  },
  getUpcomingMilestones: (orgId, limit = 20) =>
    request(`/organisations/${orgId}/upcoming-milestones?limit=${limit}`),
  getRecentlyAchievedMilestones: (orgId) =>
    request(`/organisations/${orgId}/recently-achieved-milestones`),
  getOrgFixtures: (orgId) => request(`/organisations/${orgId}/fixtures`),
  // Published team lists (live from the CA feed). mode 'upcoming' | 'past'.
  getOrgLineups: (orgId, { mode, seasonId, gradeId, category, finalsOnly, offset, limit } = {}) => {
    const q = new URLSearchParams()
    if (mode) q.set('mode', mode)
    if (seasonId) q.set('season_id', seasonId)
    if (gradeId) q.set('grade_id', gradeId)
    if (category) q.set('category', category)
    if (finalsOnly) q.set('finals_only', 'true')
    if (offset) q.set('offset', offset)
    if (limit) q.set('limit', limit)
    const qs = q.toString()
    return request(`/organisations/${orgId}/lineups${qs ? `?${qs}` : ''}`)
  },
  // One match's lineup, for a direct link from a Fixtures-page row.
  getOrgLineup: (orgId, matchId) => request(`/organisations/${orgId}/lineups/${matchId}`),

  // Players
  // Public roster. Players the club has hidden (players.is_public false) are
  // left out unless includeHidden is passed AND the caller is signed in as
  // this club — admin screens that genuinely need the whole roster (Merge
  // Players, Awards, the Yearbook editor) pass it; the public Players page
  // and the navbar search deliberately don't.
  listPlayers: (orgId, { includeHidden = false } = {}) =>
    request(`/players?org_id=${orgId}${includeHidden ? '&include_hidden=true' : ''}`),
  getPlayer: (playerId) => request(`/players/${playerId}`),
  playerFormats: (playerId, { seasonId } = {}) => {
    const params = new URLSearchParams()
    if (seasonId) params.set('season_id', seasonId)
    const qs = params.toString()
    return request(`/players/${playerId}/formats${qs ? `?${qs}` : ''}`)
  },
  getPlayerStats: (playerId, { seasonId, gradeId, lastNGames, startDate, endDate, categories, formats, competitions, grades } = {}) => {
    const params = new URLSearchParams()
    if (seasonId) params.set('season_id', seasonId)
    if (gradeId) params.set('grade_id', gradeId)
    if (lastNGames) params.set('last_n_games', lastNGames)
    if (startDate) params.set('start_date', startDate)
    if (endDate) params.set('end_date', endDate)
    if (categories) params.set('categories', categories)
    if (formats) params.set('formats', formats)
    if (competitions) params.set('competitions', competitions)
    for (const g of [].concat(grades || [])) if (g) params.append('grades', g)
    return request(`/players/${playerId}/stats?${params}`)
  },
  // `scope` is the same grade-type / match-type selection the career stats call
  // takes (see getPlayerStats) — every one of these reads the same per-game rows
  // the scoped career totals do, so a profile filtered to Women's or to T20 must
  // not have an out-of-scope game reappear in one of these panels.
  // Accepts a {categories, formats} object; a bare string is read as
  // `categories`, which is what the older call sites passed.
  getPlayerDismissals: (playerId, scope) =>
    request(`/players/${playerId}/dismissals${scopeQuery(scope)}`),
  getPlayerByPosition: (playerId, scope) =>
    request(`/players/${playerId}/by-position${scopeQuery(scope)}`),
  getPlayerByGrade: (playerId, scope) =>
    request(`/players/${playerId}/by-grade${scopeQuery(scope)}`),
  getPlayerBowlingByGrade: (playerId, scope) =>
    request(`/players/${playerId}/bowling-by-grade${scopeQuery(scope)}`),
  getPlayerBowlingDismissals: (playerId, scope) =>
    request(`/players/${playerId}/bowling-dismissals${scopeQuery(scope)}`),
  getPlayerBowlingByBatterPosition: (playerId, scope) =>
    request(`/players/${playerId}/bowling-by-batter-position${scopeQuery(scope)}`),
  getPlayerByVenue: (playerId, scope) =>
    request(`/players/${playerId}/by-venue${scopeQuery(scope)}`),
  getPlayerByOpposition: (playerId, scope) =>
    request(`/players/${playerId}/by-opposition${scopeQuery(scope)}`),
  // Public teammates: who this player has shared a side with, and the with-vs-
  // without split of the player's output alongside one teammate.
  // Both take the page's scope: "men's teammates" and the with/without split
  // inside one competition are real questions the filter bar has to answer.
  getPlayerTeammates: (playerId, scope) =>
    request(`/players/${playerId}/teammates${scopeQuery(scope)}`),
  getPlayerTeammateSplit: (playerId, teammateId, scope) =>
    request(`/players/${playerId}/teammates/${teammateId}${scopeQuery(scope)}`),
  // Takes the grade-type / match-type / competition scope like every other
  // Analysis panel: the filter bar is page-level, so a grid that ignored it
  // put the women's grades back one click after the Batting tab dropped them.
  getPlayerTeamBreakdown: (playerId, { seasonId, ...scope } = {}) => {
    const params = new URLSearchParams(scopeQuery(scope).replace(/^\?/, ''))
    if (seasonId) params.set('season_id', seasonId)
    const qs = params.toString()
    return request(`/players/${playerId}/team-breakdown${qs ? `?${qs}` : ''}`)
  },
  getPlayerSeasons: (playerId, scope) =>
    request(`/players/${playerId}/seasons${scopeQuery(scope)}`).then(noteSeasons),
  getPlayerMilestones: (playerId) => request(`/players/${playerId}/milestones`),
  getPlayerPartnerships: (playerId, scope) =>
    request(`/players/${playerId}/partnerships${scopeQuery(scope)}`),
  getPlayerActivity: (playerId) => request(`/players/${playerId}/activity`),
  getPlayerUpcomingMilestones: (playerId) => request(`/players/${playerId}/upcoming-milestones`),
  getPlayerRankings: (playerId, { seasonId } = {}) => {
    const params = new URLSearchParams()
    if (seasonId) params.set('season_id', seasonId)
    return request(`/players/${playerId}/rankings?${params}`)
  },
  requestPlayerSync: (playerId, note) =>
    request(`/players/${playerId}/request-sync`, { method: 'POST', body: JSON.stringify({ note }) }),

  // Games
  listGames: (orgId, { seasonId, gradeId, limit, finalsOnly, categories, formats, competitions } = {}) => {
    const params = new URLSearchParams({ org_id: orgId })
    if (seasonId) params.set('season_id', seasonId)
    if (gradeId) params.set('grade_id', gradeId)
    if (limit) params.set('limit', limit)
    if (finalsOnly) params.set('finals_only', 'true')
    if (categories) params.set('categories', categories)
    if (formats) params.set('formats', formats)
    if (competitions) params.set('competitions', competitions)
    return request(`/games?${params}`)
  },
  getOrgResults: (orgId, { seasonId, gradeId, finalsOnly, categories, formats, competitions } = {}) => {
    const params = new URLSearchParams({ org_id: orgId })
    if (seasonId) params.set('season_id', seasonId)
    if (gradeId) params.set('grade_id', gradeId)
    if (finalsOnly) params.set('finals_only', 'true')
    if (categories) params.set('categories', categories)
    if (formats) params.set('formats', formats)
    if (competitions) params.set('competitions', competitions)
    return request(`/organisations/${orgId}/results?${params}`)
  },
  // `org` is the club the visitor is browsing from (id or slug). A fixture between
  // two synced clubs is one record filed under whichever synced first, so the
  // page needs to be told whose side to read it from.
  getScorecard: (gameId, org) =>
    request(`/games/${gameId}/scorecard${org ? `?org=${encodeURIComponent(org)}` : ''}`),
  // A player named for a synced match who did not play it (12th man, 13th man, late withdrawal).
  getNotPlayed: (gameId) => request(`/games/${gameId}/not-played`),
  getTeamList: (gameId) => request(`/games/${gameId}/team-list`),
  getNotPlayedAdjustments: (gameId, playerId) => request(`/games/${gameId}/not-played/${playerId}/adjustments`),
  markNotPlayed: (gameId, data) =>
    request(`/games/${gameId}/not-played`, { method: 'POST', body: JSON.stringify(data) }),
  unmarkNotPlayed: (gameId, playerId) =>
    request(`/games/${gameId}/not-played/${playerId}`, { method: 'DELETE' }),
  getPlayerGamesForExclusion: (playerId) => request(`/club-admin/game-exclusions/players/${playerId}/games`),
  // A pasted scorecard link: that game's team list ({kind: 'game' | 'choose' | 'unknown'}, as matchLookup)
  findExclusionGame: (link) => request(`/club-admin/game-exclusions/find-game?link=${encodeURIComponent(link)}`),
  // A whole match the club leaves out of its players' stats (a friendly, a pre-season cup).
  getStatExclusions: () => request('/club-admin/stat-exclusions'),
  lookupStatExclusion: (link) => request(`/club-admin/stat-exclusions/lookup?link=${encodeURIComponent(link)}`),
  excludeMatchFromStats: (data) =>
    request('/club-admin/stat-exclusions', { method: 'POST', body: JSON.stringify(data) }),
  restoreMatchToStats: (id) => request(`/club-admin/stat-exclusions/${id}`, { method: 'DELETE' }),
  getGamesToCheck: () => request('/club-admin/game-exclusions/suggestions'),
  getBigSheets: () => request('/club-admin/game-exclusions/sheets'),
  checkSheet: (data) =>
    request('/club-admin/game-exclusions/sheets/check', { method: 'POST', body: JSON.stringify(data) }),
  dismissGameToCheck: (data) =>
    request('/club-admin/game-exclusions/suggestions/dismiss', { method: 'POST', body: JSON.stringify(data) }),
  // A club types the fall of wickets Cricket Australia is missing for its own innings of a synced match.
  getFowEditor: (gameId) => request(`/games/${gameId}/fall-of-wickets/editor`),
  // extras: { retirements: [{ participant_id, score, after_wicket }], unbroken, unbroken_score }
  saveFow: (gameId, innings, rows, extras = {}) =>
    request(`/games/${gameId}/fall-of-wickets/${innings}`, { method: 'PUT', body: JSON.stringify({ rows, ...extras }) }),
  resetFow: (gameId, innings) =>
    request(`/games/${gameId}/fall-of-wickets/${innings}`, { method: 'DELETE' }),
  // A club types the extras Cricket Australia's card has wrong for one innings of a synced match.
  getExtrasEditor: (gameId) => request(`/games/${gameId}/extras`),
  // body: { extras_total?, byes?, leg_byes?, wides?, no_balls?, penalties? }
  saveExtras: (gameId, innings, body) =>
    request(`/games/${gameId}/extras/${innings}`, { method: 'PUT', body: JSON.stringify(body) }),
  resetExtras: (gameId, innings) =>
    request(`/games/${gameId}/extras/${innings}`, { method: 'DELETE' }),
  // Hat-tricks recorded against a match, ticked per bowler.
  // A club types how one of its batters was out where the synced card is blank or wrong.
  getDismissalEditor: (gameId) => request(`/games/${gameId}/dismissals`),
  // body: { method, fielder_name?, bowler_name?, caught_behind? }
  saveDismissal: (gameId, innings, position, body) =>
    request(`/games/${gameId}/dismissals/${innings}/${position}`, { method: 'PUT', body: JSON.stringify(body) }),
  resetDismissal: (gameId, innings, position) =>
    request(`/games/${gameId}/dismissals/${innings}/${position}`, { method: 'DELETE' }),
  getHatTricks: (gameId) => request(`/games/${gameId}/hat-tricks`),
  setHatTrick: (gameId, playerId, on) =>
    request(`/games/${gameId}/hat-tricks/${playerId}`, { method: 'PUT', body: JSON.stringify({ hat_trick: on }) }),

  // Admin / merge tools
  getMergeCandidates: (orgId) => request(`/admin/merge-candidates?org_id=${orgId}`),
  getMergeHistory: (orgId) => request(`/admin/merge-history?org_id=${orgId}`),
  getPlayerMergeInfo: (playerId, orgId) => request(`/admin/player-info?player_id=${playerId}&org_id=${orgId}`),
  // confirmSameDayClash: the admin has read the warning that both records have a game on the
  // same date (usually two people who share a name) and still wants to merge them.
  mergePlayers: (keepPlayerId, removePlayerId, orgId, confirmSameDayClash = false) =>
    request('/admin/merge-players', {
      method: 'POST',
      body: JSON.stringify({
        keep_player_id: keepPlayerId, remove_player_id: removePlayerId, org_id: orgId,
        confirm_same_day_clash: confirmSameDayClash,
      }),
    }),
  ignorePair: (playerAId, playerBId, orgId) =>
    request('/admin/ignore-pair', {
      method: 'POST',
      body: JSON.stringify({ player_a_id: playerAId, player_b_id: playerBId, org_id: orgId }),
    }),
  undoMerge: (mergeLogId, orgId) =>
    request('/admin/undo-merge', {
      method: 'POST',
      body: JSON.stringify({ merge_log_id: mergeLogId, org_id: orgId }),
    }),

  // Families
  listFamilies: (orgId) => request(`/families?org_id=${encodeURIComponent(orgId)}`),
  getFamily: (familyId, orgId) =>
    request(`/families/${familyId}?org_id=${encodeURIComponent(orgId)}`),
  createFamily: (orgId, name, notes) =>
    request('/families', {
      method: 'POST',
      body: JSON.stringify({ org_id: orgId, name, notes: notes || null }),
    }),
  updateFamily: (familyId, orgId, patch) =>
    request(`/families/${familyId}`, {
      method: 'PATCH',
      body: JSON.stringify({ org_id: orgId, ...patch }),
    }),
  deleteFamily: (familyId, orgId) =>
    request(`/families/${familyId}?org_id=${encodeURIComponent(orgId)}`, { method: 'DELETE' }),
  addFamilyMember: (familyId, orgId, playerId, relationship) =>
    request(`/families/${familyId}/members`, {
      method: 'POST',
      body: JSON.stringify({ org_id: orgId, player_id: playerId, relationship: relationship || null }),
    }),
  updateFamilyMember: (familyId, playerId, orgId, relationship) =>
    request(`/families/${familyId}/members/${playerId}`, {
      method: 'PATCH',
      body: JSON.stringify({ org_id: orgId, relationship: relationship || null }),
    }),
  removeFamilyMember: (familyId, playerId, orgId) =>
    request(`/families/${familyId}/members/${playerId}?org_id=${encodeURIComponent(orgId)}`, {
      method: 'DELETE',
    }),
  getFamilySuggestions: (orgId) =>
    request(`/families/suggestions/list?org_id=${encodeURIComponent(orgId)}`),
  dismissFamilySuggestion: (orgId, surnameKey) =>
    request('/families/suggestions/dismiss', {
      method: 'POST',
      body: JSON.stringify({ org_id: orgId, surname_key: surnameKey }),
    }),
  // Family/Household — non-playing members (parents/guardians)
  addFamilyFeeMember: (familyId, orgId, feeMemberId, relationship, isGuardian) =>
    request(`/families/${familyId}/members/fee-member`, {
      method: 'POST',
      body: JSON.stringify({ org_id: orgId, fee_member_id: feeMemberId, relationship: relationship || null, is_guardian: !!isGuardian }),
    }),
  updateFamilyFeeMember: (familyId, feeMemberId, orgId, patch) =>
    request(`/families/${familyId}/members/fee-member/${feeMemberId}`, {
      method: 'PATCH',
      body: JSON.stringify({ org_id: orgId, ...patch }),
    }),
  removeFamilyFeeMember: (familyId, feeMemberId, orgId) =>
    request(`/families/${familyId}/members/fee-member/${feeMemberId}?org_id=${encodeURIComponent(orgId)}`, {
      method: 'DELETE',
    }),
  getFamilyFinancials: (familyId, orgId, seasonId) =>
    request(`/families/${familyId}/financials?org_id=${encodeURIComponent(orgId)}&season_id=${encodeURIComponent(seasonId)}`),

  // Grade merge tools
  listGradesWithStats: (orgId) => request(`/admin/grades-with-stats?org_id=${orgId}`),
  mergeGrades: (orgId, aliasName, canonicalName) =>
    request('/admin/merge-grades', {
      method: 'POST',
      body: JSON.stringify({ org_id: orgId, alias_name: aliasName, canonical_name: canonicalName }),
    }),
  gradeMergeCandidates: (orgId) => request(`/admin/grade-merge-candidates?org_id=${orgId}`),
  ignoreGradePair: (orgId, nameA, nameB) =>
    request('/admin/ignore-grade-pair', {
      method: 'POST',
      body: JSON.stringify({ org_id: orgId, name_a: nameA, name_b: nameB }),
    }),
  getGradeMergeHistory: (orgId) => request(`/admin/grade-merge-history?org_id=${orgId}`),
  undoGradeMerge: (mergeLogId, orgId) =>
    request('/admin/undo-grade-merge', {
      method: 'POST',
      body: JSON.stringify({ merge_log_id: mergeLogId, org_id: orgId }),
    }),

  // Venue merges (one ground spelt two ways on the cards)
  listVenues: () => request('/admin/venues'),
  mergeVenues: (spellings, name) =>
    request('/admin/merge-venues', { method: 'POST', body: JSON.stringify({ spellings, name }) }),
  venueMergeHistory: () => request('/admin/venue-merges'),
  undoVenueMerge: (mergeId) =>
    request('/admin/undo-venue-merge', { method: 'POST', body: JSON.stringify({ merge_id: mergeId }) }),
  gamesMissingVenue: () => request('/admin/venues/games?limit=10000'),
  fillGameVenues: (gameIds, venue, { override = false } = {}) =>
    request('/admin/venues/fill', { method: 'POST', body: JSON.stringify(override ? { game_ids: gameIds, venue, override } : { game_ids: gameIds, venue }) }),
  clearGameVenue: (gameId) =>
    request('/admin/venues/clear', { method: 'POST', body: JSON.stringify({ game_id: gameId }) }),
  // Opposition merges (v9.170.8): two names of one opposition club read as one.
  listOpposition: () => request('/admin/opposition'),
  mergeOpposition: (keys, name) =>
    request('/admin/merge-opposition', { method: 'POST', body: JSON.stringify({ keys, name }) }),
  oppositionMergeHistory: () => request('/admin/opposition-merges'),
  undoOppositionMerge: (key) =>
    request('/admin/undo-opposition-merge', { method: 'POST', body: JSON.stringify({ key }) }),
  // Captains for games whose scorecard names none
  gamesMissingCaptain: () => request('/admin/captains/games'),
  setGameCaptain: (gameId, playerId) =>
    request('/admin/captains/set', { method: 'POST', body: JSON.stringify({ game_id: gameId, player_id: playerId }) }),
  clearGameCaptain: (gameId) =>
    request('/admin/captains/clear', { method: 'POST', body: JSON.stringify({ game_id: gameId }) }),
  // One game found from a pasted match link (purpose 'captain' or 'venue')
  matchLookup: (link, purpose) =>
    request(`/admin/match-lookup?link=${encodeURIComponent(link)}&purpose=${purpose}`),
  // Fill-in players: the club's side of one game from a pasted link, and storing one person's figures
  fillInLookup: (link) => request(`/admin/fill-ins/lookup?link=${encodeURIComponent(link)}`),
  addFillInStats: (body) =>
    request('/admin/fill-ins/add', { method: 'POST', body: JSON.stringify(body) }),
  // A hidden (********) player, picked by batting spot, linked to one of the club's players
  linkHiddenFillIn: (body) =>
    request('/admin/fill-ins/link-hidden', { method: 'POST', body: JSON.stringify(body) }),
  hiddenFillInLinks: () => request('/admin/fill-ins/links'),
  // Every game where a fill-in's figures were added (Manual Entries' Fill-in Players tab)
  fillInRecords: () => request('/admin/fill-ins/records'),
  removeHiddenFillInLink: (linkId) =>
    request(`/admin/fill-ins/links/${linkId}/remove`, { method: 'POST' }),
  // The match page's admin switch: show a linked hidden player's own name in place of ********
  hiddenFillInGameLinks: (gameId) => request(`/admin/fill-ins/game-links?game_id=${encodeURIComponent(gameId)}`),
  setHiddenFillInShowName: (linkId, show) =>
    request(`/admin/fill-ins/links/${linkId}/show-name`, { method: 'POST', body: JSON.stringify({ show }) }),

  // Grade category label + public visibility
  classifyGrade: (gradeName, { category, categories, match_formats, is_public, display_order, counts_senior } = {}) =>
    request('/admin/grades/classify', {
      method: 'PATCH',
      // Only send what the caller actually set: the endpoint reads an omitted
      // field as "leave unchanged" and an empty array as "clear this back to
      // the suggestion", so a JSON `null` for an untouched axis would wipe it.
      body: JSON.stringify({
        grade_name: gradeName,
        ...(category !== undefined ? { category } : {}),
        ...(categories !== undefined ? { categories } : {}),
        ...(match_formats !== undefined ? { match_formats } : {}),
        ...(is_public !== undefined ? { is_public } : {}),
        ...(display_order !== undefined ? { display_order } : {}),
        ...(counts_senior !== undefined ? { counts_senior } : {}),
      }),
    }),
  applyGradeSuggestions: () =>
    request('/admin/grades/apply-suggestions', { method: 'POST' }),
  // The club's own reading order for its grades — drives Manage Grades' Order
  // column AND, via each grade's stored display_order, the row order of
  // BetterPosts' Fixtures/Results roundup posts.
  reorderGrades: (gradeNames) =>
    request('/admin/grades/reorder', { method: 'POST', body: JSON.stringify({ grade_names: gradeNames }) }),
  clearGradeOrder: () => request('/admin/grades/clear-order', { method: 'POST' }),

  // Committee Administration (core capability, not a paid module)
  committeeListPositions: (includeInactive) =>
    request(`/club-admin/committee/positions${includeInactive ? '?include_inactive=true' : ''}`),
  committeePositionsCurrent: () => request('/club-admin/committee/positions/current'),
  committeeCreatePosition: (data) =>
    request('/club-admin/committee/positions', { method: 'POST', body: JSON.stringify(data) }),
  committeeUpdatePosition: (id, data) =>
    request(`/club-admin/committee/positions/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  committeeArchivePosition: (id) =>
    request(`/club-admin/committee/positions/${id}`, { method: 'DELETE' }),
  committeeSeedStarterPositions: () =>
    request('/club-admin/committee/positions/seed-starter', { method: 'POST' }),
  committeeReorderPositions: (positionIds) =>
    request('/club-admin/committee/positions/reorder', { method: 'POST', body: JSON.stringify({ position_ids: positionIds }) }),
  committeePositionHistory: (id) => request(`/club-admin/committee/positions/${id}/history`),
  committeeStartTerm: (positionId, data) =>
    request(`/club-admin/committee/positions/${positionId}/terms`, { method: 'POST', body: JSON.stringify(data) }),
  committeeUpdateTerm: (termId, data) =>
    request(`/club-admin/committee/terms/${termId}`, { method: 'PATCH', body: JSON.stringify(data) }),
  committeeEndTerm: (termId, data) =>
    request(`/club-admin/committee/terms/${termId}/end`, { method: 'POST', body: JSON.stringify(data) }),
  committeeListTasks: ({ status, category } = {}) => {
    const p = new URLSearchParams()
    if (status) p.set('status', status)
    if (category) p.set('category', category)
    const qs = p.toString()
    return request(`/club-admin/committee/tasks${qs ? `?${qs}` : ''}`)
  },
  committeeCreateTask: (data) =>
    request('/club-admin/committee/tasks', { method: 'POST', body: JSON.stringify(data) }),
  committeeUpdateTask: (id, data) =>
    request(`/club-admin/committee/tasks/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  committeeDeleteTask: (id) =>
    request(`/club-admin/committee/tasks/${id}`, { method: 'DELETE' }),
  // Governance (migration 217) — resolutions, named votes, action dependencies,
  // notes and the strategic objectives actions are measured against.
  committeeSetTaskDependencies: (taskId, dependsOn) =>
    request(`/club-admin/committee/tasks/${taskId}/dependencies`, { method: 'PUT', body: JSON.stringify({ depends_on: dependsOn }) }),
  committeeSetMotionVotes: (meetingId, motionId, votes) =>
    request(`/club-admin/committee/meetings/${meetingId}/motions/${motionId}/votes`, { method: 'PUT', body: JSON.stringify({ votes }) }),
  committeeSetResolution: (meetingId, motionId, { resolution_ref, on = true } = {}) =>
    request(`/club-admin/committee/meetings/${meetingId}/motions/${motionId}/resolution`, { method: 'POST', body: JSON.stringify({ resolution_ref, on }) }),
  committeeListResolutions: () => request('/club-admin/committee/resolutions'),
  committeeListNotes: (entityType, entityId) =>
    request(`/club-admin/committee/notes/${entityType}/${entityId}`),
  committeeAddNote: (entityType, entityId, body, authorMemberId) =>
    request(`/club-admin/committee/notes/${entityType}/${entityId}`, { method: 'POST', body: JSON.stringify({ body, author_member_id: authorMemberId || null }) }),
  committeeDeleteNote: (noteId) =>
    request(`/club-admin/committee/notes/${noteId}`, { method: 'DELETE' }),
  // The club's strategic themes. Objectives group under one; a pillar is a
  // heading, not another level of the hierarchy.
  committeeListPillars: (includeInactive) =>
    request(`/club-admin/committee/pillars${includeInactive ? '?include_inactive=true' : ''}`),
  committeeCreatePillar: (data) =>
    request('/club-admin/committee/pillars', { method: 'POST', body: JSON.stringify(data) }),
  committeeUpdatePillar: (id, data) =>
    request(`/club-admin/committee/pillars/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  // Takes the theme's objectives with it — an objective belongs to its theme
  // (migration 276). The actions and motions serving them are kept and simply
  // stop being linked.
  committeeDeletePillar: (id) =>
    request(`/club-admin/committee/pillars/${id}`, { method: 'DELETE' }),
  // The four pillars, a plan for this year and an example objective under each,
  // so a committee edits rather than starts from nothing.
  // One level of the plan tree, in the order the browser is drawing it. Plans,
  // themes and objectives each reorder within their own level.
  committeeReorderPlans: (ids) =>
    request('/club-admin/committee/plans/reorder', { method: 'POST', body: JSON.stringify({ ids }) }),
  committeeReorderPillars: (ids) =>
    request('/club-admin/committee/pillars/reorder', { method: 'POST', body: JSON.stringify({ ids }) }),
  committeeReorderObjectives: (ids) =>
    request('/club-admin/committee/objectives/reorder', { method: 'POST', body: JSON.stringify({ ids }) }),
  committeeSeedStarterPlan: () =>
    request('/club-admin/committee/plans/seed-starter', { method: 'POST' }),
  committeeListPlans: (includeArchived) =>
    request(`/club-admin/committee/plans${includeArchived ? '?include_archived=true' : ''}`),
  committeePlanReport: (includeArchived) =>
    request(`/club-admin/committee/plans/report${includeArchived ? '?include_archived=true' : ''}`),
  committeeCreatePlan: (data) =>
    request('/club-admin/committee/plans', { method: 'POST', body: JSON.stringify(data) }),
  committeeUpdatePlan: (id, data) =>
    request(`/club-admin/committee/plans/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  // Takes the plan's themes and their objectives with it — a plan owns its
  // whole tree. Actions and motions are never deleted by it.
  committeeDeletePlan: (id) =>
    request(`/club-admin/committee/plans/${id}`, { method: 'DELETE' }),
  committeeListObjectives: (includeArchived) =>
    request(`/club-admin/committee/objectives${includeArchived ? '?include_archived=true' : ''}`),
  committeeObjectiveProgress: () => request('/club-admin/committee/objectives/progress'),
  committeeCreateObjective: (data) =>
    request('/club-admin/committee/objectives', { method: 'POST', body: JSON.stringify(data) }),
  committeeUpdateObjective: (id, data) =>
    request(`/club-admin/committee/objectives/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  committeeDeleteObjective: (id) =>
    request(`/club-admin/committee/objectives/${id}`, { method: 'DELETE' }),
  committeeListDocuments: (category) =>
    request(`/club-admin/committee/documents${category ? `?category=${category}` : ''}`),
  committeeCreateDocument: (data) =>
    request('/club-admin/committee/documents', { method: 'POST', body: JSON.stringify(data) }),
  committeeUpdateDocument: (id, data) =>
    request(`/club-admin/committee/documents/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  committeeDeleteDocument: (id) =>
    request(`/club-admin/committee/documents/${id}`, { method: 'DELETE' }),
  // Uploads go through FormData, not JSON — the file is the payload.
  committeeUploadDocument: (file, fields = {}) => {
    const form = new FormData()
    form.append('file', file)
    Object.entries(fields).forEach(([k, v]) => { if (v) form.append(k, v) })
    return fetch(`${BASE}/club-admin/committee/documents/upload`, {
      method: 'POST', body: form, credentials: 'include',
    }).then(async res => {
      if (!res.ok) {
        const e = await res.json().catch(() => ({}))
        throw new Error(typeof e.detail === 'string' ? e.detail : `HTTP ${res.status}`)
      }
      return res.json()
    })
  },
  // The bytes come from here, access re-checked server-side on every request.
  // Returned as a URL rather than fetched, so the browser can open or save it.
  committeeDocumentFileUrl: (id, { download = false } = {}) =>
    `${BASE}/club-admin/committee/documents/${id}/file${download ? '?download=1' : ''}`,
  committeeOfficeBearerAwards: () =>
    request('/club-admin/committee/office-bearer-awards'),
  committeeAdoptOfficeBearerAwards: () =>
    request('/club-admin/committee/office-bearer-awards/adopt', { method: 'POST' }),
  committeeListEvents: (upcomingOnly) =>
    request(`/club-admin/committee/events${upcomingOnly ? '?upcoming_only=true' : ''}`),
  committeeCreateEvent: (data) =>
    request('/club-admin/committee/events', { method: 'POST', body: JSON.stringify(data) }),
  committeeUpdateEvent: (id, data) =>
    request(`/club-admin/committee/events/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  committeeDeleteEvent: (id) =>
    request(`/club-admin/committee/events/${id}`, { method: 'DELETE' }),

  // Volunteer Management (core capability, not a paid module)
  volunteerDirectory: () => request('/club-admin/volunteers/directory'),
  // Club members to add as a volunteer (each flagged is_volunteer already).
  volunteerSearchMembers: (q, limit = 40) =>
    request(`/club-admin/volunteers/members?limit=${limit}${q ? `&q=${encodeURIComponent(q)}` : ''}`),
  volunteerUpsertProfile: (data) =>
    request('/club-admin/volunteers/profiles', { method: 'POST', body: JSON.stringify(data) }),
  volunteerProfile: (memberId) => request(`/club-admin/volunteers/members/${memberId}/profile`),
  volunteerListHours: (memberId) => request(`/club-admin/volunteers/members/${memberId}/hours`),
  volunteerLogHours: (data) =>
    request('/club-admin/volunteers/hours', { method: 'POST', body: JSON.stringify(data) }),
  volunteerDeleteHours: (id) =>
    request(`/club-admin/volunteers/hours/${id}`, { method: 'DELETE' }),

  // BetterClubManager Directory (core capability, not a paid module)
  dirPeople: (includeArchived) => request(`/club-admin/directory/people${includeArchived ? '?include_archived=true' : ''}`),
  dirCreateMember: (data) => request('/club-admin/directory/people', { method: 'POST', body: JSON.stringify(data) }),
  dirUpdateMember: (id, data) => request(`/club-admin/directory/people/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  dirArchiveMember: (id) => request(`/club-admin/directory/people/${id}/archive`, { method: 'POST' }),
  dirRestoreMember: (id) => request(`/club-admin/directory/people/${id}/restore`, { method: 'POST' }),
  dirEnsureMemberForPlayer: (playerId) => request(`/club-admin/directory/players/${playerId}/ensure-member`, { method: 'POST' }),
  // Membership types: the WHOLE set, not a delta. The player variants mint the
  // member row server-side, so a read-through player can be typed in one call.
  dirSetMemberTypes: (memberId, body) => request(`/club-admin/directory/people/${memberId}/membership-types`, { method: 'PUT', body: JSON.stringify(body) }),
  dirSetPlayerTypes: (playerId, body) => request(`/club-admin/directory/players/${playerId}/membership-types`, { method: 'POST', body: JSON.stringify(body) }),
  dirSetLifeMembership: (memberId, body) => request(`/club-admin/directory/people/${memberId}/life-membership`, { method: 'PUT', body: JSON.stringify(body) }),
  dirSetPlayerLifeMembership: (playerId, body) => request(`/club-admin/directory/players/${playerId}/life-membership`, { method: 'POST', body: JSON.stringify(body) }),
  dirSeedMembershipTypes: () => request('/club-admin/directory/membership-types/seed', { method: 'POST' }),
  dirSetGender: (memberId, gender) => request(`/club-admin/directory/people/${memberId}/gender`, { method: 'PUT', body: JSON.stringify({ gender }) }),
  dirSetPlayerGender: (playerId, gender) => request(`/club-admin/directory/players/${playerId}/gender`, { method: 'POST', body: JSON.stringify({ gender }) }),
  // Squad lives on the Stats player record, so this one needs MANAGE_PLAYERS.
  dirSetSquad: (playerId, teamId) => request(`/club-admin/directory/players/${playerId}/squad`, { method: 'PUT', body: JSON.stringify({ team_id: teamId || null }) }),
  // A fee tier is per SEASON, so the season is always named.
  dirSetFeeTier: (memberId, seasonId, feeScheduleId) => request(`/club-admin/directory/people/${memberId}/fee-tier`, { method: 'PUT', body: JSON.stringify({ season_id: seasonId, fee_schedule_id: feeScheduleId || null }) }),
  dirAddRole: (memberId, roleId) => request(`/club-admin/directory/people/${memberId}/roles`, { method: 'POST', body: JSON.stringify({ role_id: roleId }) }),
  dirRemoveRole: (memberId, roleId) => request(`/club-admin/directory/people/${memberId}/roles/${roleId}`, { method: 'DELETE' }),
  dirImportPreview: (csvText) => request('/club-admin/directory/import/preview', { method: 'POST', body: JSON.stringify({ csv: csvText }) }),
  dirImportCommit: (csvText) => request('/club-admin/directory/import/commit', { method: 'POST', body: JSON.stringify({ csv: csvText }) }),
  feeMembersImportPreview: (csvText) => request('/club-admin/fees/members/import/preview', { method: 'POST', body: JSON.stringify({ csv: csvText }) }),
  feeMembersImportCommit: (csvText, seasonId) => request('/club-admin/fees/members/import/commit', { method: 'POST', body: JSON.stringify({ csv: csvText, season_id: seasonId }) }),
  dirMemberOverlays: (memberId) => request(`/club-admin/directory/people/${memberId}/overlays`),
  dirCommitteePositions: () => request('/club-admin/directory/committee-positions'),
  dirFamilies: () => request('/club-admin/directory/families'),
  dirAssignCommittee: (memberId, positionId) => request(`/club-admin/directory/people/${memberId}/committee`, { method: 'POST', body: JSON.stringify({ position_id: positionId }) }),
  dirRemoveCommittee: (memberId, termId) => request(`/club-admin/directory/people/${memberId}/committee/${termId}`, { method: 'DELETE' }),
  dirCreateFamily: (name) => request('/club-admin/directory/families', { method: 'POST', body: JSON.stringify({ name }) }),
  dirAddToFamily: (memberId, familyId, data = {}) => request(`/club-admin/directory/people/${memberId}/families`, { method: 'POST', body: JSON.stringify({ family_id: familyId, ...data }) }),
  dirRemoveFromFamily: (memberId, familyId) => request(`/club-admin/directory/people/${memberId}/families/${familyId}`, { method: 'DELETE' }),

  // BetterClubManager Roster (core capability, not a paid module)
  rosterAreas: () => request('/club-admin/roster/areas'),
  rosterCreateArea: (data) => request('/club-admin/roster/areas', { method: 'POST', body: JSON.stringify(data) }),
  rosterUpdateArea: (id, data) => request(`/club-admin/roster/areas/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  rosterDeleteArea: (id) => request(`/club-admin/roster/areas/${id}`, { method: 'DELETE' }),
  rosterSeedStarter: () => request('/club-admin/roster/areas/seed-starter', { method: 'POST' }),
  rosterReorderAreas: (areaIds) => request('/club-admin/roster/areas/reorder', { method: 'POST', body: JSON.stringify({ area_ids: areaIds }) }),
  rosterDepartments: () => request('/club-admin/roster/departments'),
  rosterCreateDepartment: (data) => request('/club-admin/roster/departments', { method: 'POST', body: JSON.stringify(data) }),
  rosterUpdateDepartment: (id, data) => request(`/club-admin/roster/departments/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  rosterDeleteDepartment: (id) => request(`/club-admin/roster/departments/${id}`, { method: 'DELETE' }),
  rosterReorderDepartments: (deptIds) => request('/club-admin/roster/departments/reorder', { method: 'POST', body: JSON.stringify({ department_ids: deptIds }) }),
  rosterSeedDepartments: () => request('/club-admin/roster/departments/seed-starter', { method: 'POST' }),
  rosterAddPattern: (areaId, data) => request(`/club-admin/roster/areas/${areaId}/patterns`, { method: 'POST', body: JSON.stringify(data) }),
  rosterDeletePattern: (id) => request(`/club-admin/roster/patterns/${id}`, { method: 'DELETE' }),
  rosterGetSettings: () => request('/club-admin/roster/settings'),
  rosterSetSettings: (data) => request('/club-admin/roster/settings', { method: 'PATCH', body: JSON.stringify(data) }),
  // Everyone rostered on for a day / week / month, with the contacts behind
  // them — what "email everyone rostered this week" resolves to.
  rosterContacts: (scope = 'week', on) =>
    request(`/club-admin/roster/contacts?scope=${scope}${on ? `&on=${on}` : ''}`),
  rosterWeek: (weekStart) => request(`/club-admin/roster/week${weekStart ? '?week_start=' + weekStart : ''}`),
  // Shifts are editable in their own right, not only generated from a pattern.
  rosterCreateShift: (data) =>
    request('/club-admin/roster/shifts', { method: 'POST', body: JSON.stringify(data) }),
  rosterUpdateShift: (id, data) =>
    request(`/club-admin/roster/shifts/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  rosterDeleteShift: (id) => request(`/club-admin/roster/shifts/${id}`, { method: 'DELETE' }),
  rosterMember: (id) => request(`/club-admin/roster/members/${id}`),
  rosterSetAvailability: (id, days) =>
    request(`/club-admin/roster/members/${id}/availability`, { method: 'PUT', body: JSON.stringify({ days }) }),
  rosterHours: (start, end) => request(`/club-admin/roster/hours?start=${start}&end=${end}`),
  rosterAssign: (weekId, shiftId, memberId) => request(`/club-admin/roster/week/${weekId}/assign`, { method: 'POST', body: JSON.stringify({ shift_id: shiftId, member_id: memberId }) }),
  rosterAutofill: (weekId) => request(`/club-admin/roster/week/${weekId}/autofill`, { method: 'POST' }),
  rosterPublish: (weekId) => request(`/club-admin/roster/week/${weekId}/publish`, { method: 'POST' }),
  // Which roles the club is short of, from the shifts nobody has filled.
  rosterShortages: (weeks = 4) => request(`/club-admin/roster/shortages?weeks=${weeks}`),
  rosterReset: (weekId) => request(`/club-admin/roster/week/${weekId}/reset`, { method: 'POST' }),
  // Confirming the roster: check what was worked, then post it to the hours ledger.
  rosterConfirmReview: (weekId) => request(`/club-admin/roster/week/${weekId}/confirm-review`),
  rosterSaveWorkedHours: (weekId, entries) =>
    request(`/club-admin/roster/week/${weekId}/worked-hours`, { method: 'PUT', body: JSON.stringify({ entries }) }),
  rosterConfirm: (weekId, entries) =>
    request(`/club-admin/roster/week/${weekId}/confirm`, { method: 'POST', body: JSON.stringify({ entries }) }),
  rosterUnconfirm: (weekId) => request(`/club-admin/roster/week/${weekId}/unconfirm`, { method: 'POST' }),
  rosterClearConfig: () => request('/club-admin/roster/clear-config', { method: 'POST' }),
  facilityRequests: () => request('/club-admin/facility-requests'),
  facilityRequestCreate: (data) => request('/club-admin/facility-requests', { method: 'POST', body: JSON.stringify(data) }),
  facilityRequestApprove: (id, force) => request(`/club-admin/facility-requests/${id}/approve${force ? '?force=true' : ''}`, { method: 'POST' }),
  facilityRequestDecline: (id) => request(`/club-admin/facility-requests/${id}/decline`, { method: 'POST' }),
  facilityRequestsClear: () => request('/club-admin/facility-requests/clear', { method: 'POST' }),

  // Qualification Management (core capability, not a paid module)
  qualListTypes: (includeInactive) =>
    request(`/club-admin/qualifications/types${includeInactive ? '?include_inactive=true' : ''}`),
  qualCreateType: (data) =>
    request('/club-admin/qualifications/types', { method: 'POST', body: JSON.stringify(data) }),
  qualUpdateType: (id, data) =>
    request(`/club-admin/qualifications/types/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  qualArchiveType: (id) =>
    request(`/club-admin/qualifications/types/${id}`, { method: 'DELETE' }),
  qualSeedStarterTypes: () =>
    request('/club-admin/qualifications/types/seed-starter', { method: 'POST' }),
  qualListMemberQualifications: (memberId) => request(`/club-admin/qualifications/members/${memberId}`),
  qualAddQualification: (data) =>
    request('/club-admin/qualifications/members/qualification', { method: 'POST', body: JSON.stringify(data) }),
  qualUpdateQualification: (id, data) =>
    request(`/club-admin/qualifications/qualification/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  qualDeleteQualification: (id) =>
    request(`/club-admin/qualifications/qualification/${id}`, { method: 'DELETE' }),
  qualExpiringReport: (withinDays) =>
    request(`/club-admin/qualifications/expiring${withinDays ? `?within_days=${withinDays}` : ''}`),

  // Committee Meeting Assistant + AGM elections/voting/motions (core capability,
  // not a paid module — same MANAGE_COMMITTEE cap as the rest of committee.py)
  committeeListAgendaTemplates: () => request('/club-admin/committee/agenda-templates'),
  committeeCreateAgendaTemplate: (data) =>
    request('/club-admin/committee/agenda-templates', { method: 'POST', body: JSON.stringify(data) }),
  committeeUpdateAgendaTemplate: (id, data) =>
    request(`/club-admin/committee/agenda-templates/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  committeeDeleteAgendaTemplate: (id) =>
    request(`/club-admin/committee/agenda-templates/${id}`, { method: 'DELETE' }),
  // The standard AGM and committee agendas, so a club edits rather than starts blank.
  committeeSeedStarterAgendaTemplates: () =>
    request('/club-admin/committee/agenda-templates/seed-starter', { method: 'POST' }),

  committeeListMeetings: (meetingType) =>
    request(`/club-admin/committee/meetings${meetingType ? `?meeting_type=${meetingType}` : ''}`),
  committeeCreateMeeting: (data) =>
    request('/club-admin/committee/meetings', { method: 'POST', body: JSON.stringify(data) }),
  committeeGetMeeting: (id) => request(`/club-admin/committee/meetings/${id}`),
  // One fetch for the live meeting screen: meeting, agenda in order, motions
  // with votes, actions raised, attendance, and who can be marked present.
  committeeMeetingRoom: (id) => request(`/club-admin/committee/meetings/${id}/room`),
  // Returns a draft; it is not saved. The secretary decides what is true.
  committeeDraftMinutes: (id) =>
    request(`/club-admin/committee/meetings/${id}/draft-minutes`, { method: 'POST' }),
  // `sections` is optional and parallel to `ids`: dragging an item under a
  // different heading moves it and re-sections it in the one request.
  committeeReorderAgenda: (meetingId, ids, sections) =>
    request(`/club-admin/committee/meetings/${meetingId}/agenda-items/reorder`,
      { method: 'POST', body: JSON.stringify(sections ? { ids, sections } : { ids }) }),
  committeeReorderMotions: (meetingId, ids) =>
    request(`/club-admin/committee/meetings/${meetingId}/motions/reorder`, { method: 'POST', body: JSON.stringify({ ids }) }),
  committeeUpdateMeeting: (id, data) =>
    request(`/club-admin/committee/meetings/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  committeeDeleteMeeting: (id) =>
    request(`/club-admin/committee/meetings/${id}`, { method: 'DELETE' }),
  committeeSetAttendance: (meetingId, entries) =>
    request(`/club-admin/committee/meetings/${meetingId}/attendance`, { method: 'PUT', body: JSON.stringify({ entries }) }),

  committeeCreateAgendaItem: (meetingId, data) =>
    request(`/club-admin/committee/meetings/${meetingId}/agenda-items`, { method: 'POST', body: JSON.stringify(data) }),
  committeeUpdateAgendaItem: (meetingId, itemId, data) =>
    request(`/club-admin/committee/meetings/${meetingId}/agenda-items/${itemId}`, { method: 'PATCH', body: JSON.stringify(data) }),
  committeeDeleteAgendaItem: (meetingId, itemId) =>
    request(`/club-admin/committee/meetings/${meetingId}/agenda-items/${itemId}`, { method: 'DELETE' }),

  committeeCreateMotion: (meetingId, data) =>
    request(`/club-admin/committee/meetings/${meetingId}/motions`, { method: 'POST', body: JSON.stringify(data) }),
  committeeUpdateMotion: (meetingId, motionId, data) =>
    request(`/club-admin/committee/meetings/${meetingId}/motions/${motionId}`, { method: 'PATCH', body: JSON.stringify(data) }),
  committeeDeleteMotion: (meetingId, motionId) =>
    request(`/club-admin/committee/meetings/${meetingId}/motions/${motionId}`, { method: 'DELETE' }),

  committeeCreateNomination: (meetingId, data) =>
    request(`/club-admin/committee/meetings/${meetingId}/nominations`, { method: 'POST', body: JSON.stringify(data) }),
  committeeUpdateNomination: (meetingId, nominationId, data) =>
    request(`/club-admin/committee/meetings/${meetingId}/nominations/${nominationId}`, { method: 'PATCH', body: JSON.stringify(data) }),
  committeeDeleteNomination: (meetingId, nominationId) =>
    request(`/club-admin/committee/meetings/${meetingId}/nominations/${nominationId}`, { method: 'DELETE' }),

  // Events/Ticketing (core capability, not a paid module) — ClubEvent CRUD
  // itself is committeeListEvents/CreateEvent/UpdateEvent/DeleteEvent above;
  // these are the registration/capacity endpoints on top.
  eventListRegistrations: (eventId) => request(`/club-admin/events/${eventId}/registrations`),
  eventCreateRegistration: (eventId, data) =>
    request(`/club-admin/events/${eventId}/registrations`, { method: 'POST', body: JSON.stringify(data) }),
  eventUpdateRegistration: (eventId, regId, data) =>
    request(`/club-admin/events/${eventId}/registrations/${regId}`, { method: 'PATCH', body: JSON.stringify(data) }),
  eventDeleteRegistration: (eventId, regId) =>
    request(`/club-admin/events/${eventId}/registrations/${regId}`, { method: 'DELETE' }),
  // Public — unauthenticated event view + register (event_id-keyed link)
  publicEventGet: (eventId) => request(`/public/events/${eventId}`),
  publicEventRegister: (eventId, data) =>
    request(`/public/events/${eventId}/register`, { method: 'POST', body: JSON.stringify(data) }),

  // Assets & Facilities (core capability, not a paid module)
  assetsListFacilities: (includeInactive) =>
    request(`/club-admin/assets/facilities${includeInactive ? '?include_inactive=true' : ''}`),
  assetsSeedFacilities: () => request('/club-admin/assets/facilities/seed-starter', { method: 'POST' }),
  assetsSeedItems: () => request('/club-admin/assets/items/seed-starter', { method: 'POST' }),
  assetsCreateFacility: (data) =>
    request('/club-admin/assets/facilities', { method: 'POST', body: JSON.stringify(data) }),
  assetsUpdateFacility: (id, data) =>
    request(`/club-admin/assets/facilities/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  assetsDeleteFacility: (id) =>
    request(`/club-admin/assets/facilities/${id}`, { method: 'DELETE' }),

  assetsListBookings: ({ facilityId, upcomingOnly } = {}) => {
    const qs = new URLSearchParams()
    if (facilityId) qs.set('facility_id', facilityId)
    if (upcomingOnly) qs.set('upcoming_only', 'true')
    const q = qs.toString()
    return request(`/club-admin/assets/bookings${q ? `?${q}` : ''}`)
  },
  assetsCreateBooking: (data) =>
    request('/club-admin/assets/bookings', { method: 'POST', body: JSON.stringify(data) }),
  assetsUpdateBooking: (id, data) =>
    request(`/club-admin/assets/bookings/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  assetsDeleteBooking: (id) =>
    request(`/club-admin/assets/bookings/${id}`, { method: 'DELETE' }),

  assetsListItems: ({ includeInactive, category, status } = {}) => {
    const qs = new URLSearchParams()
    if (includeInactive) qs.set('include_inactive', 'true')
    if (category) qs.set('category', category)
    if (status) qs.set('status', status)
    const q = qs.toString()
    return request(`/club-admin/assets/items${q ? `?${q}` : ''}`)
  },
  assetsCreateItem: (data) =>
    request('/club-admin/assets/items', { method: 'POST', body: JSON.stringify(data) }),
  assetsUpdateItem: (id, data) =>
    request(`/club-admin/assets/items/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  assetsDeleteItem: (id) =>
    request(`/club-admin/assets/items/${id}`, { method: 'DELETE' }),

  // Service and replacement due. Core since migration 279: it used to fire only
  // from BetterMerch, so a club without that module had dates that warned nobody.
  assetsAlerts: () => request('/club-admin/assets/alerts'),
  assetsListMaintenanceLogs: (subjectType, subjectId) =>
    request(`/club-admin/assets/maintenance-logs?subject_type=${subjectType}&subject_id=${subjectId}`),
  assetsCreateMaintenanceLog: (data) =>
    request('/club-admin/assets/maintenance-logs', { method: 'POST', body: JSON.stringify(data) }),
  assetsDeleteMaintenanceLog: (id) =>
    request(`/club-admin/assets/maintenance-logs/${id}`, { method: 'DELETE' }),

  // Member self-service portal — admin-side visibility check (migration 178).
  // No capability required; the real gates sit on the endpoints below.
  memberPortalStatus: () => request('/club-admin/member-portal/status'),

  // Stripe Connect — club-to-member fee payments (migration 178). Gated by
  // MANAGE_FEES + platform_settings.member_portal_enabled_for_org server-side.
  stripeConnectStatus: () => request('/club-admin/stripe-connect/status'),
  stripeConnectConnect: () => request('/club-admin/stripe-connect/connect', { method: 'POST' }),
  stripeConnectRefresh: () => request('/club-admin/stripe-connect/refresh', { method: 'POST' }),
  stripeConnectDashboardLink: () => request('/club-admin/stripe-connect/dashboard-link', { method: 'POST' }),
  stripeConnectDisconnect: () => request('/club-admin/stripe-connect/disconnect', { method: 'POST' }),
  // BetterAdmin > Payments: the club's merchant account (Stripe Connect and/or Square) for taking card payments.
  clubPaymentsStatus: () => request('/club-admin/payments/status'),
  clubPaymentsStripeConnect: () => request('/club-admin/payments/stripe/connect', { method: 'POST' }),
  clubPaymentsStripeRefresh: () => request('/club-admin/payments/stripe/refresh', { method: 'POST' }),
  clubPaymentsStripeDashboard: () => request('/club-admin/payments/stripe/dashboard-link', { method: 'POST' }),
  clubPaymentsStripeDisconnect: () => request('/club-admin/payments/stripe/disconnect', { method: 'POST' }),
  clubPaymentsSquareConnectUrl: () => request('/club-admin/payments/square/connect-url'),
  clubPaymentsSquareLocations: () => request('/club-admin/payments/square/locations'),
  clubPaymentsSquareSetLocation: (locationId, locationName) =>
    request('/club-admin/payments/square/location', { method: 'POST', body: JSON.stringify({ location_id: locationId, location_name: locationName }) }),
  clubPaymentsSquareDisconnect: () => request('/club-admin/payments/square/disconnect', { method: 'POST' }),
  // Card deposits: what each Stripe or Square deposit to the club's bank was made of.
  clubPaymentsDeposits: (params) => {
    const q = new URLSearchParams()
    Object.entries(params || {}).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== '') q.set(k, String(v)) })
    return request(`/club-admin/payments/deposits?${q.toString()}`)
  },
  clubPaymentsDeposit: (id) => request(`/club-admin/payments/deposits/${id}`),
  clubPaymentsDepositsRefresh: () => request('/club-admin/payments/deposits/refresh', { method: 'POST' }),
  // The payments report: every payment the club received, for a period, filterable by name, team and category.
  clubPaymentsReport: (params) => {
    const q = new URLSearchParams()
    Object.entries(params || {}).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== '' && v !== false) q.set(k, String(v)) })
    return request(`/club-admin/payments/report?${q.toString()}`)
  },

  // Public member self-service portal (unauthenticated — magic-link email
  // sign-in, no shared link/PIN). See services/member_portal_auth.py.
  portalStatus: (slug) => request(`/public/member-portal/${slug}/status`),
  portalRequestLink: (slug, email) =>
    request(`/public/member-portal/${slug}/request-link`, { method: 'POST', body: JSON.stringify({ email }) }),
  portalVerify: (slug, token) =>
    request(`/public/member-portal/${slug}/verify?token=${encodeURIComponent(token)}`),
  portalMe: (slug) => request(`/public/member-portal/${slug}/me`),
  portalUpdateMe: (slug, data) =>
    request(`/public/member-portal/${slug}/me`, { method: 'PATCH', body: JSON.stringify(data) }),
  portalLogout: (slug) => request(`/public/member-portal/${slug}/logout`, { method: 'POST' }),
  portalPay: (slug, kind) =>
    request(`/public/member-portal/${slug}/pay`, { method: 'POST', body: JSON.stringify({ kind }) }),

  // Merch storefront — admin (migration 179). Gated by MANAGE_MERCH + merch
  // module + platform_settings.merch_storefront_enabled_for_org.
  merchStorefrontStatus: () => request('/club-admin/merch/storefront-status'),
  merchListOrders: (status) => request(`/club-admin/merch/orders${status ? `?status=${status}` : ''}`),
  merchUpdateOrder: (id, status) =>
    request(`/club-admin/merch/orders/${id}`, { method: 'PATCH', body: JSON.stringify({ status }) }),

  // Teamwear ordering (BetterAdmin > Stock > Teamwear). See routers/teamwear.py.
  twSettings: () => request('/club-admin/teamwear/settings'),
  twSaveSettings: (patch) => request('/club-admin/teamwear/settings', { method: 'PATCH', body: JSON.stringify(patch) }),
  twRange: () => request('/club-admin/teamwear/range'),
  twCreateProduct: (data) => request('/club-admin/teamwear/range', { method: 'POST', body: JSON.stringify(data) }),
  twUpdateProduct: (id, patch) => request(`/club-admin/teamwear/range/${id}`, { method: 'PATCH', body: JSON.stringify(patch) }),
  twLinkProduct: (id) => request(`/club-admin/teamwear/range/${id}/link`, { method: 'POST' }),
  twUnlinkProduct: (id) => request(`/club-admin/teamwear/range/${id}`, { method: 'DELETE' }),
  twUploadImage: (id, file) => uploadFile(`/club-admin/teamwear/range/${id}/images`, file),
  twDeleteImage: (imageId) => request(`/club-admin/teamwear/images/${imageId}`, { method: 'DELETE' }),
  twCampaigns: () => request('/club-admin/teamwear/campaigns'),
  twCreateCampaign: (data) => request('/club-admin/teamwear/campaigns', { method: 'POST', body: JSON.stringify(data) }),
  twCampaign: (id) => request(`/club-admin/teamwear/campaigns/${id}`),
  twUpdateCampaign: (id, patch) => request(`/club-admin/teamwear/campaigns/${id}`, { method: 'PATCH', body: JSON.stringify(patch) }),
  twSetItemPrice: (id, productId, price) =>
    request(`/club-admin/teamwear/campaigns/${id}/items/${productId}/price`, { method: 'PUT', body: JSON.stringify({ price }) }),
  twLaunchPreview: (id) => request(`/club-admin/teamwear/campaigns/${id}/launch-preview`),
  twLaunch: (id, sendEmail) =>
    request(`/club-admin/teamwear/campaigns/${id}/launch`, { method: 'POST', body: JSON.stringify({ send_email: !!sendEmail }) }),
  // `to` '' sends a test to yourself; null emails the club's players.
  twLaunchEmail: (id, to) =>
    request(`/club-admin/teamwear/campaigns/${id}/launch-email`, { method: 'POST', body: JSON.stringify({ to }) }),
  twClose: (id) => request(`/club-admin/teamwear/campaigns/${id}/close`, { method: 'POST' }),
  twReopen: (id, closesAt) =>
    request(`/club-admin/teamwear/campaigns/${id}/reopen`, { method: 'POST', body: JSON.stringify({ closes_at: closesAt }) }),
  twCancel: (id) => request(`/club-admin/teamwear/campaigns/${id}/cancel`, { method: 'POST' }),
  twComplete: (id) => request(`/club-admin/teamwear/campaigns/${id}/complete`, { method: 'POST' }),
  twEmails: (id) => request(`/club-admin/teamwear/campaigns/${id}/emails`),
  twAddOrder: (id, body) => request(`/club-admin/teamwear/campaigns/${id}/orders`, { method: 'POST', body: JSON.stringify(body) }),
  twStockOrders: () => request('/club-admin/teamwear/stock-orders'),
  twAddStockOrder: (body) => request('/club-admin/teamwear/stock-orders', { method: 'POST', body: JSON.stringify(body) }),
  twOrder: (id) => request(`/club-admin/teamwear/orders/${id}`),
  twUpdateOrder: (id, patch) => request(`/club-admin/teamwear/orders/${id}`, { method: 'PATCH', body: JSON.stringify(patch) }),
  twAddLines: (id, lines) => request(`/club-admin/teamwear/orders/${id}/lines`, { method: 'POST', body: JSON.stringify({ lines }) }),
  twUpdateLine: (id, patch) => request(`/club-admin/teamwear/lines/${id}`, { method: 'PATCH', body: JSON.stringify(patch) }),
  twRemind: (id) => request(`/club-admin/teamwear/orders/${id}/remind`, { method: 'POST' }),
  twResendPaymentRequest: (id) => request(`/club-admin/teamwear/orders/${id}/payment-request`, { method: 'POST' }),
  twFindPlayers: (q) => request(`/club-admin/teamwear/players?q=${encodeURIComponent(q)}`),
  twAnswerChange: (id, status, response) =>
    request(`/club-admin/teamwear/changes/${id}`, { method: 'POST', body: JSON.stringify({ status, response }) }),
  twTriage: (id) => request(`/club-admin/teamwear/campaigns/${id}/triage`),
  twDecision: (id, productId, decision, note) =>
    request(`/club-admin/teamwear/campaigns/${id}/triage/${productId}`, { method: 'PUT', body: JSON.stringify({ decision, note }) }),
  twTopups: (id, productId, byVariant) =>
    request(`/club-admin/teamwear/campaigns/${id}/triage/${productId}/topups`, { method: 'PUT', body: JSON.stringify({ by_variant: byVariant }) }),
  twSuggestTopups: (id, productId) => request(`/club-admin/teamwear/campaigns/${id}/triage/${productId}/suggest`, { method: 'POST' }),
  twApprove: (id, approvedOn, note) =>
    request(`/club-admin/teamwear/campaigns/${id}/approval`, { method: 'POST', body: JSON.stringify({ approved_on: approvedOn, note }) }),
  twUnapprove: (id) => request(`/club-admin/teamwear/campaigns/${id}/approval`, { method: 'DELETE' }),
  twPaymentRequests: (id) => request(`/club-admin/teamwear/campaigns/${id}/payment-requests`, { method: 'POST' }),
  twPayments: (id) => request(`/club-admin/teamwear/campaigns/${id}/payments`),
  twAddPayment: (orderId, body) => request(`/club-admin/teamwear/orders/${orderId}/payments`, { method: 'POST', body: JSON.stringify(body) }),
  twVoidPayment: (id, reason) => request(`/club-admin/teamwear/payments/${id}/void`, { method: 'POST', body: JSON.stringify({ reason }) }),
  twBankPreview: (file, campaignId) => {
    const form = new FormData()
    form.append('file', file)
    if (campaignId) form.append('campaign_id', campaignId)
    return postForm('/club-admin/teamwear/payments/bank/preview', form)
  },
  twBankCommit: (rows) => request('/club-admin/teamwear/payments/bank/commit', { method: 'POST', body: JSON.stringify({ rows }) }),
  twExportStatus: (id) => request(`/club-admin/teamwear/campaigns/${id}/export`),
  twExportLock: (id) => request(`/club-admin/teamwear/campaigns/${id}/export`, { method: 'POST' }),
  twExportDownload: async (id) => {
    const res = await fetch(`${BASE}/club-admin/teamwear/campaigns/${id}/export.xlsx`, { credentials: 'include' })
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || `Download failed (${res.status})`)
    const name = /filename="([^"]+)"/.exec(res.headers.get('content-disposition') || '')?.[1] || 'teamwear-order.xlsx'
    const url = URL.createObjectURL(await res.blob())
    const a = document.createElement('a'); a.href = url; a.download = name
    document.body.appendChild(a); a.click(); a.remove()
    setTimeout(() => URL.revokeObjectURL(url), 2000)
  },
  twReceived: (id) => request(`/club-admin/teamwear/campaigns/${id}/received`, { method: 'POST' }),
  twArrivalEmail: (id, orderIds) =>
    request(`/club-admin/teamwear/campaigns/${id}/arrival-email`, { method: 'POST', body: JSON.stringify({ order_ids: orderIds || null }) }),

  // Teamwear on the Player Dashboard (the Kit page). See routers/public_teamwear.py.
  kitGet: (token, query = '') => request(`/public/availability/${token}/kit${query}`),
  kitPlace: (token, body) => request(`/public/availability/${token}/kit/orders`, { method: 'POST', body: JSON.stringify(body) }),
  kitEdit: (token, orderId, body) =>
    request(`/public/availability/${token}/kit/orders/${orderId}`, { method: 'PUT', body: JSON.stringify(body) }),
  kitCancel: (token, orderId) => request(`/public/availability/${token}/kit/orders/${orderId}/cancel`, { method: 'POST' }),
  kitChange: (token, orderId, message) =>
    request(`/public/availability/${token}/kit/orders/${orderId}/change`, { method: 'POST', body: JSON.stringify({ message }) }),
  kitPay: (token, orderId, provider) => request(`/public/availability/${token}/kit/orders/${orderId}/pay/${provider}`, { method: 'POST' }),
  kitNumberCheck: (token, number, wearerId, campaignId) => {
    const q = new URLSearchParams({ number })
    if (wearerId) q.set('wearer_player_id', wearerId)
    if (campaignId) q.set('campaign_id', campaignId)
    return request(`/public/availability/${token}/kit/number-check?${q}`)
  },

  // Merch storefront — public (unauthenticated). See routers/public_merch_store.py.
  shopStatus: (slug) => request(`/public/merch-store/${slug}/status`),
  shopCatalogue: (slug) => request(`/public/merch-store/${slug}/catalogue`),
  shopCheckout: (slug, data) =>
    request(`/public/merch-store/${slug}/checkout`, { method: 'POST', body: JSON.stringify(data) }),

  // Club Diary — annual/recurring compliance & maintenance task calendar
  // (core capability, not a paid module).
  diaryListCategories: () => request('/club-admin/club-diary/categories'),
  diaryCreateCategory: (name) =>
    request('/club-admin/club-diary/categories', { method: 'POST', body: JSON.stringify({ name }) }),
  diaryUpdateCategory: (id, data) =>
    request(`/club-admin/club-diary/categories/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  diaryDeleteCategory: (id) =>
    request(`/club-admin/club-diary/categories/${id}`, { method: 'DELETE' }),
  diaryListDefinitions: (includeInactive) =>
    request(`/club-admin/club-diary/definitions${includeInactive ? '?include_inactive=true' : ''}`),
  diaryCreateDefinition: (data) =>
    request('/club-admin/club-diary/definitions', { method: 'POST', body: JSON.stringify(data) }),
  diaryUpdateDefinition: (id, data) =>
    request(`/club-admin/club-diary/definitions/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  diaryArchiveDefinition: (id) =>
    request(`/club-admin/club-diary/definitions/${id}`, { method: 'DELETE' }),
  diarySeedStarterDefinitions: () =>
    request('/club-admin/club-diary/definitions/seed-starter', { method: 'POST' }),
  diaryDefinitionHistory: (id) => request(`/club-admin/club-diary/definitions/${id}/history`),
  diaryBoard: () => request('/club-admin/club-diary/board'),
  diaryUpdateOccurrence: (id, data) =>
    request(`/club-admin/club-diary/occurrences/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  diarySeedStarterCategories: () =>
    request('/club-admin/club-diary/categories/seed-starter', { method: 'POST' }),
  diaryAddDependency: (definitionId, dependsOnId) =>
    request(`/club-admin/club-diary/definitions/${definitionId}/dependencies`, { method: 'POST', body: JSON.stringify({ depends_on_definition_id: dependsOnId }) }),
  diaryRemoveDependency: (definitionId, dependsOnId) =>
    request(`/club-admin/club-diary/definitions/${definitionId}/dependencies/${dependsOnId}`, { method: 'DELETE' }),
  diarySeasonYears: () => request('/club-admin/club-diary/season-years'),
  diaryGenerateSeason: (year) =>
    request(`/club-admin/club-diary/season/${year}/generate`, { method: 'POST' }),
  diarySeasonPlan: (year) => request(`/club-admin/club-diary/season/${year}`),

  // Role Programs — what a role entails (assembled on read) + its measurable
  // handover checklist. Duties are edited as Club Diary tasks tagged to the role.
  rpProgram: (roleId) => request(`/club-admin/role-programs/roles/${roleId}/program`),
  rpListHandovers: (opts = {}) => {
    const p = new URLSearchParams()
    if (opts.roleId) p.set('role_id', opts.roleId)
    if (opts.status) p.set('status', opts.status)
    const qs = p.toString()
    return request(`/club-admin/role-programs/handovers${qs ? `?${qs}` : ''}`)
  },
  rpCreateHandover: (data) =>
    request('/club-admin/role-programs/handovers', { method: 'POST', body: JSON.stringify(data) }),
  rpHandover: (id) => request(`/club-admin/role-programs/handovers/${id}`),
  rpUpdateHandover: (id, data) =>
    request(`/club-admin/role-programs/handovers/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  rpReseedHandover: (id) =>
    request(`/club-admin/role-programs/handovers/${id}/reseed`, { method: 'POST' }),
  rpDeleteHandover: (id) =>
    request(`/club-admin/role-programs/handovers/${id}`, { method: 'DELETE' }),
  rpAddItem: (id, data) =>
    request(`/club-admin/role-programs/handovers/${id}/items`, { method: 'POST', body: JSON.stringify(data) }),
  rpUpdateItem: (id, itemId, data) =>
    request(`/club-admin/role-programs/handovers/${id}/items/${itemId}`, { method: 'PATCH', body: JSON.stringify(data) }),
  rpDeleteItem: (id, itemId) =>
    request(`/club-admin/role-programs/handovers/${id}/items/${itemId}`, { method: 'DELETE' }),

  // Shared member/person picker across BetterClubManager (all org members).
  feeAllMembers: () => request('/club-admin/fees/all-members'),
  // Type-to-search across everyone in the club, members and not-yet-enrolled
  // players alike. Used instead of shipping a whole roster to draw a dropdown.
  searchClubPeople: (q, limit) =>
    request(`/club-admin/fees/people/search?q=${encodeURIComponent(q)}${limit ? `&limit=${limit}` : ''}`),

  // Roles & Activities taxonomy (core capability, shared by Volunteers + Qualifications)
  raRoleTypes: (includeInactive) =>
    request(`/club-admin/roles-activities/role-types${includeInactive ? '?include_inactive=true' : ''}`),
  raCreateRoleType: (data) =>
    request('/club-admin/roles-activities/role-types', { method: 'POST', body: JSON.stringify(data) }),
  raUpdateRoleType: (id, data) =>
    request(`/club-admin/roles-activities/role-types/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  raArchiveRoleType: (id) =>
    request(`/club-admin/roles-activities/role-types/${id}`, { method: 'DELETE' }),
  raSeedRoleTypes: () =>
    request('/club-admin/roles-activities/role-types/seed-starter', { method: 'POST' }),
  // opts: { includeInactive, committee } (committee true|false filters by kind)
  raRoles: (opts = {}) => {
    const qs = new URLSearchParams()
    if (opts.includeInactive) qs.set('include_inactive', 'true')
    if (opts.committee === true) qs.set('committee', 'true')
    if (opts.committee === false) qs.set('committee', 'false')
    const q = qs.toString()
    return request(`/club-admin/roles-activities/roles${q ? `?${q}` : ''}`)
  },
  raCreateRole: (data) =>
    request('/club-admin/roles-activities/roles', { method: 'POST', body: JSON.stringify(data) }),
  raUpdateRole: (id, data) =>
    request(`/club-admin/roles-activities/roles/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  raArchiveRole: (id) =>
    request(`/club-admin/roles-activities/roles/${id}`, { method: 'DELETE' }),
  raSeedRoles: (committee) =>
    request(`/club-admin/roles-activities/roles/seed-starter${committee ? '?committee=true' : ''}`, { method: 'POST' }),
  raActivityTypes: (includeInactive) =>
    request(`/club-admin/roles-activities/activity-types${includeInactive ? '?include_inactive=true' : ''}`),
  raCreateActivityType: (data) =>
    request('/club-admin/roles-activities/activity-types', { method: 'POST', body: JSON.stringify(data) }),
  raUpdateActivityType: (id, data) =>
    request(`/club-admin/roles-activities/activity-types/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  raArchiveActivityType: (id) =>
    request(`/club-admin/roles-activities/activity-types/${id}`, { method: 'DELETE' }),
  raSeedActivityTypes: () =>
    request('/club-admin/roles-activities/activity-types/seed-starter', { method: 'POST' }),
  raActivities: (includeInactive) =>
    request(`/club-admin/roles-activities/activities${includeInactive ? '?include_inactive=true' : ''}`),
  raCreateActivity: (data) =>
    request('/club-admin/roles-activities/activities', { method: 'POST', body: JSON.stringify(data) }),
  raUpdateActivity: (id, data) =>
    request(`/club-admin/roles-activities/activities/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  raArchiveActivity: (id) =>
    request(`/club-admin/roles-activities/activities/${id}`, { method: 'DELETE' }),
  raSeedActivities: () =>
    request('/club-admin/roles-activities/activities/seed-starter', { method: 'POST' }),

  // Event types (club-defined catalogue + starter sets)
  eventListTypes: (includeInactive) =>
    request(`/club-admin/events/event-types${includeInactive ? '?include_inactive=true' : ''}`),
  eventCreateType: (data) =>
    request('/club-admin/events/event-types', { method: 'POST', body: JSON.stringify(data) }),
  eventUpdateType: (id, data) =>
    request(`/club-admin/events/event-types/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  eventArchiveType: (id) =>
    request(`/club-admin/events/event-types/${id}`, { method: 'DELETE' }),
  eventSeedTypes: (committeeOnly) =>
    request(`/club-admin/events/event-types/seed-starter${committeeOnly ? '?committee_only=true' : ''}`, { method: 'POST' }),

  // Club admin — Membership Types (migration 175) — the cross-season
  // catalogue a member's membership_type_id points at.
  feeListMembershipTypes: (includeInactive) =>
    request(`/club-admin/fees/membership-types${includeInactive ? '?include_inactive=true' : ''}`),
  feeCreateMembershipType: (data) =>
    request('/club-admin/fees/membership-types', { method: 'POST', body: JSON.stringify(data) }),
  feeUpdateMembershipType: (id, data) =>
    request(`/club-admin/fees/membership-types/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  feeArchiveMembershipType: (id) =>
    request(`/club-admin/fees/membership-types/${id}`, { method: 'DELETE' }),
  feeSeedStarterMembershipTypes: () =>
    request('/club-admin/fees/membership-types/seed-starter', { method: 'POST' }),

  // Club admin — fees (Phase 1)
  feeListSchedule: (seasonId) => request(`/club-admin/fees/schedule?season_id=${seasonId}`),
  feeCreateSchedule: (data) =>
    request('/club-admin/fees/schedule', { method: 'POST', body: JSON.stringify(data) }),
  feeUpdateSchedule: (id, data) =>
    request(`/club-admin/fees/schedule/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  feeDeleteSchedule: (id) =>
    request(`/club-admin/fees/schedule/${id}`, { method: 'DELETE' }),
  feeSeedDefaults: (seasonId) =>
    request(`/club-admin/fees/schedule/seed-defaults?season_id=${seasonId}`, { method: 'POST' }),
  feeCopySchedule: (seasonId, fromSeasonId) =>
    request('/club-admin/fees/schedule/copy-from', {
      method: 'POST',
      body: JSON.stringify({ season_id: seasonId, from_season_id: fromSeasonId }),
    }),
  feeListGrades: (seasonId) => request(`/club-admin/fees/grades?season_id=${seasonId}`),
  feeSetGradeFormat: (gradeId, feeFormat) =>
    request(`/club-admin/fees/grades/${gradeId}`, {
      method: 'PATCH',
      body: JSON.stringify({ fee_format: feeFormat }),
    }),
  feeListMembers: (seasonId) => request(`/club-admin/fees/members?season_id=${seasonId}`),
  feeCreateMember: (data) =>
    request('/club-admin/fees/members', { method: 'POST', body: JSON.stringify(data) }),
  feeEnrollMember: (data) =>
    request('/club-admin/fees/members/enroll', { method: 'POST', body: JSON.stringify(data) }),
  feeGetMember: (memberId, seasonId) =>
    request(`/club-admin/fees/members/${memberId}?season_id=${seasonId}`),
  feePatchMember: (memberId, data) =>
    request(`/club-admin/fees/members/${memberId}`, { method: 'PATCH', body: JSON.stringify(data) }),
  feePatchMemberSeason: (memberId, data) =>
    request(`/club-admin/fees/members/${memberId}/season`, { method: 'PATCH', body: JSON.stringify(data) }),
  feeRemoveMemberSeason: (memberId, seasonId) =>
    request(`/club-admin/fees/members/${memberId}/season?season_id=${seasonId}`, { method: 'DELETE' }),
  feePatchMatchDay: (entryId, data) =>
    request(`/club-admin/fees/match-days/${entryId}`, { method: 'PATCH', body: JSON.stringify(data) }),
  feeRecompute: (seasonId) =>
    request(`/club-admin/fees/recompute?season_id=${seasonId}`, { method: 'POST' }),
  // Payments
  feeListPayments: ({ seasonId, memberSeasonId, kind } = {}) => {
    const p = new URLSearchParams()
    if (seasonId) p.set('season_id', seasonId)
    if (memberSeasonId) p.set('member_season_id', memberSeasonId)
    if (kind) p.set('kind', kind)
    return request(`/club-admin/fees/payments?${p}`)
  },
  feeCreatePayment: (data) =>
    request('/club-admin/fees/payments', { method: 'POST', body: JSON.stringify(data) }),
  feeUpdatePayment: (id, data) =>
    request(`/club-admin/fees/payments/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  feeDeletePayment: (id) =>
    request(`/club-admin/fees/payments/${id}`, { method: 'DELETE' }),
  // Reports
  feeReportSummary: (seasonId) =>
    request(`/club-admin/fees/reports/summary?season_id=${seasonId}`),
  feeReportNonFinancial: (seasonId) =>
    request(`/club-admin/fees/reports/non-financial?season_id=${seasonId}`),
  feeReportCashflow: (seasonId) =>
    request(`/club-admin/fees/reports/cashflow?season_id=${seasonId}`),
  feeReportExportUrl: (seasonId) =>
    `${BASE}/club-admin/fees/reports/export?season_id=${seasonId}`,
  // Phase 3 — rollover, bulk tier, CSV import
  feeRollover: (seasonId, fromSeasonId, includeLeftClub = false) =>
    request('/club-admin/fees/rollover', {
      method: 'POST',
      body: JSON.stringify({ season_id: seasonId, from_season_id: fromSeasonId, include_left_club: includeLeftClub }),
    }),
  feeRolloverUndo: (seasonId) =>
    request('/club-admin/fees/rollover/undo', {
      method: 'POST',
      body: JSON.stringify({ season_id: seasonId }),
    }),
  feeBulkSetTier: (seasonId, memberIds, feeScheduleId) =>
    request('/club-admin/fees/members/bulk-tier', {
      method: 'POST',
      body: JSON.stringify({ season_id: seasonId, member_ids: memberIds, fee_schedule_id: feeScheduleId || null }),
    }),
  feeImportPreview: (seasonId, file, { defaultKind = 'membership', defaultMethod = 'EFT' } = {}) => {
    const form = new FormData()
    form.append('season_id', seasonId)
    form.append('file', file)
    form.append('default_kind', defaultKind)
    form.append('default_method', defaultMethod)
    return fetch(`${BASE}/club-admin/fees/payments/import/preview`, {
      method: 'POST', body: form, credentials: 'include',
    }).then(async res => {
      if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: statusMessage(res) }))
        throw new Error(typeof err.detail === 'string' ? err.detail : `HTTP ${res.status}`)
      }
      return res.json()
    })
  },
  feeImportCommit: (items) =>
    request('/club-admin/fees/payments/import/commit', {
      method: 'POST', body: JSON.stringify({ items }),
    }),
  // Square import (reuses BetterMerch's Square connection)
  feeSquareStatus: () => request('/club-admin/fees/square/status'),
  feeSquareSettings: (data) =>
    request('/club-admin/fees/square/settings', { method: 'POST', body: JSON.stringify(data) }),
  feeSquarePreview: (seasonId) =>
    request(`/club-admin/fees/square/preview?season_id=${seasonId}`, { method: 'POST' }),
  feeSquareCommit: (items) =>
    request('/club-admin/fees/square/commit', { method: 'POST', body: JSON.stringify({ items }) }),
  feeSquareDismiss: (data) =>
    request('/club-admin/fees/square/dismiss', { method: 'POST', body: JSON.stringify(data) }),
  // Xero import (own OAuth connection, owned entirely by BetterFees)
  feeXeroStatus: () => request('/club-admin/fees/xero/status'),
  feeXeroConnectUrl: () => request('/club-admin/fees/xero/connect-url'),
  feeXeroTenants: () => request('/club-admin/fees/xero/tenants'),
  feeXeroSetTenant: (tenantId, tenantName) =>
    request('/club-admin/fees/xero/tenant', { method: 'POST', body: JSON.stringify({ tenant_id: tenantId, tenant_name: tenantName }) }),
  feeXeroBankAccounts: () => request('/club-admin/fees/xero/bank-accounts'),
  feeXeroSetBankAccount: (bankAccountId, bankAccountName) =>
    request('/club-admin/fees/xero/bank-account', { method: 'POST', body: JSON.stringify({ bank_account_id: bankAccountId, bank_account_name: bankAccountName }) }),
  feeXeroSettings: (data) =>
    request('/club-admin/fees/xero/settings', { method: 'POST', body: JSON.stringify(data) }),
  feeXeroPreview: (seasonId) =>
    request(`/club-admin/fees/xero/preview?season_id=${seasonId}`, { method: 'POST' }),
  feeXeroCommit: (items) =>
    request('/club-admin/fees/xero/commit', { method: 'POST', body: JSON.stringify({ items }) }),
  feeXeroDismiss: (data) =>
    request('/club-admin/fees/xero/dismiss', { method: 'POST', body: JSON.stringify(data) }),
  feeXeroDisconnect: () => request('/club-admin/fees/xero/disconnect', { method: 'POST' }),
  // ─── BetterMerch (BetterAdmin module) — club stock register ─────────────────
  merchOverview: () => request('/club-admin/merch/overview'),
  merchAlerts: () => request('/club-admin/merch/alerts'),
  merchListProducts: ({ category, categoryId, q, includeInactive } = {}) => {
    const p = new URLSearchParams()
    if (category) p.set('category', category)
    if (categoryId) p.set('category_id', categoryId)
    if (q) p.set('q', q)
    if (includeInactive) p.set('include_inactive', 'true')
    const qs = p.toString()
    return request(`/club-admin/merch/products${qs ? `?${qs}` : ''}`)
  },
  merchListCategories: () => request('/club-admin/merch/categories'),
  merchSeedCategories: () => request('/club-admin/merch/categories/seed-defaults', { method: 'POST' }),
  merchCreateCategory: (data) =>
    request('/club-admin/merch/categories', { method: 'POST', body: JSON.stringify(data) }),
  merchRenameCategory: (id, data) =>
    request(`/club-admin/merch/categories/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  merchDeleteCategory: (id) =>
    request(`/club-admin/merch/categories/${id}`, { method: 'DELETE' }),
  merchGetProduct: (id) => request(`/club-admin/merch/products/${id}`),
  merchCreateProduct: (data) =>
    request('/club-admin/merch/products', { method: 'POST', body: JSON.stringify(data) }),
  merchUpdateProduct: (id, data) =>
    request(`/club-admin/merch/products/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  merchDeleteProduct: (id) =>
    request(`/club-admin/merch/products/${id}`, { method: 'DELETE' }),
  merchAddVariant: (productId, data) =>
    request(`/club-admin/merch/products/${productId}/variants`, { method: 'POST', body: JSON.stringify(data) }),
  merchUpdateVariant: (id, data) =>
    request(`/club-admin/merch/variants/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  merchDeleteVariant: (id) =>
    request(`/club-admin/merch/variants/${id}`, { method: 'DELETE' }),
  merchListMovements: ({ variantId, productId, playerId, kind, unpaidOnly, limit } = {}) => {
    const p = new URLSearchParams()
    if (variantId) p.set('variant_id', variantId)
    if (productId) p.set('product_id', productId)
    if (playerId) p.set('player_id', playerId)
    if (kind) p.set('kind', kind)
    if (unpaidOnly) p.set('unpaid_only', 'true')
    if (limit) p.set('limit', String(limit))
    const qs = p.toString()
    return request(`/club-admin/merch/movements${qs ? `?${qs}` : ''}`)
  },
  merchRecordMovement: (data) =>
    request('/club-admin/merch/movements', { method: 'POST', body: JSON.stringify(data) }),
  merchUpdateMovement: (id, data) =>
    request(`/club-admin/merch/movements/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  merchDeleteMovement: (id) =>
    request(`/club-admin/merch/movements/${id}`, { method: 'DELETE' }),
  // Equipment left this module with migration 279 — it is an asset, not stock.
  // The register is `assetsList/Create/Update/DeleteItem` below, in core.
  merchSearchPlayers: (q) =>
    request(`/club-admin/merch/players${q ? `?q=${encodeURIComponent(q)}` : ''}`),
  merchPlayer: (playerId) => request(`/club-admin/merch/players/${playerId}/merch`),
  merchReportSummary: () => request('/club-admin/merch/reports/summary'),
  merchExportUrl: () => `${BASE}/club-admin/merch/reports/export`,
  merchDashboard: (days = 90) => request(`/club-admin/merch/dashboard?days=${days}`),
  merchExportWorkbookUrl: (days = 90) => `${BASE}/club-admin/merch/reports/export-workbook?days=${days}`,
  merchExportMovementsUrl: (days = 0) => `${BASE}/club-admin/merch/reports/export-movements?days=${days}`,
  // BetterMerch — Square POS integration
  merchSquareStatus: () => request('/club-admin/merch/square/status'),
  merchSquareConnectUrl: () => request('/club-admin/merch/square/connect-url'),
  merchSquareLocations: () => request('/club-admin/merch/square/locations'),
  merchSquareSetLocation: (locationId, locationName) =>
    request('/club-admin/merch/square/location', { method: 'POST', body: JSON.stringify({ location_id: locationId, location_name: locationName }) }),
  merchSquareSettings: (data) =>
    request('/club-admin/merch/square/settings', { method: 'POST', body: JSON.stringify(data) }),
  merchSquareSync: () => request('/club-admin/merch/square/sync', { method: 'POST' }),
  merchSquareDisconnect: () => request('/club-admin/merch/square/disconnect', { method: 'POST' }),
  // ─── BetterCRM — club-scope (BetterAdmin module) ─────────────────────────────
  // Pipelines are opt-in "trackers" a club adds from a preset catalogue
  // (Sponsors/Grants/Alumni & Fundraising) or builds fully custom — see
  // services/crm.py's PIPELINE_TEMPLATES. Nothing is auto-seeded.
  crmTrackerCatalogue: () => request('/club-admin/crm/trackers'),
  crmActiveTrackers: () => request('/club-admin/crm/trackers/active'),
  crmAddTracker: (data) => request('/club-admin/crm/trackers', { method: 'POST', body: JSON.stringify(data) }),
  crmRemoveTracker: (pipelineId) => request(`/club-admin/crm/trackers/${pipelineId}`, { method: 'DELETE' }),
  crmReactivateTracker: (pipelineId) => request(`/club-admin/crm/trackers/${pipelineId}/reactivate`, { method: 'POST' }),
  crmPipelineBoard: (pipelineId) => request(`/club-admin/crm/pipelines/${pipelineId}/board`),
  crmStages: (pipelineId) => request(`/club-admin/crm/pipelines/${pipelineId}/stages`),
  crmAddStage: (pipelineId, data) => request(`/club-admin/crm/pipelines/${pipelineId}/stages`, { method: 'POST', body: JSON.stringify(data) }),
  crmUpdateStage: (stageId, data) => request(`/club-admin/crm/stages/${stageId}`, { method: 'PATCH', body: JSON.stringify(data) }),
  crmDeleteStage: (stageId) => request(`/club-admin/crm/stages/${stageId}`, { method: 'DELETE' }),
  crmListDeals: (pipelineId, { status, includeArchived } = {}) => {
    const p = new URLSearchParams()
    if (status) p.set('status', status)
    if (includeArchived) p.set('include_archived', 'true')
    const qs = p.toString()
    return request(`/club-admin/crm/pipelines/${pipelineId}/deals${qs ? `?${qs}` : ''}`)
  },
  crmCreateDeal: (pipelineId, data) => request(`/club-admin/crm/pipelines/${pipelineId}/deals`, { method: 'POST', body: JSON.stringify(data) }),
  crmGetDeal: (id) => request(`/club-admin/crm/deals/${id}`),
  crmUpdateDeal: (id, data) => request(`/club-admin/crm/deals/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  crmMoveDealStage: (id, data) => request(`/club-admin/crm/deals/${id}/stage`, { method: 'POST', body: JSON.stringify(data) }),
  crmCloseDeal: (id, data) => request(`/club-admin/crm/deals/${id}/close`, { method: 'POST', body: JSON.stringify(data) }),
  crmArchiveDeal: (id) => request(`/club-admin/crm/deals/${id}`, { method: 'DELETE' }),
  crmDeleteDealPermanent: (id) => request(`/club-admin/crm/deals/${id}/permanent`, { method: 'DELETE' }),
  crmListActivities: (dealId) => request(`/club-admin/crm/deals/${dealId}/activities`),
  crmAddActivity: (dealId, data) => request(`/club-admin/crm/deals/${dealId}/activities`, { method: 'POST', body: JSON.stringify(data) }),
  crmPinActivity: (dealId, activityId, pinned) => request(`/club-admin/crm/deals/${dealId}/activities/${activityId}`, { method: 'PATCH', body: JSON.stringify({ pinned }) }),
  crmListDealContacts: (dealId) => request(`/club-admin/crm/deals/${dealId}/contacts`),
  crmLinkContact: (dealId, data) => request(`/club-admin/crm/deals/${dealId}/contacts`, { method: 'POST', body: JSON.stringify(data) }),
  crmUnlinkContact: (dealId, personId) => request(`/club-admin/crm/deals/${dealId}/contacts/${personId}`, { method: 'DELETE' }),
  crmSetPointOfContact: (dealId, data) => request(`/club-admin/crm/deals/${dealId}/point-of-contact`, { method: 'POST', body: JSON.stringify(data) }),
  crmListPeople: (q) => request(`/club-admin/crm/people${q ? `?q=${encodeURIComponent(q)}` : ''}`),
  crmCreatePerson: (data) => request('/club-admin/crm/people', { method: 'POST', body: JSON.stringify(data) }),
  crmUpdatePerson: (id, data) => request(`/club-admin/crm/people/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  superCrmUpdatePerson: (id, data) => request(`/club-admin/super/crm/people/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  crmAddPersonRole: (id, data) => request(`/club-admin/crm/people/${id}/roles`, { method: 'POST', body: JSON.stringify(data) }),
  // ─── BetterCRM — platform scope (BetterCricket's own sales pipeline) ────────
  superCrmPipeline: () => request('/club-admin/super/crm/pipeline'),
  superCrmStages: () => request('/club-admin/super/crm/stages'),
  superCrmAddStage: (_pipelineId, data) => request('/club-admin/super/crm/stages', { method: 'POST', body: JSON.stringify(data) }),
  superCrmUpdateStage: (stageId, data) => request(`/club-admin/super/crm/stages/${stageId}`, { method: 'PATCH', body: JSON.stringify(data) }),
  superCrmDeleteStage: (stageId) => request(`/club-admin/super/crm/stages/${stageId}`, { method: 'DELETE' }),
  superCrmListDeals: ({ status, includeArchived } = {}) => {
    const p = new URLSearchParams()
    if (status) p.set('status', status)
    if (includeArchived) p.set('include_archived', 'true')
    const qs = p.toString()
    return request(`/club-admin/super/crm/deals${qs ? `?${qs}` : ''}`)
  },
  superCrmRecalcEngagement: () => request('/club-admin/super/crm/recalc-engagement', { method: 'POST' }),
  superCrmRecalcEngagementStatus: () => request('/club-admin/super/crm/recalc-engagement/status'),
  // Turn the current filtered deal set into an auto-generated BetterComms List.
  superCrmListExportPrepare: (dealIds) =>
    request('/club-admin/super/crm/list-export/prepare', { method: 'POST', body: JSON.stringify({ deal_ids: dealIds }) }),
  superCrmListExportCommit: (data) =>
    request('/club-admin/super/crm/list-export/commit', { method: 'POST', body: JSON.stringify(data) }),
  // Clubs Searched or Selected in the Wizard — the merged Meta Ads
  // selected/searched tables, matched to the Club Directory, plus the
  // "turn this filtered set into a BetterComms list" action.
  superWizardClubs: () => request('/club-admin/super/crm/wizard-clubs'),
  superWizardClubsCreateList: (data) =>
    request('/club-admin/super/crm/wizard-clubs/create-list', { method: 'POST', body: JSON.stringify(data) }),

  superEngagementParams: () => request('/club-admin/super/crm/engagement-params'),
  superEngagementParamsSave: (data) => request('/club-admin/super/crm/engagement-params', { method: 'PATCH', body: JSON.stringify(data) }),
  superEngagementParamsPreview: (data) => request('/club-admin/super/crm/engagement-params/preview', { method: 'POST', body: JSON.stringify(data) }),
  superCrmGetSettings: () => request('/club-admin/super/crm/settings'),
  superCrmUpdateSettings: (data) => request('/club-admin/super/crm/settings', { method: 'PATCH', body: JSON.stringify(data) }),
  superCrmCreateDeal: (data) => request('/club-admin/super/crm/deals', { method: 'POST', body: JSON.stringify(data) }),
  superCrmGetDeal: (id) => request(`/club-admin/super/crm/deals/${id}`),
  superCrmUpdateDeal: (id, data) => request(`/club-admin/super/crm/deals/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  superCrmMoveDealStage: (id, data) => request(`/club-admin/super/crm/deals/${id}/stage`, { method: 'POST', body: JSON.stringify(data) }),
  superCrmRecalcProductInterest: (id) => request(`/club-admin/super/crm/deals/${id}/recalc-product-interest`, { method: 'POST' }),
  superCrmListTargets: (periodType) =>
    request(`/club-admin/super/crm/targets${periodType ? `?period_type=${periodType}` : ''}`),
  superCrmUpsertTarget: (body) => request('/club-admin/super/crm/targets', { method: 'POST', body: JSON.stringify(body) }),
  superCrmDeleteTarget: (id) => request(`/club-admin/super/crm/targets/${id}`, { method: 'DELETE' }),
  superCrmTargetActuals: (periodType, periodKey) =>
    request(`/club-admin/super/crm/targets/actuals?period_type=${periodType}&period_key=${encodeURIComponent(periodKey)}`),
  superCrmListAutomation: () => request('/club-admin/super/crm/automation'),
  superCrmCreateAutomation: (data) =>
    request('/club-admin/super/crm/automation', { method: 'POST', body: JSON.stringify(data) }),
  superCrmUpdateAutomation: (id, data) =>
    request(`/club-admin/super/crm/automation/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  superCrmDeleteAutomation: (id) => request(`/club-admin/super/crm/automation/${id}`, { method: 'DELETE' }),
  superCrmCloseDeal: (id, data) => request(`/club-admin/super/crm/deals/${id}/close`, { method: 'POST', body: JSON.stringify(data) }),
  superCrmArchiveDeal: (id) => request(`/club-admin/super/crm/deals/${id}`, { method: 'DELETE' }),
  superCrmDeleteDealPermanent: (id, resetClub) =>
    request(`/club-admin/super/crm/deals/${id}/permanent${resetClub ? '?reset_club=true' : ''}`, { method: 'DELETE' }),
  superCrmListActivities: (dealId) => request(`/club-admin/super/crm/deals/${dealId}/activities`),
  superCrmAddActivity: (dealId, data) => request(`/club-admin/super/crm/deals/${dealId}/activities`, { method: 'POST', body: JSON.stringify(data) }),
  superCrmPinActivity: (dealId, activityId, pinned) => request(`/club-admin/super/crm/deals/${dealId}/activities/${activityId}`, { method: 'PATCH', body: JSON.stringify({ pinned }) }),
  superCrmListDealContacts: (dealId) => request(`/club-admin/super/crm/deals/${dealId}/contacts`),
  superCrmLinkContact: (dealId, data) => request(`/club-admin/super/crm/deals/${dealId}/contacts`, { method: 'POST', body: JSON.stringify(data) }),
  superCrmUnlinkContact: (dealId, personId) => request(`/club-admin/super/crm/deals/${dealId}/contacts/${personId}`, { method: 'DELETE' }),
  superCrmSetPointOfContact: (dealId, data) => request(`/club-admin/super/crm/deals/${dealId}/point-of-contact`, { method: 'POST', body: JSON.stringify(data) }),
  superCrmOwners: () => request('/club-admin/super/crm/owners'),
  superCrmListPeople: (q, marketingClubId) => {
    const p = new URLSearchParams()
    if (q) p.set('q', q)
    if (marketingClubId) p.set('marketing_club_id', marketingClubId)
    const qs = p.toString()
    return request(`/club-admin/super/crm/people${qs ? `?${qs}` : ''}`)
  },
  // ─── CRM calendar events ─────────────────────────────────────────────────────
  superCrmListDealEvents: (dealId) => request(`/club-admin/super/crm/deals/${dealId}/events`),
  superCrmAddDealEvent: (dealId, data) => request(`/club-admin/super/crm/deals/${dealId}/events`, { method: 'POST', body: JSON.stringify(data) }),
  superCrmListEvents: (params = {}) => {
    const p = new URLSearchParams()
    for (const [k, v] of Object.entries(params)) if (v != null && v !== '') p.set(k, v)
    const qs = p.toString()
    return request(`/club-admin/super/crm/events${qs ? `?${qs}` : ''}`)
  },
  superCrmCreateEvent: (data) => request('/club-admin/super/crm/events', { method: 'POST', body: JSON.stringify(data) }),
  superCrmUpdateEvent: (id, data) => request(`/club-admin/super/crm/events/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  superCrmDeleteEvent: (id) => request(`/club-admin/super/crm/events/${id}`, { method: 'DELETE' }),
  superCrmConvertClub: (marketingClubId, data) =>
    request(`/club-admin/super/crm/from-club/${marketingClubId}`, { method: 'POST', body: JSON.stringify(data) }),
  // ─── BetterImport — overlap-safe historical CSV/XLSX import ──────────────────
  importPreview: (file) => uploadFile('/club-admin/imports/preview', file),
  importResolve: (payload) =>
    request('/club-admin/imports/resolve', { method: 'POST', body: JSON.stringify(payload) }),
  importCommit: (payload) =>
    request('/club-admin/imports/commit', { method: 'POST', body: JSON.stringify(payload) }),
  importCreateGrade: (payload) =>
    request('/club-admin/imports/grades', { method: 'POST', body: JSON.stringify(payload) }),
  importList: () => request('/club-admin/imports'),
  importUndo: (batchId) =>
    request(`/club-admin/imports/${batchId}/undo`, { method: 'POST' }),
  importUndoPlayer: (batchId, playerId) =>
    request(`/club-admin/imports/${batchId}/undo-player/${playerId}`, { method: 'POST' }),
  importListPlayers: (batchId) => request(`/club-admin/imports/${batchId}/players`),
  // ─── BetterImport (profiles) — bulk player contact/profile CSV import ────────
  playerImportPreview: (file) => uploadFile('/club-admin/player-import/preview', file),
  playerImportResolve: (payload) =>
    request('/club-admin/player-import/resolve', { method: 'POST', body: JSON.stringify(payload) }),
  playerImportCommit: (payload) =>
    request('/club-admin/player-import/commit', { method: 'POST', body: JSON.stringify(payload) }),
  // ─── KlubPro → BetterStats migration (super-admin onboarding) ────────────────
  kpStatus: () => request('/club-admin/klubpro/status'),
  kpDashboard: () => request('/club-admin/klubpro/dashboard'),
  kpOrganisations: () => request('/club-admin/klubpro/organisations'),
  kpSetClubMapping: (payload) =>
    request('/club-admin/klubpro/club-mapping', { method: 'PATCH', body: JSON.stringify(payload) }),
  kpPlayers: (cm) => request(`/club-admin/klubpro/clubs/${cm}/players`),
  kpSetMatch: (cm, payload) =>
    request(`/club-admin/klubpro/clubs/${cm}/players/match`, { method: 'POST', body: JSON.stringify(payload) }),
  kpBulkApprove: (cm, items) =>
    request(`/club-admin/klubpro/clubs/${cm}/players/bulk-approve`, { method: 'POST', body: JSON.stringify({ items }) }),
  kpPlayerDryRun: (cm) => request(`/club-admin/klubpro/clubs/${cm}/players/dry-run`),
  kpPlayerImport: (cm) =>
    request(`/club-admin/klubpro/clubs/${cm}/players/import`, { method: 'POST', body: JSON.stringify({ confirm: true }) }),
  kpSponsors: (cm) => request(`/club-admin/klubpro/clubs/${cm}/sponsors`),
  kpSponsorDryRun: (cm, ids) =>
    request(`/club-admin/klubpro/clubs/${cm}/sponsors/dry-run`, { method: 'POST', body: JSON.stringify({ selected_ids: ids }) }),
  kpSponsorImport: (cm, ids) =>
    request(`/club-admin/klubpro/clubs/${cm}/sponsors/import`, { method: 'POST', body: JSON.stringify({ selected_ids: ids, confirm: true }) }),
  kpBatches: (orgId) => request(`/club-admin/klubpro/batches${orgId ? `?org_id=${orgId}` : ''}`),
  kpRollback: (batchId) =>
    request(`/club-admin/klubpro/batches/${batchId}/rollback`, { method: 'POST' }),
  // Marketing club directory (super-admin only) — crawl + outreach.
  mktStats: () => request('/club-admin/marketing/stats'),
  mktStatus: () => request('/club-admin/marketing/status'),
  mktClubs: (params = {}) => {
    const qs = mktQS(params)
    return request(`/club-admin/marketing/clubs${qs ? `?${qs}` : ''}`)
  },
  // Cheap name-only typeahead for the CRM New Deal club search — NOT mktClubs
  // (the full directory list), which also computes a COUNT(*) and scans all
  // usage_events for visit/login-intent stats the New Deal modal never shows.
  mktQuickSearchClubs: (q, limit = 8) =>
    request(`/club-admin/marketing/clubs/quick-search?q=${encodeURIComponent(q)}&limit=${limit}`),
  mktAssociations: () => request('/club-admin/marketing/associations'),
  mktCountries: () => request('/club-admin/marketing/countries'),
  mktResolveAssociation: (id, name) =>
    request('/club-admin/marketing/associations/resolve',
      { method: 'POST', body: JSON.stringify({ id, name }) }),
  mktSetAssocShortcode: (id, short) =>
    request(`/club-admin/marketing/associations/${id}/shortcode`,
      { method: 'PATCH', body: JSON.stringify({ short_code: short }) }),
  mktSetClubExcluded: (clubId, excluded) =>
    request(`/club-admin/marketing/clubs/${clubId}/excluded`,
      { method: 'PATCH', body: JSON.stringify({ excluded }) }),
  mktSetClubUtm: (clubId, utm) =>
    request(`/club-admin/marketing/clubs/${clubId}/utm`,
      { method: 'PATCH', body: JSON.stringify({ utm }) }),
  mktClubVisits: (clubId) =>
    request(`/club-admin/marketing/clubs/${clubId}/visits`),
  mktClubEngagement: (clubId) =>
    request(`/club-admin/marketing/clubs/${clubId}/engagement-breakdown`),
  mktClubLoginIntent: (clubId) =>
    request(`/club-admin/marketing/clubs/${clubId}/login-intent`),
  mktClubBoundary: (clubId) =>
    request(`/club-admin/marketing/clubs/${clubId}/boundary`),
  mktUtmValues: () => request('/club-admin/marketing/utm-values'),
  mktSetUtmAlias: (body) =>
    request('/club-admin/marketing/utm-aliases', { method: 'PUT', body: JSON.stringify(body) }),
  mktSetClubSales: (clubId, body) =>
    request(`/club-admin/marketing/clubs/${clubId}/sales`,
      { method: 'PATCH', body: JSON.stringify(body) }),
  mktTeaserStatus: () => request('/club-admin/marketing/teaser/status'),
  mktTeaserRender: (limit) =>
    request('/club-admin/marketing/teaser/render', { method: 'POST', body: JSON.stringify({ limit }) }),
  mktTeaserRefresh: (limit) =>
    request('/club-admin/marketing/teaser/refresh', { method: 'POST', body: JSON.stringify({ limit }) }),
  mktCrawlControl: (paused) =>
    request('/club-admin/marketing/crawl/control', { method: 'POST', body: JSON.stringify({ paused }) }),
  mktCrawl: (limit) =>
    request(`/club-admin/marketing/crawl${limit ? `?limit=${limit}` : ''}`, { method: 'POST' }),
  // Re-read every club's committee from PlayHQ and reconcile the directory
  // against it (prune the departed, re-tick the listed). Hours long, so it runs
  // in the background and the page polls the status.
  mktRediscover: () => request('/club-admin/marketing/rediscover', { method: 'POST' }),
  mktRediscoverStatus: () => request('/club-admin/marketing/rediscover/status'),
  // A rediscover runs whether or not the crawler is stopped, so it needs a stop
  // of its own — this is what keeps "halt all PlayHQ traffic" reachable.
  mktRediscoverStop: () => request('/club-admin/marketing/rediscover/stop', { method: 'POST' }),
  // The same for ONE club — two short requests, answers immediately.
  mktRediscoverClub: (clubId) =>
    request(`/club-admin/marketing/clubs/${clubId}/rediscover`, { method: 'POST' }),
  mktBulkTickOfficers: (filters = {}) =>
    request('/club-admin/marketing/clubs/bulk-tick-officers',
      { method: 'POST', body: JSON.stringify(filters) }),
  mktExportComms: (payload) =>
    request('/club-admin/marketing/export-comms', { method: 'POST', body: JSON.stringify(payload) }),
  mktPushToCrm: (payload) =>
    request('/club-admin/marketing/push-to-crm', { method: 'POST', body: JSON.stringify(payload) }),
  mktPushToCrmStatus: () => request('/club-admin/marketing/push-to-crm/status'),
  mktRefreshEngagement: () =>
    request('/club-admin/marketing/refresh-engagement', { method: 'POST' }),
  mktRefreshEngagementStatus: () => request('/club-admin/marketing/refresh-engagement/status'),
  mktSetContactSelected: (contactId, selected) =>
    request(`/club-admin/marketing/contacts/${contactId}`, { method: 'PATCH', body: JSON.stringify({ selected }) }),
  mktUpdateContact: (contactId, patch) =>
    request(`/club-admin/marketing/contacts/${contactId}`, { method: 'PATCH', body: JSON.stringify(patch) }),
  mktAddContact: (clubId, data) =>
    request(`/club-admin/marketing/clubs/${clubId}/contacts`, { method: 'POST', body: JSON.stringify(data) }),
  mktDeleteContact: (contactId) =>
    request(`/club-admin/marketing/contacts/${contactId}`, { method: 'DELETE' }),
  mktSyncSuppressions: (orgId) =>
    request(`/club-admin/marketing/sync-suppressions${orgId ? `?organisation_id=${orgId}` : ''}`, { method: 'POST' }),
  mktExportCsvUrl: (filters = {}) => {
    const qs = mktQS(filters)
    return `${BASE}/club-admin/marketing/export.csv${qs ? `?${qs}` : ''}`
  },
  // The Meta ad pack for the filters on screen. The zip is opened as a link
  // (cookie auth travels with it); the summary says what it would hold.
  mktAdPackSummary: (filters = {}, pack = {}) =>
    request(`/club-admin/marketing/teaser/ad-pack/summary?${mktQS({ ...filters, ...pack })}`),
  mktAdPackUrl: (filters = {}, pack = {}) =>
    `${BASE}/club-admin/marketing/teaser/ad-pack.zip?${mktQS({ ...filters, ...pack })}`,
  mktSetClubEmailed: (clubId, emailed, note) =>
    request(`/club-admin/marketing/clubs/${clubId}/emailed`,
      { method: 'PATCH', body: JSON.stringify({ emailed, note: note || null }) }),
  // Bulk apply emailed / excluded to the current filtered list.
  mktBulkEmailed: (value, filters = {}) =>
    request('/club-admin/marketing/clubs/bulk-emailed',
      { method: 'POST', body: JSON.stringify({ ...filters, value }) }),
  mktBulkExcluded: (value, filters = {}) =>
    request('/club-admin/marketing/clubs/bulk-excluded',
      { method: 'POST', body: JSON.stringify({ ...filters, value }) }),
  // Image URLs (used directly in <img src>; cookie auth travels with the request)
  kpPlayerImageUrl: (klubproPlayerId, thumb = false) =>
    `${BASE}/club-admin/klubpro/images/player/${klubproPlayerId}${thumb ? '?thumb=1' : ''}`,
  kpSponsorImageUrl: (klubproSponsorId) =>
    `${BASE}/club-admin/klubpro/images/sponsor/${klubproSponsorId}`,
  bsPlayerPhotoUrl: (playerId) => `${BASE}/images/players/${playerId}/photo`,
  // Phase 3.1 — Per-match-day Mark Paid + bulk payment
  feeMarkMatchDayPaid: (entryId, data = {}) =>
    request(`/club-admin/fees/match-days/${entryId}/mark-paid`, {
      method: 'POST', body: JSON.stringify(data),
    }),
  feeUnmarkMatchDayPaid: (entryId) =>
    request(`/club-admin/fees/match-days/${entryId}/mark-paid`, { method: 'DELETE' }),
  feeWaiveMatchDay: (entryId, data = {}) =>
    request(`/club-admin/fees/match-days/${entryId}/waive`, {
      method: 'POST', body: JSON.stringify(data),
    }),
  feeUnwaiveMatchDay: (entryId) =>
    request(`/club-admin/fees/match-days/${entryId}/waive`, { method: 'DELETE' }),
  feeBulkPayment: (data) =>
    request('/club-admin/fees/payments/bulk', { method: 'POST', body: JSON.stringify(data) }),

  // Club admin — grades
  adminListGrades: () => request('/club-admin/grades'),
  adminRenameGrade: (originalName, displayNameOverride) =>
    request('/club-admin/grades/rename', {
      method: 'PATCH',
      body: JSON.stringify({ original_name: originalName, display_name_override: displayNameOverride }),
    }),

  // Club admin — players
  adminListPlayers: () => request('/club-admin/players'),
  adminCreatePlayer: (data) =>
    request('/club-admin/players', { method: 'POST', body: JSON.stringify(data) }),
  // Players the club already holds who might be the name just typed (read-only).
  adminSimilarPlayers: (name) =>
    request('/club-admin/players/similar', { method: 'POST', body: JSON.stringify({ name }) }),
  adminPatchPlayer: (playerId, data) =>
    request(`/club-admin/players/${playerId}`, { method: 'PATCH', body: JSON.stringify(data) }),
  claimFillIn: (data) =>
    request('/players/claim-fill-in', { method: 'POST', body: JSON.stringify(data) }),
  adminListSeasons: () => request('/club-admin/seasons').then(noteSeasons),
  adminReorderSeasons: (items) =>
    request('/club-admin/seasons/reorder', { method: 'PUT', body: JSON.stringify(items) }),
  // Season merges (aliases)
  adminListSeasonMerges: () => request('/club-admin/season-merges'),
  adminCreateSeasonMerge: (canonicalSeasonId, aliasSeasonId) =>
    request('/club-admin/season-merges', {
      method: 'POST',
      body: JSON.stringify({ canonical_season_id: canonicalSeasonId, alias_season_id: aliasSeasonId }),
    }),
  adminUndoSeasonMerge: (mergeId) =>
    request(`/club-admin/season-merges/${mergeId}/undo`, { method: 'POST' }),
  // Activity log (audit trail)
  adminListActivityLog: (limit = 100) =>
    request(`/club-admin/activity-log?limit=${limit}`),
  // Usage breadcrumbs (super-admin only). `q` is a free-text search over the
  // path / route / UTM fields — threaded through every analytics view so the
  // whole page reflects "show me everything matching <term>".
  adminUsageRecent: ({ limit = 200, eventType = null, roles = [], q = '' } = {}) => {
    const params = new URLSearchParams({ limit: String(limit) })
    if (eventType) params.set('event_type', eventType)
    ;(roles || []).forEach(r => params.append('role', r))
    if (q) params.set('q', q)
    return request(`/club-admin/usage/recent?${params}`)
  },
  adminUsageTopRoutes: ({ days = 7, limit = 30, eventType = null, roles = [], q = '' } = {}) => {
    const params = new URLSearchParams({ days: String(days), limit: String(limit) })
    if (eventType) params.set('event_type', eventType)
    ;(roles || []).forEach(r => params.append('role', r))
    if (q) params.set('q', q)
    return request(`/club-admin/usage/top-routes?${params}`)
  },
  adminUsageTopUsers: ({ days = 7, limit = 30, roles = [], q = '' } = {}) => {
    const params = new URLSearchParams({ days: String(days), limit: String(limit) })
    ;(roles || []).forEach(r => params.append('role', r))
    if (q) params.set('q', q)
    return request(`/club-admin/usage/top-users?${params}`)
  },
  adminUsageSummary: ({ days = 7, roles = [], eventType = null, q = '' } = {}) => {
    const params = new URLSearchParams({ days: String(days) })
    ;(roles || []).forEach(r => params.append('role', r))
    if (eventType) params.set('event_type', eventType)
    if (q) params.set('q', q)
    return request(`/club-admin/usage/summary?${params}`)
  },
  adminUsageTimeseries: ({ days = 7, roles = [], eventType = null, q = '' } = {}) => {
    const params = new URLSearchParams({ days: String(days) })
    ;(roles || []).forEach(r => params.append('role', r))
    if (eventType) params.set('event_type', eventType)
    if (q) params.set('q', q)
    return request(`/club-admin/usage/timeseries?${params}`)
  },
  adminUsageByFeature: ({ days = 7, roles = [], eventType = null, q = '' } = {}) => {
    const params = new URLSearchParams({ days: String(days) })
    ;(roles || []).forEach(r => params.append('role', r))
    if (eventType) params.set('event_type', eventType)
    if (q) params.set('q', q)
    return request(`/club-admin/usage/by-feature?${params}`)
  },
  adminUsageByRole: ({ days = 7, eventType = null } = {}) => {
    const params = new URLSearchParams({ days: String(days) })
    if (eventType) params.set('event_type', eventType)
    return request(`/club-admin/usage/by-role?${params}`)
  },
  adminUsageByLocation: ({ days = 7, roles = [], eventType = null, q = '' } = {}) => {
    const params = new URLSearchParams({ days: String(days) })
    ;(roles || []).forEach(r => params.append('role', r))
    if (eventType) params.set('event_type', eventType)
    if (q) params.set('q', q)
    return request(`/club-admin/usage/by-location?${params}`)
  },
  adminUsageByClub: ({ days = 7, roles = [], eventType = null, q = '' } = {}) => {
    const params = new URLSearchParams({ days: String(days) })
    ;(roles || []).forEach(r => params.append('role', r))
    if (eventType) params.set('event_type', eventType)
    if (q) params.set('q', q)
    return request(`/club-admin/usage/by-club?${params}`)
  },
  adminUsageVisitors: ({ days = 7, eventType = null, anonOnly = false, q = '' } = {}) => {
    const params = new URLSearchParams({ days: String(days) })
    if (eventType) params.set('event_type', eventType)
    if (anonOnly) params.set('anon_only', 'true')
    if (q) params.set('q', q)
    return request(`/club-admin/usage/visitors?${params}`)
  },
  // Marketing attribution: Meta-ad headline, campaigns/UTM table, ad creatives,
  // landing pages, ad-click conversion. `q` searches the same path/UTM fields.
  adminUsageCampaigns: ({ days = 30, q = '' } = {}) => {
    const params = new URLSearchParams({ days: String(days) })
    if (q) params.set('q', q)
    return request(`/club-admin/usage/campaigns?${params}`)
  },
  // Realtime snapshot: active visitors, per-minute, live feed, top pages, sources, UTMs.
  adminUsageLive: () => request('/club-admin/usage/live'),
  // Snapshot of running background work — syncs, IQ prewarms, in-flight
  // registrations, active Setup Wizard sessions (Current Background Processes).
  adminUsageBackgroundProcesses: () => request('/club-admin/usage/background-processes'),
  adminCancelBackgroundSync: (runId) =>
    request(`/club-admin/usage/background-processes/syncs/${runId}/cancel`, { method: 'POST' }),
  // Idle-abandonment limits for the Current Background Processes panel (the
  // Settings dialog): how long a mid-flow registration / onboarding club can sit
  // idle before it's dropped from the panel as abandoned.
  adminUsageBackgroundSettings: () => request('/club-admin/usage/background-settings'),
  adminUpdateUsageBackgroundSettings: (data) =>
    request('/club-admin/usage/background-settings', { method: 'PATCH', body: JSON.stringify(data) }),
  // City-level visitor points for the Usage page map (city-centroid precision only).
  adminUsageGeo: ({ hours = 24 } = {}) => request(`/club-admin/usage/geo?hours=${hours}`),
  // Session duration + per-page dwell time (derived from the page_exit beacon).
  adminUsageSessionDuration: ({ days = 7 } = {}) => {
    const params = new URLSearchParams({ days: String(days) })
    return request(`/club-admin/usage/session-duration?${params}`)
  },
  // One visitor's ordered page-view path, split into sessions with per-page
  // dwell time — the "what did they click through, in what order" view.
  adminUsageJourney: (visitorId, { limit = 300 } = {}) => {
    const params = new URLSearchParams({ visitor_id: visitorId, limit: String(limit) })
    return request(`/club-admin/usage/journey?${params}`)
  },
  // Notification centre (bell icon)
  getNotificationsCount: () => request('/club-admin/notifications/count'),
  getNotificationsSummary: () => request('/club-admin/notifications/summary'),
  markNotificationsSeen: (appVersion) =>
    request('/club-admin/notifications/seen', {
      method: 'POST',
      body: JSON.stringify({ app_version: appVersion || null }),
    }),
  // Configurable notifications (migration 287) — the catalogue a club chooses
  // from, the switches it sets, each admin's own opt-out, and the stored feed.
  getNotificationSettings: () => request('/club-admin/notifications/settings'),
  patchNotificationSettings: (patch) =>
    request('/club-admin/notifications/settings', { method: 'PATCH', body: JSON.stringify(patch) }),
  putNotificationRule: (eventKey, patch) =>
    request(`/club-admin/notifications/settings/events/${encodeURIComponent(eventKey)}`,
      { method: 'PUT', body: JSON.stringify(patch) }),
  putNotificationPreference: (eventKey, channels) =>
    request(`/club-admin/notifications/settings/preferences/${encodeURIComponent(eventKey)}`,
      { method: 'PUT', body: JSON.stringify({ channels }) }),
  runNotificationScanNow: () =>
    request('/club-admin/notifications/settings/run-now', { method: 'POST' }),
  sendNotificationTestEmail: () =>
    request('/club-admin/notifications/settings/test-email', { method: 'POST' }),
  getNotificationFeed: ({ limit = 30, unreadOnly = false } = {}) =>
    request(`/club-admin/notifications/feed?limit=${limit}&unread_only=${unreadOnly ? 'true' : 'false'}`),
  markNotificationFeedRead: (notificationIds) =>
    request('/club-admin/notifications/feed/read', {
      method: 'POST',
      // null means every unread one — what "mark all read" sends.
      body: JSON.stringify({ notification_ids: notificationIds || null }),
    }),
  // Club Setup Wizard (always available; /state fails only without a club context)
  getOnboardingWizardState: () => request('/club-admin/onboarding-wizard/state'),
  getSetupFlow: () => request('/club-admin/onboarding-wizard/flow'),
  markOnboardingWizardOpened: () => request('/club-admin/onboarding-wizard/opened', { method: 'POST' }),
  dismissOnboardingWizard: () => request('/club-admin/onboarding-wizard/dismiss', { method: 'POST' }),
  setOnboardingWizardStep: (stepKey, done = true) =>
    request(`/club-admin/onboarding-wizard/steps/${stepKey}`, { method: 'POST', body: JSON.stringify({ done }) }),
  setSetupStep: (stepKey, body) =>
    request(`/club-admin/onboarding-wizard/steps/${stepKey}`, { method: 'POST', body: JSON.stringify(body) }),
  // BetterIQ opposition prewarm (Setup Wizard IQ step)
  iqPrewarmOptions: () => request('/iq/opposition/prewarm/options'),
  iqPrewarmStart: (gradeIds) =>
    request('/iq/opposition/prewarm', { method: 'POST', body: JSON.stringify({ grade_ids: gradeIds }) }),
  iqPrewarmStatus: () => request('/iq/opposition/prewarm/status'),
  // Admin sidebar bookmarks (per-user favourites)
  listBookmarks: () => request('/club-admin/bookmarks'),
  addBookmark: (path, label) =>
    request('/club-admin/bookmarks', {
      method: 'POST',
      body: JSON.stringify({ path, label: label || null }),
    }),
  removeBookmark: (path) =>
    request(`/club-admin/bookmarks?path=${encodeURIComponent(path)}`, { method: 'DELETE' }),

  // Club user management
  getInvite: (token) => request(`/auth/invite/${token}`),
  acceptInvite: (token, data) =>
    request(`/auth/invite/${token}/accept`, { method: 'POST', body: JSON.stringify(data) }),
  getPasswordReset: (token) => request(`/auth/reset-password/${token}`),
  acceptPasswordReset: (token, data) =>
    request(`/auth/reset-password/${token}/accept`, { method: 'POST', body: JSON.stringify(data) }),
  forgotPassword: (email) => request('/auth/forgot-password', { method: 'POST', body: JSON.stringify({ email }) }),
  adminListClubUsers: () => request('/club-admin/users'),
  adminListCapabilities: () => request('/club-admin/users/capabilities'),
  adminCreateClubUser: (data) =>
    request('/club-admin/users', { method: 'POST', body: JSON.stringify(data) }),
  adminUpdateClubUser: (userId, data) =>
    request(`/club-admin/users/${userId}`, { method: 'PATCH', body: JSON.stringify(data) }),
  adminDeleteClubUser: (userId) =>
    request(`/club-admin/users/${userId}`, { method: 'DELETE' }),
  adminSendPasswordReset: (userId) =>
    request(`/club-admin/users/${userId}/send-password-reset`, { method: 'POST' }),
  adminListGames: (seasonId) => {
    const params = new URLSearchParams()
    if (seasonId) params.set('season_id', seasonId)
    return request(`/club-admin/games?${params}`)
  },
  adminGetSettings: () => request('/club-admin/settings'),
  adminPatchSettings: (data) =>
    request('/club-admin/settings', { method: 'PATCH', body: JSON.stringify(data) }),
  adminUploadLogo: (file) => {
    const form = new FormData()
    form.append('file', file)
    return fetch(`${BASE}/club-admin/logo`, { method: 'POST', body: form, credentials: 'include' })
      .then(async r => {
        if (!r.ok) {
          const e = await r.json().catch(() => ({}))
          throw new Error(typeof e.detail === 'string' ? e.detail : `HTTP ${r.status}`)
        }
        return r.json()
      })
  },
  adminDeleteLogo: () => request('/club-admin/logo', { method: 'DELETE' }),
  adminUploadFont: (role, file, family) => {
    const form = new FormData()
    form.append('file', file)
    if (family) form.append('family', family)
    return fetch(`${BASE}/club-admin/font/${role}`, { method: 'POST', body: form, credentials: 'include' })
      .then(async r => {
        if (!r.ok) {
          const e = await r.json().catch(() => ({}))
          throw new Error(typeof e.detail === 'string' ? e.detail : `HTTP ${r.status}`)
        }
        return r.json()
      })
  },
  adminDeleteFont: (role) => request(`/club-admin/font/${role}`, { method: 'DELETE' }),
  adminUploadPlayerPhoto: (playerId, file) => {
    const form = new FormData()
    form.append('file', file)
    return fetch(`${BASE}/club-admin/players/${playerId}/photo`, { method: 'POST', body: form, credentials: 'include' })
      .then(async r => {
        if (!r.ok) {
          const e = await r.json().catch(() => ({}))
          throw new Error(typeof e.detail === 'string' ? e.detail : `HTTP ${r.status}`)
        }
        return r.json()
      })
  },
  adminDeletePlayerPhoto: (playerId) => request(`/club-admin/players/${playerId}/photo`, { method: 'DELETE' }),
  // The action shot, stored alongside the headshot rather than replacing it.
  adminUploadPlayerHeroPhoto: (playerId, file) => {
    const form = new FormData()
    form.append('file', file)
    return fetch(`${BASE}/club-admin/players/${playerId}/hero-photo`, { method: 'POST', body: form, credentials: 'include' })
      .then(async r => {
        if (!r.ok) {
          const e = await r.json().catch(() => ({}))
          throw new Error(typeof e.detail === 'string' ? e.detail : `HTTP ${r.status}`)
        }
        return r.json()
      })
  },
  adminDeletePlayerHeroPhoto: (playerId) => request(`/club-admin/players/${playerId}/hero-photo`, { method: 'DELETE' }),
  // The action shot (migration 375), a third photograph beside the headshot and the hero photo.
  adminUploadPlayerActionPhoto: (playerId, file) => {
    const form = new FormData()
    form.append('file', file)
    return fetch(`${BASE}/club-admin/players/${playerId}/action-photo`, { method: 'POST', body: form, credentials: 'include' })
      .then(async r => {
        if (!r.ok) {
          const e = await r.json().catch(() => ({}))
          throw new Error(typeof e.detail === 'string' ? e.detail : `HTTP ${r.status}`)
        }
        return r.json()
      })
  },
  adminDeletePlayerActionPhoto: (playerId) => request(`/club-admin/players/${playerId}/action-photo`, { method: 'DELETE' }),
  adminListPartnershipRecords: () => request('/club-admin/partnership-records'),
  adminCreatePartnershipRecord: (data) =>
    request('/club-admin/partnership-records', { method: 'POST', body: JSON.stringify(data) }),
  adminDeletePartnershipRecord: (id) =>
    request(`/club-admin/partnership-records/${id}`, { method: 'DELETE' }),
  adminPatchPartnershipRecord: (id, data) =>
    request(`/club-admin/partnership-records/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  adminRenamePartnershipGrade: (oldName, newName) =>
    request('/club-admin/partnership-records/rename-grade', {
      method: 'POST',
      body: JSON.stringify({ old_name: oldName, new_name: newName }),
    }),
  adminDownloadPartnershipTemplate: () =>
    fetch(`${BASE}/club-admin/partnership-records/template`, { credentials: 'include' }),
  adminImportPartnershipRecords: (file) => {
    const form = new FormData()
    form.append('file', file)
    return fetch(`${BASE}/club-admin/partnership-records/import`, {
      method: 'POST',
      body: form,
      credentials: 'include',
    }).then(async r => {
      const text = await r.text()
      try {
        return JSON.parse(text)
      } catch {
        throw new Error(`Server error (${r.status}): ${text.slice(0, 120)}`)
      }
    })
  },
  adminListSyncRequests: () => request('/club-admin/sync-requests'),
  adminActionSyncRequest: (id, action, adminNote) =>
    request(`/club-admin/sync-requests/${id}`, {
      method: 'POST',
      body: JSON.stringify({ action, admin_note: adminNote }),
    }),
  // Importing a club's own history from its public CricketStatz site.
  csInspect: (url) =>
    request('/club-admin/cricketstatz/inspect', {
      method: 'POST', body: JSON.stringify({ url }),
    }),
  csStartImport: (url, syncedYears = 'skip', absentReading = 'did_not_bat') =>
    request('/club-admin/cricketstatz/import', {
      method: 'POST',
      body: JSON.stringify({
        url, synced_years: syncedYears, absent_reading: absentReading,
      }),
    }),
  csRebuildPairing: () =>
    request('/club-admin/cricketstatz/pairing/rebuild', { method: 'POST' }),
  csReadNotes: () =>
    request('/club-admin/cricketstatz/notes', { method: 'POST' }),
  csStatus: () => request('/club-admin/cricketstatz/status'),
  csImports: () => request('/club-admin/cricketstatz/imports'),
  csStop: (id) =>
    request(`/club-admin/cricketstatz/imports/${id}/stop`, { method: 'POST' }),
  csUndo: (id) =>
    request(`/club-admin/cricketstatz/imports/${id}/undo`, { method: 'POST' }),
  csRecords: () => request('/club-admin/cricketstatz/records'),
  adminHardRefreshOrg: () =>
    request('/club-admin/hard-refresh', { method: 'POST' }),
  adminBackfillAggregates: () =>
    request('/club-admin/backfill-aggregates', { method: 'POST' }),
  // The pages visitors read (home, Leaderboard, Records, StatLab reports, player pages) keep their answers;
  // these rebuild them now, say how the last rebuild went, and (Super Admin) forget them first.
  adminPublicCachesStatus: () => request('/club-admin/public-caches/status'),
  adminRebuildPublicCaches: () =>
    request('/club-admin/public-caches/rebuild', { method: 'POST' }),
  adminResetPublicCaches: () =>
    request('/club-admin/public-caches/reset', { method: 'POST' }),
  // Super Admin, All Clubs: rebuild the chosen clubs' public-page caches one club at a time.
  superRebuildPublicCaches: (clubIds) =>
    request('/club-admin/super/public-caches/rebuild', { method: 'POST', body: JSON.stringify({ club_ids: clubIds }) }),
  superPublicCachesBulkStatus: () => request('/club-admin/super/public-caches/bulk-status'),
  // Draw or redraw the picture of each club's live home page (trial email 01's {{club_page_image_url}}).
  superBuildClubPagePictures: (clubIds) =>
    request('/club-admin/super/club-page-pictures', { method: 'POST', body: JSON.stringify({ club_ids: clubIds }) }),
  superClubPagePicturesStatus: () => request('/club-admin/super/club-page-pictures/status'),
  superCancelClubPagePictures: () =>
    request('/club-admin/super/club-page-pictures/cancel', { method: 'POST' }),
  // The same rebuild at a chosen time (an ISO instant), stored on the server so a restart does not lose it.
  superSchedulePublicCaches: (clubIds, runAtIso, label = '') =>
    request('/club-admin/super/public-caches/schedules', { method: 'POST', body: JSON.stringify({ club_ids: clubIds, run_at: runAtIso, label }) }),
  superListPublicCacheSchedules: () => request('/club-admin/super/public-caches/schedules'),
  superCancelPublicCacheSchedule: (id) =>
    request(`/club-admin/super/public-caches/schedules/${id}/cancel`, { method: 'POST' }),
  superCancelPublicCachesBulk: () =>
    request('/club-admin/super/public-caches/bulk-cancel', { method: 'POST' }),
  adminListSyncRuns: (limit = 30) =>
    request(`/club-admin/sync-runs?limit=${limit}`),
  adminGetSyncRun: (runId) => request(`/club-admin/sync-runs/${runId}`),
  adminClearSyncRuns: () =>
    request('/club-admin/sync-runs', { method: 'DELETE' }),
  adminClearResolvedSyncRequests: () =>
    request('/club-admin/sync-requests/resolved', { method: 'DELETE' }),
  adminGetMilestones: () => request('/club-admin/milestones'),
  // Body keys are optional: a key left out leaves that increment alone, null
  // puts it back to the default.
  adminSetMilestoneScheme: (body) =>
    request('/club-admin/milestones/scheme', { method: 'PUT', body: JSON.stringify(body) }),
  // One grade's own increments. Body: { grade, runs_step?, wickets_step?,
  // matches_step?, catches_step? }. Same rules: a key left out is untouched,
  // null follows the club's setting again.
  adminSetMilestoneGradeScheme: (body) =>
    request('/club-admin/milestones/grade-schemes', { method: 'PUT', body: JSON.stringify(body) }),
  // Seasons where Cricket Australia's figures no longer match ours — written
  // by the monthly drift check, since the scheduled sync only pulls recent
  // fixtures and never revisits older seasons on its own.
  adminGetSyncDrift: () => request('/club-admin/sync-drift'),
  adminAcknowledgeSyncDrift: () =>
    request('/club-admin/sync-drift/acknowledge', { method: 'POST' }),

  // Manual stat entries — historical backfill (v1.0.0.0 Beta)
  // Card review: a match stored twice (Cricket Australia card + the club's own), compared,
  // chosen between three ways, and undone. The long id lists ride in the URL as a GET and every
  // change is a POST, because a capability held at View level answers reads and refuses writes.
  cardReviewOverview: (fresh = false) => request(`/club-admin/card-review/overview${fresh ? '?fresh=true' : ''}`),
  cardReviewMatches: (params = {}) => {
    const q = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== '') q.set(k, v) })
    return request(`/club-admin/card-review/matches?${q}`)
  },
  cardReviewMatch: (id) => request(`/club-admin/card-review/matches/${id}`),
  cardReviewPreview: (id) => request(`/club-admin/card-review/matches/${id}/preview`),
  cardReviewCandidates: (id) => request(`/club-admin/card-review/matches/${id}/candidates`),
  cardReviewForGame: (gameId) => request(`/club-admin/card-review/game/${gameId}`),
  cardReviewChoose: (id, choice, note) =>
    request(`/club-admin/card-review/matches/${id}/choice`, { method: 'POST', body: JSON.stringify({ choice, note: note || null }) }),
  cardReviewUndo: (id) => request(`/club-admin/card-review/matches/${id}/undo`, { method: 'POST' }),
  cardReviewRefresh: (id) => request(`/club-admin/card-review/matches/${id}/refresh`, { method: 'POST' }),
  cardReviewPairOk: (id) => request(`/club-admin/card-review/matches/${id}/pair-ok`, { method: 'POST' }),
  cardReviewRelink: (id, gameId) =>
    request(`/club-admin/card-review/matches/${id}/relink`, { method: 'POST', body: JSON.stringify({ game_id: gameId }) }),
  cardReviewUnlink: (id) => request(`/club-admin/card-review/matches/${id}/unlink`, { method: 'POST' }),
  cardReviewAccept: (ids) =>
    request('/club-admin/card-review/accept', { method: 'POST', body: JSON.stringify({ match_ids: ids }) }),
  cardReviewBulkPreview: () => request('/club-admin/card-review/bulk/preview'),
  cardReviewBulkApply: (limit) =>
    request('/club-admin/card-review/bulk/apply', { method: 'POST', body: JSON.stringify({ limit: limit || null }) }),
  cardReviewBulkUndo: (batchId) =>
    request('/club-admin/card-review/bulk/undo', { method: 'POST', body: JSON.stringify({ batch_id: batchId }) }),
  cardReviewBatches: () => request('/club-admin/card-review/bulk/batches'),
  // Possible doubles (the first step), Find a match, and the filters every list shares: q, player,
  // grade, competition, date_from, date_to. Reads are GETs; every change is a POST.
  cardReviewDoubles: (params = {}) => {
    const q = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== '') q.set(k, v) })
    return request(`/club-admin/card-review/doubles?${q}`)
  },
  cardReviewHistory: (params = {}) => {
    const q = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== '') q.set(k, v) })
    return request(`/club-admin/card-review/history?${q}`)
  },
  cardReviewDoublesBulkPreview: () => request('/club-admin/card-review/doubles/bulk/preview'),
  cardReviewDoublesBulk: () => request('/club-admin/card-review/doubles/bulk', { method: 'POST' }),
  cardReviewDoubleLink: (matchId, gameId) =>
    request('/club-admin/card-review/doubles/link', { method: 'POST', body: JSON.stringify({ match_id: matchId, game_id: gameId }) }),
  cardReviewDoubleSwap: (matchId, partnerId, gameId) =>
    request('/club-admin/card-review/doubles/swap', { method: 'POST', body: JSON.stringify({ match_id: matchId, partner_id: partnerId, game_id: gameId }) }),
  cardReviewDoubleDismiss: (matchId, otherId, kind) =>
    request('/club-admin/card-review/doubles/dismiss', { method: 'POST', body: JSON.stringify({ match_id: matchId, other_id: otherId, kind }) }),
  cardReviewDoubleRestore: (matchId, otherId, kind) =>
    request('/club-admin/card-review/doubles/restore', { method: 'POST', body: JSON.stringify({ match_id: matchId, other_id: otherId, kind }) }),
  cardReviewFind: (params = {}) => {
    const q = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => { if (v !== undefined && v !== null && v !== '') q.set(k, v) })
    return request(`/club-admin/card-review/find?${q}`)
  },
  cardReviewFindOptions: () => request('/club-admin/card-review/find/options'),
  cardReviewExportUrl: () => `${BASE}/club-admin/card-review/export.csv`,
  playerGames: (playerId, season) =>
    request(`/club-admin/player-games/${playerId}${season ? `?season=${encodeURIComponent(season)}` : ''}`),
  playerGamesExportUrl: (playerId, season) =>
    `${BASE}/club-admin/player-games/${playerId}/export.csv${season ? `?season=${encodeURIComponent(season)}` : ''}`,
  adminListSeasonAdjustments: () => request('/club-admin/manual-entries/season-adjustments'),
  adminCreateSeasonAdjustment: (data) =>
    request('/club-admin/manual-entries/season-adjustments', { method: 'POST', body: JSON.stringify(data) }),
  adminPatchSeasonAdjustment: (id, data) =>
    request(`/club-admin/manual-entries/season-adjustments/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  adminDeleteSeasonAdjustment: (id) =>
    request(`/club-admin/manual-entries/season-adjustments/${id}`, { method: 'DELETE' }),

  adminListCareerAdjustments: () => request('/club-admin/manual-entries/career-adjustments'),
  adminCreateCareerAdjustment: (data) =>
    request('/club-admin/manual-entries/career-adjustments', { method: 'POST', body: JSON.stringify(data) }),
  adminPatchCareerAdjustment: (id, data) =>
    request(`/club-admin/manual-entries/career-adjustments/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  adminDeleteCareerAdjustment: (id) =>
    request(`/club-admin/manual-entries/career-adjustments/${id}`, { method: 'DELETE' }),

  adminListManualGames: () => request('/club-admin/manual-entries/games'),
  adminGetManualGame: (id) => request(`/club-admin/manual-entries/games/${id}`),
  adminCreateManualGame: (data) =>
    request('/club-admin/manual-entries/games', { method: 'POST', body: JSON.stringify(data) }),
  adminCheckManualGame: (data) =>
    request('/club-admin/manual-entries/games/check', { method: 'POST', body: JSON.stringify(data) }),
  adminPatchManualGame: (id, data) =>
    request(`/club-admin/manual-entries/games/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  // The match's own fields only (date, teams, result, winner, grade, Final, Grand Final), never its scorecard.
  // Only a field that is sent changes; a field left out is left alone.
  adminPatchManualGameDetails: (id, data) =>
    request(`/club-admin/manual-entries/games/${id}/details`, { method: 'PATCH', body: JSON.stringify(data) }),
  adminDeleteManualGame: (id) =>
    request(`/club-admin/manual-entries/games/${id}`, { method: 'DELETE' }),

  adminListManualEntryAudit: (limit = 200) =>
    request(`/club-admin/manual-entries/audit?limit=${limit}`),
  adminUndoManualEntry: (logId) =>
    request(`/club-admin/manual-entries/audit/${logId}/undo`, { method: 'POST' }),
  adminListGradesBySeason: () => request('/club-admin/manual-entries/grades'),
  adminCreateManualSeason: (data) =>
    request('/club-admin/manual-entries/seasons', { method: 'POST', body: JSON.stringify(data) }),
  // Which season a match date belongs to, and whether the club holds it.
  // Read-only — asked as soon as a card is read, before anyone has decided
  // to import it. The server owns the Jul-Jun boundary so the upload screen
  // cannot disagree with the rest of the app about which year a date is in.
  adminSeasonForDate: (playedAt) =>
    request(`/club-admin/manual-entries/seasons/for-date?played_at=${encodeURIComponent(playedAt)}`),
  adminUpdateSeason: (id, data) =>
    request(`/club-admin/manual-entries/seasons/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  adminDeleteManualSeason: (id) =>
    request(`/club-admin/manual-entries/seasons/${id}`, { method: 'DELETE' }),
  adminCreateManualGrade: (data) =>
    request('/club-admin/manual-entries/grades', { method: 'POST', body: JSON.stringify(data) }),
  adminDeleteManualGrade: (id) =>
    request(`/club-admin/manual-entries/grades/${id}`, { method: 'DELETE' }),
  adminListManualEntryKnownValues: () => request('/club-admin/manual-entries/known-values'),
  adminCheckScorecardDuplicate: (playedAt, opponent = '', excludeId = '') =>
    request(`/club-admin/manual-entries/scorecard/check-duplicate?played_at=${encodeURIComponent(playedAt)}&opponent=${encodeURIComponent(opponent)}${excludeId ? `&exclude_id=${encodeURIComponent(excludeId)}` : ''}`),

  // Upload Historical Scorecard: POST photo(s), get a reviewed both-team scorecard
  // back (the model reads them, we don't write anything until the admin imports).
  adminExtractScorecard: (fileList) => {
    const form = new FormData()
    Array.from(fileList).forEach(f => form.append('files', f))
    return fetch(`${BASE}/club-admin/manual-entries/scorecard/extract`, {
      method: 'POST', body: form, credentials: 'include',
    }).then(async r => {
      const text = await r.text()
      let body
      try { body = JSON.parse(text) } catch { throw new Error(`Server error (${r.status}): ${text.slice(0, 200)}`) }
      if (!r.ok) throw new Error(typeof body.detail === 'string' ? body.detail : `HTTP ${r.status}`)
      return body
    })
  },

  adminDownloadSeasonAdjustmentTemplate: () =>
    fetch(`${BASE}/club-admin/manual-entries/season-adjustments/template.csv`, { credentials: 'include' }),
  adminImportSeasonAdjustments: (file) => {
    const form = new FormData()
    form.append('file', file)
    return fetch(`${BASE}/club-admin/manual-entries/season-adjustments/import`, {
      method: 'POST', body: form, credentials: 'include',
    }).then(async r => {
      const text = await r.text()
      try { return JSON.parse(text) }
      catch { throw new Error(`Server error (${r.status}): ${text.slice(0, 160)}`) }
    })
  },
  adminDownloadManualGamesTemplate: () =>
    fetch(`${BASE}/club-admin/manual-entries/games/template.csv`, { credentials: 'include' }),
  // The scorecard import wizard: preview -> resolve -> commit, the same shape
  // the historical-stats import uses. `resolve` is read-only and idempotent,
  // so the review screen calls it again on every answer the admin changes.
  //
  // Which is why `preview` hands back a TOKEN and the two steps after it send
  // that rather than the rows: a club's recovered history is 184,661 rows and
  // about 145 MB as a JSON body, and re-sending it per keystroke is what made
  // a big import impossible. `rows` is still accepted by both, unchanged, for
  // a caller that would rather post them itself.
  adminPreviewManualGames: (file) => {
    const form = new FormData()
    form.append('file', file)
    return fetch(`${BASE}/club-admin/manual-entries/games/import/preview`, {
      method: 'POST', body: form, credentials: 'include',
    }).then(async r => {
      const text = await r.text()
      let body
      try { body = JSON.parse(text) } catch { throw new Error(`Server error (${r.status}): ${text.slice(0, 160)}`) }
      if (!r.ok) throw new Error(body?.detail || `Server error (${r.status})`)
      return body
    })
  },
  adminResolveManualGames: (payload) =>
    request('/club-admin/manual-entries/games/import/resolve', { method: 'POST', body: JSON.stringify(payload) }),
  adminCommitManualGames: (payload) =>
    request('/club-admin/manual-entries/games/import/commit', { method: 'POST', body: JSON.stringify(payload) }),

  adminImportManualGames: (file) => {
    const form = new FormData()
    form.append('file', file)
    return fetch(`${BASE}/club-admin/manual-entries/games/import`, {
      method: 'POST', body: form, credentials: 'include',
    }).then(async r => {
      const text = await r.text()
      try { return JSON.parse(text) }
      catch { throw new Error(`Server error (${r.status}): ${text.slice(0, 160)}`) }
    })
  },

  // Public marketing Contact form — store a club onboarding enquiry.
  submitOnboarding: (payload) =>
    request('/public/contact', { method: 'POST', body: JSON.stringify(payload) }),
  // Webinar registration (/demo). `webinarDetails` carries the one thing the
  // page can't know for itself — whether a recording has been published yet;
  // the date and labels render from src/data/webinar.js so the headline paints
  // without waiting on this.
  webinarDetails: () => request('/public/webinar'),
  registerForWebinar: (payload) =>
    request('/public/webinar/register', { method: 'POST', body: JSON.stringify(payload) }),
  superWebinarRegistrations: () => request('/club-admin/super/webinar-registrations'),
  // The escape hatch on the day — the hourly sweep is what normally sends
  // these, and nobody is emailed twice either way (the claim is on the row).
  superSendWebinarReminders: () =>
    request('/club-admin/super/webinar-reminders', { method: 'POST' }),
  // Push anyone StreamYard does not have yet. The register route pushes each
  // one as it arrives and the hourly pass retries; this is the catch-up for
  // registrations taken before that existed.
  superSyncWebinarStreamyard: () =>
    request('/club-admin/super/webinar-streamyard-sync', { method: 'POST' }),
  // Correct a registrant's name. StreamYard requires a surname and refuses a
  // blank one, so a single-word name cannot be pushed — this is what lets that
  // reason stop being true, since the push deliberately retries a skipped row.
  superPatchWebinarRegistration: (id, payload) =>
    request(`/club-admin/super/webinar-registrations/${id}`, {
      method: 'PATCH', body: JSON.stringify(payload),
    }),
  // Club lookup behind the Contact form's Club name field. Same Cricket
  // Australia club list the self-serve registration wizard searches, on the
  // Contact form's own endpoint so it works whether or not self-serve
  // registration is switched on.
  contactClubSearch: (q) =>
    request(`/public/contact/club-search?q=${encodeURIComponent(q)}`),

  // Super admin
  superOverview: () => request('/club-admin/super/overview'),
  superListOnboarding: () => request('/club-admin/super/onboarding-requests'),
  // Login-attempt audit log (super admin). opts: { limit, onlyFailures, q }
  // Better HQ > Reporting > Trial Summary: every club that signed up or went on a trial.
  superTrialSummary: () => request('/club-admin/super/trial-summary'),
  // Its Calendar view: trial dates, emails sent, setup steps and admin use per Perth day, start to end inclusive.
  superTrialCalendar: (start, end) => request(`/club-admin/super/trial-summary/calendar?start=${start}&end=${end}`),
  superListLoginAttempts: (opts = {}) => {
    const p = new URLSearchParams()
    if (opts.limit) p.set('limit', opts.limit)
    if (opts.onlyFailures) p.set('only_failures', 'true')
    if (opts.q) p.set('q', opts.q)
    const qs = p.toString()
    return request(`/club-admin/super/login-attempts${qs ? `?${qs}` : ''}`)
  },
  superUpdateOnboarding: (id, status) =>
    request(`/club-admin/super/onboarding-requests/${id}`, { method: 'PATCH', body: JSON.stringify({ status }) }),
  superDeleteOnboarding: (id) =>
    request(`/club-admin/super/onboarding-requests/${id}`, { method: 'DELETE' }),
  // Meta Ads HQ dashboard (super admin) — BetterCricket's own campaign spend.
  metaAdsSummary: () => request('/club-admin/meta-ads/summary'),
  // Live validity + expiry of both Meta tokens (ads_read + CAPI). Drives the
  // HQ page's expiry chip and the sidebar's attention badge.
  metaAdsTokenHealth: () => request('/club-admin/meta-ads/token-health'),
  metaAdsHistory: (days = 14) => request(`/club-admin/meta-ads/history?days=${days}`),
  metaAdsAdHistory: (adId, days = 30) => request(`/club-admin/meta-ads/ad-history/${adId}?days=${days}`),
  metaAdsRefresh: () => request('/club-admin/meta-ads/refresh', { method: 'POST' }),
  // Manual +/- correction to the Meta-reported lead count (indicative only).
  metaAdsAdjustLeads: (delta, note = '') =>
    request('/club-admin/meta-ads/leads/adjust', { method: 'POST', body: JSON.stringify({ delta, note }) }),
  metaAdsLeadAdjustments: () => request('/club-admin/meta-ads/leads/adjustments'),
  metaAdsAdSignups: () => request('/club-admin/meta-ads/ad-signups'),
  // `scope`: 'campaign' (default, the selected campaign's visitors from its restart date)
  // or 'all' (every source). The period is `days`.
  metaAdsRegistrationFunnel: (days = 30, scope = 'campaign') =>
    request(`/club-admin/meta-ads/registration-funnel?days=${days}&scope=${scope}`),
  // The on-site traffic card for the SELECTED campaign (the Usage page's own is all traffic).
  metaAdsOnsite: (days = 30, scope = 'campaign') =>
    request(`/club-admin/meta-ads/onsite?days=${days}&scope=${scope}`),
  // "Clubs selected"/"Clubs searched" are a follow-up/lead-management list,
  // not a funnel-stat window — default to a full year so a super admin sees
  // every past lead, not just the last 30 days (server caps at 730).
  metaAdsSelectedClubs: (days = 365, scope = 'campaign') =>
    request(`/club-admin/meta-ads/selected-clubs?days=${days}&scope=${scope}`),
  // Clubs typed into the search box (results loaded) but not necessarily
  // clicked — the interest before a selection. See searched-clubs endpoint.
  metaAdsSearchedClubs: (days = 365, scope = 'campaign') =>
    request(`/club-admin/meta-ads/searched-clubs?days=${days}&scope=${scope}`),
  // Clubs whose season page (/preview/<token>) a visitor opened, with or without a search.
  metaAdsSeasonPageClubs: (days = 365, scope = 'campaign') =>
    request(`/club-admin/meta-ads/season-page-clubs?days=${days}&scope=${scope}`),
  metaAdsHideSelection: (name, days = 365, scope = 'campaign') =>
    request(`/club-admin/meta-ads/selected-clubs/hide?days=${days}&scope=${scope}`, { method: 'POST', body: JSON.stringify({ name }) }),
  metaAdsUnhideSelection: (name, days = 365, scope = 'campaign') =>
    request(`/club-admin/meta-ads/selected-clubs/unhide?days=${days}&scope=${scope}`, { method: 'POST', body: JSON.stringify({ name }) }),
  // Campaign picker — list the ad account's campaigns + which one the dashboard
  // is scoped to, and switch it (stored in the DB, no .env edit / redeploy).
  metaAdsCampaigns: () => request('/club-admin/meta-ads/campaigns'),
  metaAdsSetCampaign: (campaignId) =>
    request('/club-admin/meta-ads/campaign', { method: 'POST', body: JSON.stringify({ campaign_id: campaignId }) }),
  // "Counting since" cutoff — excludes data from before it out of the
  // on-site funnel/table numbers and Meta's own campaign insights (never the
  // "Free trial registrations" KPI, which always counts every real
  // completed registration). Pass null/omit `since` to clear it.
  metaAdsCountingSince: () => request('/club-admin/meta-ads/counting-since'),
  metaAdsSetCountingSince: (since) =>
    request('/club-admin/meta-ads/counting-since', { method: 'POST', body: JSON.stringify({ since }) }),
  // Re-scope the admin app to another club. Pass null to return to the home
  // club. A super admin may pick any club; a club admin only a club a Super
  // Admin has linked to theirs. Returns the fresh /auth/me payload.
  switchClub: (clubId) =>
    request('/auth/switch-club', { method: 'POST', body: JSON.stringify({ club_id: clubId }) }),
  // Linked clubs (migration 322): a Super Admin groups clubs so their Club
  // Admins can switch between them.
  // Privacy requests: find a person at any club, and download the PDF of what we
  // hold about them. The PDF needs the session cookie, so it is fetched directly.
  superFindPrivacyPlayers: (q) => request(`/club-admin/super/privacy/players?q=${encodeURIComponent(q)}`),
  superPlayerDataReport: async (id) => {
    const res = await fetch(`${BASE}/club-admin/super/privacy/players/${id}/data-report.pdf`, { credentials: 'include' })
    if (!res.ok) {
      let detail = ''
      try { detail = (await res.json()).detail } catch { /* not JSON */ }
      throw new Error(detail || `Could not create the report (${res.status})`)
    }
    const m = /filename="([^"]+)"/.exec(res.headers.get('content-disposition') || '')
    return { blob: await res.blob(), filename: m ? m[1] : 'data-held.pdf' }
  },
  superListClubLinks: () => request('/club-admin/super/club-links'),
  superLinkClubs: (clubAId, clubBId) =>
    request('/club-admin/super/club-links', { method: 'POST', body: JSON.stringify({ club_a_id: clubAId, club_b_id: clubBId }) }),
  superUnlinkClub: (clubId) =>
    request(`/club-admin/super/club-links/${clubId}`, { method: 'DELETE' }),
  superListClubs: (includeArchived = false) =>
    request(`/club-admin/super/clubs${includeArchived ? '?include_archived=true' : ''}`),
  // CSV export: clubs with a module trial expiring within `days` (default 3),
  // club admin name/email with a Club Directory fallback baked in server-side.
  superExportTrialsEndingSoon: (days = 3) =>
    fetch(`${BASE}/club-admin/super/clubs/trials-ending-soon.csv?days=${days}`, { credentials: 'include' }),
  superGetGeneralSettings: () => request('/club-admin/super/general-settings'),
  superUpdateGeneralSettings: (data) =>
    request('/club-admin/super/general-settings', { method: 'PATCH', body: JSON.stringify(data) }),
  // Backup/restore task history + current DB size stats (super admin).
  superListBackupTasks: (params = {}) => {
    const q = new URLSearchParams(params).toString()
    return request(`/club-admin/super/backups${q ? `?${q}` : ''}`)
  },
  superBackupStats: () => request('/club-admin/super/backups/stats'),
  superRunBackupNow: () => request('/club-admin/super/backups/run', { method: 'POST' }),
  // Manual, on-demand download of a backup bundle file — still age-encrypted
  // in transit, same as it sits on disk (no offsite auto-sync anywhere).
  superDownloadBackupFile: (taskId, file) =>
    fetch(`${BASE}/club-admin/super/backups/${taskId}/download?file=${file}`, { credentials: 'include' }),
  // Restore is available both over SSH (ops/backup/restore.sh, unchanged) and
  // here — gated by a typed confirmation word plus the private key itself,
  // entered fresh every time and never stored (see backup_admin.py's module
  // docstring for the full safety model).
  superBackupRestoreFull: (taskId, confirmWord, privateKey) =>
    request(`/club-admin/super/backups/${taskId}/restore-full`, {
      method: 'POST', body: JSON.stringify({ confirm_word: confirmWord, private_key: privateKey }),
    }),
  superBackupRestoreClub: (taskId, orgId, confirmWord, privateKey) =>
    request(`/club-admin/super/backups/${taskId}/restore-club`, {
      method: 'POST', body: JSON.stringify({ org_id: orgId, confirm_word: confirmWord, private_key: privateKey }),
    }),
  // Self-serve club trial registration (internal, flag-gated — see
  // docs/self-serve-trial-onboarding-plan.md). 404s while the platform flag is off.
  selfServeTrialStatus: () => request('/self-serve-trial/status'),
  selfServeTrialSearch: (q) => request(`/self-serve-trial/search?q=${encodeURIComponent(q)}`),
  selfServeTrialPrepare: (data) =>
    request('/self-serve-trial/prepare', { method: 'POST', body: JSON.stringify(data) }),
  selfServeTrialValidateAdmin: (data) =>
    request('/self-serve-trial/validate-admin', { method: 'POST', body: JSON.stringify(data) }),
  selfServeTrialSendCode: (email) =>
    request('/self-serve-trial/verify-email/send', { method: 'POST', body: JSON.stringify({ email }) }),
  selfServeTrialCheckCode: (email, code) =>
    request('/self-serve-trial/verify-email/check', { method: 'POST', body: JSON.stringify({ email, code }) }),
  selfServeTrialVerificationStatus: (email) =>
    request(`/self-serve-trial/verify-email/status?email=${encodeURIComponent(email)}`),
  selfServeTrialAcknowledge: (data) =>
    request('/self-serve-trial/acknowledge', { method: 'POST', body: JSON.stringify(data) }),
  selfServeTrialSubmit: (data) =>
    request('/self-serve-trial/submit', { method: 'POST', body: JSON.stringify(data) }),
  selfServeTrialLoginAs: (userId) =>
    request(`/self-serve-trial/login-as/${userId}`, { method: 'POST' }),

  // Public self-serve trial registration (the /trial ad-campaign landing page)
  // — unauthenticated mirrors of the selfServeTrial* endpoints above, same
  // wizard, no super-admin session. 404s while the platform flag is off.
  publicSelfServeStatus: () => request('/public/self-serve/status'),
  publicTrustedClubs: () => request('/public/trusted-clubs'),
  publicSelfServeSearch: (q) => request(`/public/self-serve/search?q=${encodeURIComponent(q)}`),
  // /trial: a registered club whose trial has ended asks for more time. Emailed to staff.
  publicRequestTrialExtension: (data) =>
    request('/public/self-serve/request-trial-extension', { method: 'POST', body: JSON.stringify(data) }),
  publicSelfServePrepare: (data) =>
    request('/public/self-serve/prepare', { method: 'POST', body: JSON.stringify(data) }),
  publicSelfServeValidateAdmin: (data) =>
    request('/public/self-serve/validate-admin', { method: 'POST', body: JSON.stringify(data) }),
  publicSelfServeSendCode: (email) =>
    request('/public/self-serve/verify-email/send', { method: 'POST', body: JSON.stringify({ email }) }),
  publicSelfServeCheckCode: (email, code) =>
    request('/public/self-serve/verify-email/check', { method: 'POST', body: JSON.stringify({ email, code }) }),
  publicSelfServeAcknowledge: (data) =>
    request('/public/self-serve/acknowledge', { method: 'POST', body: JSON.stringify(data) }),
  publicSelfServeSubmit: (data) =>
    request('/public/self-serve/submit', { method: 'POST', body: JSON.stringify(data) }),
  // Fire-and-forget step-transition beacon for the registration funnel
  // breakdown on the Meta Ads dashboard — callers should not await/block on
  // this (see trackFunnelStep in SelfServeTrialModal.jsx).
  // A prospect club's teaser page (/preview/:token). Unauthenticated; the token is the credential.
  publicTeaser: (token) => request(`/public/teaser/${encodeURIComponent(token)}`),
  // The teaser page for the club a visitor just picked on /trial. `ids` are
  // every identifier the picker gave for it (CA's `id` / `organisationGuid`,
  // PlayHQ's `playHQId`); the server matches on any of them and answers
  // { found: false } for a club it holds no teaser for.
  publicTeaserByClub: (ids) =>
    request(`/public/teaser/by-club?${mktQS({ id: [...new Set((ids || []).filter(Boolean).map(String))] })}`),
  publicTeaserEvent: (token, kind, section = null, visitorId = null) =>
    request(`/public/teaser/${encodeURIComponent(token)}/event`, {
      method: 'POST', body: JSON.stringify({ kind, section, visitor_id: visitorId }),
    }),
  publicSelfServeTrackStep: (step, visitorId, club = null) =>
    request('/public/self-serve/track-step', {
      method: 'POST',
      body: JSON.stringify({
        step,
        visitor_id: visitorId,
        // Sent with club_prepared (the picked club) and club_searched (the top
        // result a search returned) so a dropped-off visitor's club is
        // recoverable on the Meta Ads page. `query` is the raw text typed and
        // `result_count` how many clubs came back — both sent only with
        // club_searched. The count is what tells a search that identified ONE
        // club from a half-typed query whose top match means nothing.
        club_name: club?.name || undefined,
        club_org_id: club?.org_id || undefined,
        query: club?.query || undefined,
        result_count: club?.result_count,
      }),
    }),
  // Association socials workspaces (BetterSocials only, no club behind them).
  superListAssociationWorkspaces: () => request('/club-admin/super/association-workspaces'),
  // BetterAssociation's nominated users (routers/club_admin, services/association_access.py).
  superAssociationAccess: () => request('/club-admin/super/association-access'),
  superCreateAssociationUser: (data) => request('/club-admin/super/association-users', { method: 'POST', body: JSON.stringify(data) }),
  superSetAssociationAccess: (userId, workspaceIds) =>
    request(`/club-admin/super/association-access/${userId}`, { method: 'PUT', body: JSON.stringify({ workspace_ids: workspaceIds }) }),
  superCreateAssociationWorkspace: (data) =>
    request('/club-admin/super/association-workspaces', { method: 'POST', body: JSON.stringify(data) }),
  superCreateClub: (data) =>
    request('/club-admin/super/clubs', { method: 'POST', body: JSON.stringify(data) }),
  superPatchClub: (clubId, data) =>
    request(`/club-admin/super/clubs/${clubId}`, { method: 'PATCH', body: JSON.stringify(data) }),
  superArchiveClub: (clubId) =>
    request(`/club-admin/super/clubs/${clubId}/archive`, { method: 'POST' }),
  superRestoreClub: (clubId) =>
    request(`/club-admin/super/clubs/${clubId}/restore`, { method: 'POST' }),
  // Club merger — fold a source club's synced history into a target club,
  // then archive the source (services/org_merge.py).
  superClubMergePreview: (sourceClubId, targetClubId) =>
    request(`/club-admin/super/clubs/${sourceClubId}/merge-preview?target_id=${targetClubId}`),
  superClubMerge: (sourceClubId, targetClubId) =>
    request(`/club-admin/super/clubs/${sourceClubId}/merge-into/${targetClubId}`, { method: 'POST' }),
  // Retroactive fix for a club merged before season/grade-stats repointing
  // was added to merge_organisation — repoints orphaned player_season_stats/
  // player_season_grade_stats rows left on the old predecessor's season/grade.
  superClubRepairMergeStats: (clubId) =>
    request(`/club-admin/super/clubs/${clubId}/repair-merge-stats`, { method: 'POST' }),
  // Pause Sync / Cancel Sync / Continue Sync for a club's current Full Sync
  // (migration 160) — All Clubs row actions.
  superClubSyncControl: (clubId, action) =>
    request(`/club-admin/super/clubs/${clubId}/sync-control`, { method: 'POST', body: JSON.stringify({ action }) }),
  // Per-module subscriptions (migration 118).
  superStartModuleTrial: (clubId, moduleKey, body = {}) =>
    request(`/club-admin/super/clubs/${clubId}/modules/${moduleKey}/trial`, { method: 'POST', body: JSON.stringify(body) }),
  superPatchModule: (clubId, moduleKey, data) =>
    request(`/club-admin/super/clubs/${clubId}/modules/${moduleKey}`, { method: 'PATCH', body: JSON.stringify(data) }),
  superRemoveModule: (clubId, moduleKey) =>
    request(`/club-admin/super/clubs/${clubId}/modules/${moduleKey}`, { method: 'DELETE' }),
  // Primary / owner admin (migration 118).
  superListClubAdmins: (clubId) => request(`/club-admin/super/clubs/${clubId}/admins`),
  superSetPrimaryAdmin: (clubId, userId) =>
    request(`/club-admin/super/clubs/${clubId}/primary-admin`, { method: 'PUT', body: JSON.stringify({ user_id: userId }) }),
  getPrimaryAdmin: () => request('/club-admin/primary-admin'),
  transferPrimaryAdmin: (userId) =>
    request('/club-admin/primary-admin/transfer', { method: 'POST', body: JSON.stringify({ user_id: userId }) }),
  // Account / plan status page (Phase 19) — per-module Subscribed / In Trial /
  // Trial Expired / Never Trialed status plus trial/subscribe eligibility.
  accountGetPlan: () => request('/club-admin/account/plan'),
  // Per-account UI preferences (namespaced JSON). getUiPrefs -> { prefs }.
  // setUiPrefs shallow-merges by namespace (send { ns: value }, or { ns: null }
  // to clear). Persists across sessions/devices, unlike localStorage.
  getUiPrefs: () => request('/club-admin/account/ui-prefs'),
  setUiPrefs: (prefs) => request('/club-admin/account/ui-prefs', { method: 'PATCH', body: JSON.stringify({ prefs }) }),
  getOwnProfile: () => request('/club-admin/account/profile'),
  patchOwnProfile: (body) => request('/club-admin/account/profile', { method: 'PATCH', body: JSON.stringify(body) }),
  // Self-service instant trial start / cancel (Dashboard "START TRIAL" and the
  // Account page's per-row actions) — bypass the module-requests queue entirely.
  startModuleTrial: (moduleKey) =>
    request(`/club-admin/modules/${moduleKey}/start-trial`, { method: 'POST' }),
  cancelModule: (moduleKey, confirmText) =>
    request(`/club-admin/modules/${moduleKey}/cancel`, { method: 'POST', body: JSON.stringify({ confirm: confirmText }) }),
  // Module action requests — the trial/subscription queue (migration 119).
  requestModule: (moduleKey, kind = 'trial', note) =>
    request('/club-admin/module-requests', { method: 'POST', body: JSON.stringify({ module_key: moduleKey, kind, note }) }),
  // Stripe Checkout billing (migration 150) — flag-gated, see
  // platform_settings.billing_checkout_enabled. billingQuote is pure price
  // math (no Stripe call); billingCreateCheckoutSession creates a real
  // Checkout Session and returns its redirect URL. couponCode (migration 154)
  // is optional on both — a discount-coupon redeemed alongside a fresh
  // subscribe, see services/discount_coupons.py.
  billingQuote: (moduleKeys, couponCode) =>
    request('/club-admin/billing/quote', {
      method: 'POST',
      body: JSON.stringify({ module_keys: moduleKeys, coupon_code: couponCode || undefined }),
    }),
  billingCreateCheckoutSession: (moduleKeys, couponCode) =>
    request('/club-admin/billing/checkout-session', {
      method: 'POST',
      body: JSON.stringify({ module_keys: moduleKeys, coupon_code: couponCode || undefined }),
    }),
  billingListInvoices: () => request('/club-admin/billing/invoices'),
  // Pay by invoice (migration 308) — routers/billing.py + services/invoice_billing.py.
  // Invoicing is arranged by a Super Admin (the super* calls, by club id); a
  // club reads its own overview and can have an open invoice re-emailed.
  // billingSetMethod / billingRequestInvoice are kept for now but no screen
  // calls them: the server refuses both for anyone but a Super Admin.
  billingInvoiceOverview: () => request('/club-admin/billing/invoice-billing'),
  billingSetMethod: (method) =>
    request('/club-admin/billing/billing-method', { method: 'PUT', body: JSON.stringify({ method }) }),
  billingRequestInvoice: (moduleKeys, couponCode) =>
    request('/club-admin/billing/invoices/request', {
      method: 'POST',
      body: JSON.stringify({ module_keys: moduleKeys, coupon_code: couponCode || undefined }),
    }),
  billingResendInvoice: (invoiceId) =>
    request(`/club-admin/billing/invoices/${invoiceId}/resend`, { method: 'POST' }),
  superInvoiceOverview: (orgId) => request(`/club-admin/billing/super/clubs/${orgId}/invoice-billing`),
  superSetBillingMethod: (orgId, method) =>
    request(`/club-admin/billing/super/clubs/${orgId}/billing-method`, { method: 'PUT', body: JSON.stringify({ method }) }),
  superInvoiceQuote: (orgId, moduleKeys, couponCode) =>
    request(`/club-admin/billing/super/clubs/${orgId}/invoice-quote`, {
      method: 'POST',
      body: JSON.stringify({ module_keys: moduleKeys, coupon_code: couponCode || undefined }),
    }),
  superRequestInvoice: (orgId, moduleKeys, couponCode) =>
    request(`/club-admin/billing/super/clubs/${orgId}/invoices`, {
      method: 'POST',
      body: JSON.stringify({ module_keys: moduleKeys, coupon_code: couponCode || undefined }),
    }),
  superIssueRenewalInvoice: (orgId) =>
    request(`/club-admin/billing/super/clubs/${orgId}/renewal-invoice`, { method: 'POST' }),
  superResendInvoice: (orgId, invoiceId) =>
    request(`/club-admin/billing/super/clubs/${orgId}/invoices/${invoiceId}/resend`, { method: 'POST' }),
  superVoidInvoice: (orgId, invoiceId) =>
    request(`/club-admin/billing/super/clubs/${orgId}/invoices/${invoiceId}/void`, { method: 'POST' }),
  // Payment method management — routers/billing.py. Primary-admin self-serve
  // (current club) and Super Admin (any club by org_id) share the same
  // response shape ({default_payment_method_id, payment_methods}).
  billingListPaymentMethods: () => request('/club-admin/billing/payment-methods'),
  billingCreatePaymentMethodSetupSession: () =>
    request('/club-admin/billing/payment-methods/setup-session', { method: 'POST' }),
  billingSetDefaultPaymentMethod: (pmId) =>
    request(`/club-admin/billing/payment-methods/${pmId}/default`, { method: 'POST' }),
  billingRemovePaymentMethod: (pmId) =>
    request(`/club-admin/billing/payment-methods/${pmId}`, { method: 'DELETE' }),
  superListPaymentMethods: (orgId) =>
    request(`/club-admin/billing/super/clubs/${orgId}/payment-methods`),
  superCreatePaymentMethodSetupSession: (orgId) =>
    request(`/club-admin/billing/super/clubs/${orgId}/payment-methods/setup-session`, { method: 'POST' }),
  superSetDefaultPaymentMethod: (orgId, pmId) =>
    request(`/club-admin/billing/super/clubs/${orgId}/payment-methods/${pmId}/default`, { method: 'POST' }),
  superRemovePaymentMethod: (orgId, pmId) =>
    request(`/club-admin/billing/super/clubs/${orgId}/payment-methods/${pmId}`, { method: 'DELETE' }),
  // Super-Admin-only rollup of every discount actually paid out, sourced from
  // billing_invoices — see routers/billing.py::discount_report.
  superDiscountReport: (dateFrom, dateTo) => {
    const params = new URLSearchParams()
    if (dateFrom) params.set('date_from', dateFrom)
    if (dateTo) params.set('date_to', dateTo)
    const qs = params.toString()
    return request(`/club-admin/billing/discount-report${qs ? `?${qs}` : ''}`)
  },
  // Named people only — routers/revenues.py. basis: 'fy' | 'season'.
  superRevenues: (basis) => request(`/club-admin/super/revenues?basis=${encodeURIComponent(basis)}`),
  // Setup Wizard analytics (super-admin) — routers/wizard_analytics.py.
  superWizardAnalytics: () => request('/club-admin/super/wizard-analytics'),
  // BetterCricket-managed discount coupons (migration 154) —
  // routers/discount_coupons.py. couponRedeem is the club-facing "apply a
  // code to my already-live subscription ahead of renewal" action; the rest
  // are Super-Admin catalogue CRUD.
  couponRedeem: (code) =>
    request('/club-admin/coupons/redeem', { method: 'POST', body: JSON.stringify({ code }) }),
  superListCoupons: () => request('/club-admin/coupons'),
  superCreateCoupon: (data) =>
    request('/club-admin/coupons', { method: 'POST', body: JSON.stringify(data) }),
  superUpdateCoupon: (couponId, data) =>
    request(`/club-admin/coupons/${couponId}`, { method: 'PATCH', body: JSON.stringify(data) }),
  superDeactivateCoupon: (couponId) =>
    request(`/club-admin/coupons/${couponId}/deactivate`, { method: 'POST' }),
  superCouponRedemptions: (couponId) => request(`/club-admin/coupons/${couponId}/redemptions`),
  superRevokeCouponRedemption: (couponId, redemptionId) =>
    request(`/club-admin/coupons/${couponId}/revoke/${redemptionId}`, { method: 'POST' }),
  superForceApplyCoupon: (organisationId, code) =>
    request('/club-admin/coupons/force-apply', {
      method: 'POST',
      body: JSON.stringify({ organisation_id: organisationId, code }),
    }),
  listMyModuleRequests: () => request('/club-admin/module-requests'),
  superListModuleRequests: (status) =>
    request(`/club-admin/super/module-requests${status ? `?status=${encodeURIComponent(status)}` : ''}`),
  superCountModuleRequests: () => request('/club-admin/super/module-requests/count'),
  superApproveModuleRequest: (id, body = {}) =>
    request(`/club-admin/super/module-requests/${id}/approve`, { method: 'POST', body: JSON.stringify(body) }),
  superDismissModuleRequest: (id) =>
    request(`/club-admin/super/module-requests/${id}/dismiss`, { method: 'POST' }),
  // BetterComms sending tiers (migration 125). Club-facing:
  commsGetLimits: () => request('/club-admin/comms/limits'),
  commsRequestLimit: (body = {}) =>
    request('/club-admin/comms/limits/request', { method: 'POST', body: JSON.stringify(body) }),
  // Super-admin tier-request queue + suspensions.
  superListCommsRequests: (status) =>
    request(`/club-admin/super/comms/requests${status ? `?status=${encodeURIComponent(status)}` : ''}`),
  superCountCommsRequests: () => request('/club-admin/super/comms/requests/count'),
  superApproveCommsRequest: (id, body = {}) =>
    request(`/club-admin/super/comms/requests/${id}/approve`, { method: 'POST', body: JSON.stringify(body) }),
  superDenyCommsRequest: (id, body = {}) =>
    request(`/club-admin/super/comms/requests/${id}/deny`, { method: 'POST', body: JSON.stringify(body) }),
  superReinstateComms: (clubId, body = {}) =>
    request(`/club-admin/super/clubs/${clubId}/comms/reinstate`, { method: 'POST', body: JSON.stringify(body) }),
  // Account send rate (AWS ceiling + our pacing rate), super-admin managed.
  superGetCommsRates: () => request('/club-admin/super/comms/rates'),
  superUpdateCommsRates: (body = {}) =>
    request('/club-admin/super/comms/rates', { method: 'PATCH', body: JSON.stringify(body) }),
  // Super-admin messages on the club admin dashboard (routers/admin_broadcasts.py).
  getAdminBroadcasts: () => request('/club-admin/broadcasts'),
  markAdminBroadcastsSeen: (ids) =>
    request('/club-admin/broadcasts/seen', { method: 'POST', body: JSON.stringify({ ids }) }),
  dismissAdminBroadcast: (id) =>
    request(`/club-admin/broadcasts/${id}/dismiss`, { method: 'POST' }),
  // The admin help window (routers/support_chat.py): who to open Chatwoot as, or { enabled: false }.
  getSupportChatIdentity: () => request('/club-admin/support-chat/identity'),
  // The posted daily updates, for the What's New page (any club admin).
  getProductUpdates: () => request('/club-admin/product-updates'),
  // Daily product update (routers/product_updates.py): the Stop switch, a preview
  // of the next post, the log of every attempt, Run now, and Take down.
  superProductUpdates: () => request('/club-admin/super/product-updates'),
  superProductUpdatesControl: (paused) =>
    request('/club-admin/super/product-updates/control', { method: 'POST', body: JSON.stringify({ paused }) }),
  superProductUpdatesPreview: () =>
    request('/club-admin/super/product-updates/preview', { method: 'POST' }),
  superProductUpdatesRun: () =>
    request('/club-admin/super/product-updates/run', { method: 'POST' }),
  superProductUpdatesBackfill: () =>
    request('/club-admin/super/product-updates/backfill', { method: 'POST' }),
  superProductUpdatesTakeDown: (id) =>
    request(`/club-admin/super/product-updates/${id}`, { method: 'DELETE' }),
  superListBroadcasts: () => request('/club-admin/super/broadcasts'),
  superBroadcastAudience: () => request('/club-admin/super/broadcasts/audience'),
  superCreateBroadcast: (data) =>
    request('/club-admin/super/broadcasts', { method: 'POST', body: JSON.stringify(data) }),
  superUpdateBroadcast: (id, data) =>
    request(`/club-admin/super/broadcasts/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  superClearBroadcast: (id) => request(`/club-admin/super/broadcasts/${id}/clear`, { method: 'POST' }),
  superRestoreBroadcast: (id) => request(`/club-admin/super/broadcasts/${id}/restore`, { method: 'POST' }),
  superResetBroadcastViews: (id) => request(`/club-admin/super/broadcasts/${id}/reset-views`, { method: 'POST' }),
  superDeleteBroadcast: (id) => request(`/club-admin/super/broadcasts/${id}`, { method: 'DELETE' }),
  superBroadcastRecipients: (id) => request(`/club-admin/super/broadcasts/${id}/recipients`),
  superListUsers: () => request('/club-admin/super/users'),
  superCreateUser: (data) =>
    request('/club-admin/super/users', { method: 'POST', body: JSON.stringify(data) }),
  superUpdateUser: (userId, data) =>
    request(`/club-admin/super/users/${userId}`, { method: 'PATCH', body: JSON.stringify(data) }),
  superDeleteUser: (userId) =>
    request(`/club-admin/super/users/${userId}`, { method: 'DELETE' }),

  // Sales Workspace — same access for a 'sales' role user or a super admin
  // (see routers/auth.py's require_sales_or_super); a 'sales' caller is
  // always restricted server-side to their own assigned clubs regardless of
  // what filters are sent here.
  salesWorkspaceClubs: (params = {}) => {
    const qs = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => {
      if (Array.isArray(v)) { if (v.length) qs.set(k, v.join(',')); return }
      if (v !== undefined && v !== null && v !== '' && v !== false) qs.set(k, v)
    })
    const q = qs.toString()
    return request(`/club-admin/sales-workspace/clubs${q ? `?${q}` : ''}`)
  },
  salesWorkspaceTeam: () => request('/club-admin/sales-workspace/team'),
  salesWorkspaceStaff: () => request('/club-admin/sales-workspace/staff'),
  salesWorkspaceEventOwners: () => request('/club-admin/sales-workspace/event-owners'),
  salesWorkspacePerformance: (ownerUserId) => {
    const qs = ownerUserId ? `?owner_user_id=${ownerUserId}` : ''
    return request(`/club-admin/sales-workspace/performance${qs}`)
  },
  // The clubs behind one clickable figure on the Performance screen. `params`
  // is the cell's own identity ({panel:'activity', window, metric, user_id} or
  // {panel:'pipeline', owner, cell, contacted_only}) — the server re-derives
  // the number from it, so the list always matches what was clicked.
  salesWorkspaceDrilldown: (params) => {
    const qs = new URLSearchParams(
      Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== '')
    ).toString()
    return request(`/club-admin/sales-workspace/performance/drilldown?${qs}`)
  },
  salesWorkspaceClub: (dealId) => request(`/club-admin/sales-workspace/clubs/${dealId}`),
  // Fetched separately from the drawer payload on purpose — a club whose
  // suburb polygon has never been cached costs an upstream Nominatim
  // lookup, which used to hold up the whole detail pane.
  salesWorkspaceClubBoundary: (dealId) =>
    request(`/club-admin/sales-workspace/clubs/${dealId}/boundary`),
  // Where the club came from — the /trial pick, how far its registration got,
  // and the Meta ad behind it. Its own request so the beacon reads behind it
  // can't hold up the detail pane.
  salesWorkspaceClubSignals: (dealId) =>
    request(`/club-admin/sales-workspace/clubs/${dealId}/signals`),
  // The engagement breakdown and the website analytics. Its own request for
  // the same reason as the two above: both walk big tables, and a club with
  // real history took long enough to hold the whole drawer hostage.
  salesWorkspaceClubAnalytics: (dealId) =>
    request(`/club-admin/sales-workspace/clubs/${dealId}/analytics`),
  salesWorkspaceCallOutcomes: () => request('/club-admin/sales-workspace/call-outcomes'),
  salesWorkspaceLogCall: (dealId, data) =>
    request(`/club-admin/sales-workspace/clubs/${dealId}/calls`, { method: 'POST', body: JSON.stringify(data) }),
  salesWorkspaceAddNote: (dealId, data) =>
    request(`/club-admin/sales-workspace/clubs/${dealId}/notes`, { method: 'POST', body: JSON.stringify(data) }),
  salesWorkspaceEditNote: (dealId, activityId, data) =>
    request(`/club-admin/sales-workspace/clubs/${dealId}/notes/${activityId}`, { method: 'PATCH', body: JSON.stringify(data) }),
  salesWorkspaceAddContact: (dealId, data) =>
    request(`/club-admin/sales-workspace/clubs/${dealId}/contacts`, { method: 'POST', body: JSON.stringify(data) }),
  salesWorkspaceSetInterest: (dealId, moduleKeys) =>
    request(`/club-admin/sales-workspace/clubs/${dealId}/interest`, {
      method: 'PATCH', body: JSON.stringify({ module_keys: moduleKeys }),
    }),

  // ─── Sales Commissions (super admin) ───────────────────────────────────
  salesCommissions: () => request('/club-admin/sales-commissions'),
  salesCommissionPeriods: (periodType) =>
    request(`/club-admin/sales-commissions/periods?period_type=${encodeURIComponent(periodType)}`),
  salesCommissionDeals: (repUserId, status) =>
    request(`/club-admin/sales-commissions/deals?rep_user_id=${encodeURIComponent(repUserId)}`
            + `&status=${encodeURIComponent(status)}`),
  salesCommissionSetRate: (userId, ratePercent) =>
    request('/club-admin/sales-commissions/rate', {
      method: 'PUT', body: JSON.stringify({ user_id: userId, rate_percent: ratePercent }),
    }),
  salesCommissionClearRate: (userId) =>
    request(`/club-admin/sales-commissions/rate/${userId}`, { method: 'DELETE' }),
  salesCommissionAddPayment: (payload) =>
    request('/club-admin/sales-commissions/payments', {
      method: 'POST', body: JSON.stringify(payload),
    }),
  salesCommissionDeletePayment: (paymentId) =>
    request(`/club-admin/sales-commissions/payments/${paymentId}`, { method: 'DELETE' }),
  // confirmReassign answers the server's "this club has been attributed to X"
  // 409 — the club is a sales rep's for commission and this hands it
  // somewhere else. Never send it up front: the point is that a super admin
  // sees the prompt first.
  salesWorkspaceAssign: (dealId, ownerUserId, confirmReassign = false) =>
    request(`/club-admin/sales-workspace/clubs/${dealId}/assign`, {
      method: 'PATCH',
      body: JSON.stringify({ owner_user_id: ownerUserId || null, confirm_reassign: confirmReassign }),
    }),
  // unassign=true sends the selected clubs back into the shared pool
  // (owner_user_id cleared to NULL) — ownerUserIds is ignored either way.
  salesWorkspaceBulkAssign: (dealIds, ownerUserIds, unassign = false, confirmReassign = false) =>
    request('/club-admin/sales-workspace/bulk-assign', {
      method: 'POST',
      body: JSON.stringify({
        deal_ids: dealIds, owner_user_ids: ownerUserIds, unassign, confirm_reassign: confirmReassign,
      }),
    }),
  salesWorkspaceStartTrial: (dealId, data) =>
    request(`/club-admin/sales-workspace/clubs/${dealId}/start-trial`, { method: 'POST', body: JSON.stringify(data) }),
  salesWorkspaceExtendTrial: (dealId, data) =>
    request(`/club-admin/sales-workspace/clubs/${dealId}/extend-trial`, { method: 'POST', body: JSON.stringify(data) }),
  salesWorkspaceSetDoNotContact: (dealId, contactId, doNotContact, reason) =>
    request(`/club-admin/sales-workspace/clubs/${dealId}/contacts/${contactId}/do-not-contact`, {
      method: 'PATCH', body: JSON.stringify({ do_not_contact: doNotContact, reason: reason || null }),
    }),
  salesWorkspaceFollowUps: (ownerUserId) => {
    const qs = ownerUserId ? `?owner_user_id=${ownerUserId}` : ''
    return request(`/club-admin/sales-workspace/follow-ups${qs}`)
  },
  salesWorkspaceCompleteFollowUp: (activityId) =>
    request(`/club-admin/sales-workspace/follow-ups/${activityId}/done`, { method: 'POST' }),
  salesWorkspaceEmailTemplates: () => request('/club-admin/sales-workspace/email-templates'),
  salesWorkspaceEmailPreview: (dealId, data) =>
    request(`/club-admin/sales-workspace/clubs/${dealId}/email-preview`, { method: 'POST', body: JSON.stringify(data) }),
  salesWorkspaceSendEmail: (dealId, data) =>
    request(`/club-admin/sales-workspace/clubs/${dealId}/email`, { method: 'POST', body: JSON.stringify(data) }),
  salesWorkspaceLists: () => request('/club-admin/sales-workspace/lists'),
  salesWorkspaceList: (listId) => request(`/club-admin/sales-workspace/lists/${listId}`),
  salesWorkspaceImportFromWizardClubs: (data) =>
    request('/club-admin/sales-workspace/lists/from-wizard-clubs', { method: 'POST', body: JSON.stringify(data) }),
  salesWorkspaceImportFromCrmDeals: (data) =>
    request('/club-admin/sales-workspace/lists/from-crm-deals', { method: 'POST', body: JSON.stringify(data) }),
  salesWorkspaceListEvents: () => request('/club-admin/sales-workspace/events'),
  salesWorkspaceClubContacts: (dealId) => request(`/club-admin/sales-workspace/clubs/${dealId}/contacts`),
  salesWorkspaceCreateEvent: (data) =>
    request('/club-admin/sales-workspace/events', { method: 'POST', body: JSON.stringify(data) }),
  salesWorkspaceUpdateEvent: (eventId, data) =>
    request(`/club-admin/sales-workspace/events/${eventId}`, { method: 'PATCH', body: JSON.stringify(data) }),
  salesWorkspaceDeleteEvent: (eventId) =>
    request(`/club-admin/sales-workspace/events/${eventId}`, { method: 'DELETE' }),
  superSendPasswordReset: (userId) =>
    request(`/club-admin/super/users/${userId}/send-password-reset`, { method: 'POST' }),
  superResetPassword: (userId, newPassword) =>
    request(`/club-admin/super/users/${userId}/reset-password`, {
      method: 'POST',
      body: JSON.stringify({ new_password: newPassword }),
    }),

  // Achievements
  listAchievements: (orgId, { playerId, season } = {}) => {
    const params = new URLSearchParams({ org_id: orgId })
    if (playerId) params.set('player_id', playerId)
    if (season) params.set('season', season)
    return request(`/achievements?${params}`)
  },
  createAchievement: (data) =>
    request('/achievements', { method: 'POST', body: JSON.stringify(data) }),
  updateAchievement: (id, data) =>
    request(`/achievements/${id}`, { method: 'PUT', body: JSON.stringify(data) }),
  deleteAchievement: (id, orgId) =>
    request(`/achievements/${id}?org_id=${orgId}`, { method: 'DELETE' }),
  downloadAchievementsTemplate: () =>
    fetch(`${BASE}/achievements/template`, { credentials: 'include' }),
  importAchievements: (orgId, file) => {
    const form = new FormData()
    form.append('file', file)
    return fetch(`${BASE}/achievements/import?org_id=${orgId}`, {
      method: 'POST',
      body: form,
      credentials: 'include',
    }).then(async r => {
      const body = await r.text()
      let data = null
      try { data = JSON.parse(body) } catch { /* the server answered with plain text */ }
      if (!r.ok || !data) {
        throw new Error(data?.detail || (r.ok ? 'The server sent back something unexpected.' : `The import failed (error ${r.status}). Nothing was added.`))
      }
      return data
    })
  },
  forceImportAchievements: (orgId, rows, { batchId = null, filename = null } = {}) =>
    request(`/achievements/import/force?org_id=${orgId}`, {
      method: 'POST',
      body: JSON.stringify({ rows, batch_id: batchId, filename }),
    }),
  linkAchievementPlayers: (orgId, links, batchId = null) =>
    request(`/achievements/link?org_id=${orgId}`, {
      method: 'POST',
      body: JSON.stringify({ links, batch_id: batchId }),
    }),
  listAchievementImports: (orgId) =>
    request(`/achievements/imports?org_id=${orgId}`),
  undoAchievementImport: (orgId, batchId) =>
    request(`/achievements/imports/${batchId}/undo?org_id=${orgId}`, { method: 'POST' }),
  parseAchievementsPdf: (orgId, file) => {
    const form = new FormData()
    form.append('file', file)
    return fetch(`${BASE}/achievements/parse-pdf?org_id=${orgId}`, {
      method: 'POST',
      body: form,
      credentials: 'include',
    }).then(async r => {
      const data = await r.json().catch(() => ({}))
      if (!r.ok) throw new Error(data.detail || 'Could not read the PDF')
      return data
    })
  },
  parseAchievementsUrl: (orgId, url) =>
    request(`/achievements/parse-url?org_id=${orgId}`, {
      method: 'POST',
      body: JSON.stringify({ url }),
    }),

  // Yearbooks
  listYearbooks: (orgId) => request(`/yearbooks/${orgId}`),
  getYearbook: (orgId, seasonId) => request(`/yearbooks/${orgId}/${seasonId}`),
  publishYearbook: (orgId, seasonId) => request(`/yearbooks/${orgId}/${seasonId}/publish`, { method: 'POST' }),
  unpublishYearbook: (orgId, seasonId) => request(`/yearbooks/${orgId}/${seasonId}/unpublish`, { method: 'POST' }),
  generateYearbookStubs: (orgId) => request(`/yearbooks/${orgId}/generate-stubs`, { method: 'POST' }),
  generateYearbookNarrative: (orgId, seasonId) =>
    request(`/yearbooks/${orgId}/${seasonId}/generate-narrative`, { method: 'POST' }),
  getYearbookOverview: (orgId, seasonId, gradeId) => {
    const params = new URLSearchParams()
    if (gradeId) params.set('grade_id', gradeId)
    return request(`/yearbooks/${orgId}/${seasonId}/stats/overview?${params}`)
  },
  getYearbookBatting: (orgId, seasonId, { gradeId, minInnings = 1, limit = 50 } = {}) => {
    const params = new URLSearchParams({ min_innings: minInnings, limit })
    if (gradeId) params.set('grade_id', gradeId)
    return request(`/yearbooks/${orgId}/${seasonId}/stats/batting?${params}`)
  },
  getYearbookBowling: (orgId, seasonId, { gradeId, minWickets = 1, limit = 50 } = {}) => {
    const params = new URLSearchParams({ min_wickets: minWickets, limit })
    if (gradeId) params.set('grade_id', gradeId)
    return request(`/yearbooks/${orgId}/${seasonId}/stats/bowling?${params}`)
  },
  getYearbookFielding: (orgId, seasonId, { gradeId, limit = 50 } = {}) => {
    const params = new URLSearchParams({ limit })
    if (gradeId) params.set('grade_id', gradeId)
    return request(`/yearbooks/${orgId}/${seasonId}/stats/fielding?${params}`)
  },
  getYearbookAllrounders: (orgId, seasonId, { gradeId, minRuns = 100, minWickets = 5 } = {}) => {
    const params = new URLSearchParams({ min_runs: minRuns, min_wickets: minWickets })
    if (gradeId) params.set('grade_id', gradeId)
    return request(`/yearbooks/${orgId}/${seasonId}/stats/allrounders?${params}`)
  },
  getYearbookSuperlatives: (orgId, seasonId, gradeId) => {
    const params = new URLSearchParams()
    if (gradeId) params.set('grade_id', gradeId)
    return request(`/yearbooks/${orgId}/${seasonId}/stats/superlatives?${params}`)
  },
  getYearbookResults: (orgId, seasonId, gradeId) => {
    const params = new URLSearchParams()
    if (gradeId) params.set('grade_id', gradeId)
    return request(`/yearbooks/${orgId}/${seasonId}/stats/results?${params}`)
  },
  getYearbookPartnerships: (orgId, seasonId, gradeId) => {
    const params = new URLSearchParams()
    if (gradeId) params.set('grade_id', gradeId)
    return request(`/yearbooks/${orgId}/${seasonId}/stats/partnerships?${params}`)
  },
  getYearbookMilestones: (orgId, seasonId) =>
    request(`/yearbooks/${orgId}/${seasonId}/stats/milestones`),
  getYearbookGrades: (orgId, seasonId) =>
    request(`/yearbooks/${orgId}/${seasonId}/stats/grades`),
  getYearbookDismissals: (orgId, seasonId, gradeId) => {
    const params = new URLSearchParams()
    if (gradeId) params.set('grade_id', gradeId)
    return request(`/yearbooks/${orgId}/${seasonId}/stats/dismissals?${params}`)
  },
  getYearbookPlayers: (orgId, seasonId, gradeId) => {
    const params = new URLSearchParams()
    if (gradeId) params.set('grade_id', gradeId)
    return request(`/yearbooks/${orgId}/${seasonId}/stats/players?${params}`)
  },
  createYearbookSection: (orgId, seasonId, data) =>
    request(`/yearbooks/${orgId}/${seasonId}/sections`, { method: 'POST', body: JSON.stringify(data) }),
  updateYearbookSection: (orgId, seasonId, sectionId, data) =>
    request(`/yearbooks/${orgId}/${seasonId}/sections/${sectionId}`, { method: 'PUT', body: JSON.stringify(data) }),
  deleteYearbookSection: (orgId, seasonId, sectionId) =>
    request(`/yearbooks/${orgId}/${seasonId}/sections/${sectionId}`, { method: 'DELETE' }),
  addHonourBoardEntry: (orgId, seasonId, data) =>
    request(`/yearbooks/${orgId}/${seasonId}/honour-board`, { method: 'POST', body: JSON.stringify(data) }),
  deleteHonourBoardEntry: (orgId, seasonId, entryId) =>
    request(`/yearbooks/${orgId}/${seasonId}/honour-board/${entryId}`, { method: 'DELETE' }),
  uploadYearbookHero: (orgId, seasonId, formData) =>
    fetch(`/api/yearbooks/${orgId}/${seasonId}/upload/hero`, { method: 'POST', body: formData, credentials: 'include' })
      .then(r => r.ok ? r.json() : r.json().then(e => Promise.reject(new Error(e.detail || 'Upload failed')))),
  clearYearbookHero: (orgId, seasonId) =>
    request(`/yearbooks/${orgId}/${seasonId}/upload/hero`, { method: 'DELETE' }),
  uploadYearbookGallery: (orgId, seasonId, formData) =>
    fetch(`/api/yearbooks/${orgId}/${seasonId}/upload/gallery`, { method: 'POST', body: formData, credentials: 'include' })
      .then(r => r.ok ? r.json() : r.json().then(e => Promise.reject(new Error(e.detail || 'Upload failed')))),
  deleteYearbookImage: (orgId, seasonId, imageId) =>
    request(`/yearbooks/${orgId}/${seasonId}/images/${imageId}`, { method: 'DELETE' }),
  createYearbookAward: (orgId, seasonId, data) =>
    request(`/yearbooks/${orgId}/${seasonId}/awards`, { method: 'POST', body: JSON.stringify(data) }),
  deleteYearbookAward: (orgId, seasonId, awardId) =>
    request(`/yearbooks/${orgId}/${seasonId}/awards/${awardId}`, { method: 'DELETE' }),
  addFeaturedAchievement: (orgId, seasonId, achievementId) =>
    request(`/yearbooks/${orgId}/${seasonId}/featured-achievements`, { method: 'POST', body: JSON.stringify({ achievement_id: parseInt(achievementId, 10) }) }),
  removeFeaturedAchievement: (orgId, seasonId, achievementId) =>
    request(`/yearbooks/${orgId}/${seasonId}/featured-achievements/${parseInt(achievementId, 10)}`, { method: 'DELETE' }),

  // Award Definitions
  listAwardDefinitions: (orgId) =>
    request(`/award-definitions?org_id=${orgId}`),
  createAwardDefinition: (data) =>
    request('/award-definitions', { method: 'POST', body: JSON.stringify(data) }),
  updateAwardDefinition: (id, data) =>
    request(`/award-definitions/${id}`, { method: 'PUT', body: JSON.stringify(data) }),
  deleteAwardDefinition: (id) =>
    request(`/award-definitions/${id}`, { method: 'DELETE' }),
  seedAwardDefinitions: (orgId, template = 'global') =>
    request(`/award-definitions/seed?org_id=${orgId}&template=${template}`, { method: 'POST' }),

  // StatLab — schema (targets, metrics, context filters, derived queries)
  statlabSchema: () => request('/statlab/schema'),

  // StatLab — main query. Pass `filterTree` for nested AND/OR; the legacy
  // `filters` flat list is preserved for backward compatibility.
  statlabQuery: (orgId, {
    target = 'player_career',
    sortBy = 'runs',
    sortDir = 'desc',
    limit = 100,
    page = 1,
    filters = [],
    filterTree = null,
    context = {},
  } = {}) => {
    const params = new URLSearchParams({ org_id: orgId, target, sort_by: sortBy, sort_dir: sortDir, limit, page })
    if (filterTree) {
      params.set('filter_tree', JSON.stringify(filterTree))
    } else {
      filters.forEach(f => params.append('filters', f))
    }
    _appendContext(params, context)
    return request(`/statlab/query?${params}`)
  },

  // StatLab — derived (streak-style) queries
  statlabDerived: (orgId, name, { limit = 100, page = 1, context = {} } = {}) => {
    const params = new URLSearchParams({ org_id: orgId, limit, page })
    _appendContext(params, context)
    return request(`/statlab/derived/${name}?${params}`)
  },

  // StatLab — distinct values for attribute pickers (gender, role, awards, etc.)
  statlabPickerValues: (orgId, kind, search = '') => {
    const params = new URLSearchParams({ org_id: orgId, kind })
    if (search) params.set('search', search)
    return request(`/statlab/picker-values?${params}`)
  },

  // StatLab — saved reports
  statlabListReports: (orgId) => request(`/statlab/reports?org_id=${orgId}`),
  statlabGetReport: (slug, orgId) => request(`/statlab/reports/${slug}?org_id=${orgId}`),
  statlabCreateReport: (data) =>
    request('/statlab/reports', { method: 'POST', body: JSON.stringify(data) }),
  statlabPatchReport: (reportId, data) =>
    request(`/statlab/reports/${reportId}`, { method: 'PATCH', body: JSON.stringify(data) }),
  statlabDeleteReport: (reportId) =>
    request(`/statlab/reports/${reportId}`, { method: 'DELETE' }),
  statlabListPendingReports: () => request('/statlab/reports/pending'),
  statlabReviewReport: (reportId, data) =>
    request(`/statlab/reports/${reportId}/review`, { method: 'POST', body: JSON.stringify(data) }),

  // Sponsors (public)
  getClubSponsors: (slug) => request(`/clubs/${slug}/sponsors`),

  // ---- Instructional videos (/videos) -------------------------------------
  // The public reads are unauthenticated; the manage calls are Super Admin
  // only and re-checked server-side, so the UI gate is presentation alone.
  // Uploads go through FormData, not JSON — the file is the payload — and a
  // field left out of the form is left alone by the backend, which is what
  // lets the title form save without touching the uploaded video.
  publicVideos: () => request('/public/videos'),
  publicVideo: (slug) => request(`/public/videos/${slug}`),

  adminVideos: () => request('/club-admin/super/videos'),
  adminCreateVideo: (fields, video, poster) =>
    videoUpload('/club-admin/super/videos', 'POST', fields, video, poster),
  adminUpdateVideo: (id, fields, video, poster) =>
    videoUpload(`/club-admin/super/videos/${id}`, 'PATCH', fields, video, poster),
  adminDeleteVideo: (id) =>
    request(`/club-admin/super/videos/${id}`, { method: 'DELETE' }),
  adminReorderVideos: (ids) =>
    request('/club-admin/super/videos/reorder', { method: 'POST', body: JSON.stringify({ ids }) }),


  // Sponsors (admin)
  adminListSponsors: () => request('/club-admin/sponsors'),
  adminCreateSponsor: (data) =>
    request('/club-admin/sponsors', { method: 'POST', body: JSON.stringify(data) }),
  adminPatchSponsor: (id, data) =>
    request(`/club-admin/sponsors/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  adminUploadSponsorLogo: (id, file) => {
    const form = new FormData()
    form.append('file', file)
    return fetch(`${BASE}/club-admin/sponsors/${id}/logo`, { method: 'POST', body: form, credentials: 'include' })
      .then(async r => {
        if (!r.ok) {
          const e = await r.json().catch(() => ({}))
          throw new Error(typeof e.detail === 'string' ? e.detail : `HTTP ${r.status}`)
        }
        return r.json()
      })
  },
  adminDeleteSponsorLogo: (id) =>
    request(`/club-admin/sponsors/${id}/logo`, { method: 'DELETE' }),
  adminDeleteSponsor: (id) =>
    request(`/club-admin/sponsors/${id}`, { method: 'DELETE' }),
  adminReorderSponsors: (items) =>
    request('/club-admin/sponsors/reorder', { method: 'PUT', body: JSON.stringify(items) }),
  // The tier and spot definitions plus the club's own tier names.
  adminGetSponsorSettings: () => request('/club-admin/sponsors/settings'),
  adminPutSponsorSettings: (data) =>
    request('/club-admin/sponsors/settings', { method: 'PUT', body: JSON.stringify(data) }),
  // The sponsors a post starts with, and the team/grade pins behind them.
  adminGetPostDefaults: () => request('/club-admin/sponsors/post-defaults'),
  adminPutPostDefaults: (data) =>
    request('/club-admin/sponsors/post-defaults', { method: 'PUT', body: JSON.stringify(data) }),
  // The sponsor picked for the player share card and for the Player Cards.
  adminGetCardSponsors: () => request('/club-admin/sponsors/card-sponsors'),
  adminPutCardSponsors: (data) =>
    request('/club-admin/sponsors/card-sponsors', { method: 'PUT', body: JSON.stringify(data) }),
  adminPostSponsorDefault: ({ team, grade } = {}) => {
    const params = new URLSearchParams()
    if (team) params.set('team', team)
    if (grade) params.set('grade', grade)
    const qs = params.toString()
    return request(`/club-admin/sponsors/post-default${qs ? `?${qs}` : ''}`)
  },
  // The club's own names for its public sections, each optionally linked to a sponsor.
  // The order the club's public Honour Board lists groups, roles and people in.
  adminGetHonourBoardLayout: () => request('/club-admin/honour-board-layout'),
  adminPutHonourBoardLayout: (layout) =>
    request('/club-admin/honour-board-layout', { method: 'PUT', body: JSON.stringify(layout) }),
  adminGetSectionNames: () => request('/club-admin/sponsors/section-names'),
  adminPutSectionNames: (sections) =>
    request('/club-admin/sponsors/section-names', { method: 'PUT', body: JSON.stringify({ sections }) }),

  // ─── Club Room Mode ────────────────────────────────────────────────────────
  clubRoomGetSettings: () => request('/club-admin/club-room/settings'),
  clubRoomPatchSettings: (data) =>
    request('/club-admin/club-room/settings', { method: 'PATCH', body: JSON.stringify(data) }),
  clubRoomCreateSlide: (data) =>
    request('/club-admin/club-room/slides', { method: 'POST', body: JSON.stringify(data) }),
  clubRoomPatchSlide: (id, data) =>
    request(`/club-admin/club-room/slides/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  clubRoomDeleteSlide: (id) =>
    request(`/club-admin/club-room/slides/${id}`, { method: 'DELETE' }),
  clubRoomReorderSlides: (items) =>
    request('/club-admin/club-room/slides/reorder', { method: 'PUT', body: JSON.stringify(items) }),
  clubRoomListMedia: (source) =>
    request(`/club-admin/club-room/media${source ? `?source=${source}` : ''}`),
  clubRoomUploadMedia: (file, caption) => {
    const form = new FormData()
    form.append('file', file)
    if (caption) form.append('caption', caption)
    return fetch(`${BASE}/club-admin/club-room/media`, { method: 'POST', body: form, credentials: 'include' })
      .then(async r => {
        if (!r.ok) {
          const e = await r.json().catch(() => ({}))
          throw new Error(typeof e.detail === 'string' ? e.detail : `HTTP ${r.status}`)
        }
        return r.json()
      })
  },
  clubRoomSaveSocialExport: (blob, caption) => {
    const form = new FormData()
    form.append('file', blob, 'post.png')
    if (caption) form.append('caption', caption)
    return fetch(`${BASE}/club-admin/club-room/media/social-export`, { method: 'POST', body: form, credentials: 'include' })
      .then(async r => {
        if (!r.ok) {
          const e = await r.json().catch(() => ({}))
          throw new Error(typeof e.detail === 'string' ? e.detail : `HTTP ${r.status}`)
        }
        return r.json()
      })
  },
  clubRoomDeleteMedia: (id) =>
    request(`/club-admin/club-room/media/${id}`, { method: 'DELETE' }),
  clubRoomListReports: () => request('/club-admin/club-room/reports'),
  clubRoomHonourSources: () => request('/club-admin/club-room/honour-sources'),
  clubRoomGradeTypes: () => request('/club-admin/club-room/grade-types'),
  clubRoomAwardNames: (category, subcategory) => {
    const q = new URLSearchParams({ category })
    if (subcategory) q.set('subcategory', subcategory)
    return request(`/club-admin/club-room/award-names?${q}`)
  },
  clubRoomPlay: () => request('/club-admin/club-room/play'),
  clubRoomGetPublicLink: () => request('/club-admin/club-room/public-link'),
  clubRoomSetPublicLink: (data) =>
    request('/club-admin/club-room/public-link', { method: 'POST', body: JSON.stringify(data) }),
  clubRoomRegeneratePublicLink: () =>
    request('/club-admin/club-room/public-link/regenerate', { method: 'POST' }),

  // Club Room Mode — public link (unauthenticated)
  publicClubRoomLanding: (token) => request(`/public/club-room/${token}`),
  publicClubRoomVerify: (token, pin) =>
    request(`/public/club-room/${token}/verify`, { method: 'POST', body: JSON.stringify({ pin }) }),
  publicClubRoomPlay: (token) => request(`/public/club-room/${token}/play`),

  // ─── Front-end Website (public) ───────────────────────────────────────────
  webGetSite: (slug) => request(`/clubs/${slug}/website`),
  webListNews: (slug, { limit = 24, offset = 0 } = {}) =>
    request(`/clubs/${slug}/website/news?limit=${limit}&offset=${offset}`),
  webGetArticle: (slug, newsSlug) => request(`/clubs/${slug}/website/news/${newsSlug}`),
  webGetPage: (slug, pageSlug) => request(`/clubs/${slug}/website/pages/${pageSlug}`),
  webGetHonours: (slug) => request(`/clubs/${slug}/website/honours`),
  webGetCommittee: (slug) => request(`/clubs/${slug}/website/committee`),
  webGetGallery: (slug) => request(`/clubs/${slug}/website/gallery`),
  webGetAlbum: (slug, albumId) => request(`/clubs/${slug}/website/gallery/${albumId}`),

  // ─── Front-end Website (admin) ────────────────────────────────────────────
  webAdminSettings: () => request('/club-admin/website/settings'),
  webAdminSaveSettings: (data) =>
    request('/club-admin/website/settings', { method: 'PUT', body: JSON.stringify(data) }),
  webAdminUploadHero: (file) => uploadFile('/club-admin/website/hero', file),
  webAdminDeleteHero: () => request('/club-admin/website/hero', { method: 'DELETE' }),
  // News
  webAdminListNews: () => request('/club-admin/website/news'),
  webAdminGetNews: (id) => request(`/club-admin/website/news/${id}`),
  webAdminCreateNews: (data) =>
    request('/club-admin/website/news', { method: 'POST', body: JSON.stringify(data) }),
  webAdminUpdateNews: (id, data) =>
    request(`/club-admin/website/news/${id}`, { method: 'PUT', body: JSON.stringify(data) }),
  webAdminDeleteNews: (id) => request(`/club-admin/website/news/${id}`, { method: 'DELETE' }),
  webAdminUploadNewsCover: (id, file) => uploadFile(`/club-admin/website/news/${id}/cover`, file),
  webAdminDeleteNewsCover: (id) =>
    request(`/club-admin/website/news/${id}/cover`, { method: 'DELETE' }),
  // Pages
  webAdminListPages: () => request('/club-admin/website/pages'),
  webAdminCreatePage: (data) =>
    request('/club-admin/website/pages', { method: 'POST', body: JSON.stringify(data) }),
  webAdminUpdatePage: (id, data) =>
    request(`/club-admin/website/pages/${id}`, { method: 'PUT', body: JSON.stringify(data) }),
  webAdminDeletePage: (id) => request(`/club-admin/website/pages/${id}`, { method: 'DELETE' }),
  webAdminReorderPages: (ids) =>
    request('/club-admin/website/pages/reorder', { method: 'POST', body: JSON.stringify({ ids }) }),
  // Honours
  webAdminListHonours: () => request('/club-admin/website/honours'),
  webAdminHonourCategories: () => request('/club-admin/website/honour-categories'),
  webAdminHonourAchievements: (category, subcategory) => {
    const q = new URLSearchParams({ category })
    if (subcategory) q.set('subcategory', subcategory)
    return request(`/club-admin/website/honour-achievements?${q}`)
  },
  webAdminCreateBoard: (data) =>
    request('/club-admin/website/honours/boards', { method: 'POST', body: JSON.stringify(data) }),
  webAdminUpdateBoard: (id, data) =>
    request(`/club-admin/website/honours/boards/${id}`, { method: 'PUT', body: JSON.stringify(data) }),
  webAdminDeleteBoard: (id) =>
    request(`/club-admin/website/honours/boards/${id}`, { method: 'DELETE' }),
  webAdminCreateEntry: (boardId, data) =>
    request(`/club-admin/website/honours/boards/${boardId}/entries`, { method: 'POST', body: JSON.stringify(data) }),
  webAdminUpdateEntry: (id, data) =>
    request(`/club-admin/website/honours/entries/${id}`, { method: 'PUT', body: JSON.stringify(data) }),
  webAdminDeleteEntry: (id) =>
    request(`/club-admin/website/honours/entries/${id}`, { method: 'DELETE' }),
  // Committee
  webAdminCommitteeConfig: () => request('/club-admin/website/committee-config'),
  webAdminSaveCommitteeConfig: (data) =>
    request('/club-admin/website/committee-config', { method: 'PUT', body: JSON.stringify(data) }),
  webAdminListCommittee: () => request('/club-admin/website/committee'),
  webAdminCreateCommittee: (data) =>
    request('/club-admin/website/committee', { method: 'POST', body: JSON.stringify(data) }),
  webAdminUpdateCommittee: (id, data) =>
    request(`/club-admin/website/committee/${id}`, { method: 'PUT', body: JSON.stringify(data) }),
  webAdminDeleteCommittee: (id) =>
    request(`/club-admin/website/committee/${id}`, { method: 'DELETE' }),
  webAdminUploadCommitteePhoto: (id, file) =>
    uploadFile(`/club-admin/website/committee/${id}/photo`, file),
  webAdminDeleteCommitteePhoto: (id) =>
    request(`/club-admin/website/committee/${id}/photo`, { method: 'DELETE' }),
  // Gallery
  webAdminListGallery: () => request('/club-admin/website/gallery'),
  webAdminCreateAlbum: (data) =>
    request('/club-admin/website/gallery/albums', { method: 'POST', body: JSON.stringify(data) }),
  webAdminUpdateAlbum: (id, data) =>
    request(`/club-admin/website/gallery/albums/${id}`, { method: 'PUT', body: JSON.stringify(data) }),
  webAdminDeleteAlbum: (id) =>
    request(`/club-admin/website/gallery/albums/${id}`, { method: 'DELETE' }),
  webAdminAddGalleryImage: (albumId, file) =>
    uploadFile(`/club-admin/website/gallery/albums/${albumId}/images`, file),
  webAdminUpdateGalleryImage: (id, data) =>
    request(`/club-admin/website/gallery/images/${id}`, { method: 'PUT', body: JSON.stringify(data) }),
  webAdminDeleteGalleryImage: (id) =>
    request(`/club-admin/website/gallery/images/${id}`, { method: 'DELETE' }),

  // Records
  // Premiership squads and office-bearer boards, both read out of the
  // honours a club has already recorded against its players.
  getPremierships: (orgId) => request(`/honours/${orgId}/premierships`),
  // The clubs that recorded a premiership off this scorecard (the scorecard banner).
  getGamePremierships: (gameId) => request(`/honours/games/${gameId}/premierships`),
  // What a club says a match was, for its premierships (services/premierships.set_tag). `match` is a
  // play.cricket.com.au link or match ID; kind 'normal' | 'final' | 'grand_final', or null to remove.
  listMatchTags: (orgId) => request(`/honours/${orgId}/premierships/tags`),
  getMatchTag: (orgId, gameId) => request(`/honours/${orgId}/premierships/tags/${gameId}`),
  setMatchTag: (orgId, match, kind, won = false) =>
    request(`/honours/${orgId}/premierships/tags`, { method: 'PUT', body: JSON.stringify({ match, kind, won }) }),
  // What the automatic premierships would write for the signed-in club, and writing them.
  // Mark Player of the Match / 12th Man / 13th Man on a premiership card, add or remove a player.
  editPremiershipSquad: (orgId, body) =>
    request(`/honours/${orgId}/premierships/squad`, { method: 'POST', body: JSON.stringify(body) }),
  previewAutoPremierships: (orgId) => request(`/honours/${orgId}/premierships/auto`),
  applyAutoPremierships: (orgId) => request(`/honours/${orgId}/premierships/auto`, { method: 'POST' }),
  getOfficeBearers: (orgId) => request(`/honours/${orgId}/office-bearers`),
  getRecords: (orgId, { seasonId, gradeId, gradeName, finalsOnly, captainOnly, gender, categories, formats, competitions } = {}) => {
    const params = new URLSearchParams()
    if (seasonId) params.set('season_id', seasonId)
    if (gradeId) params.set('grade_id', gradeId)
    if (gradeName) params.set('grade_name', gradeName)
    if (finalsOnly) params.set('finals_only', 'true')
    if (captainOnly) params.set('captain_only', 'true')
    if (gender) params.set('gender', gender)
    if (categories) params.set('categories', categories)
    if (formats) params.set('formats', formats)
    if (competitions) params.set('competitions', competitions)
    return request(`/records/${orgId}?${params}`)
  },
  // The CLUB's own record book — team totals, margins, streaks, seasons.
  // No `gender` or `captainOnly`: both are attributes of a person, and a team
  // total has neither.
  getClubRecords: (orgId, { seasonId, gradeId, gradeName, finalsOnly, categories, formats, competitions } = {}) => {
    const params = new URLSearchParams()
    if (seasonId) params.set('season_id', seasonId)
    if (gradeId) params.set('grade_id', gradeId)
    if (gradeName) params.set('grade_name', gradeName)
    if (finalsOnly) params.set('finals_only', 'true')
    if (categories) params.set('categories', categories)
    if (formats) params.set('formats', formats)
    if (competitions) params.set('competitions', competitions)
    return request(`/records/${orgId}/club?${params}`)
  },
  getRecordsGrades: (orgId, seasonId) => {
    const params = new URLSearchParams()
    if (seasonId) params.set('season_id', seasonId)
    return request(`/records/${orgId}/grades?${params}`)
  },
  getRecordsMilestones: (orgId, gradeName) => {
    const params = new URLSearchParams()
    if (gradeName) params.set('grade_name', gradeName)
    return request(`/records/${orgId}/milestones?${params}`)
  },

  // Leaderboard
  battingLeaderboard: (orgId, { seasonId, gradeId, gradeName, sortBy, limit, minRuns, minRateInnings, finalsOnly, captainOnly, gender, overseas, categories, formats, competitions } = {}) => {
    const params = new URLSearchParams({ org_id: orgId })
    if (seasonId) params.set('season_id', seasonId)
    if (gradeId) params.set('grade_id', gradeId)
    if (gradeName) params.set('grade_name', gradeName)
    if (sortBy) params.set('sort_by', sortBy)
    if (limit) params.set('limit', limit)
    if (minRuns != null) params.set('min_runs', minRuns)
    if (minRateInnings != null) params.set('min_rate_innings', minRateInnings)
    if (finalsOnly) params.set('finals_only', 'true')
    if (captainOnly) params.set('captain_only', 'true')
    if (gender) params.set('gender', gender)
    if (overseas) params.set('overseas', overseas)
    if (categories) params.set('categories', categories)
    if (formats) params.set('formats', formats)
    if (competitions) params.set('competitions', competitions)
    return request(`/leaderboard/batting?${params}`)
  },
  bowlingLeaderboard: (orgId, { seasonId, gradeId, gradeName, sortBy, limit, minOvers, minWickets, minRateSpells, finalsOnly, captainOnly, gender, overseas, categories, formats, competitions } = {}) => {
    const params = new URLSearchParams({ org_id: orgId })
    if (seasonId) params.set('season_id', seasonId)
    if (gradeId) params.set('grade_id', gradeId)
    if (gradeName) params.set('grade_name', gradeName)
    if (sortBy) params.set('sort_by', sortBy)
    if (limit) params.set('limit', limit)
    if (minOvers != null) params.set('min_overs', minOvers)
    if (minWickets != null) params.set('min_wickets', minWickets)
    if (minRateSpells != null) params.set('min_rate_spells', minRateSpells)
    if (finalsOnly) params.set('finals_only', 'true')
    if (captainOnly) params.set('captain_only', 'true')
    if (gender) params.set('gender', gender)
    if (overseas) params.set('overseas', overseas)
    if (categories) params.set('categories', categories)
    if (formats) params.set('formats', formats)
    if (competitions) params.set('competitions', competitions)
    return request(`/leaderboard/bowling?${params}`)
  },
  fieldingLeaderboard: (orgId, { seasonId, gradeId, gradeName, sortBy, limit, finalsOnly, captainOnly, gender, overseas, categories, formats, competitions } = {}) => {
    const params = new URLSearchParams({ org_id: orgId })
    if (seasonId) params.set('season_id', seasonId)
    if (gradeId) params.set('grade_id', gradeId)
    if (gradeName) params.set('grade_name', gradeName)
    if (sortBy) params.set('sort_by', sortBy)
    if (limit) params.set('limit', limit)
    if (finalsOnly) params.set('finals_only', 'true')
    if (captainOnly) params.set('captain_only', 'true')
    if (gender) params.set('gender', gender)
    if (overseas) params.set('overseas', overseas)
    if (categories) params.set('categories', categories)
    if (formats) params.set('formats', formats)
    if (competitions) params.set('competitions', competitions)
    return request(`/leaderboard/fielding?${params}`)
  },
  sirsLeaderboard: (orgId, type, { seasonId, gradeName, finalsOnly, captainOnly, limit, gender, overseas, categories, formats, competitions } = {}) => {
    const params = new URLSearchParams({ org_id: orgId })
    if (seasonId) params.set('season_id', seasonId)
    if (gradeName) params.set('grade_name', gradeName)
    if (finalsOnly) params.set('finals_only', 'true')
    if (captainOnly) params.set('captain_only', 'true')
    if (limit) params.set('limit', limit)
    if (gender) params.set('gender', gender)
    if (overseas) params.set('overseas', overseas)
    if (categories) params.set('categories', categories)
    if (formats) params.set('formats', formats)
    if (competitions) params.set('competitions', competitions)
    return request(`/leaderboard/sirs/${type}?${params}`)
  },
  getPlayerCaptainStats: (playerId, scope) => request(`/players/${playerId}/captain-stats${scopeQuery(scope)}`),
  // Every catch and stumping the player took, oldest first, with the bowler it came off.
  // Same filters as the fielding headline, and the season when one is picked.
  getPlayerFieldingDismissals: (playerId, scope, seasonId) => {
    const qs = scopeQuery(scope)
    const season = seasonId ? `${qs ? '&' : '?'}season_id=${encodeURIComponent(seasonId)}` : ''
    return request(`/players/${playerId}/fielding-dismissals${qs}${season}`)
  },

  // ─── BetterSelect: Fixtures ─────────────────────────────
  bsListFixtures: (upcomingOnly = false, { hideJuniors = false } = {}) => {
    const q = [upcomingOnly && 'upcoming_only=true', hideJuniors && 'hide_juniors=true'].filter(Boolean).join('&')
    return request(`/fixtures${q ? '?' + q : ''}`)
  },
  bsCreateFixture: (data) =>
    request('/fixtures', { method: 'POST', body: JSON.stringify(data) }),
  bsUpdateFixture: (id, data) =>
    request(`/fixtures/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  bsDeleteFixture: (id) => request(`/fixtures/${id}`, { method: 'DELETE' }),
  bsSyncFixtures: () => request('/fixtures/sync', { method: 'POST' }),

  // ─── BetterSelect: Teams ────────────────────────────────
  bsListTeams: (includeInactive = false) =>
    request(`/teams${includeInactive ? '?include_inactive=true' : ''}`),
  bsTeamGradeOptions: () => request('/teams/grade-options'),
  bsTeamLadders: () => request('/ladders/teams'),
  laddersPublic: (slug) => request(`/ladders/public/${slug}`),
  laddersGrade: (gradeId) => request(`/ladders/grade/${gradeId}`),
  bsCreateTeam: (data) =>
    request('/teams', { method: 'POST', body: JSON.stringify(data) }),
  bsUpdateTeam: (id, data) =>
    request(`/teams/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  bsDeleteTeam: (id) => request(`/teams/${id}`, { method: 'DELETE' }),
  bsSeedTeams: (body) => request('/teams/seed', { method: 'POST', body: body ? JSON.stringify(body) : undefined }),
  bsSeedCandidates: ({ seasons = 3 } = {}) => request(`/teams/seed-candidates?seasons=${seasons}`),
  bsResequenceTeams: () => request('/teams/resequence', { method: 'POST' }),
  bsAutoAssignSuggest: ({ seasons = 2, onlyUnassigned = false, minShare = 0.2 } = {}) =>
    request(`/teams/auto-assign-suggest?seasons=${seasons}&only_unassigned=${onlyUnassigned}&min_share=${minShare}`),
  bsTeamMembers: (id) => request(`/teams/${id}/members`),
  bsAddTeamMember: (id, playerId) =>
    request(`/teams/${id}/members`, { method: 'POST', body: JSON.stringify({ player_id: playerId }) }),
  bsRemoveTeamMember: (id, playerId) =>
    request(`/teams/${id}/members/${playerId}`, { method: 'DELETE' }),
  // Assign one or many players to selection-pool squads. A player can be in
  // several squads, so `action` says what happens: 'set' (replace the whole
  // set — the default), 'add' (keep the others), 'move' (from `from` to
  // squadTeamId), 'remove' (drop `from`). Powers the Squads board's drag/move,
  // per-squad add, card "＋" and auto-assign.
  bsAssignSquad: (playerIds, squadTeamId, { action = 'set', from = null } = {}) =>
    request('/teams/squad-assign', { method: 'POST', body: JSON.stringify({
      player_ids: playerIds, squad_team_id: squadTeamId ?? null, action,
      from_squad_team_id: from ?? null,
    }) }),

  // ─── BetterSelect: Availability ─────────────────────────
  bsAvailabilityConfig: () => request('/availability/config'),
  bsAvailabilityMatrix: ({ juniors = false } = {}) =>
    request(`/availability/matrix${tzQuery()}${juniors ? (tzQuery() ? '&' : '?') + 'juniors=true' : ''}`),
  bsSetAvailability: (data) =>
    request('/availability', { method: 'POST', body: JSON.stringify(data) }),
  // Mark a dormant player "no longer dormant" (active true), or dormant again (false).
  bsSetDormancy: (playerId, active) =>
    request(`/availability/players/${playerId}/dormancy`, { method: 'PUT', body: JSON.stringify({ active }) }),
  bsBulkAvailability: (items) =>
    request('/availability/bulk', { method: 'POST', body: JSON.stringify({ items }) }),
  bsAvailabilityPeriods: (includePast = false) =>
    request(`/availability/periods${includePast ? '?include_past=true' : ''}`),
  bsCreateAvailabilityPeriod: (data) =>
    request('/availability/periods', { method: 'POST', body: JSON.stringify(data) }),
  bsDeleteAvailabilityPeriod: (id) =>
    request(`/availability/periods/${id}`, { method: 'DELETE' }),

  // ─── Player Dashboard (BetterStats): the page's switches, behind MANAGE_SETTINGS ───
  getPlayerDashboardSettings: () => request(`/player-dashboard/settings${tzQuery()}`),
  setPlayerDashboardSettings: (data) =>
    request(`/player-dashboard/settings${tzQuery()}`, { method: 'POST', body: JSON.stringify(data) }),
  // The club's own cards on the Player Dashboard (links, announcements, events, image banners).
  // Each answers with the whole settings payload.
  createPlayerDashboardCustomModule: (data) =>
    request(`/player-dashboard/custom-modules${tzQuery()}`, { method: 'POST', body: JSON.stringify(data) }),
  updatePlayerDashboardCustomModule: (id, data) =>
    request(`/player-dashboard/custom-modules/${id}${tzQuery()}`, { method: 'PATCH', body: JSON.stringify(data) }),
  deletePlayerDashboardCustomModule: (id) =>
    request(`/player-dashboard/custom-modules/${id}${tzQuery()}`, { method: 'DELETE' }),
  uploadPlayerDashboardCustomModuleImage: (id, file) => uploadFile(`/player-dashboard/custom-modules/${id}/image${tzQuery()}`, file),
  deletePlayerDashboardCustomModuleImage: (id) =>
    request(`/player-dashboard/custom-modules/${id}/image${tzQuery()}`, { method: 'DELETE' }),
  regeneratePlayerDashboardLink: () => request('/player-dashboard/regenerate', { method: 'POST' }),
  // People who added themselves on the Player Dashboard ("Can't find your name?").
  listPlayerRegistrations: () => request('/player-dashboard/registrations'),
  approvePlayerRegistration: (id) => request(`/player-dashboard/registrations/${id}/approve`, { method: 'POST' }),
  archivePlayerRegistration: (id) => request(`/player-dashboard/registrations/${id}/archive`, { method: 'POST' }),
  restorePlayerRegistration: (id) => request(`/player-dashboard/registrations/${id}/restore`, { method: 'POST' }),
  reactivateRegisteredPlayer: (id) => request(`/player-dashboard/registrations/${id}/reactivate`, { method: 'POST' }),
  updatePlayerRegistration: (id, data) =>
    request(`/player-dashboard/registrations/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),

  // ─── Player Cards (BetterStats): the club's settings, behind MANAGE_SETTINGS ───
  getPlayerCardSettings: () => request('/player-cards/settings'),
  updatePlayerCardSettings: (data) =>
    request('/player-cards/settings', { method: 'PATCH', body: JSON.stringify(data) }),
  setPlayerCardHidden: (playerId, hidden) =>
    request(`/player-cards/players/${playerId}/hidden`, { method: 'POST', body: JSON.stringify({ hidden }) }),
  refreshPlayerCardSpecials: () => request('/player-cards/refresh-specials', { method: 'POST' }),
  getPlayerCardChallenges: () => request('/player-cards/challenges'),
  createPlayerCardChallenge: (data) => request('/player-cards/challenges', { method: 'POST', body: JSON.stringify(data) }),
  updatePlayerCardChallenge: (id, data) => request(`/player-cards/challenges/${id}`, { method: 'PUT', body: JSON.stringify(data) }),
  deletePlayerCardChallenge: (id) => request(`/player-cards/challenges/${id}`, { method: 'DELETE' }),
  createPlayerCardGiftDesigned: (form) => postForm('/player-cards/gifts/designed', form),
  createPlayerCardGift: (data) => request('/player-cards/gifts', { method: 'POST', body: JSON.stringify(data) }),
  addPlayerCardEvent: (data) => request('/player-cards/events', { method: 'POST', body: JSON.stringify(data) }),
  deletePlayerCardEvent: (id) => request(`/player-cards/events/${id}`, { method: 'DELETE' }),
  savePlayerCardDesign: (target, data) =>
    request(`/player-cards/designs/${encodeURIComponent(target)}`, { method: 'PUT', body: JSON.stringify(data) }),
  uploadPlayerCardDesignImage: (target, kind, file) => uploadFile(`/player-cards/designs/${encodeURIComponent(target)}/${kind}`, file),
  removePlayerCardDesignImage: (target, kind) =>
    request(`/player-cards/designs/${encodeURIComponent(target)}/${kind}`, { method: 'DELETE' }),
  resetPlayerCardDesign: (target) => request(`/player-cards/designs/${encodeURIComponent(target)}`, { method: 'DELETE' }),
  trimPlayerCardGifts: (apply) => request('/player-cards/trim-gifts', { method: 'POST', body: JSON.stringify({ apply: !!apply }) }),
  getPlayerCardOverview: () => request('/player-cards/overview'),
  getPlayerCardActivity: () => request('/player-cards/activity'),
  getPlayerCardWanted: () => request('/player-cards/wanted'),
  getPlayerCardCatalogue: (params = {}) => request(`/player-cards/catalogue?${new URLSearchParams(Object.entries(params).filter(([, v]) => v !== '' && v != null)).toString()}`),
  getPlayerCardPlayer: (id) => request(`/player-cards/players/${id}`),
  getPlayerCardSwaps: (params = {}) => request(`/player-cards/swaps?${new URLSearchParams(Object.entries(params).filter(([, v]) => v !== '' && v != null)).toString()}`),

  // ─── BetterSelect: self-service availability link (admin) ───
  bsGetSelfService: () => request('/availability/self-service'),
  bsSetSelfService: (data) =>
    request('/availability/self-service', { method: 'POST', body: JSON.stringify(data) }),
  bsRegenerateSelfService: () =>
    request('/availability/self-service/regenerate', { method: 'POST' }),

  // ─── BetterSelect: Fines (admin) ───
  // A squad's fines tracker. Nothing is deleted: a wrong row is voided, a fine
  // type that is no longer used is archived.
  bsFinesSquads: () => request('/fines/squads'),
  bsFinesSquad: (teamId) => request(`/fines/squads/${teamId}`),
  bsFinesSettings: (teamId, data) =>
    request(`/fines/squads/${teamId}/settings`, { method: 'PATCH', body: JSON.stringify(data) }),
  bsFinesAddType: (teamId, data) =>
    request(`/fines/squads/${teamId}/types`, { method: 'POST', body: JSON.stringify(data) }),
  bsFinesPatchType: (typeId, data) =>
    request(`/fines/types/${typeId}`, { method: 'PATCH', body: JSON.stringify(data) }),
  bsFinesAddEntries: (teamId, data) =>
    request(`/fines/squads/${teamId}/entries`, { method: 'POST', body: JSON.stringify(data) }),
  bsFinesVoidEntry: (id) => request(`/fines/entries/${id}/void`, { method: 'POST' }),
  bsFinesRestoreEntry: (id) => request(`/fines/entries/${id}/restore`, { method: 'POST' }),
  bsFinesAddPayment: (teamId, data) =>
    request(`/fines/squads/${teamId}/payments`, { method: 'POST', body: JSON.stringify(data) }),
  bsFinesVoidPayment: (id) => request(`/fines/payments/${id}/void`, { method: 'POST' }),
  bsFinesRestorePayment: (id) => request(`/fines/payments/${id}/restore`, { method: 'POST' }),
  bsFinesLedger: (teamId, playerId) => request(`/fines/squads/${teamId}/players/${playerId}/ledger`),
  // The side picked in the squad's week (who to fine), and the report behind the PDF.
  bsFinesSession: (teamId, date) => request(`/fines/squads/${teamId}/session${date ? `?date=${date}` : ''}`),
  bsFinesReport: (teamId, { from, to } = {}) => {
    const q = new URLSearchParams()
    if (from) q.set('date_from', from)
    if (to) q.set('date_to', to)
    const qs = q.toString()
    return request(`/fines/squads/${teamId}/report${qs ? `?${qs}` : ''}`)
  },

  // ─── Public: self-service availability (no admin auth; player cookie) ───
  // Outside the admin surface — players reach these via the magic link + PIN.
  availPublicLanding: (token) => request(`/public/availability/${token}`),
  availPublicRegisterForm: (token) => request(`/public/availability/${token}/register`),
  availPublicPastPlayers: (token, q) => request(`/public/availability/${token}/past-players?q=${encodeURIComponent(q)}`),
  availPublicRegister: (token, data) =>
    request(`/public/availability/${token}/register`, { method: 'POST', body: JSON.stringify(data) }),
  availPublicVerify: (token, player_id, pin) =>
    request(`/public/availability/${token}/verify`, { method: 'POST', body: JSON.stringify({ player_id, pin }) }),
  availPublicSwitch: (token) =>
    request(`/public/availability/${token}/switch`, { method: 'POST' }),
  availPublicMe: (token) => request(`/public/availability/${token}/me${tzQuery()}`),
  // The verified player's own page: squads, locked selections, training.
  // Tonight's nets for the verified player, and checking themselves in to one.
  availPublicNets: (token) => request(`/public/availability/${token}/me/nets`),
  availPublicNetsCheckIn: (token, sessionId) =>
    request(`/public/availability/${token}/me/nets/${sessionId}/checkin`, { method: 'POST' }),
  // The captain's after-the-game sheet: who is in for next week, for the side that has just played.
  availPublicCaptain: (token) => request(`/public/availability/${token}/me/captain${tzQuery()}`),
  availPublicCaptainSet: (token, data) =>
    request(`/public/availability/${token}/me/captain/availability`, { method: 'POST', body: JSON.stringify({ tz: browserTz(), ...data }) }),
  availPublicProfile: (token) => request(`/public/availability/${token}/me/profile${tzQuery()}`),
  // Pay what you owe the club by card (the page's Club admin section). The server works out the amounts.
  availPublicPay: (token, body) =>
    request(`/public/availability/${token}/me/pay`, { method: 'POST', body: JSON.stringify(body) }),
  availPublicPayStatus: (token, paymentId) => request(`/public/availability/${token}/me/pay/${paymentId}`),
  // The competition ladder for the player's squads (the page's Ladder module).
  // Where the player ranks in the club this season (runs, wickets, catches). Read when Stats opens.
  availPublicRanks: (token) => request(`/public/availability/${token}/me/ranks`),
  // One tap on a club's own link card, for the count the club sees. Nothing about who tapped is kept.
  availPublicCustomClick: (token, id) => request(`/public/availability/${token}/me/custom/${id}/click`, { method: 'POST' }),
  availPublicLadder: (token) => request(`/public/availability/${token}/me/ladder`),
  availPublicSet: (token, data) =>
    request(`/public/availability/${token}/me`, { method: 'POST', body: JSON.stringify({ ...data, tz: browserTz() }) }),
  // The player's own contact details, for the Update details form. The save re-checks
  // the PIN and sends only the fields that changed ("" clears one).
  availPublicDetails: (token) => request(`/public/availability/${token}/me/details`),
  availPublicUpdateDetails: (token, data) =>
    request(`/public/availability/${token}/me/details`, { method: 'PATCH', body: JSON.stringify(data) }),
  // Player Cards on the player's own page: the collection and the packs ready, opening one, opening all.
  availPublicCards: (token) => request(`/public/availability/${token}/me/cards`),
  availPublicOpenCard: (token, packId) =>
    request(`/public/availability/${token}/me/cards/packs/${packId}/open`, { method: 'POST' }),
  availPublicOpenAllCards: (token) =>
    request(`/public/availability/${token}/me/cards/open-all`, { method: 'POST' }),
  // Swapping doubles with another player: the board, one player's doubles, asking, and answering.
  availPublicSwaps: (token, { history = false } = {}) => request(`/public/availability/${token}/me/cards/swaps${history ? '?history=true' : ''}`),
  availPublicSwapPlayer: (token, playerId) => request(`/public/availability/${token}/me/cards/swaps/players/${playerId}`),
  availPublicChallenges: (token) => request(`/public/availability/${token}/me/cards/challenges`),
  availPublicChallengeOptions: (token) => request(`/public/availability/${token}/me/cards/challenge-options`),
  availPublicChallenge: (token, id) => request(`/public/availability/${token}/me/cards/challenges/${id}`),
  availPublicCheckChallenge: (token, id, cards) => request(`/public/availability/${token}/me/cards/challenges/${id}/check`, { method: 'POST', body: JSON.stringify({ cards }) }),
  availPublicSubmitChallenge: (token, id, cards) => request(`/public/availability/${token}/me/cards/challenges/${id}/submit`, { method: 'POST', body: JSON.stringify({ cards }) }),
  availPublicCreateMySet: (token, data) => request(`/public/availability/${token}/me/cards/my-sets`, { method: 'POST', body: JSON.stringify(data) }),
  availPublicDeleteMySet: (token, id) => request(`/public/availability/${token}/me/cards/my-sets/${id}`, { method: 'DELETE' }),
  availPublicSets: (token) => request(`/public/availability/${token}/me/cards/sets`),
  // Named CardSet, not availPublicSet: that name is the availability answer write above, and a second key of the same name silently replaces it.
  availPublicCardSet: (token, key) => request(`/public/availability/${token}/me/cards/sets/${encodeURIComponent(key)}`),
  availPublicShowcase: (token) => request(`/public/availability/${token}/me/cards/showcase`),
  availPublicPutShowcase: (token, keys) => request(`/public/availability/${token}/me/cards/showcase`, { method: 'PUT', body: JSON.stringify({ keys }) }),
  availPublicBoard: (token) => request(`/public/availability/${token}/me/cards/board`),
  availPublicFeed: (token) => request(`/public/availability/${token}/me/cards/feed`),
  availPublicWants: (token) => request(`/public/availability/${token}/me/cards/wants`),
  availPublicAddWant: (token, key) => request(`/public/availability/${token}/me/cards/wants`, { method: 'POST', body: JSON.stringify({ key }) }),
  availPublicRemoveWant: (token, key) => request(`/public/availability/${token}/me/cards/wants?key=${encodeURIComponent(key)}`, { method: 'DELETE' }),
  availPublicDismissSuggestedSwap: (token, data) => request(`/public/availability/${token}/me/cards/swaps/suggested/dismiss`, { method: 'POST', body: JSON.stringify(data) }),
  availPublicRestoreSuggestedSwap: (token, data) => request(`/public/availability/${token}/me/cards/swaps/suggested/restore`, { method: 'POST', body: JSON.stringify(data) }),
  availPublicMarket: (token) => request(`/public/availability/${token}/me/cards/market`),
  availPublicMarketPlayer: (token, playerId) => request(`/public/availability/${token}/me/cards/market/${encodeURIComponent(playerId)}`),
  availPublicSpares: (token) => request(`/public/availability/${token}/me/cards/spares`),
  availPublicSetPile: (token, key, on) => request(`/public/availability/${token}/me/cards/pile`, { method: 'POST', body: JSON.stringify({ key, on }) }),
  availPublicSetSpareOpen: (token, key, open) => request(`/public/availability/${token}/me/cards/spares/open`, { method: 'POST', body: JSON.stringify({ key, open }) }),
  availPublicCard: (token, key) => request(`/public/availability/${token}/me/cards/card?key=${encodeURIComponent(key)}`),
  availPublicCardPrefs: (token) => request(`/public/availability/${token}/me/cards/prefs`),
  availPublicSaveCardPrefs: (token, data) => request(`/public/availability/${token}/me/cards/prefs`, { method: 'PUT', body: JSON.stringify(data) }),
  availPublicCounterSwap: (token, id, data) => request(`/public/availability/${token}/me/cards/swaps/${id}/counter`, { method: 'POST', body: JSON.stringify(data) }),
  availPublicCatalogue: (token, params) =>
    request(`/public/availability/${token}/me/cards/catalogue?${new URLSearchParams(Object.entries(params).filter(([, v]) => v !== '' && v != null)).toString()}`),
  availPublicCatalogueHolders: (token, key) =>
    request(`/public/availability/${token}/me/cards/catalogue/holders?key=${encodeURIComponent(key)}`),
  availPublicSwapFind: (token, q) =>
    request(`/public/availability/${token}/me/cards/swaps/find?q=${encodeURIComponent(q)}`),
  availPublicAskSwap: (token, data) =>
    request(`/public/availability/${token}/me/cards/swaps`, { method: 'POST', body: JSON.stringify(data) }),
  availPublicAnswerSwap: (token, id, action) =>
    request(`/public/availability/${token}/me/cards/swaps/${id}/${action}`, { method: 'POST' }),

  // ─── Public: net check-in (no admin auth; player cookie) ───
  // Reached by scanning the QR code on the fence or tapping the NFC tag —
  // both hold this same URL. check-in joins every session running right now.
  netsPublicLanding: (token) => request(`/public/net-checkin/${token}`),
  netsPublicVerify: (token, player_id, pin) =>
    request(`/public/net-checkin/${token}/verify`, { method: 'POST', body: JSON.stringify({ player_id, pin }) }),
  netsPublicSwitch: (token) =>
    request(`/public/net-checkin/${token}/switch`, { method: 'POST' }),
  netsPublicCheckIn: (token) =>
    request(`/public/net-checkin/${token}/check-in`, { method: 'POST' }),
  netsPublicRegister: (token, data) =>
    request(`/public/net-checkin/${token}/register`, { method: 'POST', body: JSON.stringify(data) }),

  // ─── BetterSelect: vote collection (admin) ───
  // Every admin vote call names the MEDAL it acts on. Omitting medalId falls
  // back server-side to the club's first medal, which is what keeps a link
  // saved before medals existed landing on the club's original count.
  votesMedals: () => request('/votes/medals'),
  votesCreateMedal: (data) =>
    request('/votes/medals', { method: 'POST', body: JSON.stringify(data) }),
  votesUpdateMedal: (medalId, data) =>
    request(`/votes/medals/${medalId}`, { method: 'PATCH', body: JSON.stringify(data) }),
  votesDeleteMedal: (medalId, { confirm } = {}) =>
    request(`/votes/medals/${medalId}${confirm ? '?confirm=true' : ''}`, { method: 'DELETE' }),
  votesRegenerateLink: (medalId) =>
    request(`/votes/medals/${medalId}/regenerate`, { method: 'POST' }),
  votesVoterOptions: () => request('/votes/voter-options'),
  votesGetWeighting: (medalId) => request(`/votes/medals/${medalId}/weighting`),
  votesGetSettings: (medalId) => request(`/votes/settings${medalId ? `?medal_id=${medalId}` : ''}`),
  votesSetSettings: (data, medalId) =>
    request(`/votes/settings${medalId ? `?medal_id=${medalId}` : ''}`,
      { method: 'POST', body: JSON.stringify(data) }),
  votesFixtures: ({ year, grade_id, round_key, q, medal_id } = {}) => {
    const params = new URLSearchParams()
    if (year) params.set('year', year)
    if (grade_id) params.set('grade_id', grade_id)
    if (round_key) params.set('round_key', round_key)
    if (q) params.set('q', q)
    if (medal_id) params.set('medal_id', medal_id)
    const qs = params.toString()
    return request(`/votes/fixtures${qs ? `?${qs}` : ''}`)
  },
  votesFixtureDetail: (fixtureId, medalId) =>
    request(`/votes/fixtures/${fixtureId}${medalId ? `?medal_id=${medalId}` : ''}`),
  votesAdminBallot: (fixtureId, medalId, data) =>
    request(`/votes/fixtures/${fixtureId}/ballots${medalId ? `?medal_id=${medalId}` : ''}`,
      { method: 'POST', body: JSON.stringify(data) }),
  votesDeleteBallot: (ballotId) => request(`/votes/ballots/${ballotId}`, { method: 'DELETE' }),
  votesSetFixtureSource: (fixtureId, eligibility_source, medalId) =>
    request(`/votes/fixtures/${fixtureId}/source${medalId ? `?medal_id=${medalId}` : ''}`,
      { method: 'POST', body: JSON.stringify({ eligibility_source }) }),
  votesLockFixture: (fixtureId, medalId) =>
    request(`/votes/fixtures/${fixtureId}/lock${medalId ? `?medal_id=${medalId}` : ''}`, { method: 'POST' }),
  votesReopenFixture: (fixtureId, medalId) =>
    request(`/votes/fixtures/${fixtureId}/reopen${medalId ? `?medal_id=${medalId}` : ''}`, { method: 'POST' }),
  votesLeaderboard: ({ year, grade_id, through_round, medal_id } = {}) => {
    const q = new URLSearchParams()
    if (year) q.set('year', year)
    if (grade_id) q.set('grade_id', grade_id)
    if (through_round) q.set('through_round', through_round)
    if (medal_id) q.set('medal_id', medal_id)
    const qs = q.toString()
    return request(`/votes/leaderboard${qs ? `?${qs}` : ''}`)
  },
  votesBulkState: ({ fixture_ids, action, medal_id }) =>
    request('/votes/bulk-state', {
      method: 'POST',
      body: JSON.stringify({ fixture_ids, action, medal_id }),
    }),
  votesNudge: (fixtureId, body) =>
    request('/votes/nudge', {
      method: 'POST',
      body: JSON.stringify(fixtureId ? { fixture_id: fixtureId, ...body } : body),
    }),

  // ─── Public: vote collection (no admin auth; player cookie or typed name) ───
  votePublicLanding: (token, { team, round_key, q } = {}) => {
    const params = new URLSearchParams()
    if (team) params.set('team', team)
    if (round_key) params.set('round_key', round_key)
    if (q) params.set('q', q)
    const qs = params.toString()
    return request(`/public/votes/${token}${qs ? `?${qs}` : ''}`)
  },
  votePublicVerify: (token, player_id, pin) =>
    request(`/public/votes/${token}/verify`, { method: 'POST', body: JSON.stringify({ player_id, pin }) }),
  votePublicSwitch: (token) =>
    request(`/public/votes/${token}/switch`, { method: 'POST' }),
  votePublicFixture: (token, fixtureId) => request(`/public/votes/${token}/fixtures/${fixtureId}`),
  votePublicSubmit: (token, fixtureId, data) =>
    request(`/public/votes/${token}/fixtures/${fixtureId}/ballot`, { method: 'POST', body: JSON.stringify(data) }),

  // ─── BetterFantasyCricket: public member play ───────────
  fanViewAsManagers: (token) => request(`/public/fantasy/${token}/view-as/managers`),
  fanViewAsSwitch: (token, managerId) =>
    request(`/public/fantasy/${token}/view-as/switch`, { method: 'POST', body: JSON.stringify({ manager_id: managerId }) }),
  fanViewAsExit: (token) => request(`/public/fantasy/${token}/view-as/exit`, { method: 'POST' }),
  fanLanding: (token) => request(`/public/fantasy/${token}`),
  fanRegister: (token, data) => request(`/public/fantasy/${token}/register`, { method: 'POST', body: JSON.stringify(data) }),
  fanLogin: (token, data) => request(`/public/fantasy/${token}/login`, { method: 'POST', body: JSON.stringify(data) }),
  fanForgotPin: (token, data) => request(`/public/fantasy/${token}/forgot-pin`, { method: 'POST', body: JSON.stringify(data) }),
  fanLogout: (token) => request(`/public/fantasy/${token}/logout`, { method: 'POST' }),
  fanPool: (token) => request(`/public/fantasy/${token}/pool`),
  fanMe: (token) => request(`/public/fantasy/${token}/me`),
  fanRound: (token, n) => request(`/public/fantasy/${token}/round${n != null ? `?n=${n}` : ''}`),
  fanSaveSquad: (token, data) => request(`/public/fantasy/${token}/squad`, { method: 'POST', body: JSON.stringify(data) }),
  fanTransfer: (token, out_player_id, in_player_id) =>
    request(`/public/fantasy/${token}/transfer`, { method: 'POST', body: JSON.stringify({ out_player_id, in_player_id }) }),
  // Several swaps at once; the server checks the budget over the whole set.
  fanTransfers: (token, swaps) =>
    request(`/public/fantasy/${token}/transfers`, { method: 'POST', body: JSON.stringify({ swaps }) }),
  fanCancelQueuedTransfer: (token, id) =>
    request(`/public/fantasy/${token}/transfer/queued/${id}`, { method: 'DELETE' }),
  fanSetCaptain: (token, captain_player_id, vice_player_id) =>
    request(`/public/fantasy/${token}/captain`, { method: 'POST', body: JSON.stringify({ captain_player_id, vice_player_id }) }),
  fanChip: (token, chip) => request(`/public/fantasy/${token}/chip`, { method: 'POST', body: JSON.stringify({ chip }) }),
  fanCancelChip: (token, chip) => request(`/public/fantasy/${token}/chip/cancel`, { method: 'POST', body: JSON.stringify({ chip }) }),
  fanLadder: (token) => request(`/public/fantasy/${token}/ladder`),
  fanRoundWinners: (token) => request(`/public/fantasy/${token}/round-winners`),
  fanRoundInsights: (token, n) => request(`/public/fantasy/${token}/round-insights${n != null ? `?round=${n}` : ''}`),
  fanRoundRanking: (token, n) => request(`/public/fantasy/${token}/round-ranking/${n}`),
  fanTeam: (token, squadId) => request(`/public/fantasy/${token}/team/${squadId}`),
  fanTeams: (token) => request(`/public/fantasy/${token}/teams`),
  fanLeagues: (token) => request(`/public/fantasy/${token}/leagues`),
  fanLeague: (token, leagueId) => request(`/public/fantasy/${token}/leagues/${leagueId}`),
  fanLeaveLeague: (token, leagueId) => request(`/public/fantasy/${token}/leagues/${leagueId}/leave`, { method: 'POST' }),
  fanCreateLeague: (token, name) => request(`/public/fantasy/${token}/leagues`, { method: 'POST', body: JSON.stringify({ name }) }),
  fanJoinLeague: (token, code) => request(`/public/fantasy/${token}/leagues/join`, { method: 'POST', body: JSON.stringify({ code }) }),
  fanH2H: (token, leagueId, { round, opponent_squad_id } = {}) => {
    const qs = new URLSearchParams()
    if (round != null) qs.set('round', round)
    if (opponent_squad_id) qs.set('opponent_squad_id', opponent_squad_id)
    const q = qs.toString()
    return request(`/public/fantasy/${token}/h2h/${leagueId}${q ? `?${q}` : ''}`)
  },
  fanRounds: (token) => request(`/public/fantasy/${token}/rounds`),
  fanLive: (token) => request(`/public/fantasy/${token}/live`),
  fanPlayer: (token, playerId) => request(`/public/fantasy/${token}/player/${playerId}`),
  fanNotifications: (token) => request(`/public/fantasy/${token}/notifications`),
  fanUpdateProfile: (token, data) => request(`/public/fantasy/${token}/profile`, { method: 'POST', body: JSON.stringify(data) }),
  fanDraftLeagues: (token) => request(`/public/fantasy/${token}/draft-leagues`),
  fanJoinDraft: (token, leagueId) => request(`/public/fantasy/${token}/draft-leagues/${leagueId}/join`, { method: 'POST' }),
  fanDraftState: (token, leagueId) => request(`/public/fantasy/${token}/draft/${leagueId}`),
  fanDraftPick: (token, leagueId, player_id) =>
    request(`/public/fantasy/${token}/draft/${leagueId}/pick`, { method: 'POST', body: JSON.stringify({ player_id }) }),
  fanDraftNominate: (token, leagueId, player_id, opening_bid) =>
    request(`/public/fantasy/${token}/draft/${leagueId}/nominate`, { method: 'POST', body: JSON.stringify({ player_id, opening_bid }) }),
  fanDraftBid: (token, leagueId, amount) =>
    request(`/public/fantasy/${token}/draft/${leagueId}/bid`, { method: 'POST', body: JSON.stringify({ amount }) }),
  fanDraftWishlist: (token, leagueId, player_ids) =>
    request(`/public/fantasy/${token}/draft/${leagueId}/wishlist`, { method: 'PUT', body: JSON.stringify({ player_ids }) }),
  fanDraftLadder: (token, leagueId) => request(`/public/fantasy/${token}/draft/${leagueId}/ladder`),
  fanDraftWaiver: (token, leagueId, add_player_id, drop_player_id) =>
    request(`/public/fantasy/${token}/draft/${leagueId}/waiver`, { method: 'POST', body: JSON.stringify({ add_player_id, drop_player_id }) }),
  fanDraftManage: (token, leagueId) => request(`/public/fantasy/${token}/draft/${leagueId}/manage`),
  fanDraftTrade: (token, leagueId, receiver_squad_id, give, get) =>
    request(`/public/fantasy/${token}/draft/${leagueId}/trade`, { method: 'POST', body: JSON.stringify({ receiver_squad_id, give, get }) }),
  fanRespondTrade: (token, tradeId, accept) =>
    request(`/public/fantasy/${token}/trades/${tradeId}/respond`, { method: 'POST', body: JSON.stringify({ accept }) }),

  // ─── BetterSelect: Selection (lineups) ──────────────────
  bsSelectionOverview: ({ hideJuniors = false } = {}) =>
    request(`/selection/overview${hideJuniors ? '?hide_juniors=true' : ''}`),
  // `trimOld` is the Selection Whiteboard's: the server leaves out players the club's "Played within"
  // window hides anyway. Everything else reads the whole pool.
  bsGetSelection: (fixtureId, { trimOld = false } = {}) => request(`/selection/${fixtureId}${trimOld ? '?trim_old=true' : ''}`),
  // Every team's selection for a day in one request: the club-wide part is worked out once and each player's
  // record is sent once. `expandBoard` (pages/admin/betterselect/selectionBoard.js) puts it back per team.
  bsSelectionBoard: (fixtureIds, { trimOld = false } = {}) => request(`/selection/board?ids=${fixtureIds.join(',')}${trimOld ? '&trim_old=true' : ''}`),
  // `lock` locks the side as it is confirmed (Confirm on the board does).
  bsSetSelection: (fixtureId, players, demotions = [], { lock = false } = {}) =>
    request(`/selection/${fixtureId}`, { method: 'PUT', body: JSON.stringify({ players, demotions, lock }) }),
  bsLockSelection: (fixtureId) => request(`/selection/${fixtureId}/lock`, { method: 'POST' }),
  bsUnlockSelection: (fixtureId) => request(`/selection/${fixtureId}/unlock`, { method: 'POST' }),
  bsSelectionHistory: (fixtureId) => request(`/selection/${fixtureId}/history`),
  // Past Lineups: one team's saved XIs going back in time. `team` is a key from
  // bsPastLineupTeams; `fixtureId` means "the team this fixture belongs to".
  bsPastLineupTeams: ({ hideJuniors = false } = {}) =>
    request(`/selection/past-lineups/teams${hideJuniors ? '?hide_juniors=true' : ''}`),
  bsPastLineups: ({ team, fixtureId, offset = 0, limit = 8, hideJuniors = false } = {}) => {
    const q = new URLSearchParams()
    if (team) q.set('team', team)
    else if (fixtureId) q.set('fixture_id', fixtureId)
    if (offset) q.set('offset', String(offset))
    q.set('limit', String(limit))
    if (hideJuniors) q.set('hide_juniors', 'true')
    return request(`/selection/past-lineups?${q.toString()}`)
  },
  // Audit History: the club-wide trail of changes to players.
  bsAuditEvents: (params = {}) => request(`/audit/events${auditQuery(params)}`),
  bsAuditFacets: () => request('/audit/facets'),
  // Same filters as the list. Fetched with the session cookie, then saved as a file.
  bsAuditExport: async (params = {}) => {
    const res = await fetch(`${BASE}/audit/export.csv${auditQuery(params)}`, { credentials: 'include' })
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || `Export failed (${res.status})`)
    const name = /filename="([^"]+)"/.exec(res.headers.get('content-disposition') || '')?.[1] || 'audit-history.csv'
    const url = URL.createObjectURL(await res.blob())
    const a = document.createElement('a'); a.href = url; a.download = name
    document.body.appendChild(a); a.click(); a.remove()
    setTimeout(() => URL.revokeObjectURL(url), 2000)
  },
  // Autosaved, unconfirmed side for a fixture. `opts` goes to fetch, so a
  // leaving page can pass { keepalive: true }.
  // Email the CONFIRMED side: `to` is 'captain' (team sheet with every player's
  // mobile) or 'players' (each selected player their selection, plus `message`).
  bsNotifySelection: (fixtureId, to, message) =>
    request(`/selection/${fixtureId}/notify`, { method: 'POST', body: JSON.stringify({ to, message: message || null }) }),
  bsSelectionNotices: (fixtureId) => request(`/selection/${fixtureId}/notices`),
  bsGetSelectionDraft: (fixtureId) => request(`/selection/${fixtureId}/draft`),
  bsSaveSelectionDraft: (fixtureId, draft, opts = {}) =>
    request(`/selection/${fixtureId}/draft`, { method: 'PUT', body: JSON.stringify(draft), ...opts }),
  // `baseVersion` is the draft version the board last saw: a draft someone else
  // has changed since is refused with 409 (error.detail = the current draft).
  bsDiscardSelectionDraft: (fixtureId, baseVersion = 0, opts = {}) =>
    request(`/selection/${fixtureId}/draft${baseVersion ? `?base_version=${baseVersion}` : ''}`, { method: 'DELETE', ...opts }),
  // With a fixtureId the size is saved on that fixture's team; without one it is
  // the club default.
  // `minSize` is only sent when given: undefined leaves the team's minimum
  // alone, null clears it, a number sets it (the fewest players the side may field).
  bsSetDefaultTeamSize: (size, fixtureId, minSize) =>
    request('/selection/default-team-size', { method: 'POST', body: JSON.stringify({
      size, fixture_id: fixtureId || null, ...(minSize === undefined ? {} : { min_size: minSize }),
    }) }),
  // The previous fixture's named XI (for Selection's "fill from last week").
  bsPreviousXI: (fixtureId) => request(`/selection/${fixtureId}/previous-xi`),
  // Player ids named in any saved XI for the round containing `on` (a date) —
  // powers the cross-screen "Selected" filter.
  bsSelectedPlayers: (on) => request(`/selection/selected-players?on=${encodeURIComponent(on)}`),

  // ─── BetterSelect: association rules ────────────────────
  // The club's own competition rules — age limits, overseas caps, bowling
  // workloads, finals qualification — plus the BetterSelect settings that sit
  // with them. All MANAGE_SELECTIONS: these are a selector's settings.
  bsRules: () => request('/selection-rules'),
  bsCreateRule: (data) => request('/selection-rules', { method: 'POST', body: JSON.stringify(data) }),
  bsUpdateRule: (id, data) =>
    request(`/selection-rules/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  bsDeleteRule: (id) => request(`/selection-rules/${id}`, { method: 'DELETE' }),
  bsReorderRules: (ids) =>
    request('/selection-rules/reorder', { method: 'POST', body: JSON.stringify({ ids }) }),
  bsRuleSettings: (data) =>
    request('/selection-rules/settings', { method: 'PATCH', body: JSON.stringify(data) }),
  // The BetterComms templates a selection email can be linked to (written in
  // Admin > Comms > Templates), plus the {{variables}} they can use. A preview
  // fills one in with a made-up match; nothing is sent.
  bsSelectionEmailTemplates: () => request('/selection-rules/email-templates'),
  bsPreviewSelectionEmailTemplate: (templateId, to) =>
    request('/selection-rules/email-templates/preview', { method: 'POST', body: JSON.stringify({ template_id: templateId, to }) }),
  // Per-player exceptions to one rule: a permit, an association clearance, or
  // the tick a free-text rule asks for.
  bsRulePlayers: (id) => request(`/selection-rules/${id}/players`),
  bsSetRulePlayer: (id, playerId, state, note) =>
    request(`/selection-rules/${id}/players/${playerId}`,
      { method: 'PUT', body: JSON.stringify({ state, note }) }),
  bsSeedStarterRules: () => request('/selection-rules/starter', { method: 'POST' }),

  // ─── BetterSelect: Net Manager ──────────────────────────
  // EVERY player on the club's books, each tagged `dormant` / `inactive` so the
  // check-in list can group them. Nothing is filtered out: a player standing at
  // the door has to be findable whatever the app thinks of their last game.
  nmRoster: () => request('/nets/roster'),
  // Club default timer/rotation settings.
  nmGetSettings: () => request('/nets/settings'),
  nmSetSettings: (data) =>
    request('/nets/settings', { method: 'PUT', body: JSON.stringify(data) }),
  // Junior Rotation (BetterSelect): saved groups of typed names, a fair batting
  // order and fielding rotation per game, the season tally, and the parent link.
  rotPresets: () => request('/rotation/presets'),
  rotListGroups: (archived = false) => request(`/rotation/groups?archived=${archived ? 'true' : 'false'}`),
  rotCreateGroup: (data) => request('/rotation/groups', { method: 'POST', body: JSON.stringify(data) }),
  rotGetGroup: (id) => request(`/rotation/groups/${id}`),
  rotPatchGroup: (id, data) => request(`/rotation/groups/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  rotRegenerateLink: (id) => request(`/rotation/groups/${id}/regenerate-link`, { method: 'POST' }),
  rotArchiveGroup: (id, undo = false) => request(`/rotation/groups/${id}/archive?undo=${undo ? 'true' : 'false'}`, { method: 'POST' }),
  rotAddPlayers: (id, names) => request(`/rotation/groups/${id}/players`, { method: 'POST', body: JSON.stringify({ names }) }),
  rotPatchPlayer: (id, data) => request(`/rotation/players/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  rotFixtures: () => request('/rotation/fixtures'),
  rotRounds: (groupId) => request(`/rotation/groups/${groupId}/rounds`),
  rotCreateRound: (groupId, data) => request(`/rotation/groups/${groupId}/rounds`, { method: 'POST', body: JSON.stringify(data) }),
  rotGetRound: (id) => request(`/rotation/rounds/${id}`),
  rotPutRound: (id, data) => request(`/rotation/rounds/${id}`, { method: 'PUT', body: JSON.stringify(data) }),
  rotGenerate: (id, data) => request(`/rotation/rounds/${id}/generate`, { method: 'POST', body: JSON.stringify(data || {}) }),
  rotLock: (id) => request(`/rotation/rounds/${id}/lock`, { method: 'POST' }),
  rotUnlock: (id) => request(`/rotation/rounds/${id}/unlock`, { method: 'POST' }),
  rotDeleteRound: (id) => request(`/rotation/rounds/${id}`, { method: 'DELETE' }),
  rotTally: (groupId) => request(`/rotation/groups/${groupId}/tally`),
  rotPublic: (token) => request(`/public/rotation/${encodeURIComponent(token)}`),
  // Sessions (training days).
  nmListSessions: (limit = 40) => request(`/nets/sessions?limit=${limit}`),
  nmCreateSession: (data = {}) =>
    request('/nets/sessions', { method: 'POST', body: JSON.stringify(data) }),
  nmGetSession: (id) => request(`/nets/sessions/${id}`),
  nmUpdateSession: (id, data) =>
    request(`/nets/sessions/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  nmDeleteSession: (id) => request(`/nets/sessions/${id}`, { method: 'DELETE' }),
  // Time-slot sessions: save the grid's plan (first time, slot length, finish,
  // second go, nets and their squads), and put one person in a chosen cell.
  nmSetPlan: (id, body) =>
    request(`/nets/sessions/${id}/plan`, { method: 'PUT', body: JSON.stringify(body) }),
  // Change when a slot starts; every later time moves with it.
  nmSetSlotTime: (id, body) =>
    request(`/nets/sessions/${id}/slot-time`, { method: 'POST', body: JSON.stringify(body) }),
  nmMoveSlot: (id, body) =>
    request(`/nets/sessions/${id}/slots`, { method: 'POST', body: JSON.stringify(body) }),
  // The live session. Every device open on it polls nmLive with the version it
  // last saw; a matching version comes back as {version, server_time,
  // unchanged: true} and costs almost nothing. Every write below is a small,
  // discrete change that bumps that version, so two devices on the one session
  // build on each other's work instead of overwriting it — there is deliberately
  // no "replace the whole attendance list" call any more.
  nmLive: (id, since) =>
    request(`/nets/sessions/${id}/live${since == null ? '' : `?since=${since}`}`),
  nmAddAttendee: (id, body) =>
    request(`/nets/sessions/${id}/attendees`, { method: 'POST', body: JSON.stringify(body) }),
  nmRemoveAttendee: (id, attendeeId) =>
    request(`/nets/sessions/${id}/attendees/${attendeeId}`, { method: 'DELETE' }),
  nmPatchAttendee: (id, attendeeId, body) =>
    request(`/nets/sessions/${id}/attendees/${attendeeId}`, { method: 'PATCH', body: JSON.stringify(body) }),
  // Re-order the waiting queue. Send the waiting attendee ids in the order you
  // want them; anyone checked in from another device meanwhile keeps their place.
  nmReorderQueue: (id, ids) =>
    request(`/nets/sessions/${id}/queue`, { method: 'POST', body: JSON.stringify({ ids }) }),
  // Pass the turn number the screen is showing: a rotation is the one action
  // that must not happen twice, so a second device tapping the same turn is
  // quietly ignored rather than skipping a whole group of batters.
  nmRotate: (id, autostart, turnSeq) =>
    request(`/nets/sessions/${id}/rotate`, {
      method: 'POST',
      body: JSON.stringify({ autostart, turn_seq: turnSeq ?? null }),
    }),
  // action: 'start' | 'pause' | 'reset' | 'expire'
  nmTimer: (id, action, durationSeconds) =>
    request(`/nets/sessions/${id}/timer`, {
      method: 'POST',
      body: JSON.stringify({ action, duration_seconds: durationSeconds ?? null }),
    }),
  // Reports. days = 0 means all time.
  nmAttendanceReport: (days = 120) => request(`/nets/reports/attendance?days=${days}`),
  nmAttendanceReportCsvUrl: (days = 120) => `${BASE}/nets/reports/attendance.csv?days=${days}`,
  nmSessionCsvUrl: (id) => `${BASE}/nets/sessions/${id}/attendance.csv`,
  nmPlayerAttendance: (playerId) => request(`/nets/players/${playerId}/attendance`),
  // Self check-in link — the one URL behind both the printed QR code and the
  // NFC tag. The backend returns a PATH; the panel prefixes the origin.
  nmGetCheckInLink: () => request('/nets/checkin-link'),
  // One session's own link (minted on first ask for an older session) and a new
  // token for it alone.
  nmSessionCheckInLink: (id) => request(`/nets/sessions/${id}/checkin-link`),
  nmRegenerateSessionCheckInLink: (id) =>
    request(`/nets/sessions/${id}/checkin-link/regenerate`, { method: 'POST' }),
  nmSetCheckInLink: (data) =>
    request('/nets/checkin-link', { method: 'POST', body: JSON.stringify(data) }),
  nmRegenerateCheckInLink: () =>
    request('/nets/checkin-link/regenerate', { method: 'POST' }),
  // People who scanned in without being on the list.
  nmListRegistrations: (status = 'pending') =>
    request(`/nets/registrations?status=${encodeURIComponent(status)}`),
  // playerId folds the registration into someone already on the roster;
  // omitted, a new player is created from what they typed.
  nmApproveRegistration: (id, playerId = null) =>
    request(`/nets/registrations/${id}/approve`, {
      method: 'POST',
      body: JSON.stringify({ player_id: playerId }),
    }),
  nmDismissRegistration: (id) =>
    request(`/nets/registrations/${id}/dismiss`, { method: 'POST' }),
  // Guests from recent net sessions who aren't on the roster, grouped by name.
  // days = 0 means all time.
  nmUnresolvedGuests: (days = 90) => request(`/nets/guests?days=${days}`),
  // Turn one into a player. playerId matches them to someone already on the
  // roster; omitted, a player is created. Their whole attendance history moves
  // across either way, not just the sessions the list was showing.
  nmPromoteGuest: (key, { playerId = null, name = null } = {}) =>
    request('/nets/guests/promote', {
      method: 'POST',
      body: JSON.stringify({ key, player_id: playerId, name }),
    }),

  // ─── BetterSelect: Player profile ───────────────────────
  bsGetPlayerProfile: (id) => request(`/players/${id}/profile`),
  // Mark many players active or inactive at once (Admin, Players). Returns { updated, unchanged, not_found }.
  bulkPlayerStatus: (playerIds, status) =>
    request('/players/bulk-status', { method: 'POST', body: JSON.stringify({ player_ids: playerIds, status }) }),
  bsUpdatePlayerProfile: (id, data) =>
    request(`/players/${id}/profile`, { method: 'PATCH', body: JSON.stringify(data) }),
  // A player held only because their name matches a person who asked to be
  // removed: the club confirms they are somebody else. Returns the profile.
  bsReleasePrivacyHold: (id) => request(`/players/${id}/privacy-release`, { method: 'POST' }),

  // Former/alternate names — so a live feed (Play.Cricket, a Grassroots
  // scorecard) using an old name still resolves to this player.
  playerAliases: (id) => request(`/players/${id}/aliases`),
  addPlayerAlias: (id, alias_name) =>
    request(`/players/${id}/aliases`, { method: 'POST', body: JSON.stringify({ alias_name }) }),
  deletePlayerAlias: (id, aliasId) =>
    request(`/players/${id}/aliases/${aliasId}`, { method: 'DELETE' }),

  // ─── BetterIQ: Opposition analysis ──────────────────────
  // Opponents we have history against + upcoming fixtures to scout.
  iqListOpponents: () => request('/iq/opposition/opponents'),
  // Instant report from data we already hold (head-to-head, our record vs them).
  // `grade` (a grade name) and `seasonIds` (array of season ids) scope the
  // historical sections to match the record card's All-time/Season/Grade toggle.
  iqOppositionReport: ({ opponent, fixtureId, grade, seasonIds, name, selectedOnly } = {}) => {
    const qs = _iqQs(opponent, fixtureId, null, name)
    const extra = new URLSearchParams()
    if (grade) extra.set('grade', grade)
    // The printed cheat sheet lists only the XI picked for the fixture.
    if (selectedOnly && fixtureId) extra.set('selected_only', 'true')
    if (seasonIds && seasonIds.length) extra.set('season_ids', seasonIds.join(','))
    const tail = extra.toString()
    return request(`/iq/opposition/report?${qs}${tail ? `&${tail}` : ''}`)
  },
  // Live dossier (squad + form + deep vs-us). Poll until status === 'ready'.
  // `team` (a grade_id from the dossier's `teams`) narrows the scout to one side;
  // omit it for the whole club. `grade` (the filter bar's grade names, '||'-
  // joined) scopes which of THEIR grades are scouted AND the vs-us pool — the
  // server resolves names, so no client-side grade-id translation is needed.
  // `opponent` can be ANY CA org GUID (club search): a club outside our
  // competitions is discovered via its own org endpoints.
  iqOppositionDossier: ({ opponent, fixtureId, team, grade, name } = {}) =>
    request(`/iq/opposition/dossier?${_iqQs(opponent, fixtureId, team, name)}${grade ? `&grade=${encodeURIComponent(grade)}` : ''}`),
  // The opposition's named XI for a fixture, matched to their scouted squad.
  iqOppositionLineup: ({ opponent, fixtureId, team, grade, name, refresh } = {}) =>
    request(`/iq/opposition/lineup?${_iqQs(opponent, fixtureId, team, name)}${grade ? `&grade=${encodeURIComponent(grade)}` : ''}${refresh ? '&refresh=true' : ''}`),
  // Live ladder standing for an upcoming opponent (our row + theirs).
  iqOpponentLadder: ({ opponent, fixtureId } = {}) =>
    request(`/iq/opposition/ladder?${_iqQs(opponent, fixtureId)}`),
  iqMatchOpponent: ({ opponentName, oppKey, displayName } = {}) =>
    request(`/iq/opposition/match?opponent_name=${encodeURIComponent(opponentName)}&opp_key=${encodeURIComponent(oppKey)}${displayName ? `&display_name=${encodeURIComponent(displayName)}` : ''}`, { method: 'POST' }),
  iqRefreshDossier: ({ opponent, fixtureId, team, grade, name } = {}) =>
    request(`/iq/opposition/dossier/refresh?${_iqQs(opponent, fixtureId, team, name)}${grade ? `&grade=${encodeURIComponent(grade)}` : ''}`, { method: 'POST' }),
  // Search opposition players by name across every opponent we've faced.
  iqSearchOpponentPlayers: (q) => request(`/iq/opposition/player-search?q=${encodeURIComponent(q)}`),
  // Every player at a club across the last 5 years (light list from the cached
  // career blob) — so a player who hasn't appeared this season is still
  // searchable/selectable on the scout pages. Poll while status === 'building'.
  iqClubPlayers: ({ org, clubName } = {}) =>
    request(`/iq/opposition/club-players?org=${encodeURIComponent(org)}${clubName ? `&club_name=${encodeURIComponent(clubName)}` : ''}`),
  // Last-5-years season-by-season career for any player at any club (CA season
  // aggregates; the whole club is cached once, sliced per player). Poll while
  // status === 'building'. `org` = the club's CA org GUID (dossier opponent.org_id).
  iqPlayerCareer: ({ org, player, clubName } = {}) =>
    request(`/iq/opposition/player-career?org=${encodeURIComponent(org)}&player=${encodeURIComponent(player)}${clubName ? `&club_name=${encodeURIComponent(clubName)}` : ''}`),
  // Scorecard-level deep dive on one external player (dismissals, positions,
  // conversion across the window). First build takes a minute or two; poll.
  iqPlayerDeep: ({ org, player, playerName, clubName } = {}) =>
    request(`/iq/opposition/player-deep?org=${encodeURIComponent(org)}&player=${encodeURIComponent(player)}${playerName ? `&player_name=${encodeURIComponent(playerName)}` : ''}${clubName ? `&club_name=${encodeURIComponent(clubName)}` : ''}`),
  // One opposition player's record against OUR club, from the scorecards of
  // every game we've played their club: who got them out, who caught them,
  // which of our batters they dismissed. Poll while status === 'building'.
  iqPlayerVsUs: ({ oppKey, player, playerName, clubName } = {}) =>
    request(`/iq/opposition/player-vs-us?opponent=${encodeURIComponent(oppKey)}&player=${encodeURIComponent(player)}${playerName ? `&player_name=${encodeURIComponent(playerName)}` : ''}${clubName ? `&club_name=${encodeURIComponent(clubName)}` : ''}`),
  // Manual scouting tags for opponent players (handedness, bowler type, notes…).
  iqOpponentTags: () => request('/iq/opposition/player-tags'),
  iqSaveOpponentTag: (playerId, body) =>
    request(`/iq/opposition/player-tags/${encodeURIComponent(playerId)}`, { method: 'PUT', body: JSON.stringify(body) }),

  // ─── BetterIQ: Selection analysis ───────────────────────
  // Fixtures with a saved BetterSelect lineup, ready to analyse. `gradeId`
  // filters server-side BEFORE the row cap, so a lower-grade picker isn't
  // starved by 40 rows of higher-grade fixtures.
  iqSelectionLineups: (gradeId) =>
    request(`/iq/selection/lineups${gradeId ? `?grade_id=${encodeURIComponent(gradeId)}` : ''}`),
  // Balance / form / warnings / promote-rest / fairness for one fixture's XI.
  iqSelectionAnalysis: (fixtureId) =>
    request(`/iq/selection/analysis?fixture_id=${encodeURIComponent(fixtureId)}`),

  // Every player in OUR club (full history, light career summary) — backs the
  // unified Player search, which spans our players and any external club.
  iqAllPlayers: () => request('/iq/players'),
  // Natural-language question grounded in the club's own data.
  iqAsk: (question, history = [], signal) => request('/iq/ask', { method: 'POST', body: JSON.stringify({ question, history }), signal }),

  // ─── BetterIQ: Player trends & development ──────────────
  iqTrendsOverview: (seasonId, gradeId) => {
    const qs = new URLSearchParams()
    if (seasonId) qs.set('season_id', seasonId)
    if (gradeId) qs.set('grade_id', gradeId)
    const s = qs.toString()
    return request(`/iq/trends/overview${s ? `?${s}` : ''}`)
  },
  iqTrendsPlayers: (seasonId, gradeId) => {
    const qs = new URLSearchParams()
    if (seasonId) qs.set('season_id', seasonId)
    if (gradeId) qs.set('grade_id', gradeId)
    const s = qs.toString()
    return request(`/iq/trends/players${s ? `?${s}` : ''}`)
  },
  // Per-player cards. Pass the filter bar's season/grade so the card matches the
  // header — omitted, each is the career all-grades view (the payload's `scope`
  // key says which was served, so the UI can badge it honestly).
  iqTrendsPlayer: (playerId, seasonId, gradeId) => {
    const qs = new URLSearchParams()
    if (seasonId) qs.set('season_id', seasonId)
    if (gradeId) qs.set('grade_id', gradeId)
    const s = qs.toString()
    return request(`/iq/trends/player/${encodeURIComponent(playerId)}${s ? `?${s}` : ''}`)
  },
  iqPlayerDeepDive: (playerId, seasonId, gradeId) => {
    const qs = new URLSearchParams()
    if (seasonId) qs.set('season_id', seasonId)
    if (gradeId) qs.set('grade_id', gradeId)
    const s = qs.toString()
    return request(`/iq/trends/player/${encodeURIComponent(playerId)}/deep${s ? `?${s}` : ''}`)
  },
  // 6-axis batting/bowling radar, normalised vs the squad (50 = squad median).
  iqPlayerRadar: (playerId, seasonId) =>
    request(`/iq/trends/player/${encodeURIComponent(playerId)}/radar${seasonId ? `?season_id=${encodeURIComponent(seasonId)}` : ''}`),
  // Bowler wicket-quality deep dive (set vs new batters, fielders, discipline).
  iqBowlerDeepDive: (playerId, seasonId, gradeId) => {
    const qs = new URLSearchParams()
    if (seasonId) qs.set('season_id', seasonId)
    if (gradeId) qs.set('grade_id', gradeId)
    const s = qs.toString()
    return request(`/iq/trends/player/${encodeURIComponent(playerId)}/bowling-deep${s ? `?${s}` : ''}`)
  },
  // Teammates: who a player has shared a side with (most games first), and the
  // with-vs-without split of the focal player's output alongside one teammate.
  iqTeammates: (playerId) => request(`/iq/teammates/${encodeURIComponent(playerId)}`),
  iqTeammateSplit: (playerId, teammateId) =>
    request(`/iq/teammates/${encodeURIComponent(playerId)}/with/${encodeURIComponent(teammateId)}`),
  // Manual scouting card for one of OUR players (batting/bowling intel — the
  // ball-level read CA can't give us). Mirror of the opponent player tags.
  iqPlayerScouting: (playerId) => request(`/iq/trends/player/${encodeURIComponent(playerId)}/scouting`),
  iqSavePlayerScouting: (playerId, body) =>
    request(`/iq/trends/player/${encodeURIComponent(playerId)}/scouting`, { method: 'PUT', body: JSON.stringify(body) }),

  // ─── BetterIQ: Team self-analysis ───────────────────────
  // What the two grade filters should offer this club, and what its own
  // default leaves out. Cheap, and asked once when the filter bar loads.
  iqGradeScope: () => request('/iq/grade-scope'),
  iqTeamSeasons: () => request('/iq/team/seasons'),
  iqTeamGrades: (seasonId) => request(`/iq/team/grades${seasonId ? `?season_id=${encodeURIComponent(seasonId)}` : ''}`),
  iqTeamOverview: (seasonId, gradeId, seasonIds) => {
    const qs = new URLSearchParams()
    if (seasonId) qs.set('season_id', seasonId)
    if (gradeId) qs.set('grade_id', gradeId)
    if (Array.isArray(seasonIds)) seasonIds.forEach(id => id && qs.append('season_ids', id))
    const s = qs.toString()
    return request(`/iq/team/overview${s ? `?${s}` : ''}`)
  },
  iqTeamMvp: (seasonId, gradeId, seasonIds) => {
    const qs = new URLSearchParams()
    if (seasonId) qs.set('season_id', seasonId)
    if (gradeId) qs.set('grade_id', gradeId)
    if (Array.isArray(seasonIds)) seasonIds.forEach(id => id && qs.append('season_ids', id))
    const s = qs.toString()
    return request(`/iq/team/mvp${s ? `?${s}` : ''}`)
  },
  // Innings phase shape (Powerplay/Middle/Death) from ball-by-ball data — recent
  // live-scored games only. Our team's, and an opponent's.
  iqTeamPhases: (seasonId, gradeId, side) => {
    const qs = new URLSearchParams()
    if (seasonId) qs.set('season_id', seasonId)
    if (gradeId) qs.set('grade_id', gradeId)
    if (side) qs.set('side', side)
    const s = qs.toString()
    return request(`/iq/team/phases${s ? `?${s}` : ''}`)
  },
  iqOppositionPhases: ({ opponent, fixtureId } = {}) =>
    request(`/iq/opposition/phases?${_iqQs(opponent, fixtureId)}`),

  // ─── BetterIQ: Post-match review ────────────────────────
  iqReviewGames: (seasonId, gradeId, seasonIds) => {
    const qs = new URLSearchParams()
    if (seasonId) qs.set('season_id', seasonId)
    if (gradeId) qs.set('grade_id', gradeId)
    if (Array.isArray(seasonIds) && seasonIds.length) qs.set('season_ids', seasonIds.join(','))
    const s = qs.toString()
    return request(`/iq/review/games${s ? `?${s}` : ''}`)
  },
  iqGameReview: (gameId) => request(`/iq/review/game/${encodeURIComponent(gameId)}`),

  // ─── BetterComms (BetterAdmin module) — bulk email ──────────────────────────
  commsListContacts: ({ query = '', subscribed } = {}) => {
    const qs = new URLSearchParams()
    if (query) qs.set('query', query)
    if (subscribed != null) qs.set('subscribed', String(subscribed))
    const s = qs.toString()
    return request(`/club-admin/comms/contacts${s ? `?${s}` : ''}`)
  },
  commsCreateContact: (email, name) =>
    request('/club-admin/comms/contacts', { method: 'POST', body: JSON.stringify({ email, name }) }),
  commsUpdateContact: (id, patch) =>
    request(`/club-admin/comms/contacts/${id}`, { method: 'PATCH', body: JSON.stringify(patch) }),
  commsDeleteContact: (id) =>
    request(`/club-admin/comms/contacts/${id}`, { method: 'DELETE' }),
  commsBulkDeleteContacts: (contactIds) =>
    request('/club-admin/comms/contacts/bulk-delete', { method: 'POST', body: JSON.stringify({ contact_ids: contactIds }) }),
  commsRemoveContactsFromAllLists: (contactIds) =>
    request('/club-admin/comms/contacts/remove-from-all-lists', { method: 'POST', body: JSON.stringify({ contact_ids: contactIds }) }),
  commsImportContacts: (text) =>
    request('/club-admin/comms/contacts/import', { method: 'POST', body: JSON.stringify({ text }) }),
  commsFirstNameFindReplace: (find, replace) =>
    request('/club-admin/comms/contacts/first-name-find-replace', { method: 'POST', body: JSON.stringify({ find, replace }) }),
  commsAudiencePreview: (audience) =>
    request('/club-admin/comms/audience/preview', { method: 'POST', body: JSON.stringify(audience) }),

  // Campaigns: automated email sequences (BetterCricket internal). The API path says
  // "sequences" because /comms/campaigns is the Emails screen's single sends.
  commsSeqOptions: () => request('/club-admin/comms/sequences/options'),
  commsSeqList: () => request('/club-admin/comms/sequences'),
  commsSeqCreate: (data) =>
    request('/club-admin/comms/sequences', { method: 'POST', body: JSON.stringify(data) }),
  commsSeqGet: (id) => request(`/club-admin/comms/sequences/${id}`),
  commsSeqUpdate: (id, data) =>
    request(`/club-admin/comms/sequences/${id}`, { method: 'PUT', body: JSON.stringify(data) }),
  // A new draft with the same setup and none of the original's clubs or history.
  commsSeqDuplicate: (id) => request(`/club-admin/comms/sequences/${id}/duplicate`, { method: 'POST' }),
  // Rename only, in any state. Not the full-definition save.
  commsSeqRename: (id, name) =>
    request(`/club-admin/comms/sequences/${id}/name`, { method: 'PATCH', body: JSON.stringify({ name }) }),
  commsSeqDelete: (id) => request(`/club-admin/comms/sequences/${id}`, { method: 'DELETE' }),
  commsSeqSegmentSummary: (segmentId, category = 'marketing') =>
    request(`/club-admin/comms/sequences/segment-summary?segment_id=${encodeURIComponent(segmentId)}&category=${encodeURIComponent(category)}`),
  // Clubs the entry segment matches that have nobody who can be emailed, with the reason for each.
  commsSeqCannotBeEmailed: (id) => request(`/club-admin/comms/sequences/${id}/cannot-be-emailed`),
  // onlyNew: what activating with "only new clubs meeting the criteria" would do (clubs that started qualifying today).
  commsSeqPreview: (id, { onlyNew = false } = {}) =>
    request(`/club-admin/comms/sequences/${id}/preview${onlyNew ? '?only_new=true' : ''}`, { method: 'POST' }),
  commsSeqActivate: (id, includeExisting) =>
    request(`/club-admin/comms/sequences/${id}/activate`, { method: 'POST', body: JSON.stringify({ include_existing: includeExisting }) }),
  commsSeqPause: (id) => request(`/club-admin/comms/sequences/${id}/pause`, { method: 'POST' }),
  commsSeqResume: (id) => request(`/club-admin/comms/sequences/${id}/resume`, { method: 'POST' }),
  commsSeqEnd: (id) => request(`/club-admin/comms/sequences/${id}/end`, { method: 'POST' }),
  commsSeqRemoveClub: (id, enrolmentId) =>
    request(`/club-admin/comms/sequences/${id}/enrolments/${enrolmentId}/remove`, { method: 'POST' }),
  commsSeqRunNow: (id) => request(`/club-admin/comms/sequences/${id}/run-now`, { method: 'POST' }),
  commsSeqOverview: (id) => request(`/club-admin/comms/sequences/${id}/overview`),
  commsSeqRecipients: (id, { q = '', state = '', limit = 50, offset = 0 } = {}) => {
    const qs = new URLSearchParams()
    if (q) qs.set('q', q)
    if (state) qs.set('state', state)
    qs.set('limit', String(limit))
    qs.set('offset', String(offset))
    return request(`/club-admin/comms/sequences/${id}/recipients?${qs.toString()}`)
  },
  commsSeqLog: (id, f = {}, { limit = 50, offset = 0 } = {}) =>
    request(`/club-admin/comms/sequences/${id}/log?${commsSeqLogQuery(f, { limit, offset })}`),
  // The same filters as a CSV download, named by the server.
  commsSeqLogCsv: async (id, f = {}) => {
    const res = await fetch(`${BASE}/club-admin/comms/sequences/${id}/log.csv?${commsSeqLogQuery(f)}`, { credentials: 'include' })
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || `Download failed (${res.status})`)
    const name = /filename="([^"]+)"/.exec(res.headers.get('content-disposition') || '')?.[1] || 'campaign-log.csv'
    const url = URL.createObjectURL(await res.blob())
    const a = document.createElement('a'); a.href = url; a.download = name
    document.body.appendChild(a); a.click(); a.remove()
    setTimeout(() => URL.revokeObjectURL(url), 2000)
  },
  commsSeqEnrolment: (id, enrolmentId) =>
    request(`/club-admin/comms/sequences/${id}/enrolments/${enrolmentId}`),
  commsSeqSteps: (id) => request(`/club-admin/comms/sequences/${id}/steps`),
  commsSeqContactHistory: (contactId) =>
    request(`/club-admin/comms/sequences/contacts/${contactId}/history`),

  commsListCampaigns: () => request('/club-admin/comms/campaigns'),
  commsCampaignEngagement: () => request('/club-admin/comms/campaigns/engagement'),
  commsCreateCampaign: (data) =>
    request('/club-admin/comms/campaigns', { method: 'POST', body: JSON.stringify(data) }),
  commsGetCampaign: (id) => request(`/club-admin/comms/campaigns/${id}`),
  commsUpdateCampaign: (id, data) =>
    request(`/club-admin/comms/campaigns/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  commsDeleteCampaign: (id) =>
    request(`/club-admin/comms/campaigns/${id}`, { method: 'DELETE' }),
  commsTestCampaign: (id, email) =>
    request(`/club-admin/comms/campaigns/${id}/test`, { method: 'POST', body: JSON.stringify({ email }) }),
  commsSendCampaign: (id) =>
    request(`/club-admin/comms/campaigns/${id}/send`, { method: 'POST' }),
  commsCampaignStatus: (id) => request(`/club-admin/comms/campaigns/${id}/status`),
  commsCampaignRecipients: (id, only) =>
    request(`/club-admin/comms/campaigns/${id}/recipients${only ? `?only=${only}` : ''}`),
  commsPreviewCampaign: (id, index = 0) => request(`/club-admin/comms/campaigns/${id}/preview?index=${index}`),

  commsGetSettings: () => request('/club-admin/comms/settings'),
  commsSetSettings: (data) =>
    request('/club-admin/comms/settings', { method: 'PUT', body: JSON.stringify(data) }),
  commsSendTestEmail: (email) =>
    request('/club-admin/comms/test-email', { method: 'POST', body: JSON.stringify({ email }) }),
  commsSesStatus: () => request('/club-admin/comms/ses-status'), // super admin only
  commsProvisionTenants: (all = false) =>
    request(`/club-admin/comms/ses/provision-tenants${all ? '?all=true' : ''}`, { method: 'POST' }),
  // Super-admin: club vs BetterCricket marketing-outreach context.
  commsGetContext: () => request('/club-admin/comms/context'),
  commsSetMarketingOrg: (organisationId) =>
    request('/club-admin/comms/marketing-org', { method: 'POST', body: JSON.stringify({ organisation_id: organisationId }) }),
  commsEnsureMarketingOrg: () => request('/club-admin/comms/marketing-org/ensure', { method: 'POST' }),
  // Deliverability (Phase 1): global suppression + per-contact event history.
  commsListSuppressions: () => request('/club-admin/comms/suppressions'),
  commsRemoveSuppression: (email) =>
    request(`/club-admin/comms/suppressions?email=${encodeURIComponent(email)}`, { method: 'DELETE' }),
  commsContactEvents: (contactId) => request(`/club-admin/comms/contacts/${contactId}/events`),
  commsContactDetail: (contactId) => request(`/club-admin/comms/contacts/${contactId}`),
  commsMergeVariables: () => request('/club-admin/comms/merge-variables'),
  // Dynamic segments (Phase 2): saved queries over contacts + cricket data.
  commsListSegments: () => request('/club-admin/comms/segments'),
  commsCreateSegment: (name, definition) =>
    request('/club-admin/comms/segments', { method: 'POST', body: JSON.stringify({ name, definition }) }),
  commsUpdateSegment: (id, name, definition) =>
    request(`/club-admin/comms/segments/${id}`, { method: 'PUT', body: JSON.stringify({ name, definition }) }),
  commsDeleteSegment: (id) => request(`/club-admin/comms/segments/${id}`, { method: 'DELETE' }),
  // Copy a segment whole — its rules, its exclusions AND its frozen static set.
  commsDuplicateSegment: (id) => request(`/club-admin/comms/segments/${id}/duplicate`, { method: 'POST' }),
  // preview/resolve take the draft STATIC member set too, so the live count is
  // the UNION of (rule matches) ∪ (hand-picked contacts).
  commsPreviewSegment: (definition, staticIds = null) =>
    request('/club-admin/comms/segments/preview', { method: 'POST', body: JSON.stringify({ name: '', definition, static_member_ids: staticIds }) }),
  commsResolveSegment: (definition, staticIds = null) =>
    request('/club-admin/comms/segments/resolve', { method: 'POST', body: JSON.stringify({ name: '', definition, static_member_ids: staticIds }) }),
  commsSegmentExportCsvUrl: (id) => `${BASE}/club-admin/comms/segments/${id}/export.csv`,
  commsSegmentOptions: () => request('/club-admin/comms/segments/options'),
  // The UNION size of a saved segment (rules ∪ static set) — the rail figure.
  // Opt out the contacts in a segment today. Without apply it only counts and samples; with apply it needs the count it showed.
  commsSegmentOptOut: (id, body) =>
    request(`/club-admin/comms/segments/${id}/opt-out-contacts`, { method: 'POST', body: JSON.stringify(body) }),
  commsSegmentSize: (id) => request(`/club-admin/comms/segments/${id}/size`),
  // The frozen hand-picked (static) member set on a segment. Persist immediately.
  commsSegmentMembers: (id) => request(`/club-admin/comms/segments/${id}/members`),
  commsAddSegmentMembers: (id, contactIds) =>
    request(`/club-admin/comms/segments/${id}/members`, { method: 'POST', body: JSON.stringify({ contact_ids: contactIds }) }),
  commsRemoveSegmentMember: (id, contactId) =>
    request(`/club-admin/comms/segments/${id}/members/${contactId}`, { method: 'DELETE' }),
  commsRemoveSegmentMembers: (id, contactIds) =>
    request(`/club-admin/comms/segments/${id}/members/remove`, { method: 'POST', body: JSON.stringify({ contact_ids: contactIds }) }),
  // Turn a filtered BetterAdmin Directory selection into an auto static segment.
  // Sends person keys, never emails — the server reads the addresses itself.
  commsCreateSegmentFromDirectory: ({ name, keys }) =>
    request('/club-admin/comms/segments/from-directory', { method: 'POST', body: JSON.stringify({ name, keys }) }),
  // Search for (and hydrate already-chosen) clubs/contacts for the
  // "is any of / is none of" segment rules. `ids` is answered whatever the
  // search term is, so a saved rule keeps rendering its chosen names.
  commsSegmentEntities: (kind, q = '', ids = []) => {
    const p = new URLSearchParams({ kind })
    if (q) p.set('q', q)
    if (ids.length) p.set('ids', ids.join(','))
    return request(`/club-admin/comms/segments/entities?${p}`)
  },
  // (Lists→Segments merge: the old commsList* / commsCreateList* methods are
  // gone. A "list" is now a static segment — see the segment methods above.)
  // Email templates (Phase 3).
  commsListTemplates: () => request('/club-admin/comms/templates'),
  commsGetTemplate: (id) => request(`/club-admin/comms/templates/${id}`),
  commsCreateTemplate: (name, html, subject) =>
    request('/club-admin/comms/templates', { method: 'POST', body: JSON.stringify({ name, html, subject }) }),
  commsUpdateTemplate: (id, name, html, subject) =>
    request(`/club-admin/comms/templates/${id}`, { method: 'PUT', body: JSON.stringify({ name, html, subject }) }),
  commsDeleteTemplate: (id) => request(`/club-admin/comms/templates/${id}`, { method: 'DELETE' }),
  commsDuplicateTemplate: (id) =>
    request(`/club-admin/comms/templates/${id}/duplicate`, { method: 'POST' }),
  commsPreviewTemplate: (html, utm) =>
    request('/club-admin/comms/templates/preview', { method: 'POST', body: JSON.stringify({ html, utm }) }),

  // BetterFantasyCricket (admin surface)
  fantasyConfig: () => request('/club-admin/fantasy/config'),
  fantasyGetSeason: () => request('/club-admin/fantasy/season'),
  fantasyCreateSeason: (season_year, name) =>
    request('/club-admin/fantasy/season', { method: 'POST', body: JSON.stringify({ season_year, name }) }),
  fantasyBuildPool: (seasonId, reset) =>
    request(`/club-admin/fantasy/season/${seasonId}/build-pool${reset ? '?reset=true' : ''}`, { method: 'POST' }),
  fantasyGenerateRounds: (seasonId) =>
    request(`/club-admin/fantasy/season/${seasonId}/generate-rounds`, { method: 'POST' }),
  fantasyGetStart: (seasonId) => request(`/club-admin/fantasy/season/${seasonId}/start`),
  fantasySetStart: (seasonId, startDate) =>
    request(`/club-admin/fantasy/season/${seasonId}/start`, { method: 'PUT', body: JSON.stringify({ start_date: startDate }) }),
  fantasyListPool: (seasonId) => request(`/club-admin/fantasy/season/${seasonId}/pool`),
  fantasyPatchPool: (poolId, data) =>
    request(`/club-admin/fantasy/pool/${poolId}`, { method: 'PATCH', body: JSON.stringify(data) }),
  fantasyListRounds: (seasonId) => request(`/club-admin/fantasy/season/${seasonId}/rounds`),
  fantasyRoundWinners: (seasonId) => request(`/club-admin/fantasy/season/${seasonId}/round-winners`),
  fantasyPriceMovements: (seasonId) => request(`/club-admin/fantasy/season/${seasonId}/price-movements`),
  fantasySetRoundLock: (roundId, lock_at) =>
    request(`/club-admin/fantasy/rounds/${roundId}/lock`, { method: 'PATCH', body: JSON.stringify({ lock_at }) }),
  fantasySettleRound: (roundId) =>
    request(`/club-admin/fantasy/rounds/${roundId}/settle`, { method: 'POST' }),
  fantasyUnsettleRound: (roundId) =>
    request(`/club-admin/fantasy/rounds/${roundId}/unsettle`, { method: 'POST' }),
  fantasyViewAs: (managerId) =>
    request('/club-admin/fantasy/view-as', { method: 'POST', body: JSON.stringify({ manager_id: managerId }) }),
  superFantasyCompetitions: () => request('/club-admin/fantasy/super/competitions'),
  fantasyRealignPlan: (seasonId, refresh = false) =>
    request(`/club-admin/fantasy/season/${seasonId}/rounds/realign${refresh ? '?refresh=true' : ''}`),
  fantasyRealignApply: (seasonId) =>
    request(`/club-admin/fantasy/season/${seasonId}/rounds/realign`, { method: 'POST' }),
  fantasySyncScores: (seasonId) =>
    request(`/club-admin/fantasy/season/${seasonId}/sync-scores`, { method: 'POST' }),
  fantasySettleDue: (seasonId) =>
    request(`/club-admin/fantasy/season/${seasonId}/settle-due`, { method: 'POST' }),
  fantasyDeleteSeason: (seasonId) =>
    request(`/club-admin/fantasy/season/${seasonId}`, { method: 'DELETE' }),
  fantasyListDraftLeagues: (seasonId) => request(`/club-admin/fantasy/season/${seasonId}/draft-leagues`),
  fantasyCreateDraftLeague: (seasonId, data) =>
    request(`/club-admin/fantasy/season/${seasonId}/draft-leagues`, { method: 'POST', body: JSON.stringify(data) }),
  fantasyStartDraft: (leagueId) => request(`/club-admin/fantasy/draft-leagues/${leagueId}/start`, { method: 'POST' }),
  fantasyAdvanceDraft: (leagueId) => request(`/club-admin/fantasy/draft-leagues/${leagueId}/advance`, { method: 'POST' }),
  fantasyProcessWaivers: (leagueId) => request(`/club-admin/fantasy/draft-leagues/${leagueId}/process-waivers`, { method: 'POST' }),
  fantasySetRegistration: (seasonId, registration_open) =>
    request(`/club-admin/fantasy/season/${seasonId}/registration`, { method: 'POST', body: JSON.stringify({ registration_open }) }),
  fantasyRegenerateLink: () => request('/club-admin/fantasy/regenerate-link', { method: 'POST' }),
  fantasyUpdateRules: (seasonId, data) =>
    request(`/club-admin/fantasy/season/${seasonId}/rules`, { method: 'PATCH', body: JSON.stringify(data) }),
  fantasyUpdateScoring: (seasonId, data) =>
    request(`/club-admin/fantasy/season/${seasonId}/scoring`, { method: 'PATCH', body: JSON.stringify(data) }),
  fantasyAvailablePlayers: (seasonId, q = '') =>
    request(`/club-admin/fantasy/season/${seasonId}/available-players?q=${encodeURIComponent(q)}`),
  fantasyAddPoolPlayer: (seasonId, data) =>
    request(`/club-admin/fantasy/season/${seasonId}/pool`, { method: 'POST', body: JSON.stringify(data) }),
  fantasyAddNewPlayer: (seasonId, data) =>
    request(`/club-admin/fantasy/season/${seasonId}/pool/new-player`, { method: 'POST', body: JSON.stringify(data) }),
  fantasyRemovePoolPlayer: (poolId) =>
    request(`/club-admin/fantasy/pool/${poolId}`, { method: 'DELETE' }),
  fantasyManagers: () => request('/club-admin/fantasy/managers'),
  fantasyUpdateManager: (managerId, data) =>
    request(`/club-admin/fantasy/managers/${managerId}`, { method: 'PATCH', body: JSON.stringify(data) }),
  fantasyDeleteManager: (managerId) =>
    request(`/club-admin/fantasy/managers/${managerId}`, { method: 'DELETE' }),
  fantasyManagerTeams: (managerId) =>
    request(`/club-admin/fantasy/managers/${managerId}/teams`),
  fantasyPlayerSearch: (seasonId, q) =>
    request(`/club-admin/fantasy/season/${seasonId}/player-search?q=${encodeURIComponent(q)}`),
  fantasyAddSquadPlayer: (squadId, data) =>
    request(`/club-admin/fantasy/squads/${squadId}/players`, { method: 'POST', body: JSON.stringify(data) }),
  fantasyRemoveSquadPlayer: (squadId, playerId, fromRound = 1) =>
    request(`/club-admin/fantasy/squads/${squadId}/players/${playerId}?from_round=${fromRound}`, { method: 'DELETE' }),
  fantasyGrades: (seasonId) => request(`/club-admin/fantasy/season/${seasonId}/grades`),
  fantasySetGrades: (seasonId, excludedKeys) =>
    request(`/club-admin/fantasy/season/${seasonId}/grades`, { method: 'PUT', body: JSON.stringify({ excluded_keys: excludedKeys }) }),
  fantasyUnmatched: (seasonId) => request(`/club-admin/fantasy/season/${seasonId}/unmatched-players`),
  fantasyMergePlayer: (seasonId, keepId, removeId) =>
    request(`/club-admin/fantasy/season/${seasonId}/merge-player`, { method: 'POST', body: JSON.stringify({ keep_player_id: keepId, remove_player_id: removeId }) }),
  fantasyManualScores: (seasonId) => request(`/club-admin/fantasy/season/${seasonId}/manual-scores`),
  fantasySetManualScore: (roundId, playerId, data) =>
    request(`/club-admin/fantasy/rounds/${roundId}/players/${playerId}/score`, { method: 'PUT', body: JSON.stringify(data) }),
  fantasyClearManualScore: (roundId, playerId) =>
    request(`/club-admin/fantasy/rounds/${roundId}/players/${playerId}/score`, { method: 'DELETE' }),
}

function _iqQs(opponent, fixtureId, team, name) {
  const qs = new URLSearchParams()
  if (opponent) qs.set('opponent', opponent)
  if (fixtureId) qs.set('fixture_id', fixtureId)
  if (team) qs.set('team', team)
  // Display name for a club outside our history (picked from the CA-wide club
  // search) — without it the backend can only echo the org GUID back.
  if (name) qs.set('name', name)
  return qs.toString()
}
