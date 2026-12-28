import { useState, useEffect, useRef } from 'react'
import { setAdminNameFormat } from '../../lib/useAdminNameFormat'
import { Link } from 'react-router-dom'
import { api } from '../../lib/api'
import AdminLayout from '../../components/admin/AdminLayout'
import ImageEditorModal from '../../components/ImageEditorModal'
import {
  BRAND, COLOR_FIELDS, HONOUR_FIELDS, PALETTE_FIELDS, resolveTheme, buildThemeCss,
  deriveDarkPalette, gradientCss, resolveClubFonts, DISPLAY_FONT_PRESETS, BODY_FONT_PRESETS, MONO_FONT_PRESETS,
  FONT_WEIGHT_CHOICES, FONT_WEIGHT_DEFAULTS,
} from '../../lib/theme'
import { validateImageFile } from '../../lib/validation'
import { FontRoleField, PrimaryAdminCard } from '../../components/admin/settingsKit'
import { BASE_URL } from '../../data/marketing'
import { CATEGORY_LABELS, FORMAT_LABELS, MATCH_FORMATS } from '../../lib/gradeCategories'

const INPUT_CLS = 'w-full bg-pb-surface2 border pb-hairline text-pb-text text-sm rounded px-3 py-2 focus:outline-none focus:border-pb-accent'
const HEX_RE = /^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$/

const LABEL = 'font-mono text-[10px] tracking-wide3 text-pb-faint uppercase block mb-1.5'

// "Hide juniors": for a club that runs its juniors under the same club id as its
// seniors and wants the public Stats to be seniors only. The preview reads what
// the switch would do RIGHT NOW (which competitions count as junior, and who
// would disappear), so it can be checked before saving.
function HideJuniorsSection({ checked, onChange }) {
  const [preview, setPreview] = useState(null)
  const [error, setError] = useState(null)
  const [showAll, setShowAll] = useState(false)
  useEffect(() => {
    api.adminJuniorsPreview().then(setPreview).catch(e => setError(e.message))
  }, [])
  const comps = preview?.junior_competitions || []
  const players = preview?.hidden_players || []
  return (
    <div className="pt-5 pb-hairline-t" id="hide-juniors">
      <label className={LABEL}>Hide juniors from public stats</label>
      <p className="font-mono text-[10px] text-pb-faintest mb-3">
        For clubs that run juniors under the same club as their seniors. When this is on, your
        public pages leave out every game played in a junior competition and hide any player who
        has only ever played junior cricket. A player who has played a senior game stays, with
        their senior figures only. You and your other admins still see everything while signed in.
        Off by default.
      </p>
      <label className="flex items-start gap-2.5 cursor-pointer">
        <input type="checkbox" checked={checked}
          onChange={e => onChange(e.target.checked)}
          data-testid="hide-juniors-toggle"
          className="accent-pb-accent mt-0.5 shrink-0" />
        <span className="leading-tight">
          <span className="text-pb-text text-sm">Hide juniors from the public site</span>
          <span className="font-mono text-[10px] text-pb-faintest block">
            Which competitions count as junior is set on the{' '}
            <Link to="/admin/grades#competitions" className="text-pb-accent hover:underline">Grades &amp; Competitions</Link> page
          </span>
        </span>
      </label>
      {error && <p className="text-pb-red text-xs mt-2">{error}</p>}
      {preview && (
        <div className="mt-3 border pb-hairline rounded p-3" data-testid="hide-juniors-preview">
          <p className="text-pb-dim text-xs leading-relaxed">
            {comps.length
              ? <>Junior right now: {comps.map(c => c.name).join(', ')} ({preview.junior_grade_count} {preview.junior_grade_count === 1 ? 'grade' : 'grades'}).</>
              : 'None of your competitions read as junior, so turning this on would hide nothing.'}
            {' '}
            {preview.hidden_player_count === 0
              ? 'No players would be hidden.'
              : <>{preview.hidden_player_count} {preview.hidden_player_count === 1 ? 'player' : 'players'} {preview.enabled ? 'are' : 'would be'} hidden.</>}
          </p>
          {players.length > 0 && (
            <>
              <button type="button" onClick={() => setShowAll(v => !v)}
                className="text-xs font-mono uppercase tracking-wide2 text-pb-accent mt-2">
                {showAll ? 'Close the list' : 'Show who'}
              </button>
              {showAll && (
                <ul className="mt-2 max-h-48 overflow-auto text-xs text-pb-faint columns-2 gap-4">
                  {players.map(p => <li key={p.id} className="truncate">{p.name}</li>)}
                </ul>
              )}
            </>
          )}
        </div>
      )}
    </div>
  )
}

function ColorField({ label, hint, value, fallback, onChange, onReset }) {
  const isDefault = value.toLowerCase() === fallback.toLowerCase()
  return (
    <div>
      <div className="flex items-center justify-between mb-1.5">
        <label className="font-mono text-[10px] tracking-wide3 text-pb-faint uppercase">{label}</label>
        {!isDefault && (
          <button type="button" onClick={onReset}
            className="font-mono text-[9px] tracking-wide2 text-pb-faint hover:text-pb-accent transition">
            Reset
          </button>
        )}
      </div>
      <div className="flex items-center gap-2">
        <input type="color" value={HEX_RE.test(value) ? value : fallback}
          onChange={e => onChange(e.target.value)}
          className="w-10 h-9 rounded border pb-hairline bg-pb-surface2 cursor-pointer shrink-0" />
        <input type="text" value={value} onChange={e => onChange(e.target.value)}
          className="flex-1 bg-pb-surface2 border pb-hairline rounded px-3 py-2 text-pb-text text-sm font-mono focus:outline-none focus:border-pb-accent" />
      </div>
      {hint && <p className="font-mono text-[10px] text-pb-faintest mt-1">{hint}</p>}
    </div>
  )
}

