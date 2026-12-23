import { Link, useLocation, useNavigate } from 'react-router-dom'
import { useState, useEffect, useCallback, useMemo } from 'react'
import { useAuth } from '../../contexts/AuthContext'
import { CAP } from '../../lib/capabilities'
import { dashboardTiles } from '../../lib/modules'
import { moduleBrand } from '../../lib/moduleBrand'
import { associationModuleLink } from './AssociationLayout'
import { IS_AFL } from '../../lib/sport'
import BookmarkButton from './BookmarkButton'
import { api } from '../../lib/api'
import { SITE_VERSION } from '../../version'
import NotificationBell from '../NotificationBell'
import NotificationModal from '../NotificationModal'
import ClubSwitcher from './ClubSwitcher'
import LinkedClubSwitcher from './LinkedClubSwitcher'
import TrialBanner from './TrialBanner'
import SupportChat from './SupportChat'
import BrandLogo from '../BrandLogo'
import { SUPER_OVERVIEW, SUPER_SECTIONS, SALES_MANAGEMENT_ITEMS, visibleSectionItems, sectionBadgeCount } from '../../lib/superNav'

// `cap: null` means everyone gets it (dashboard, read-only listing pages).
// `cap: <CAP>` hides the link from users without that capability.
// `fullAdmin: true` hides it from a person locked to one module (club-wide screens that
// belong to no module, like Plan & Billing); the server refuses them either way.
// BetterSelect / BetterSocials / BetterFees are NOT here — each is its own
// module surface (own layout + nav), reached from the dashboard module tiles.
// Items within each headed section are kept in ALPHABETICAL order (by label)
// — keep it that way when adding links. Dashboard and the Setup Wizard sit in
// the unheaded top section as the two standing entry points.
// The BetterStats data tools (Cricket Data / Content / Tools) and the club
// back-office tools (Club Admin) now live in their own module surfaces
// (BetterStatsLayout / BetterClubManagerLayout), reached from their dashboard
// cards — so the main admin sidebar is just the app chrome: the two standing
// entry points, then Account. Everything a super admin needs sits in Better HQ.
const NAV_SECTIONS = [
  {
    items: [
      { to: '/admin', label: 'Dashboard', exact: true, cap: null },
      { to: '/admin/setup', label: 'Setup Wizard', cap: null, fullAdmin: true, badge: 'setupLeft' },
    ],
  },
  {
    heading: 'Account',
    items: [
      { to: '/admin/activity', label: 'Activity Log', cap: CAP.MANAGE_USERS },
      // No capability: every admin may choose what reaches their own inbox.
      // The club-wide half of that screen is gated inside it, and on the server.
      { to: '/admin/notifications', label: 'Notifications', cap: null },
      { to: '/admin/account', label: 'Plan & Billing', cap: null, fullAdmin: true },
      { to: '/admin/settings', label: 'Settings', cap: CAP.MANAGE_SETTINGS },
      { to: '/admin/users', label: 'Users', cap: CAP.MANAGE_USERS },
    ],
  },
]

// Better HQ nav (Platform Overview + grouped sections) lives in
// ../../lib/superNav so the sidebar and the section hub pages share one source
// of truth.

export default function AdminLayout({ children }) {
  const { user, logout, switchClub, hasCapability, hasModule, coreLive, justLoggedIn, clearJustLoggedIn } = useAuth()

  // index.css sets `scroll-behavior: smooth` on <html> for the marketing
  // site's own in-page anchor links (href="#section") — but that property
  // applies to EVERY scroll performed on the document, including ones the
  // browser triggers on its own (reported live: clicking a module-interest
  // pill in the Sales Workspace visibly scrolled the whole page over ~250ms,
  // even with no scrollIntoView/scrollTo/focus call anywhere in the trigger
  // path — traced to this one global rule, confirmed by disabling it
  // directly). The admin app never has anchor-link navigation, so it has no
  // use for the smooth variant and every admin screen is better off with the
  // instant default. Scoped to exactly the admin session's lifetime (set on
  // mount, restored on unmount) so the marketing site keeps its smooth
  // anchor scrolling untouched.
  useEffect(() => {
    const prev = document.documentElement.style.scrollBehavior
    document.documentElement.style.scrollBehavior = 'auto'
    return () => { document.documentElement.style.scrollBehavior = prev }
  }, [])

  // Super-admin module-request queue badge — refreshed on mount.
  useEffect(() => {
    if (user?.role !== 'super_admin') return
    let alive = true
    api.superCountModuleRequests()
      .then(d => { if (alive) setModuleReqCount(d?.outstanding || 0) })
      .catch(() => {})
    api.superCountCommsRequests()
      .then(d => { if (alive) setCommsReqCount(d?.total || 0) })
      .catch(() => {})
    api.superListUnpauseRequests('pending')
      .then(d => { if (alive) setUnpauseReqCount(Array.isArray(d) ? d.length : 0) })
      .catch(() => {})
    // Meta token health — lights the Reporting badge when the ads_read or CAPI
    // token is expired/expiring, so a silent lapse is caught in the sidebar
    // without opening the Meta Ads page (the Aug 2026 outage went unseen for
    // ten days). Best-effort; a hiccup just leaves the badge dark.
    api.metaAdsTokenHealth()
      .then(d => { if (alive) setMetaTokenAlert(d?.attention ? 1 : 0) })
      .catch(() => {})
    api.superGetGeneralSettings()
      .then(s => { if (alive) setSelfServeEnabled(!!s?.self_serve_registration_enabled) })
      .catch(() => {})
    return () => { alive = false }
  }, [user?.role])
  const location = useLocation()
  const navigate = useNavigate()
  const [mobileOpen, setMobileOpen] = useState(false)
  // Outstanding module requests (super-admin queue badge).
  const [moduleReqCount, setModuleReqCount] = useState(0)
  // Pending BetterComms tier requests + breaker-suspended clubs (badge).
  const [commsReqCount, setCommsReqCount] = useState(0)
  // Pending unpause requests from password-protected trial-ended clubs (badge).
  const [unpauseReqCount, setUnpauseReqCount] = useState(0)
  // 1 when a Meta token (ads_read or CAPI) is expired/expiring within the warn
  // window — lights the Reporting section badge. See routers/meta_ads.py.
  const [metaTokenAlert, setMetaTokenAlert] = useState(0)
  // Self-serve trial registration platform flag — off by default; hides the
  // internal-only menu item until a super admin turns it on (General Settings).
  const [selfServeEnabled, setSelfServeEnabled] = useState(false)
  const [bellOpen, setBellOpen] = useState(false)
  const [bellSummary, setBellSummary] = useState(null)
  const [bellError, setBellError] = useState(null)
  const [bellRefresh, setBellRefresh] = useState(0)
  // Setup Wizard (/admin/setup) — availability is only known once the first
  // state fetch succeeds (the endpoint 404s outright when the platform flag
  // is off, same "doesn't exist" convention as the self-serve flag).
  const [wizardAvailable, setWizardAvailable] = useState(false)
  // Member self-service portal + Stripe Connect fee payments (migration 178)
  // — off by default; per direct instruction invisible to every club admin
  // until a super admin switches platform_settings.member_portal_enabled on
  // (globally, or for this one club via its override). No capability gate
  // alone can hide this, since MANAGE_FEES-holding admins would otherwise
  // see it immediately — see routers/member_portal_admin.py.
  const [memberPortalVisible, setMemberPortalVisible] = useState(false)
  // Setup steps still to do (total - done from /state, skipped included) —
  // the little count badge on the sidebar's Setup Wizard item. Replaced the
  // old every-5th-dashboard-visit toast: a steady, quiet signal beats a
  // pop-over now that the dashboard carries its own setup card.
  const [setupLeft, setSetupLeft] = useState(0)

  // Filter nav: drop links the user lacks the cap for. Empty sections are
  // dropped too so a heading never renders with nothing under it. (Club admins
  // hold every capability, so in practice they see the full set.)
  // A person a Primary Admin locked to one module has the club_member role.
  const isFullAdmin = user?.role === 'club_admin' || user?.role === 'super_admin'
  const visibleSections = NAV_SECTIONS.map(s => ({
    ...s,
    items: s.items.filter(i =>
      (i.cap == null || hasCapability(i.cap)) &&
      (!i.fullAdmin || isFullAdmin) &&
      (i.flag !== 'memberPortal' || memberPortalVisible)),
  })).filter(s => s.items.length > 0)

  // Better HQ sidebar entries — each section resolves to whichever of its items
  // are visible (the self-serve trial page is hidden until its platform flag is
  // on). An empty section is dropped; a single-item section renders as a direct
  // link to that item; a multi-item section renders as a hub button. Badge
  // counts are summed onto the section button.
  const visibleSuperSections = SUPER_SECTIONS.map(section => {
    const items = visibleSectionItems(section, { selfServeEnabled, canViewRevenues: user?.can_view_revenues })
    return {
      ...section,
      items,
      hubTo: `/admin/super/hub/${section.key}`,
      badge: sectionBadgeCount(section, { moduleReqCount, commsReqCount, unpauseReqCount, metaTokenAlert }),
    }
  }).filter(s => s.items.length > 0)

  // Give a bookmarked page a sensible name. Known nav routes carry their own
  // label; anything else (a deep/dynamic page) falls back to a tidied-up last
  // path segment so the bookmark still reads cleanly.
  const labelForPath = useMemo(() => {
    const map = {}
    NAV_SECTIONS.forEach(s => s.items.forEach(i => { map[i.to] = i.label }))
    map[SUPER_OVERVIEW.to] = SUPER_OVERVIEW.label
    SUPER_SECTIONS.forEach(s => {
      map[`/admin/super/hub/${s.key}`] = s.label
      s.items.forEach(i => { map[i.to] = i.label })
    })
    // These no longer render as their own hub tiles (folded under the one
    // "Sales Management" tile), but a bookmark to one directly should still
    // show its own name, not the generic path-segment fallback.
    SALES_MANAGEMENT_ITEMS.forEach(i => { map[i.to] = i.label })
    dashboardTiles().forEach(m => { if (m.to) map[m.to] = m.name })
    return (path) => {
      if (map[path]) return map[path]
      const seg = path.split('/').filter(Boolean).pop() || 'Page'
      return seg.replace(/-/g, ' ').replace(/\b\w/g, c => c.toUpperCase())
    }
  }, [])

  // Open the modal immediately, then fetch the summary in the background.
  // If we wait for the fetch to resolve and it errors, the modal silently
  // never opens — which presents as "clicking the bell does nothing".
  const openBell = useCallback(async () => {
    setBellError(null)
    setBellOpen(true)
    try {
      const s = await api.getNotificationsSummary()
      setBellSummary(s)
    } catch (e) {
      setBellError(e?.message || 'Failed to load notifications')
    }
  }, [])

  const closeBell = useCallback(async () => {
    setBellOpen(false)
    try {
      await api.markNotificationsSeen(SITE_VERSION)
      setBellRefresh(r => r + 1)
    } catch {}
  }, [])

  // Mark all read without closing — clears the unread (sync runs, milestones,
  // what's new), refetches so the panel settles on what's coming up, and
  // refreshes the bell badge. Marking seen is the load-bearing step; the
  // refetch is best-effort so a hiccup there still leaves the badge cleared.
  const clearBell = useCallback(async () => {
    try {
      await api.markNotificationsSeen(SITE_VERSION)
    } catch {
      return
    }
    try {
      const s = await api.getNotificationsSummary()
      setBellSummary(s)
    } catch {}
    setBellRefresh(r => r + 1)
  }, [])

  // Auto-open on login if there's anything unseen (sync runs, milestones,
  // or pending requests).
  //
  // STILL Super Admin only, now that the bell itself is not. Opening a panel
  // over a club admin the moment they log in is a different decision from
  // giving them the bell, and nobody has asked for it — the badge is how they
  // find out there is something there.
  useEffect(() => {
    if (!justLoggedIn || !user) return
    let cancelled = false
    ;(async () => {
      if (user.role === 'super_admin') {
        try {
          const s = await api.getNotificationsSummary()
          if (cancelled) return
          if ((s.unseen_count || 0) > 0) {
            setBellSummary(s)
            setBellOpen(true)
          }
        } catch {}
      }
      clearJustLoggedIn()
    })()
    return () => { cancelled = true }
  }, [justLoggedIn, user, clearJustLoggedIn])

  // Setup Wizard: availability (the SETUP GUIDE button) is checked on
  // every mount, not gated to justLoggedIn — every admin page wraps itself
  // in its own <AdminLayout>, so this component remounts on every in-app
  // navigation, and a check tied to justLoggedIn (a one-shot flag cleared
  // right after the first effect run following a real login) would only
  // ever catch the very first page after login, vanishing on the next click.
  // The auto-open (now a NAVIGATION to /admin/setup, not a modal) still only
  // fires on a genuine fresh login (read from justLoggedIn's value at the
  // moment this runs, not as a dependency) so it doesn't re-fire on every
  // ordinary navigation — should_auto_open's own conservative gating
  // (brand-new club, or the one-shot reopen-after-sync for a club that
  // engaged) is what makes that safe to check this often. The button shows
  // for every role — a super admin acting-as a club can run setup too —
  // but the auto-navigation stays club-admin-only so a super admin is
  // never yanked into a club's onboarding. A failed state fetch (e.g. no
  // acting-as club selected) just hides the header shortcut; the sidebar
  // Setup Wizard item is the unconditional entry point.
  useEffect(() => {
    // A person locked to one module has no setup wizard (it is the Primary Admin's), so
    // they are never sent into it on login either.
    if (!user || (user.access?.mode && user.access.mode !== 'full')) { setWizardAvailable(false); return }
    let cancelled = false
    ;(async () => {
      try {
        const s = await api.getOnboardingWizardState()
        if (cancelled) return
        setWizardAvailable(true)
        setSetupLeft(Math.max(0, (s.total || 0) - (s.done || 0)))
        const willAutoOpen = justLoggedIn && s.should_auto_open && user.role !== 'super_admin'
          && !location.pathname.startsWith('/admin/setup')
        if (willAutoOpen) {
          navigate('/admin/setup')
          return
        }
      } catch {
        // No club context (or any other failure) — just hide the shortcut
        if (!cancelled) { setWizardAvailable(false); setSetupLeft(0) }
      }
    })()
    return () => { cancelled = true }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user])

  useEffect(() => {
    if (!user) { setMemberPortalVisible(false); return }
    let cancelled = false
    api.memberPortalStatus()
      .then(s => { if (!cancelled) setMemberPortalVisible(!!s?.enabled) })
      .catch(() => { if (!cancelled) setMemberPortalVisible(false) })
    return () => { cancelled = true }
  }, [user])

  const handleLogout = async () => {
    await logout()
    navigate('/login')
  }

  const isActive = (to, exact) =>
    exact ? location.pathname === to : location.pathname.startsWith(to)

  return (
    <div className="min-h-screen bg-pb-bg text-pb-text flex flex-col">
      {/* Top bar */}
      <header className="bg-pb-surface border-b pb-hairline-b sticky top-0 z-50">
        <div className="max-w-7xl mx-auto px-4 flex items-center justify-between h-14">
          <div className="flex items-center gap-3">
            <Link to="/" className="flex items-center gap-2 group">
              <BrandLogo className="w-7 h-7 object-contain" />
              <span className="font-display font-bold text-base tracking-wider uppercase text-pb-text group-hover:text-pb-accent transition-colors">
                BetterCricket
              </span>
            </Link>
            <span className="hidden sm:block text-pb-faintest text-sm">/</span>
            <span className="hidden sm:block font-mono text-[11px] tracking-wide2 text-pb-faint">ADMIN</span>
          </div>

          {/* Everything here except the burger is desktop-only (`sm:`+) —
              on mobile these all move into the drawer's own action row below
              instead, so this row is never wider than logo + burger and the
              page never needs horizontal scroll to reach the burger. */}
          <div className="flex items-center gap-3">
            <div className="hidden sm:block">
              <ClubSwitcher />
            </div>
            {/* A Club Admin of linked clubs picks which one they work in. Absent
                (renders nothing) for a club with no link. */}
            {user?.can_switch_linked_clubs && (
              <div className="hidden sm:block">
                <LinkedClubSwitcher />
              </div>
            )}
            {user?.club_slug && (
              <Link
                to={`/${user.club_slug}`}
                className="hidden sm:inline-flex items-center gap-1.5 font-mono text-[10px] tracking-wide2 text-pb-faint hover:text-pb-text transition-colors border pb-hairline rounded px-3 py-1.5"
                title="Open your public club site"
              >
                <svg className="w-3 h-3" fill="none" stroke="currentColor" viewBox="0 0 24 24" strokeWidth={2}>
                  <path strokeLinecap="round" strokeLinejoin="round" d="M14 5h5v5M19 5l-7 7M11 5H7a2 2 0 00-2 2v10a2 2 0 002 2h10a2 2 0 002-2v-4" />
                </svg>
                VIEW PUBLIC PAGE
              </Link>
            )}
            <div className="hidden sm:block">
              <BookmarkButton pageLabel={labelForPath(location.pathname)} variant="bar" />
            </div>
            {wizardAvailable && (
              <button
                onClick={() => navigate('/admin/setup')}
                title="Setup guide"
                className="hidden sm:inline-flex items-center gap-1.5 font-mono text-[10px] tracking-wide2 text-pb-faint hover:text-pb-text transition-colors border pb-hairline rounded px-3 py-1.5"
              >
                SETUP GUIDE
              </button>
            )}
            {/* THE BELL IS FOR EVERY ADMIN, NOT ONLY BetterCricket'S OWN STAFF.
                It was gated on super_admin while the panel was internal, and the
                gate outlived the reason for it: everything the panel shows is
                the CLUB's own — its syncs, its milestones, its pending requests,
                and since v9.69.0 the notifications the club configured for
                itself. Safe to lift because the gate was never the real check:
                every endpoint behind it is club-scoped through get_current_club
                and refuses nothing on role (PRIVILEGED_ROLES only ever WIDENS a
                capability check there). Same call v9.6.1 made for the
                BetterClubhouse screens. */}
            <div className="hidden sm:block">
              <NotificationBell onOpen={openBell} refreshTrigger={bellRefresh} />
            </div>
            <span className="hidden sm:block font-mono text-[11px] text-pb-faint">
              {user?.display_name || user?.username}
              {user?.role === 'super_admin' && (
                <span className="ml-1 text-[10px]" style={{ color: 'var(--pb-accent)' }}>(SUPER)</span>
              )}
            </span>
            <button
              onClick={handleLogout}
              className="hidden sm:inline-flex font-mono text-[10px] tracking-wide2 text-pb-faint hover:text-pb-text transition-colors border pb-hairline rounded px-3 py-1.5"
            >
              LOG OUT
            </button>
            <button
              className="md:hidden text-pb-faint hover:text-pb-text p-1"
              onClick={() => setMobileOpen(o => !o)}
            >
              <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                {mobileOpen
                  ? <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M6 18L18 6M6 6l12 12" />
                  : <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 6h16M4 12h16M4 18h16" />
                }
              </svg>
            </button>
          </div>
        </div>
      </header>

      {/* Trial-conversion bar — sits directly under the chrome header so a
          trialling club always has a prominent way to subscribe. */}
      <TrialBanner />

      {/* Acting-as banner — a persistent reminder that a Better staff member is
          scoped to a club other than their own, so changes land on the right
          club. */}
      {user?.acting_as_club && (
        <div
          className="text-center font-mono text-[10px] tracking-wide2 py-1.5 px-4"
          style={{ background: 'color-mix(in srgb, var(--pb-accent) 18%, transparent)', color: 'var(--pb-text)' }}
        >
          MANAGING <span className="font-bold" style={{ color: 'var(--pb-accent)' }}>{(user.club_name || user.club_slug || '').toUpperCase()}</span> AS SUPER ADMIN ·{' '}
          <button onClick={() => switchClub(null)} className="underline hover:no-underline">
            return to {user.home_club_name || 'home club'}
          </button>
        </div>
      )}

      {/* Association socials workspace: its tools live in the BetterAssociation
          module (AssociationLayout). The only club-layout screen it still opens
          is Branding, so this is the way back, nothing more. */}
      {user?.workspace_kind === 'association' && (
        <div className="font-mono text-[10px] tracking-wide2 py-1.5 px-4 bg-pb-surface2 text-pb-dim" data-testid="association-workspace-banner">
          <Link to="/admin/association" className="hover:text-pb-text">← BACK TO BETTERASSOCIATION</Link>
        </div>
      )}

      {/* Linked-club banner — a Club Admin working in a club other than their
          own is told so on every page, with a way back, so a change never lands
          on the wrong club unnoticed. */}
      {user?.acting_as_linked_club && (
        <div
          className="text-center font-mono text-[10px] tracking-wide2 py-1.5 px-4"
          style={{ background: 'color-mix(in srgb, var(--pb-accent) 18%, transparent)', color: 'var(--pb-text)' }}
          data-testid="linked-club-banner"
        >
          WORKING IN <span className="font-bold" style={{ color: 'var(--pb-accent)' }}>{(user.club_name || user.club_slug || '').toUpperCase()}</span> ·{' '}
          <button onClick={() => switchClub(null)} className="underline hover:no-underline">
            back to {user.home_club_name || 'your club'}
          </button>
        </div>
      )}

      <div className="flex flex-1 max-w-7xl mx-auto w-full">
        {/* Mobile drawer backdrop — dims the page and closes the menu on tap.
            Sits below the sidebar (z-40) and the header (z-50); mobile only. */}
        {mobileOpen && (
          <div
            className="fixed inset-0 z-30 bg-black/60 md:hidden"
            onClick={() => setMobileOpen(false)}
          />
        )}
        {/* Sidebar — an inline column on desktop, but a fixed slide-in drawer on
            mobile so it overlays the page instead of fighting <main> for width in
            the same flex row (which made the content overlap / go askew when the
            burger was tapped). The header (z-50) stays above the z-40 drawer so
            the burger/✕ remains tappable to close it. */}
        <aside className={`
          ${mobileOpen
            ? 'fixed left-0 top-14 bottom-0 z-40 w-64 max-w-[80vw] overflow-y-auto bg-pb-surface shadow-2xl'
            : 'hidden'}
          md:static md:z-auto md:block md:w-40 md:max-w-none md:overflow-visible md:bg-transparent md:shadow-none
          shrink-0 border-r pb-hairline-r pt-3 pb-6 px-1.5
        `}>
          <nav>
            {/* Mobile-only action row — the header hides ClubSwitcher / view
                public page / setup guide / notifications / user name / log out
                below `sm` so the top bar never overflows; those same actions
                live here instead so nothing is lost on a phone. */}
            <div className="md:hidden mb-2 pb-2 border-b pb-hairline-b space-y-1.5">
              {user?.can_switch_clubs && (
                <div className="px-2"><ClubSwitcher /></div>
              )}
              {user?.can_switch_linked_clubs && (
                <div className="px-2"><LinkedClubSwitcher /></div>
              )}
              <div className="px-2 flex items-center justify-between gap-2 font-mono text-[11px] text-pb-faint">
                <span className="truncate">
                  {user?.display_name || user?.username}
                  {user?.role === 'super_admin' && (
                    <span className="ml-1 text-[10px]" style={{ color: 'var(--pb-accent)' }}>(SUPER)</span>
                  )}
                </span>
                <button onClick={handleLogout} className="shrink-0 tracking-wide2 hover:text-pb-text transition-colors border pb-hairline rounded px-2 py-1">
                  LOG OUT
                </button>
              </div>
              <div className="px-2">
                <BookmarkButton
                  pageLabel={labelForPath(location.pathname)}
                  variant="inline"
                  onNavigate={() => setMobileOpen(false)}
                />
              </div>
              <div className="px-2 flex items-center gap-2 flex-wrap">
                {user?.club_slug && (
                  <Link
                    to={`/${user.club_slug}`}
                    onClick={() => setMobileOpen(false)}
                    className="inline-flex items-center gap-1.5 font-mono text-[10px] tracking-wide2 text-pb-faint hover:text-pb-text transition-colors border pb-hairline rounded px-2.5 py-1"
                  >
                    VIEW PUBLIC PAGE
                  </Link>
                )}
                {wizardAvailable && (
                  <button
                    onClick={() => { setMobileOpen(false); navigate('/admin/setup') }}
                    className="inline-flex items-center gap-1.5 font-mono text-[10px] tracking-wide2 text-pb-faint hover:text-pb-text transition-colors border pb-hairline rounded px-2.5 py-1"
                  >
                    SETUP GUIDE
                  </button>
                )}
                <button
                  onClick={() => { setMobileOpen(false); openBell() }}
                  className="inline-flex items-center gap-1.5 font-mono text-[10px] tracking-wide2 text-pb-faint hover:text-pb-text transition-colors border pb-hairline rounded px-2.5 py-1"
                >
                  NOTIFICATIONS
                </button>
              </div>
            </div>

            {/* This lockup links to /admin — the whole-platform dashboard (every
                module), not the BetterStats surface (that's its own card now). So
                it wears the BetterCricket house brand, not a module mark. The
                "Cricket" suffix stays the fixed brand green (--pb-brand), never
                the club's white-label accent. */}
            <Link
              to="/admin"
              onClick={() => setMobileOpen(false)}
              className="flex items-center gap-2 px-2 py-2 mb-1 border-b pb-hairline-b"
            >
              <BrandLogo className="w-6 h-6 object-contain shrink-0" />
              <span className="font-display font-bold text-[14px] leading-none">
                Better<span style={{ color: 'var(--pb-brand)' }}>Cricket</span>
              </span>
            </Link>

            {/* Better HQ — staff-only platform tools. Pinned to the TOP because
                for a super admin this is their primary surface (the club admin
                sections below are whichever club they're acting as). */}
            {user?.role === 'super_admin' && (
              <div
                className="pb-2 mb-1 border-b pb-hairline-b rounded"
                style={{ background: 'color-mix(in srgb, var(--pb-accent) 7%, transparent)' }}
              >
                <div className="pb-1 px-2 pt-1 font-mono text-[10px] tracking-wide3 uppercase" style={{ color: 'var(--pb-accent)' }}>
                  Better HQ
                </div>
                {/* Platform Overview stays a pinned standalone link; the rest of
                    the tools are grouped into sections. A section with one visible
                    item links straight to it; a multi-item section opens its hub
                    page (a small chevron marks it as a group). */}
                {(() => {
                  const rows = [
                    { to: SUPER_OVERVIEW.to, label: SUPER_OVERVIEW.label, active: isActive(SUPER_OVERVIEW.to, SUPER_OVERVIEW.exact) },
                    ...visibleSuperSections.map(section => {
                      if (section.items.length === 1) {
                        const item = section.items[0]
                        return { to: item.to, label: item.label, badge: section.badge, active: isActive(item.to, item.exact) }
                      }
                      const active = location.pathname === section.hubTo || section.items.some(i => isActive(i.to, i.exact))
                      return { to: section.hubTo, label: section.label, badge: section.badge, group: true, active }
                    }),
                  ]
                  return rows.map(row => (
                    <Link
                      key={row.to}
                      to={row.to}
                      onClick={() => setMobileOpen(false)}
                      className={`flex items-center justify-between gap-2 px-2 py-1.5 rounded transition-colors font-mono text-[11px] tracking-wide2 ${
                        row.active
                          ? 'bg-pb-surface2 text-pb-text'
                          : 'text-pb-faint hover:text-pb-text hover:bg-pb-surface2'
                      }`}
                      style={row.active ? { color: 'var(--pb-accent)' } : {}}
                    >
                      <span>{row.label.toUpperCase()}</span>
                      <span className="flex items-center gap-1.5 shrink-0">
                        {row.badge > 0 && (
                          <span className="inline-flex items-center justify-center min-w-[16px] h-4 px-1 rounded-full bg-amber-500/20 text-amber-300 text-[9px] font-semibold">
                            {row.badge}
                          </span>
                        )}
                        {row.group && <span className="text-pb-faintest text-[13px] leading-none">›</span>}
                      </span>
                    </Link>
                  ))
                })()}
              </div>
            )}

            {/* Modules — the headline Better products. Bolder + on top of the
                admin sections below; each opens its own module surface. Modules
                the club's plan doesn't include are greyed out (with the plan
                that unlocks them); BetterIQ shows "Soon". */}
            <div className="pb-2 mb-1 border-b pb-hairline-b">
              <div className="pb-1 px-2 font-mono text-[10px] tracking-wide3 text-pb-faint uppercase">Modules</div>
              {/* A workspace's only module is BetterAssociation; a club's tiles mean nothing there. */}
              {(user?.workspace_kind === 'association' ? [] : dashboardTiles()).map(mod => {
                // Core (BetterStats) being live is a hard prerequisite for the
                // whole platform: when it's not, EVERYTHING locks — including the
                // alwaysOpen tiles (BetterStats itself and the BetterSocials hub,
                // whose Core website is dark anyway). While Core is live,
                // alwaysOpen keeps those two reachable and add-ons gate on their
                // own entitlement.
                const entitled = coreLive && (mod.alwaysOpen || (mod.isGroup ? mod.members.some(m => hasModule(m.key)) : hasModule(mod.key)))
                const brand = moduleBrand(mod.key)
                const suffix = mod.name.startsWith('Better') ? mod.name.slice('Better'.length) : null
                const Label = ({ muted }) => (
                  <span className="truncate">
                    {suffix
                      ? <>Better<span style={muted ? undefined : { color: brand.accent }}>{suffix}</span></>
                      : mod.name}
                  </span>
                )
                if (mod.built && entitled) {
                  return (
                    <Link
                      key={mod.key}
                      to={mod.to}
                      onClick={() => setMobileOpen(false)}
                      className={`flex items-center gap-2 px-2 py-1.5 rounded transition-colors font-display font-bold text-[13px] text-pb-text ${
                        isActive(mod.to) ? 'bg-pb-surface2' : 'hover:bg-pb-surface2'
                      }`}
                    >
                      <img src={brand.logo} alt="" className="w-4 h-4 rounded shrink-0" />
                      <Label />
                    </Link>
                  )
                }
                const locked = mod.built  // built but not entitled
                return (
                  <div
                    key={mod.key}
                    title={!coreLive && mod.built ? 'Subscribe to BetterStats to reactivate' : locked ? 'Available as an add-on' : 'Coming soon'}
                    className="flex items-center gap-2 px-2 py-1.5 rounded font-display font-bold text-[13px] text-pb-faintest cursor-default select-none"
                  >
                    <img src={brand.logo} alt="" className="w-4 h-4 rounded shrink-0 grayscale opacity-50" />
                    <Label muted />
                    <span className="font-mono text-[9px] ml-auto">{locked ? '🔒' : 'SOON'}</span>
                  </div>
                )
              })}
              {(() => {
                // BetterAssociation sits with the other modules: inside a
                // workspace it is home; a super admin in a club opens the
                // workspace list (Super Admin only for now).
                const assoc = IS_AFL ? null : associationModuleLink(user)
                if (!assoc) return null
                const brand = moduleBrand('association')
                return (
                  <Link to={assoc.to} onClick={() => setMobileOpen(false)} data-testid="module-association"
                    className={`flex items-center gap-2 px-2 py-1.5 rounded transition-colors font-display font-bold text-[13px] text-pb-text ${
                      isActive(assoc.to) ? 'bg-pb-surface2' : 'hover:bg-pb-surface2'
                    }`}>
                    <img src={brand.logo} alt="" className="w-4 h-4 rounded shrink-0" />
                    <span className="truncate">Better<span style={{ color: brand.accent }}>Association</span></span>
                  </Link>
                )
              })()}
            </div>

            {visibleSections.map((section, i) => (
              <div
                key={section.heading || `section-${i}`}
                className={i > 0 ? 'mt-3 pt-3 border-t pb-hairline-t' : ''}
              >
                {section.heading && (
                  <div className="pb-1 px-2 font-mono text-[10px] tracking-wide3 text-pb-faint uppercase">
                    {section.heading}
                  </div>
                )}
                {section.items.map(link => (
                  <Link
                    key={link.to}
                    to={link.to}
                    onClick={() => setMobileOpen(false)}
                    className={`flex items-center justify-between gap-2 px-2 py-1.5 rounded transition-colors font-mono text-[11px] tracking-wide2 ${
                      isActive(link.to, link.exact)
                        ? 'bg-pb-surface2 text-pb-text'
                        : 'text-pb-faint hover:text-pb-text hover:bg-pb-surface2'
                    }`}
                    style={isActive(link.to, link.exact) ? { color: 'var(--pb-accent)' } : {}}
                  >
                    <span>{link.label.toUpperCase()}</span>
                    {link.badge === 'setupLeft' && setupLeft > 0 && (
                      <span
                        className="inline-flex items-center justify-center min-w-[16px] h-4 px-1 rounded-full text-[9px] font-semibold"
                        style={{
                          background: 'color-mix(in srgb, var(--pb-accent) 20%, transparent)',
                          color: 'var(--pb-accent)',
                        }}
                        title={`${setupLeft} setup step${setupLeft === 1 ? '' : 's'} still to do`}
                      >
                        {setupLeft}
                      </span>
                    )}
                  </Link>
                ))}
              </div>
            ))}
          </nav>
        </aside>

        {/* Main content */}
        <main className="flex-1 px-6 py-6 min-w-0">
          {children}
        </main>
      </div>

      {/* Mounted for every admin, alongside the bell above. Gating the MODAL
          separately is how a lifted gate half-works: the bell renders, it opens
          nothing, and the click reads as broken. */}
      <NotificationModal isOpen={bellOpen} summary={bellSummary} error={bellError} onClose={closeBell} onClear={clearBell} />
      {/* The help window (Chatwoot). Draws nothing unless the server says it is set up. */}
      <SupportChat />
    </div>
  )
}