const FONT_ROLE_LABEL = { display: 'Heading', body: 'Body', mono: 'Numbers' }

// "We don't count T20s in our senior games": which match types count towards the
// club's senior tally. Offers only the match types the club has played, plus any
// it already unticked. Never lets the last one go, which the server refuses too.
function SeniorMatchTypes({ value, available, countsJuniors, onChange }) {
  const offered = MATCH_FORMATS.filter(f => available.includes(f) || value.includes(f))
  if (offered.length < 2) return null
  const counted = offered.filter(f => !value.includes(f))
  return (
    <div className="pt-5 pb-hairline-t" id="senior-match-types" data-testid="senior-match-types">
      <label className={LABEL}>Match types that count as senior</label>
      <p className="font-mono text-[10px] text-pb-faintest mb-3">
        Untick a match type your club does not count in a player's senior games, runs and wickets.
        It comes out of senior figures on profiles, the leaderboard and Records, and out of senior
        milestones and their emails. The games stay in the match list, the player's profile shows
        them on a line of their own, and picking the match type in a filter brings them back.
      </p>
      <div className="space-y-2">
        {offered.map(key => {
          const on = !value.includes(key)
          return (
            <label key={key} className="flex items-center gap-2.5 cursor-pointer">
              <input
                type="checkbox"
                checked={on}
                disabled={on && counted.length === 1}
                onChange={() => onChange(on ? [...value, key] : value.filter(f => f !== key))}
                className="accent-pb-accent shrink-0 disabled:opacity-50" />
              <span className="text-pb-text text-sm">{FORMAT_LABELS[key]} matches count as senior</span>
            </label>
          )
        })}
      </div>
      <p className="font-mono text-[10px] text-pb-faintest mt-2">
        {countsJuniors
          ? "Your stats count juniors by default, so a profile opens on every game a player has played and this does not change it. The senior figure is under Grade Type, Men's, and beside the full one on milestones."
          : 'A game with no match type on record still counts, unless its grade only plays a match type you have unticked.'}
        {' '}To leave out one grade or competition, use{' '}
        <Link to="/admin/grades" className="text-pb-accent hover:underline">Grades &amp; Competitions</Link>.
      </p>
    </div>
  )
}

export default function AdminSettings() {
  const [settings, setSettings] = useState(null)
  const [form, setForm] = useState({})
  const [theme, setTheme] = useState(() => resolveTheme(null))
  const [msg, setMsg] = useState('')
  const [msgKind, setMsgKind] = useState('success') // 'success' | 'error'
  const [saving, setSaving] = useState(false)
  const [logoUrl, setLogoUrl] = useState(null)
  const [logoBusy, setLogoBusy] = useState(false)
  const [logoEditorSource, setLogoEditorSource] = useState(null)
  const [pinInput, setPinInput] = useState('')
  const [fontConfig, setFontConfig] = useState({})
  const [fontMeta, setFontMeta] = useState({})
  const [fontBusy, setFontBusy] = useState({ display: false, body: false, mono: false })
  const fileRef = useRef(null)

  useEffect(() => {
    api.adminGetSettings().then(s => {
      setSettings(s)
      setLogoUrl(s.logo_url || null)
      setTheme(resolveTheme(s.theme_config))
      setFontConfig(s.font_config || {})
      setFontMeta({
        font_display_url: s.font_display_url, font_display_format: s.font_display_format,
        font_body_url: s.font_body_url, font_body_format: s.font_body_format,
        font_mono_url: s.font_mono_url, font_mono_format: s.font_mono_format,
      })
      setForm({
        name: s.name || '',
        contact_email: s.contact_email || '',
        theme_mode: s.theme_mode || 'auto',
        player_name_format: s.player_name_format || 'last_first',
        dormancy_months: s.dormancy_months ?? 24,
        select_show_age: !!s.select_show_age,
        // null (not 0/'') is "every player" — the PATCH reads presence, so a
        // null here genuinely clears any age limit the club had set.
        select_show_age_under: s.select_show_age_under ?? null,
        public_show_role: !!s.public_show_role,
        public_show_batting: !!s.public_show_batting,
        public_show_bowling: !!s.public_show_bowling,
        public_show_opening: !!s.public_show_opening,
        public_show_gender: !!s.public_show_gender,
        include_fill_ins_in_stats: !!s.include_fill_ins_in_stats,
        count_sub_fielder_games: !!s.count_sub_fielder_games,
        stats_grade_categories: s.effective_stats_grade_categories || [],
        senior_excluded_formats: s.senior_excluded_formats || [],
        stats_auto_show_played_grades: s.stats_auto_show_played_grades !== false,
        // Blank means "no club preference", which is not the same as 0 (no
        // qualification), so an unset value stays an empty string here rather
        // than becoming a number.
        stats_min_rate_innings: s.stats_min_rate_innings ?? '',
        stats_min_rate_spells: s.stats_min_rate_spells ?? '',
        public_header_logo: !!s.public_header_logo,
        show_competition_filters: !!s.show_competition_filters,
        hide_juniors: !!s.hide_juniors,
        password_protected: !!s.password_protected,
      })
    }).catch(() => {})
  }, [])

  // Live-preview the edited palette while on this page.
  useEffect(() => {
    const style = document.getElementById('admin-theme-preview') || (() => {
      const el = document.createElement('style')
      el.id = 'admin-theme-preview'
      document.head.appendChild(el)
      return el
    })()
    const fonts = resolveClubFonts({ font_config: fontConfig, ...fontMeta })
    style.textContent = buildThemeCss(theme, fonts)
    return () => { document.getElementById('admin-theme-preview')?.remove() }
  }, [theme, fontConfig, fontMeta])

  const flash = (text) => {
    setMsg(text)
    setMsgKind('success')
    setTimeout(() => setMsg(''), 3000)
  }
  const flashError = (text) => {
    setMsg(text)
    setMsgKind('error')
  }

  const publicUrl = settings?.slug ? `${BASE_URL}/${settings.slug}` : ''
  const copyPublicUrl = async () => {
    if (!publicUrl) return
    try {
      await navigator.clipboard.writeText(publicUrl)
      flash('Link copied')
    } catch {
      flashError('Could not copy link — select and copy manually')
    }
  }

  const setColor = (key, val) => setTheme(t => ({ ...t, [key]: val }))
  const setSeries = (i, val) => setTheme(t => ({
    ...t, chart_series: t.chart_series.map((c, idx) => idx === i ? val : c),
  }))
  const setPalette = (mode, key, val) => setTheme(t => ({
    ...t, [mode]: { ...t[mode], [key]: val },
  }))
  const resetAll = () => setTheme(resolveTheme(null))

  const handleLogoSelect = (e) => {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file) return
    const err = validateImageFile(file)
    if (err) {
      flashError(err)
      return
    }
    setLogoEditorSource(file)
  }

  const handleLogoUpload = async (file) => {
    setLogoEditorSource(null)
    setLogoBusy(true)
    setMsg('')
    try {
      const res = await api.adminUploadLogo(file)
      setLogoUrl(res.logo_url)
      flash('Logo updated')
    } catch (err) {
      flashError(err.message)
    } finally {
      setLogoBusy(false)
    }
  }

  const handleLogoRemove = async () => {
    setLogoBusy(true)
    setMsg('')
    try {
      await api.adminDeleteLogo()
      setLogoUrl(null)
      flash('Logo removed')
    } catch (err) {
      flashError(err.message)
    } finally {
      setLogoBusy(false)
    }
  }

  // The chosen weight survives a change of family — it is a separate decision,
  // and losing it every time someone tries another font would be maddening.
  const selectFontPreset = (role, preset) =>
    setFontConfig(c => ({ ...c, [role]: { ...(c[role] || {}), source: 'preset', preset } }))
  const selectFontDefault = (role) =>
    setFontConfig((c) => {
      const weight = c[role]?.weight
      const n = { ...c }
      if (weight) n[role] = { source: 'default', weight }
      else delete n[role]
      return n
    })
  const selectFontWeight = (role, weight) =>
    setFontConfig((c) => {
      const entry = { ...(c[role] || { source: 'default' }) }
      if (weight === FONT_WEIGHT_DEFAULTS[role]) delete entry.weight
      else entry.weight = weight
      if (entry.source === 'default' && !entry.weight) {
        const n = { ...c }
        delete n[role]
        return n
      }
      return { ...c, [role]: entry }
    })

  const uploadFont = async (role, file, family) => {
    setFontBusy(b => ({ ...b, [role]: true }))
    setMsg('')
    try {
      const res = await api.adminUploadFont(role, file, family)
      setFontConfig(res.font_config || {})
      setFontMeta({
        font_display_url: res.font_display_url, font_display_format: res.font_display_format,
        font_body_url: res.font_body_url, font_body_format: res.font_body_format,
        font_mono_url: res.font_mono_url, font_mono_format: res.font_mono_format,
      })
      flash(`${FONT_ROLE_LABEL[role] || role} font updated`)
    } catch (err) {
      flashError(err.message)
    } finally {
      setFontBusy(b => ({ ...b, [role]: false }))
    }
  }

  const removeFont = async (role) => {
    setFontBusy(b => ({ ...b, [role]: true }))
    setMsg('')
    try {
      const res = await api.adminDeleteFont(role)
      setFontConfig(res.font_config || {})
      setFontMeta(m => ({ ...m, [`font_${role}_url`]: null, [`font_${role}_format`]: null }))
      flash(`${FONT_ROLE_LABEL[role] || role} font removed`)
    } catch (err) {
      flashError(err.message)
    } finally {
      setFontBusy(b => ({ ...b, [role]: false }))
    }
  }

  const save = async (e) => {
    e.preventDefault()
    setSaving(true)
    setMsg('')
    try {
      const payload = { ...form, theme_config: theme, font_config: fontConfig }
      // An empty box means "no club preference", which the server stores as
      // null and reads as the platform default. A typed 0 is a different
      // answer — no qualification — so it must survive as a real 0.
      for (const k of ['stats_min_rate_innings', 'stats_min_rate_spells']) {
        const raw = payload[k]
        payload[k] = raw === '' || raw == null ? null : Math.max(0, parseInt(raw, 10) || 0)
      }
      if (/^\d{4}$/.test(pinInput)) payload.access_pin = pinInput
      await api.adminPatchSettings(payload)
      if (payload.player_name_format) setAdminNameFormat(payload.player_name_format)
      setPinInput('')
      flash('Settings saved')
      api.adminGetSettings().then(setSettings).catch(() => {})
    } catch (err) {
      flashError(err.message)
    } finally {
      setSaving(false)
    }
  }

  const canEnablePasswordProtect = settings && ['trial', 'active'].includes(settings.subscription_status)

  if (!settings) return (
    <AdminLayout>
      <div className="font-mono text-[11px] text-pb-faint">Loading…</div>
    </AdminLayout>
  )

  return (
    <AdminLayout>
      <div className="max-w-2xl">
        <h1 className="font-display font-bold text-2xl text-pb-text mb-6">Club Settings</h1>

        <PrimaryAdminCard />

        <form onSubmit={save} className="space-y-6">
          {/* --- Identity --- */}
          <div className="space-y-5">
            <div>
              <label className={LABEL}>Club name</label>
              <input type="text" value={form.name}
                onChange={e => setForm(f => ({ ...f, name: e.target.value }))}
                className={INPUT_CLS} />
              {publicUrl && (
                <div className="flex items-center gap-2 mt-1.5">
                  <a
                    href={publicUrl}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="font-mono text-[11px] hover:underline transition-colors truncate"
                    style={{ color: 'var(--pb-accent)' }}
                  >
                    {publicUrl}
                  </a>
                  <button
                    type="button"
                    onClick={copyPublicUrl}
                    title="Copy link"
                    aria-label="Copy public club link"
                    className="text-pb-faint hover:text-pb-text transition-colors shrink-0"
                  >
                    <svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24" strokeWidth={2}>
                      <rect x="9" y="9" width="11" height="11" rx="2" />
                      <path strokeLinecap="round" strokeLinejoin="round" d="M5 15V5a2 2 0 012-2h10" />
                    </svg>
                  </button>
                </div>
              )}
            </div>
            <div>
              <label className={LABEL}>Contact email</label>
              <input type="email" value={form.contact_email}
                onChange={e => setForm(f => ({ ...f, contact_email: e.target.value }))}
                className={INPUT_CLS} />
            </div>
          </div>

          {/* --- Logo --- */}
          <div>
            <label className={LABEL}>Club logo</label>
            <div className="flex items-center gap-4">
              <div className="w-16 h-16 rounded border pb-hairline bg-pb-surface2 flex items-center justify-center overflow-hidden shrink-0">
                {logoUrl
                  ? <img src={logoUrl} alt="Club logo" className="w-full h-full object-contain" />
                  : <span className="font-mono text-[9px] text-pb-faintest">No logo</span>}
              </div>
              <div className="flex flex-col gap-2 min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <button type="button" onClick={() => fileRef.current?.click()} disabled={logoBusy}
                    className="px-3 py-1.5 rounded font-mono text-[10px] tracking-wide2 border pb-hairline text-pb-text hover:bg-pb-surface2 transition disabled:opacity-50">
                    {logoBusy ? 'Working…' : (logoUrl ? 'Replace logo' : 'Upload logo')}
                  </button>
                  {logoUrl && (
                    <button type="button" onClick={() => setLogoEditorSource(logoUrl)} disabled={logoBusy}
                      className="px-3 py-1.5 rounded font-mono text-[10px] tracking-wide2 border pb-hairline text-pb-text hover:bg-pb-surface2 transition disabled:opacity-50">
                      Edit (crop / remove background)
                    </button>
                  )}
                  {logoUrl && (
                    <button type="button" onClick={handleLogoRemove} disabled={logoBusy}
                      className="px-3 py-1.5 rounded font-mono text-[10px] tracking-wide2 text-pb-faint hover:text-pb-red transition disabled:opacity-50">
                      Remove
                    </button>
                  )}
                </div>
                <p className="font-mono text-[10px] text-pb-faintest">
                  PNG, JPG, WEBP or GIF · max 15 MB. Use Edit to crop or remove the background on the existing logo. With a custom logo set, it appears top-left and the BetterCricket logo moves to the top-right.
                </p>
                <label className="flex items-start gap-2.5 mt-3 cursor-pointer">
                  <input type="checkbox" checked={!!form.public_header_logo}
                    onChange={e => setForm(f => ({ ...f, public_header_logo: e.target.checked }))}
                    className="mt-0.5 w-4 h-4 accent-pb-accent shrink-0" />
                  <span>
                    <span className="text-sm text-pb-text">Show the logo on your club dashboard</span>
                    <span className="block font-mono text-[10px] text-pb-faintest mt-0.5">
                      Puts the crest beside your club name at the top of the public dashboard, as well as in the menu bar.
                    </span>
                  </span>
                </label>
              </div>
            </div>
            <input ref={fileRef} type="file" accept="image/png,image/jpeg,image/webp,image/gif"
              className="hidden" onChange={handleLogoSelect} />
            <ImageEditorModal
              open={!!logoEditorSource}
              source={logoEditorSource}
              title="Edit Club Logo"
              aspect={null}
              outputType="image/png"
              outputName="club-logo.png"
              onCancel={() => setLogoEditorSource(null)}
              onApply={handleLogoUpload}
            />
          </div>

          {/* --- Theme + branding --- */}
          <div className="pt-5 pb-hairline-t">
            <div className="flex items-center justify-between mb-4">
              <h2 className="font-display font-bold text-sm text-pb-text uppercase tracking-wide2">Branding & theme</h2>
              <button type="button" onClick={resetAll}
                className="font-mono text-[9px] tracking-wide2 text-pb-faint hover:text-pb-red transition uppercase">
                Reset all branding
              </button>
            </div>

            <div className="mb-5">
              <label className={LABEL}>Default theme</label>
              <select value={form.theme_mode}
                onChange={e => setForm(f => ({ ...f, theme_mode: e.target.value }))}
                className="bg-pb-surface2 border pb-hairline rounded px-3 py-2 text-pb-text text-sm focus:outline-none focus:border-pb-accent">
                <option value="auto">Auto (visitor's system preference)</option>
                <option value="dark">Dark</option>
                <option value="light">Light</option>
              </select>
              <p className="font-mono text-[10px] text-pb-faintest mt-1">
                Visitors can still flip the theme themselves with the navbar toggle.
              </p>
            </div>

            <div className="grid sm:grid-cols-2 gap-x-4 gap-y-4">
              {COLOR_FIELDS.map(f => (
                <ColorField key={f.key} label={f.label} hint={f.hint}
                  value={theme[f.key]} fallback={BRAND[f.key]}
                  onChange={v => setColor(f.key, v)}
                  onReset={() => setColor(f.key, BRAND[f.key])} />
              ))}
            </div>

            {/* Gradient preview — shows how the two accents pair up */}
            <div className="mt-4 rounded-md border pb-hairline overflow-hidden">
              <div className="h-9" style={{ background: gradientCss(theme.accent, theme.accent2) }} />
              <p className="font-mono text-[10px] text-pb-faintest px-2.5 py-1.5">
                Accent → secondary gradient, used on banners, share cards and the dashboard header.
              </p>
            </div>

            {/* Honour category colours */}
            <div className="mt-6">
              <label className="font-mono text-[10px] tracking-wide3 text-pb-faint uppercase block mb-1">Honour categories</label>
              <p className="font-mono text-[10px] text-pb-faintest mb-3">Colour-codes achievement badges and the pills under a player's name.</p>
              <div className="grid sm:grid-cols-2 gap-x-4 gap-y-4">
                {HONOUR_FIELDS.map(f => (
                  <ColorField key={f.key} label={f.label} hint={f.hint}
                    value={theme[f.key]} fallback={BRAND[f.key]}
                    onChange={v => setColor(f.key, v)}
                    onReset={() => setColor(f.key, BRAND[f.key])} />
                ))}
              </div>
            </div>

            {/* Chart series palette */}
            <div className="mt-5">
              <div className="flex items-center justify-between mb-1.5">
                <label className="font-mono text-[10px] tracking-wide3 text-pb-faint uppercase">Chart series palette</label>
                <button type="button" onClick={() => setColor('chart_series', [...BRAND.chart_series])}
                  className="font-mono text-[9px] tracking-wide2 text-pb-faint hover:text-pb-accent transition">Reset</button>
              </div>
              <p className="font-mono text-[10px] text-pb-faintest mb-2">Used for multi-segment charts such as dismissal breakdowns.</p>
              <div className="flex flex-wrap gap-2">
                {theme.chart_series.map((c, i) => (
                  <input key={i} type="color" value={HEX_RE.test(c) ? c : '#888888'}
                    onChange={e => setSeries(i, e.target.value)}
                    className="w-9 h-9 rounded border pb-hairline bg-pb-surface2 cursor-pointer" />
                ))}
              </div>
            </div>

            {/* Light theme surfaces — bg / cards / text picked individually */}
            <div className="mt-5">
              <div className="flex items-center justify-between mb-2">
                <label className="font-mono text-[10px] tracking-wide3 text-pb-faint uppercase">light theme — background &amp; text</label>
                <button type="button"
                  onClick={() => setTheme(t => ({ ...t, light: { ...BRAND.light } }))}
                  className="font-mono text-[9px] tracking-wide2 text-pb-faint hover:text-pb-accent transition">Reset</button>
              </div>
              <div className="grid grid-cols-3 gap-3">
                {PALETTE_FIELDS.map(f => (
                  <div key={f.key} className="flex flex-col gap-1">
                    <input type="color"
                      value={HEX_RE.test(theme.light[f.key]) ? theme.light[f.key] : BRAND.light[f.key]}
                      onChange={e => setPalette('light', f.key, e.target.value)}
                      className="w-full h-9 rounded border pb-hairline bg-pb-surface2 cursor-pointer" />
                    <span className="font-mono text-[9px] text-pb-faintest leading-tight">{f.label}</span>
                  </div>
                ))}
              </div>
            </div>

            {/* Dark theme — pick one base colour; cards/panels/borders derive from it */}
            <div className="mt-5">
              <div className="flex items-center justify-between mb-2">
                <label className="font-mono text-[10px] tracking-wide3 text-pb-faint uppercase">dark theme — background</label>
                <button type="button"
                  onClick={() => setTheme(t => ({ ...t, dark: { ...BRAND.dark } }))}
                  className="font-mono text-[9px] tracking-wide2 text-pb-faint hover:text-pb-accent transition">Reset</button>
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div className="flex flex-col gap-1">
                  <input type="color"
                    value={HEX_RE.test(theme.dark.bg) ? theme.dark.bg : BRAND.dark.bg}
                    onChange={e => setTheme(t => ({ ...t, dark: deriveDarkPalette(e.target.value, t.dark) }))}
                    className="w-full h-9 rounded border pb-hairline bg-pb-surface2 cursor-pointer" />
                  <span className="font-mono text-[9px] text-pb-faintest leading-tight">Base background</span>
                </div>
                <div className="flex flex-col gap-1">
                  <input type="color"
                    value={HEX_RE.test(theme.dark.text) ? theme.dark.text : BRAND.dark.text}
                    onChange={e => setPalette('dark', 'text', e.target.value)}
                    className="w-full h-9 rounded border pb-hairline bg-pb-surface2 cursor-pointer" />
                  <span className="font-mono text-[9px] text-pb-faintest leading-tight">Text</span>
                </div>
              </div>
              {/* Derived ramp: base → cards → borders, so the operator sees the cohesion */}
              <div className="flex items-center gap-1.5 mt-2">
                {['bg', 'surface', 'surface2', 'hairline', 'hairline2'].map(k => (
                  <span key={k} title={k} className="h-5 flex-1 rounded border pb-hairline"
                    style={{ background: theme.dark[k] }} />
                ))}
              </div>
              <p className="font-mono text-[10px] text-pb-faintest mt-1.5">
                Cards, panels and borders are derived from the base so a custom dark colour (navy, maroon…) stays cohesive.
              </p>
            </div>
          </div>

          {/* --- Typography --- */}
          <div className="pt-5 pb-hairline-t">
            <h2 className="font-display font-bold text-sm text-pb-text uppercase tracking-wide2 mb-1">Typography</h2>
            <p className="font-mono text-[10px] text-pb-faintest mb-4">
              Pick a built-in font or upload your own (e.g. to match your club's own website) — separately for headings and body text.
            </p>
            <div className="space-y-6">
              <FontRoleField role="display" label="Headings" hint="Page titles, navigation, section headers. Font files: woff2, woff, ttf or otf, max 6 MB."
                presets={DISPLAY_FONT_PRESETS} config={fontConfig.display} busy={fontBusy.display}
                sampleText="The Applecross Cricket Club"
                onSelectPreset={p => selectFontPreset('display', p)}
                onSelectDefault={() => selectFontDefault('display')}
                onUpload={(file, family) => uploadFont('display', file, family)}
                onSelectWeight={w => selectFontWeight('display', w)}
                onRemove={() => removeFont('display')} />
              <FontRoleField role="body" label="Body text" hint="Ordinary paragraph and table text across the site. Font files: woff2, woff, ttf or otf, max 6 MB."
                presets={BODY_FONT_PRESETS} config={fontConfig.body} busy={fontBusy.body}
                sampleText="Season averages, records and match reports."
                onSelectPreset={p => selectFontPreset('body', p)}
                onSelectDefault={() => selectFontDefault('body')}
                onUpload={(file, family) => uploadFont('body', file, family)}
                onSelectWeight={w => selectFontWeight('body', w)}
                onRemove={() => removeFont('body')} />
              <FontRoleField role="mono" label="Numbers & stats" hint="Scores, averages and tabular figures across the site. Font files: woff2, woff, ttf or otf, max 6 MB."
                presets={MONO_FONT_PRESETS} config={fontConfig.mono} busy={fontBusy.mono}
                sampleText="1,234 runs · 56 wickets · 89.4 avg"
                onSelectPreset={p => selectFontPreset('mono', p)}
                onSelectDefault={() => selectFontDefault('mono')}
                onUpload={(file, family) => uploadFont('mono', file, family)}
                onSelectWeight={w => selectFontWeight('mono', w)}
                onRemove={() => removeFont('mono')} />
            </div>
          </div>

          {/* --- Player name format --- */}
          <div className="pt-5 pb-hairline-t">
            <label className={LABEL}>Player name format</label>
            <select value={form.player_name_format}
              onChange={e => setForm(f => ({ ...f, player_name_format: e.target.value }))}
              className="bg-pb-surface2 border pb-hairline rounded px-3 py-2 text-pb-text text-sm focus:outline-none focus:border-pb-accent">
              <option value="last_first">Last Name, First Name (e.g. Smith, John)</option>
              <option value="first_last">First Name Last Name (e.g. John Smith)</option>
              <option value="first_initial_last">First Initial Last Name (e.g. J. Smith)</option>
              <option value="last_first_initial">Last Name, First Initial (e.g. Smith, J.)</option>
            </select>
            <p className="font-mono text-[10px] text-pb-faintest mt-1">Applies to all player names across the site</p>
          </div>

          {/* --- BetterSelect settings moved to their own screen ---
               The dormant-player window, default side size and age display now
               live with the association rules they belong to, under
               BetterSelect → Setup, which is gated on MANAGE_SELECTIONS —
               the person picking sides, rather than whoever edits the club's
               colours. Nothing else on this page changed. */}
          <div className="pt-5 pb-hairline-t">
            <label className={LABEL}>BetterSelect</label>
            <p className="font-mono text-[10px] text-pb-faintest mb-3">
              The dormant-player window, default side size and whether ages show on the selection
              board have moved in with your association's selection rules.
            </p>
            <Link to="/admin/betterselect/rules"
              className="inline-flex items-center gap-1.5 text-sm text-pb-accent hover:underline">
              Selection rules &amp; settings →
            </Link>
          </div>

          {/* --- Public profile: visible player attributes --- */}
          <div className="pt-5 pb-hairline-t">
            <label className={LABEL}>Public profile — visible attributes</label>
            <p className="font-mono text-[10px] text-pb-faintest mb-3">
              Choose which descriptive player attributes appear on the public player profile. Overseas status is always shown.
            </p>
            <div className="space-y-2.5">
              {[
                ['public_show_role', 'Player role', 'e.g. All Rounder, Wicketkeeper-Batter'],
                ['public_show_batting', 'Batting hand', 'Right / left handed'],
                ['public_show_bowling', 'Bowling style', 'e.g. Right-arm fast, Off spin'],
                ['public_show_opening', 'Opening batter', 'Shows an OPENER badge under the name'],
                ['public_show_gender', 'Gender', 'Male / female'],
              ].map(([key, label, hint]) => (
                <label key={key} className="flex items-start gap-2.5 cursor-pointer">
                  <input type="checkbox" checked={!!form[key]}
                    onChange={e => setForm(f => ({ ...f, [key]: e.target.checked }))}
                    className="accent-pb-accent mt-0.5 shrink-0" />
                  <span className="leading-tight">
                    <span className="text-pb-text text-sm">{label}</span>
                    <span className="font-mono text-[10px] text-pb-faintest block">{hint}</span>
                  </span>
                </label>
              ))}
            </div>
          </div>

          {/* --- Fill-in players on the scorecard --- */}
          <div className="pt-5 pb-hairline-t">
            <label className={LABEL}>Fill-in players</label>
            <p className="font-mono text-[10px] text-pb-faintest mb-3">
              A borrowed player's runs and wickets always show on a game's batting/bowling
              card. This decides whether they also show by name in the partnerships and
              fielding cards on that same scorecard, or are left out of those two. Never
              affects club records — a fill-in never counts toward an all-time record either way.
            </p>
            <label className="flex items-start gap-2.5 cursor-pointer">
              <input type="checkbox" checked={!!form.include_fill_ins_in_stats}
                onChange={e => setForm(f => ({ ...f, include_fill_ins_in_stats: e.target.checked }))}
                className="accent-pb-accent mt-0.5 shrink-0" />
              <span className="leading-tight">
                <span className="text-pb-text text-sm">Show fill-ins in partnerships &amp; fielding</span>
                <span className="font-mono text-[10px] text-pb-faintest block">Off shows those two cards with registered players only</span>
              </span>
            </label>
          </div>

          {/* --- Substitute fielders --- */}
          <div className="pt-5 pb-hairline-t">
            <label className={LABEL}>Substitute fielders</label>
            <p className="font-mono text-[10px] text-pb-faintest mb-3">
              Cricket Australia's scorecard can't tell a substitute fielder from a player in the side, so a sub's
              game counts until you mark it. Mark the game from the match page or from Adjustments, with the
              reason Substitute fielder. Any catch, run out or stumping they took always stays theirs. This
              decides whether the game counts as one of their games. Play Cricket does not count them.
            </p>
            <label className="flex items-start gap-2.5 cursor-pointer">
              <input type="checkbox" checked={!!form.count_sub_fielder_games}
                onChange={e => setForm(f => ({ ...f, count_sub_fielder_games: e.target.checked }))}
                className="accent-pb-accent mt-0.5 shrink-0" data-testid="count-sub-fielder-games" />
              <span className="leading-tight">
                <span className="text-pb-text text-sm">Count games as a substitute fielder</span>
                <span className="font-mono text-[10px] text-pb-faintest block">Off takes the game off their games played, as Play Cricket does. The catch stays either way</span>
              </span>
            </label>
          </div>

          {/* --- Which match types count as senior --- */}
          <SeniorMatchTypes
            value={form.senior_excluded_formats || []}
            available={settings.available_match_formats || []}
            countsJuniors={(form.stats_grade_categories || []).includes('junior')}
            onChange={v => setForm(f => ({ ...f, senior_excluded_formats: v }))} />

          {/* --- Which grades count towards stats --- */}
          {(settings.available_grade_categories || []).length > 1 && (
            <div className="pt-5 pb-hairline-t">
              <label className={LABEL}>Stats by grade</label>
              <p className="font-mono text-[10px] text-pb-faintest mb-3">
                Which of your grades count towards career totals, leaderboards and club
                records. Junior grades are left out by default, so an Under-14 season
                doesn't sit inside a senior batting average — a player who made 200
                against other 14-year-olds and 50 in first grade reads as a first-grade
                batsman.
              </p>
              <p className="font-mono text-[10px] text-pb-faintest mb-3">
                This is what a visitor sees first, not a wall. Every stats page has an
                Include row for switching a category back on, and nothing is deleted or
                hidden — the figures come straight back. Picking a specific grade from a
                Grade dropdown always shows that grade, whatever is ticked here.
              </p>
              <div className="space-y-2">
                {(settings.available_grade_categories || []).map(key => (
                  <label key={key} className="flex items-start gap-2.5 cursor-pointer">
                    <input
                      type="checkbox"
                      disabled={key === 'senior'}
                      checked={(form.stats_grade_categories || []).includes(key)}
                      onChange={e => setForm(f => {
                        const cur = f.stats_grade_categories || []
                        return {
                          ...f,
                          stats_grade_categories: e.target.checked
                            ? [...cur, key]
                            : cur.filter(c => c !== key),
                        }
                      })}
                      className="accent-pb-accent mt-0.5 shrink-0 disabled:opacity-50" />
                    <span className="leading-tight">
                      <span className="text-pb-text text-sm">{CATEGORY_LABELS[key] || key} grades count by default</span>
                      {key === 'senior' && (
                        <span className="font-mono text-[10px] text-pb-faintest block">
                          Always counted — it's the baseline the others are added to
                        </span>
                      )}
                    </span>
                  </label>
                ))}
              </div>
              <p className="font-mono text-[10px] text-pb-faintest mt-2">
                A grade's category is set on the Grades screen, under Manage Grades. A grade
                nobody has classified is worked out from its name, so Under 14s, Colts and
                Year 7 are picked up without anyone labelling them. Untick everything here
                to go back to the standard default.
              </p>

              <label className="flex items-start gap-2.5 cursor-pointer mt-4 pt-4 pb-hairline-t">
                <input
                  type="checkbox"
                  checked={!!form.stats_auto_show_played_grades}
                  onChange={e => setForm(f => ({ ...f, stats_auto_show_played_grades: e.target.checked }))}
                  className="accent-pb-accent mt-0.5 shrink-0" />
                <span className="leading-tight">
                  <span className="text-pb-text text-sm">Show a player the grades they actually played</span>
                  <span className="font-mono text-[10px] text-pb-faintest block mt-1">
                    A 13-year-old who has only ever played junior cricket would otherwise
                    open their own profile on a page of zeroes. With this on, a profile
                    that would have nothing to show counts the grades that player did play
                    and says so at the top. It only changes what loads first — anyone can
                    still switch a category on or off themselves, and it never affects the
                    Leaderboard or Records.
                  </span>
                </span>
              </label>

              <div className="mt-4 pt-4 pb-hairline-t">
                <label className={LABEL}>Before a strike rate or economy is published</label>
                <p className="font-mono text-[10px] text-pb-faintest mb-3">
                  A strike rate needs runs and balls faced from the same innings, and
                  plenty of cricket is still scored in a book that never recorded balls.
                  Rates are worked out from the innings that did, and say so. Set how many
                  of those a player needs before they are ranked on a leaderboard. Leave
                  blank to rank everyone; anyone reading a board can raise it for their own
                  look without changing this.
                </p>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label className="font-mono text-[10px] text-pb-faint block mb-1">
                      Innings with balls faced
                    </label>
                    <input
                      type="number"
                      min="0"
                      max="200"
                      placeholder="No minimum"
                      value={form.stats_min_rate_innings ?? ''}
                      onChange={e => setForm(f => ({ ...f, stats_min_rate_innings: e.target.value }))}
                      className={INPUT_CLS} />
                  </div>
                  <div>
                    <label className="font-mono text-[10px] text-pb-faint block mb-1">
                      Spells with overs recorded
                    </label>
                    <input
                      type="number"
                      min="0"
                      max="200"
                      placeholder="No minimum"
                      value={form.stats_min_rate_spells ?? ''}
                      onChange={e => setForm(f => ({ ...f, stats_min_rate_spells: e.target.value }))}
                      className={INPUT_CLS} />
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* --- Show Competition filters --- */}
          <div className="pt-5 pb-hairline-t">
            <label className={LABEL}>Show Competition Filters</label>
            <p className="font-mono text-[10px] text-pb-faintest mb-3">
              Show competition breakdowns on your public pages: the Competition filter
              row on the Leaderboard, Records, Players, Games and dashboard, and the
              Competitions tab on each player's profile. Off by default. While it is on,
              the "All" pill means the sum of every competition it lists, rather than your
              Cricket Australia lifetime totals.
            </p>
            <label className="flex items-start gap-2.5 cursor-pointer">
              <input type="checkbox" checked={!!form.show_competition_filters}
                onChange={e => setForm(f => ({ ...f, show_competition_filters: e.target.checked }))}
                className="accent-pb-accent mt-0.5 shrink-0" />
              <span className="leading-tight">
                <span className="text-pb-text text-sm">Show the Competition filter on public pages</span>
                <span className="font-mono text-[10px] text-pb-faintest block">Only appears when your club plays in more than one competition</span>
              </span>
            </label>
          </div>

          {/* --- Hide juniors from public stats --- */}
          <HideJuniorsSection
            checked={!!form.hide_juniors}
            onChange={v => setForm(f => ({ ...f, hide_juniors: v }))}
          />

          {/* --- Password protection --- */}
          <div className="pt-5 pb-hairline-t">
            <label className={LABEL}>Password protection</label>
            <p className="font-mono text-[10px] text-pb-faintest mb-3">
              Make your public page private behind a 4-digit PIN — share it internally
              (committee, teammates) without it being publicly visible. This doesn't
              affect your own admin login.
            </p>
            <label className={`flex items-start gap-2.5 ${canEnablePasswordProtect || form.password_protected ? 'cursor-pointer' : 'cursor-not-allowed opacity-50'}`}>
              <input type="checkbox" checked={!!form.password_protected}
                disabled={!canEnablePasswordProtect && !form.password_protected}
                onChange={e => setForm(f => ({ ...f, password_protected: e.target.checked }))}
                className="accent-pb-accent mt-0.5 shrink-0" />
              <span className="leading-tight">
                <span className="text-pb-text text-sm">Password protect this page</span>
                <span className="font-mono text-[10px] text-pb-faintest block">
                  {settings?.password_protect_reason === 'trial_ended'
                    ? "Currently locked by BetterCricket (trial ended) — get in touch to unlock."
                    : 'Visitors must enter the PIN below to view your public page'}
                </span>
              </span>
            </label>
            {!canEnablePasswordProtect && !form.password_protected && (
              <p className="font-mono text-[10px] text-pb-faintest mt-2">
                Only available while your club is on a trial or an active subscription.
              </p>
            )}
            <div className="mt-3 max-w-[220px]">
              <label className={LABEL}>{settings?.has_pin ? 'Change PIN' : 'Set a 4-digit PIN'}</label>
              <input
                type="text"
                inputMode="numeric"
                maxLength={4}
                value={pinInput}
                onChange={e => setPinInput(e.target.value.replace(/\D/g, '').slice(0, 4))}
                placeholder={settings?.has_pin ? '••••' : '0000'}
                className={INPUT_CLS + ' font-mono tracking-[0.3em] text-center'}
              />
              {settings?.has_pin && !pinInput && (
                <p className="font-mono text-[10px] text-pb-faintest mt-1">Leave blank to keep the current PIN</p>
              )}
            </div>
          </div>

          <div className="pt-2 flex items-center gap-4">
            <button type="submit" disabled={saving}
              className="px-5 py-2 rounded font-mono text-[10px] tracking-wide2 font-semibold transition disabled:opacity-50 text-pb-bg"
              style={{ background: 'var(--pb-accent)' }}>
              {saving ? 'Saving…' : 'SAVE SETTINGS'}
            </button>
            {msg && (
              <span
                className="font-mono text-[11px]"
                style={{ color: msgKind === 'error' ? 'var(--pb-negative)' : 'var(--pb-accent)' }}
              >
                {msg}
              </span>
            )}
          </div>
        </form>

        <div className="mt-8 pt-6 pb-hairline-t">
          <div className="font-mono text-[10px] text-pb-faint space-y-1">
            <div>Club slug: <span className="text-pb-dim">{settings.slug}</span></div>
            <div>Club ID: <span className="text-pb-faintest">{settings.id}</span></div>
          </div>
        </div>
      </div>
    </AdminLayout>
  )
}
