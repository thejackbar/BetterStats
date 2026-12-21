import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { api } from '../../lib/api'
import { SUPPORT_EMAIL } from '../../data/marketing'
import { MODULE_TOGGLES } from '../../lib/modules'
import { moduleBrand } from '../../lib/moduleBrand'
import { ProgressBar } from '../ProgressBar'
import { getAttribution, getVisitorId } from '../../lib/visitor'
import { getMetaEventContext } from '../../lib/metaPixel'

// BetterStats (core) is mandatory, not a selectable trial — same reasoning as
// the Super Admin per-club module editor this list is shared with.
const SELECTABLE_MODULES = MODULE_TOGGLES.filter((m) => m.key !== 'core')

// Step scaffold for the self-serve trial registration flow (see
// docs/self-serve-trial-onboarding-plan.md). Steps after 'verify' aren't built
// yet — each lands in its own later phase. Keeping the list here now so the
// stepper UI doesn't need reshaping when a step's content arrives.
const STEPS = [
  { key: 'club', label: 'Club' },
  { key: 'admin', label: 'Your details' },
  { key: 'verify', label: 'Verify email' },
  { key: 'ack', label: 'Acknowledgements' },
  { key: 'submit', label: 'Submit' },
]

const orgName = (org) => org.name || org.shortName || org.organisationName || org.id || ''

const FIELD_CLS = 'w-full bg-pb-surface2 text-pb-text border pb-hairline rounded px-3 py-2 text-sm outline-none focus:border-pb-accent'

// Shared "already registered" wording for both the search-step duplicate
// card and the prepare-step 409 fallback, so the two surfaces read
// identically. `slug` links the club name itself to its public page;
// `adminLabel` (first name + last initial, e.g. "Elton B…") is omitted
// gracefully when the club has no resolvable primary admin.
function DuplicateClubNotice({ name, slug, adminLabel }) {
  return (
    <p className="font-mono text-[11px] text-pb-text">
      {name} has already been registered in BetterCricket - see{' '}
      {slug ? (
        <a href={`/${slug}`} target="_blank" rel="noopener noreferrer" className="underline">
          {name}
        </a>
      ) : (
        name
      )}
      's public page on BetterCricket. Please either (a) contact your club's administrator
      {adminLabel ? ` ${adminLabel} ;` : ';'}{' '}
      or (b) email us at{' '}
      <a href={`mailto:${SUPPORT_EMAIL}`} className="underline">{SUPPORT_EMAIL}</a>{' '}
      if you think your club has been incorrectly registered.
    </p>
  )
}

/**
 * The self-serve club trial registration modal shell. Two callers, one wizard:
 * the Super Admin "Self-Serve Trial (Internal)" page (default), and — with
 * `publicMode` — the public /trial ad-campaign landing page. Public mode
 * targets the unauthenticated /public/self-serve endpoints, carries the
 * visitor's first-touch ad attribution + Meta Pixel dedup context, skips the
 * admin-only sync-log polling and login-as button (the public submit sets the
 * new admin's session cookie itself), and finishes by redirecting into the
 * brand-new club's own dashboard. Closes on backdrop click, the close button,
 * or Escape; restores focus to whatever triggered it, matching the convention
 * in components/marketing/Lightbox.jsx.
 *
 * Controlled — render only while open:
 *   {open && <SelfServeTrialModal defaultTrialDays={14} onClose={() => setOpen(false)} />}
 */
export default function SelfServeTrialModal({ defaultTrialDays, onClose, publicMode = false, initialClub = null }) {
  const closeBtnRef = useRef(null)
  const previouslyFocused = useRef(null)
  const [step, setStep] = useState('club')

  // Public-mode plumbing, all inert for the internal caller: which API family
  // each step hits, when the wizard opened (the backend's minimum-fill-time
  // bot check), and a honeypot field bots fill but people never see.
  const calls = publicMode ? {
    search: api.publicSelfServeSearch,
    prepare: api.publicSelfServePrepare,
    validateAdmin: api.publicSelfServeValidateAdmin,
    sendCode: api.publicSelfServeSendCode,
    checkCode: api.publicSelfServeCheckCode,
    acknowledge: api.publicSelfServeAcknowledge,
    submit: api.publicSelfServeSubmit,
  } : {
    search: api.selfServeTrialSearch,
    prepare: api.selfServeTrialPrepare,
    validateAdmin: api.selfServeTrialValidateAdmin,
    sendCode: api.selfServeTrialSendCode,
    checkCode: api.selfServeTrialCheckCode,
    acknowledge: api.selfServeTrialAcknowledge,
    submit: api.selfServeTrialSubmit,
  }
  const formStartedAtRef = useRef(Date.now())
  const [honeypot, setHoneypot] = useState('')

  // Best-effort step beacon for the registration-funnel breakdown (public
  // mode only — internal Super Admin trial creation isn't part of the ad
  // campaign this feeds). Never awaited/blocks the UI; a beacon failure is
  // silently dropped, same posture as the Meta pixel calls elsewhere here.
  const trackFunnelStep = (stepName, club = null) => {
    if (!publicMode) return
    api.publicSelfServeTrackStep(stepName, getVisitorId(), club).catch(() => {})
  }

  useEffect(() => {
    previouslyFocused.current = document.activeElement
    closeBtnRef.current?.focus()

    const onKey = (e) => { if (e.key === 'Escape') onClose() }
    document.addEventListener('keydown', onKey)
    const prevOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'

    return () => {
      document.removeEventListener('keydown', onKey)
      document.body.style.overflow = prevOverflow
      if (previouslyFocused.current?.focus) previouslyFocused.current.focus()
    }
  }, [onClose])

  // ─── Step 1: club search (Phase 2) ──────────────────────────────────────
  const [query, setQuery] = useState('')
  const [results, setResults] = useState([])
  const [showResults, setShowResults] = useState(false)
  const [searching, setSearching] = useState(false)
  const [searchError, setSearchError] = useState('')
  const [selectedClub, setSelectedClub] = useState(null)
  const [duplicateClub, setDuplicateClub] = useState(null)
  const debounceRef = useRef(null)
  // Last club we beaconed a `club_searched` step for — dedupes a settling
  // search so typing a club name logs its top match once, not per keystroke.
  const searchedOrgRef = useRef(null)

  // ─── Step 1b: club identity preview (Phase 3) ───────────────────────────
  // Prepared server-side (name, short name, slug) the same way the existing
  // "New Club" flow derives them — read-only here, the operator can't edit
  // any of these fields.
  const [preparing, setPreparing] = useState(false)
  const [preparedClub, setPreparedClub] = useState(null)
  const [prepareError, setPrepareError] = useState(null)

  useEffect(() => {
    if (!selectedClub) {
      setPreparedClub(null)
      setPrepareError(null)
      return
    }
    let alive = true
    setPreparing(true)
    setPrepareError(null)
    // Public mode: one event_id shared between the browser pixel (fired on
    // success below) and the backend's server-side Conversions API Lead, so
    // Meta dedupes the pair — same pattern as QuickEnquiryModal.
    const meta = publicMode ? getMetaEventContext() : undefined
    calls.prepare({
      org_id: selectedClub.id,
      name: orgName(selectedClub),
      short_name: selectedClub.shortName || '',
      ...(publicMode ? { website: honeypot, meta } : {}),
    })
      .then((prepared) => {
        if (!alive) return
        setPreparedClub(prepared)
        trackFunnelStep('club_prepared', { name: prepared.name, org_id: prepared.org_id })
        if (publicMode && typeof window !== 'undefined' && typeof window.fbq === 'function') {
          window.fbq('track', 'Lead', {
            content_name: 'Self-serve trial started',
            content_category: 'self_serve_trial',
            value: 399,
            currency: 'AUD',
          }, { eventID: meta.eventId })
        }
      })
      .catch((e) => {
        if (!alive) return
        setPrepareError(e?.detail && typeof e.detail === 'object'
          ? e.detail
          : { message: e?.message || 'Could not prepare this club.' })
      })
      .finally(() => { if (alive) setPreparing(false) })
    return () => { alive = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedClub])

  useEffect(() => {
    if (debounceRef.current) clearTimeout(debounceRef.current)
    if (selectedClub) return
    if (!query || query.trim().length < 2) {
      setResults([])
      setShowResults(false)
      return
    }
    debounceRef.current = setTimeout(async () => {
      setSearching(true)
      setSearchError('')
      try {
        const q = query.trim()
        const data = await calls.search(q)
        const list = Array.isArray(data) ? data : []
        setResults(list)
        setShowResults(true)
        // Interest-without-a-click: beacon the top match (+ raw text) so a
        // searched-but-not-selected club still shows on the Meta Ads page.
        // Public mode only (trackFunnelStep no-ops internally otherwise).
        const top = list[0]
        if (top && searchedOrgRef.current !== (top.id || orgName(top))) {
          searchedOrgRef.current = top.id || orgName(top)
          trackFunnelStep('club_searched', { name: orgName(top), org_id: top.id, query: q, result_count: list.length })
        }
      } catch (e) {
        setResults([])
        setSearchError(e?.message || 'Club search failed.')
      } finally {
        setSearching(false)
      }
    }, 350)
    return () => clearTimeout(debounceRef.current)
  }, [query, selectedClub])

  const selectClub = (org) => {
    setShowResults(false)
    if (org.already_registered) {
      setDuplicateClub(org)
      setSelectedClub(null)
      return
    }
    setDuplicateClub(null)
    setSelectedClub(org)
    setQuery(orgName(org))
  }

  const clearClub = () => {
    setSelectedClub(null)
    setDuplicateClub(null)
    setQuery('')
    setResults([])
  }

  // Pre-seed the club when the caller (the /trial search-first hero) already
  // picked one, so the visitor doesn't re-search inside the wizard. Only
  // not-yet-registered clubs are ever passed in, so this goes straight to the
  // prepare/preview path. Runs once on mount.
  const seededRef = useRef(false)
  useEffect(() => {
    if (seededRef.current || !initialClub) return
    seededRef.current = true
    selectClub(initialClub)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // ─── Step 2: Primary Club Admin details (Phase 4) ───────────────────────
  // First name and email only (v9.144.2). The six-field version lost about 9
  // in 10 people at this step. The server fills display name (the name as
  // typed) and username (the email, so they sign in with it) when these are
  // blank, and last name and mobile are offered later on the dashboard
  // (club_admin /account/profile). The other keys stay in the payload, blank,
  // so the internal caller and the /submit contract are unchanged.
  // Password isn't collected here — deliberately deferred to immediately
  // before final submission (a later phase), so a plaintext password spends
  // less time sitting in client state across email verification and
  // acknowledgements.
  const [adminForm, setAdminForm] = useState({
    first_name: '', last_name: '', display_name: '', username: '', email: '', mobile_number: '',
  })
  const [adminErrors, setAdminErrors] = useState({})
  const [adminValidating, setAdminValidating] = useState(false)
  const [adminValid, setAdminValid] = useState(false)
  // True when the email is an earlier admin of this club whose trial ended (the server says so).
  // They keep their existing login: no password is asked and nobody is signed in afterwards.
  const [returningAdmin, setReturningAdmin] = useState(false)
  const adminDebounceRef = useRef(null)

  const setAdminField = (field, value) => setAdminForm((f) => ({ ...f, [field]: value }))

  // Shown under the two fields: any server error about a field this form no
  // longer draws (rare: the server fills those itself), so it is never silent.
  const ADMIN_FIELDS_SHOWN = ['first_name', 'email']
  const otherAdminErrors = Object.entries(adminErrors)
    .filter(([k]) => !ADMIN_FIELDS_SHOWN.includes(k)).map(([, v]) => v)

  // Beacon: the form is on screen. "Club selected" also counts clicks on
  // registered clubs and season-page previews, so it is not this number.
  const formOpenedRef = useRef(false)
  useEffect(() => {
    if (step !== 'admin' || formOpenedRef.current) return
    formOpenedRef.current = true
    trackFunnelStep('signup_form_opened', preparedClub ? { name: preparedClub.name, org_id: preparedClub.org_id } : null)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step])

  useEffect(() => {
    if (step !== 'admin') return
    if (adminDebounceRef.current) clearTimeout(adminDebounceRef.current)
    const hasAnything = Object.values(adminForm).some((v) => v.trim())
    if (!hasAnything) {
      setAdminErrors({})
      setAdminValid(false)
      return
    }
    adminDebounceRef.current = setTimeout(async () => {
      setAdminValidating(true)
      try {
        const result = await calls.validateAdmin({
          ...adminForm, org_id: preparedClub?.org_id || '', club_name: preparedClub?.name || '',
        })
        setAdminErrors(result?.errors || {})
        setAdminValid(!!result?.valid)
        setReturningAdmin(!!result?.valid && !!result?.returning_admin)
      } catch {
        setAdminValid(false)
        setReturningAdmin(false)
      } finally {
        setAdminValidating(false)
      }
    }, 350)
    return () => clearTimeout(adminDebounceRef.current)
  }, [adminForm, step, preparedClub?.org_id])

  // ─── Step 3: email verification (Phase 6) ───────────────────────────────
  const [codeSent, setCodeSent] = useState(false)
  const [sending, setSending] = useState(false)
  const [sendError, setSendError] = useState('')
  const [verifyCode, setVerifyCode] = useState('')
  const [checking, setChecking] = useState(false)
  const [verifyError, setVerifyError] = useState('')
  const [verified, setVerified] = useState(false)
  // Told by the server only once the emailed code is right, so only the owner of the mailbox ever sees it: this address
  // had unsubscribed from marketing. It gets one optional, unticked line on the terms step. Never blocks registering.
  const [marketingUnsub, setMarketingUnsub] = useState(false)
  const [marketingOptIn, setMarketingOptIn] = useState(false)

  // The code goes out as soon as the step opens (no extra click), once per
  // email address; "Resend code" is there if it does not arrive.
  const autoSentForRef = useRef(null)
  const codeInputRef = useRef(null)

  // Changing the email restarts verification from scratch.
  useEffect(() => {
    setCodeSent(false)
    setSendError('')
    setVerifyCode('')
    setVerifyError('')
    setVerified(false)
    setMarketingUnsub(false)
    setMarketingOptIn(false)
  }, [adminForm.email])

  const sendCode = async () => {
    autoSentForRef.current = adminForm.email
    setSending(true)
    setSendError('')
    try {
      await calls.sendCode(adminForm.email)
      setCodeSent(true)
      trackFunnelStep('email_code_sent')
    } catch (e) {
      setSendError(e?.message || 'Could not send the verification email.')
    } finally {
      setSending(false)
    }
  }

  const checkCode = async () => {
    setChecking(true)
    setVerifyError('')
    try {
      const checked = await calls.checkCode(adminForm.email, verifyCode.trim())
      setMarketingUnsub(!!checked?.marketing_unsubscribed)
      setVerified(true)
      trackFunnelStep('email_verified')
      // Straight on to the next step: nothing left to do on this one.
      setTimeout(() => setStep((s) => (s === 'verify' ? 'ack' : s)), 700)
    } catch (e) {
      setVerifyError(e?.message || 'Incorrect code.')
    } finally {
      setChecking(false)
    }
  }

  useEffect(() => {
    if (step !== 'verify' || verified || codeSent || sending) return
    if (autoSentForRef.current === adminForm.email) return
    sendCode()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step, verified, codeSent, adminForm.email])

  useEffect(() => {
    if (step === 'verify' && codeSent && !verified) codeInputRef.current?.focus()
  }, [step, codeSent, verified])

  // Four digits typed or pasted is the whole answer, so check it then.
  useEffect(() => {
    if (step === 'verify' && codeSent && !verified && !checking && verifyCode.length === 4) checkCode()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [verifyCode])

  // ─── Step 4: acknowledgements (Phase 7) ─────────────────────────────────
  const [ackTerms, setAckTerms] = useState(false)
  const [ackPrivacy, setAckPrivacy] = useState(false)
  const [ackSubmitting, setAckSubmitting] = useState(false)
  const [ackError, setAckError] = useState('')
  const [ackAccepted, setAckAccepted] = useState(false)

  const allAckChecked = ackTerms && ackPrivacy

  const confirmAcknowledgements = async () => {
    setAckSubmitting(true)
    setAckError('')
    try {
      await calls.acknowledge({
        email: adminForm.email,
        club_name: preparedClub?.name || '',
        accept_terms: ackTerms,
        accept_privacy: ackPrivacy,
      })
      setAckAccepted(true)
      trackFunnelStep('acknowledgements_accepted')
      setStep('submit')
    } catch (e) {
      setAckError(e?.message || 'Could not record acknowledgements.')
    } finally {
      setAckSubmitting(false)
    }
  }

  // ─── Step 5: modules + password + final submission (Phases 8-10) ─────────
  // Password is collected here, not with the rest of the admin details —
  // deliberately deferred to right before submission (Phase 4's original
  // decision), so it spends less time sitting in state. /submit revalidates
  // everything, then creates the real club and admin account.
  // Every club gets every module on trial — not a choice, so there's no
  // selection state to track; the checkboxes below are shown checked and
  // disabled purely to communicate what's included.
  const [password, setPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [showConfirmPassword, setShowConfirmPassword] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [submitError, setSubmitError] = useState('')
  const [submitted, setSubmitted] = useState(false)
  const [submitResult, setSubmitResult] = useState(null)
  const [syncRun, setSyncRun] = useState(null)
  const [loggingInAs, setLoggingInAs] = useState(false)
  const [loginAsError, setLoginAsError] = useState('')
  // Minted once per modal instance and reused across retries — a double
  // click or a retry after a network error replays the same key rather than
  // registering as a second attempt. Lazily initialised so a fresh UUID isn't
  // generated (and discarded) on every render.
  const idempotencyKeyRef = useRef(null)
  if (idempotencyKeyRef.current === null) {
    idempotencyKeyRef.current = (typeof crypto !== 'undefined' && crypto.randomUUID)
      ? crypto.randomUUID() : `${Date.now()}-${Math.random()}`
  }

  const passwordChecks = {
    length: password.length >= 10,
    upper: /[A-Z]/.test(password),
    digit: /\d/.test(password),
    special: /[^A-Za-z0-9]/.test(password),
    match: !!password && password === confirmPassword,
  }
  const passwordValid = Object.values(passwordChecks).every(Boolean)
  const canSubmit = !!preparedClub && adminValid && verified && ackAccepted && (passwordValid || returningAdmin) && !submitting

  const submitRegistration = async () => {
    setSubmitting(true)
    setSubmitError('')
    trackFunnelStep('submit_attempted')
    // Public mode: one event_id shared between the browser pixel's
    // CompleteRegistration (fired on success below) and the backend's
    // server-side copy, so Meta dedupes the pair.
    const meta = publicMode ? getMetaEventContext() : undefined
    try {
      const result = await calls.submit({
        idempotency_key: idempotencyKeyRef.current,
        org_id: preparedClub.org_id,
        name: preparedClub.name,
        first_name: adminForm.first_name,
        last_name: adminForm.last_name,
        display_name: adminForm.display_name,
        username: adminForm.username,
        email: adminForm.email,
        mobile_number: adminForm.mobile_number,
        password,
        confirm_password: confirmPassword,
        modules: SELECTABLE_MODULES.map((m) => m.key),
        // Only sent when the line was shown. Absent means the person was never asked.
        ...(marketingUnsub ? { marketing_opt_in: marketingOptIn } : {}),
        ...(publicMode ? {
          website: honeypot,
          form_started_at: formStartedAtRef.current,
          attribution: getAttribution(),
          visitorId: getVisitorId(),
          meta,
        } : {}),
      })
      if (result?.status === 'completed') {
        setSubmitResult(result)
        setSubmitted(true)
        trackFunnelStep('registration_completed')
        if (publicMode) {
          // The registration IS the campaign conversion — browser pixel +
          // GA4, then straight into the new club's own dashboard (the public
          // submit already set this browser's session cookie for the new
          // admin). Small delay so the pixel beacons get out before the
          // navigation tears the page down.
          if (typeof window !== 'undefined' && typeof window.fbq === 'function') {
            window.fbq('track', 'CompleteRegistration', {
              content_name: 'Self-serve trial registration',
              content_category: 'self_serve_trial',
              value: 399,
              currency: 'AUD',
            }, { eventID: meta.eventId })
          }
          if (typeof window !== 'undefined' && typeof window.gtag === 'function') {
            window.gtag('event', 'sign_up', { method: 'self_serve_trial' })
          }
          // A returning admin is not signed in (their login is untouched), so they stay on
          // this screen and are pointed at the sign-in page. Everyone else goes straight in.
          if (!result.returning_admin) {
            // Same fresh-login marker the internal login-as flow sets — makes
            // the post-redirect fetchMe() count as a genuine first login so
            // the bell and setup-wizard auto-open fire for the new admin.
            try { sessionStorage.setItem('bs_pending_fresh_login', '1') } catch { /* skip */ }
            setTimeout(() => window.location.assign(result.redirect || '/admin'), 1200)
          }
        }
      }
    } catch (e) {
      setSubmitError(e?.message || 'Could not submit registration.')
    } finally {
      setSubmitting(false)
    }
  }

  // Live sync progress right here — the operator just triggered this club's
  // first sync and shouldn't have to leave the modal (or log in as the new
  // club) to see it land. Same 4s cadence as AdminSync.jsx's own polling;
  // stops once the run is no longer 'running'.
  useEffect(() => {
    // Public mode never polls sync logs — that endpoint needs an admin
    // session this browser only just acquired, and the visitor is being
    // redirected into their dashboard anyway.
    if (publicMode || !submitted || !submitResult?.org_id) return undefined
    let cancelled = false
    let intervalId = null
    const poll = async () => {
      try {
        const logs = await api.getSyncLogs(submitResult.org_id)
        const run = logs.find((r) => r.id === submitResult.run_id) || logs[0] || null
        if (cancelled) return
        setSyncRun(run)
        if (run && run.status !== 'running' && intervalId) {
          clearInterval(intervalId)
          intervalId = null
        }
      } catch {
        // best-effort — a polling hiccup shouldn't disrupt the success screen
      }
    }
    poll()
    intervalId = setInterval(poll, 4000)
    return () => { cancelled = true; if (intervalId) clearInterval(intervalId) }
  }, [submitted, submitResult?.org_id, submitResult?.run_id])

  const loginAsNewAdmin = async () => {
    if (!submitResult?.user_id) return
    if (!window.confirm(
      "This will end your Super Admin session and log you in as the new club "
      + "admin instead, so you can see exactly what they'll see. Continue?"
    )) return
    setLoggingInAs(true)
    setLoginAsError('')
    try {
      await api.selfServeTrialLoginAs(submitResult.user_id)
      // Unlike switchClub's hard reload, this one IS a genuine fresh login
      // for the new admin (not a super admin acting-as) — the bell and
      // onboarding wizard auto-open checks should fire for it. They key off
      // AuthContext's justLoggedIn, which only login()/acceptInvite() set;
      // this flow mints the session itself and never calls those, so this
      // marker is what makes the post-reload fetchMe() count as one too.
      try { sessionStorage.setItem('bs_pending_fresh_login', '1') } catch { /* skip */ }
      // Hard reload (not a client-side route change) — matches switchClub's
      // own pattern, so every already-mounted admin page refetches under the
      // new session rather than showing stale super-admin-scoped data.
      window.location.assign('/admin')
    } catch (e) {
      setLoginAsError(e?.message || 'Could not log in as the new admin.')
      setLoggingInAs(false)
    }
  }

  const syncProgressLabel = (s) => {
    const phase = s?.progress_phase || 'Starting'
    if (s?.progress_done != null && s?.progress_total != null) {
      return `${phase} · ${Number(s.progress_done).toLocaleString()} / ${Number(s.progress_total).toLocaleString()}`
    }
    return phase
  }

  return createPortal(
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4"
      style={{ backdropFilter: 'blur(2px)' }}
      onClick={(e) => { if (e.target === e.currentTarget) onClose() }}
      role="dialog"
      aria-modal="true"
      aria-labelledby="self-serve-trial-modal-title"
    >
      <div className="pb-card bg-pb-surface w-full max-w-lg max-h-[92vh] overflow-hidden flex flex-col">
        <div className="flex items-center justify-between gap-3 px-5 py-3 border-b pb-hairline shrink-0">
          <h2 id="self-serve-trial-modal-title" className="font-display font-bold text-base text-pb-text">
            Start your club's {defaultTrialDays} Day Free Trial
          </h2>
          <button
            ref={closeBtnRef}
            onClick={onClose}
            aria-label="Close"
            className="text-pb-faint hover:text-pb-text p-1 rounded hover:bg-pb-surface2 font-mono text-sm"
          >
            ✕
          </button>
        </div>

        <div className="px-5 py-4 overflow-y-auto space-y-4">
          <ol className="flex flex-wrap gap-2">
            {STEPS.map((s, i) => {
              const currentIndex = STEPS.findIndex((x) => x.key === step)
              return (
                <li key={s.key}
                  className={`px-2 py-1 rounded font-mono text-[10px] tracking-wide2 border pb-hairline ${
                    i === currentIndex ? 'text-pb-text' : 'text-pb-faintest'
                  }`}>
                  {i + 1}. {s.label}
                </li>
              )
            })}
          </ol>

          {step === 'club' && (
            <>
              {publicMode && (
                // Honeypot: never visible or focusable for a person; a
                // form-filler bot that autocompletes every field trips it and
                // the backend quietly no-ops the whole registration.
                <div aria-hidden="true" style={{ position: 'absolute', left: '-9999px', top: 0, height: 0, overflow: 'hidden' }}>
                  <label htmlFor="ss-website">Website</label>
                  <input
                    id="ss-website"
                    type="text"
                    name="website"
                    tabIndex={-1}
                    autoComplete="off"
                    value={honeypot}
                    onChange={(e) => setHoneypot(e.target.value)}
                  />
                </div>
              )}
              <div className="relative">
                <label className="font-mono text-[10px] text-pb-faint block mb-1">Search for your club</label>
                <input
                  type="text"
                  value={query}
                  disabled={!!selectedClub}
                  onChange={(e) => { setQuery(e.target.value); setDuplicateClub(null) }}
                  onFocus={() => { if (results.length > 0) setShowResults(true) }}
                  placeholder="Start typing your club's name…"
                  className={`${FIELD_CLS} disabled:opacity-60`}
                />

                {showResults && results.length > 0 && !selectedClub && (
                  // Normal flow, not absolute — an absolutely positioned box is
                  // taken out of layout and doesn't expand the scrollable body's
                  // content height, so it silently gets clipped by the modal
                  // card's own height limit regardless of its own max-h. Normal
                  // flow lets the body's scrollbar (below) actually reach it.
                  <div className="mt-1 w-full pb-card bg-pb-surface max-h-[440px] overflow-y-auto">
                    {results.map((org) => {
                      const location = [org.suburb, org.stateName].filter(Boolean).join(', ')
                      return (
                        <button
                          key={org.id}
                          type="button"
                          onClick={() => selectClub(org)}
                          className="w-full text-left px-3 py-2.5 hover:bg-pb-surface2 border-b pb-hairline last:border-b-0"
                        >
                          <div className="text-pb-text text-sm flex items-center justify-between gap-2">
                            <span>{orgName(org)}</span>
                            {org.already_registered && (
                              <span className="font-mono text-[9px] tracking-wide2 text-pb-faintest uppercase shrink-0">
                                Registered
                              </span>
                            )}
                          </div>
                          {org.shortName && org.shortName !== org.name && (
                            <div className="text-pb-faint text-xs mt-0.5">{org.shortName}</div>
                          )}
                          {location && (
                            <div className="text-pb-faintest text-xs mt-0.5">{location}</div>
                          )}
                        </button>
                      )
                    })}
                  </div>
                )}

                {showResults && !searching && results.length === 0 && query.trim().length >= 2 && !selectedClub && (
                  <div className="mt-1 w-full pb-card bg-pb-surface px-3 py-2">
                    <p className="font-mono text-[11px] text-pb-faintest">No clubs found for "{query.trim()}".</p>
                  </div>
                )}

                {searching && (
                  <p className="font-mono text-[10px] text-pb-faintest mt-1">Searching…</p>
                )}
                {searchError && (
                  <p className="font-mono text-[10px] text-pb-red mt-1">{searchError}</p>
                )}
              </div>

              {duplicateClub && (
                <div className="pb-card p-4 bg-pb-surface2 border-pb-red/40">
                  <DuplicateClubNotice
                    name={orgName(duplicateClub)}
                    slug={duplicateClub.already_registered_slug}
                    adminLabel={duplicateClub.already_registered_by}
                  />
                </div>
              )}

              {selectedClub && (
                <div className="pb-card p-4 bg-pb-surface2 space-y-3">
                  <div className="flex items-center justify-between gap-3">
                    <p className="font-mono text-[10px] tracking-wide3 text-pb-faint uppercase">Selected club</p>
                    <button
                      type="button"
                      onClick={clearClub}
                      className="font-mono text-[10px] text-pb-faint hover:text-pb-text underline shrink-0"
                    >
                      Change
                    </button>
                  </div>

                  {preparing && (
                    <p className="font-mono text-[11px] text-pb-faintest">Preparing club details…</p>
                  )}

                  {!preparing && prepareError && (
                    prepareError.name ? (
                      <DuplicateClubNotice
                        name={prepareError.name}
                        slug={prepareError.slug}
                        adminLabel={prepareError.admin_label}
                      />
                    ) : (
                      <p className="font-mono text-[11px] text-pb-red">{prepareError.message}</p>
                    )
                  )}

                  {!preparing && !prepareError && preparedClub && (
                    <>
                    <dl className="space-y-2">
                      <div>
                        <dt className="font-mono text-[9px] tracking-wide2 text-pb-faintest uppercase">Club name</dt>
                        <dd className="text-pb-text text-sm">{preparedClub.name}</dd>
                      </div>
                      {preparedClub.short_name && (
                        <div>
                          <dt className="font-mono text-[9px] tracking-wide2 text-pb-faintest uppercase">Short name</dt>
                          <dd className="text-pb-text text-sm">{preparedClub.short_name}</dd>
                        </div>
                      )}
                      <div>
                        <dt className="font-mono text-[9px] tracking-wide2 text-pb-faintest uppercase">URL</dt>
                        <dd className="text-pb-text text-sm">betterat.cricket/{preparedClub.slug}</dd>
                      </div>
                    </dl>
                    <button
                      type="button"
                      data-testid="claim-club"
                      onClick={() => setStep('admin')}
                      className="w-full px-4 py-3 rounded-lg font-display font-semibold text-sm text-pb-bg transition hover:opacity-90"
                      style={{ background: 'var(--pb-accent)', overflowWrap: 'anywhere' }}
                    >
                      Sync every season of {preparedClub.short_name || preparedClub.name}
                    </button>
                    <p className="text-center font-mono text-[10px] text-pb-faint -mt-1">
                      About a minute · free · no card
                    </p>
                    </>
                  )}
                </div>
              )}

              {!selectedClub && (
                <div className="pb-card p-4 bg-pb-surface2">
                  <p className="font-mono text-[11px] text-pb-faint">
                    Search for and select a club to continue.
                  </p>
                </div>
              )}
            </>
          )}

          {step === 'admin' && (
            <div className="space-y-3">
              <p className="text-sm text-pb-text">
                Two quick details and {preparedClub?.short_name || preparedClub?.name || 'your club'} is yours.
              </p>
              <div>
                <label htmlFor="ss-first-name" className="font-mono text-[10px] text-pb-faint block mb-1">First name</label>
                <input id="ss-first-name" type="text" value={adminForm.first_name}
                  autoFocus autoComplete="given-name"
                  onChange={(e) => setAdminField('first_name', e.target.value)}
                  className={FIELD_CLS} />
                {adminErrors.first_name && <p className="font-mono text-[10px] text-pb-red mt-1">{adminErrors.first_name}</p>}
              </div>

              <div>
                <label htmlFor="ss-email" className="font-mono text-[10px] text-pb-faint block mb-1">Email address</label>
                <input id="ss-email" type="email" value={adminForm.email}
                  autoComplete="email" inputMode="email"
                  onChange={(e) => setAdminField('email', e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && adminValid && !adminValidating) {
                      trackFunnelStep('admin_details_completed'); setStep('verify')
                    }
                  }}
                  className={FIELD_CLS} />
                {adminErrors.email && <p className="font-mono text-[10px] text-pb-red mt-1">{adminErrors.email}</p>}
              </div>

              {otherAdminErrors.map((msg) => (
                <p key={msg} className="font-mono text-[10px] text-pb-red">{msg}</p>
              ))}

              {adminValidating && (
                <p className="font-mono text-[10px] text-pb-faintest">Checking…</p>
              )}
              {!adminValidating && adminValid && (
                <p className="font-mono text-[10px] text-emerald-400">✓ All details valid</p>
              )}

              <div className="pb-card p-4 bg-pb-surface2" data-testid={returningAdmin ? 'returning-admin-note' : undefined}>
                {returningAdmin ? (
                  <p className="font-mono text-[11px] text-pb-faint">
                    Welcome back. This email is already an admin of this club, so we'll restart
                    your trial on it. Your existing login stays as it is: there's no password to
                    set, and you'll sign in with the one you already use.
                  </p>
                ) : (
                  <p className="font-mono text-[11px] text-pb-faint">
                    You'll sign in with this email. Next we send it a 4-digit code, then you
                    set a password and you're in your club's dashboard.
                  </p>
                )}
              </div>
            </div>
          )}

          {step === 'verify' && (
            <div className="space-y-3">
              <p className="font-mono text-[11px] text-pb-faint">
                {codeSent
                  ? <>We've sent a 4-digit code to <span className="text-pb-text">{adminForm.email}</span>. Type or paste it below. It's valid for 24 hours.</>
                  : <>Sending a 4-digit code to <span className="text-pb-text">{adminForm.email}</span>…</>}
              </p>

              {verified ? (
                <div className="pb-card p-4 bg-pb-surface2">
                  <p className="font-mono text-[11px] text-emerald-400">✓ Email verified</p>
                </div>
              ) : (
                <>
                  {!codeSent ? (
                    <button
                      type="button"
                      onClick={sendCode}
                      disabled={sending}
                      className="px-4 py-2 rounded font-mono text-[10px] tracking-wide2 font-semibold transition disabled:opacity-40 text-pb-bg"
                      style={{ background: 'var(--pb-accent)' }}
                    >
                      {sending ? 'Sending…' : 'SEND CODE'}
                    </button>
                  ) : (
                    <>
                      <div>
                        <label className="font-mono text-[10px] text-pb-faint block mb-1">4-digit code</label>
                        <input
                          ref={codeInputRef}
                          type="text"
                          inputMode="numeric"
                          autoComplete="one-time-code"
                          aria-label="4-digit code"
                          value={verifyCode}
                          onChange={(e) => setVerifyCode(e.target.value.replace(/\D/g, '').slice(0, 4))}
                          className={`${FIELD_CLS} tracking-[0.5em] text-center`}
                        />
                        {verifyError && <p className="font-mono text-[10px] text-pb-red mt-1">{verifyError}</p>}
                      </div>
                      <div className="flex items-center gap-3">
                        <button
                          type="button"
                          onClick={checkCode}
                          disabled={checking || verifyCode.length !== 4}
                          className="px-4 py-2 rounded font-mono text-[10px] tracking-wide2 font-semibold transition disabled:opacity-40 text-pb-bg"
                          style={{ background: 'var(--pb-accent)' }}
                        >
                          {checking ? 'Checking…' : 'VERIFY'}
                        </button>
                        <button
                          type="button"
                          onClick={sendCode}
                          disabled={sending}
                          className="font-mono text-[10px] text-pb-faint hover:text-pb-text underline disabled:opacity-40"
                        >
                          {sending ? 'Sending…' : 'Resend code'}
                        </button>
                      </div>
                    </>
                  )}
                  {sendError && <p className="font-mono text-[10px] text-pb-red">{sendError}</p>}
                </>
              )}

            </div>
          )}

          {step === 'ack' && (
            <div className="space-y-3">
              <label className="flex items-start gap-2 font-mono text-[11px] text-pb-faint">
                <input type="checkbox" className="mt-0.5" checked={ackTerms}
                  onChange={(e) => setAckTerms(e.target.checked)} />
                <span>
                  I accept the{' '}
                  <a href="/terms" target="_blank" rel="noopener noreferrer" className="underline text-pb-text">
                    BetterCricket Terms of Service
                  </a>
                </span>
              </label>

              <label className="flex items-start gap-2 font-mono text-[11px] text-pb-faint">
                <input type="checkbox" className="mt-0.5" checked={ackPrivacy}
                  onChange={(e) => setAckPrivacy(e.target.checked)} />
                <span>
                  I accept the{' '}
                  <a href="/privacy" target="_blank" rel="noopener noreferrer" className="underline text-pb-text">
                    Privacy Policy
                  </a>
                </span>
              </label>

              {marketingUnsub && (
                <div className="pt-2 border-t pb-hairline space-y-1" data-testid="marketing-optin">
                  <label className="flex items-start gap-2 font-mono text-[11px] text-pb-faint">
                    <input type="checkbox" className="mt-0.5" checked={marketingOptIn} data-testid="marketing-optin-box"
                      onChange={(e) => setMarketingOptIn(e.target.checked)} />
                    <span>
                      Send me tips for getting the most from my trial, plus occasional BetterCricket news and offers.
                      Unsubscribe any time. Account and security emails are always sent.
                    </span>
                  </label>
                  <p className="font-mono text-[10px] text-pb-faint pl-6" data-testid="marketing-optin-help">
                    You unsubscribed from BetterCricket marketing emails before. If you leave this unticked, you will not get marketing.
                    You will still get account and security emails, such as sign-in codes and password resets, and emails that only help
                    you set up and use your trial. Your trial works the same either way.
                  </p>
                </div>
              )}

              {ackError && <p className="font-mono text-[10px] text-pb-red">{ackError}</p>}
            </div>
          )}

          {step === 'submit' && (
            <div className="space-y-3">
              {submitted && publicMode && submitResult?.returning_admin ? (
                <div className="pb-card p-4 bg-pb-surface2" data-testid="returning-admin-done">
                  <p className="font-mono text-[11px] text-emerald-400">
                    ✓ Your trial has restarted.
                  </p>
                  <p className="font-mono text-[10px] text-pb-faint mt-2">
                    Sign in with the email and password you already use and your club is back as
                    you left it. If you've forgotten the password, use "Forgot your password?" on
                    the sign-in page.
                  </p>
                  <a href={submitResult.redirect || '/login'}
                    className="inline-block mt-3 font-mono text-[11px] px-3 py-1.5 rounded border pb-hairline text-pb-text hover:bg-pb-surface2">
                    Go to sign in
                  </a>
                </div>
              ) : submitted && publicMode ? (
                <div className="pb-card p-4 bg-pb-surface2">
                  <p className="font-mono text-[11px] text-emerald-400">
                    ✓ Your club is set up. Taking you to your dashboard…
                  </p>
                  <p className="font-mono text-[10px] text-pb-faint mt-2">
                    We've started importing your club's playing history from
                    Cricket Australia in the background. A club with a long
                    history can take a little while, so feel free to look
                    around while it lands.
                  </p>
                </div>
              ) : submitted ? (
                <div className="pb-card p-4 bg-pb-surface2">
                  <p className="font-mono text-[11px] text-emerald-400">
                    ✓ Club and admin account created — sync started
                  </p>

                  <div className="mt-3 pt-3 border-t pb-hairline">
                    <ProgressBar
                      pct={syncRun?.status === 'success' ? 100 : (syncRun?.stats?.progress_pct ?? 0)}
                      label={
                        syncRun?.status === 'success' ? 'Sync complete'
                          : syncRun?.status === 'error' ? `Sync failed — ${syncRun.error || 'unknown error'}`
                          : syncProgressLabel(syncRun?.stats)
                      }
                      color={syncRun?.status === 'error' ? 'var(--pb-red, #ef4444)' : undefined}
                    />
                  </div>

                  <div className="mt-3 pt-3 border-t pb-hairline">
                    <button
                      onClick={loginAsNewAdmin}
                      disabled={loggingInAs}
                      className="font-mono text-[11px] px-3 py-1.5 rounded border pb-hairline text-pb-text hover:bg-pb-surface2 disabled:opacity-50"
                    >
                      {loggingInAs ? 'Logging in…' : 'Log in as new admin'}
                    </button>
                    {loginAsError && <p className="font-mono text-[10px] text-pb-red mt-1">{loginAsError}</p>}
                  </div>
                </div>
              ) : (
                <>
                  <div>
                    <p className="font-mono text-[10px] text-pb-faint block mb-1">Modules to trial</p>
                    <p className="font-mono text-[10px] text-pb-faintest mb-2">
                      Every club gets every module on trial — nothing to choose here.
                    </p>
                    {MODULE_TOGGLES.map((m) => (
                      <div key={m.key} className="flex items-center gap-2 mb-1.5">
                        <img src={moduleBrand(m.key).logo} alt="" className="w-5 h-5 rounded shrink-0" />
                        <span className="font-mono text-[11px] text-pb-faint flex-1">{m.label}</span>
                        <input type="checkbox" checked disabled />
                      </div>
                    ))}
                  </div>

                  {returningAdmin && (
                    <p className="font-mono text-[10px] text-pb-faint" data-testid="returning-admin-no-password">
                      No password needed. You keep the login you already have.
                    </p>
                  )}
                  {!returningAdmin && (<>
                  <div>
                    <label className="font-mono text-[10px] text-pb-faint block mb-1">Password</label>
                    <div className="relative">
                      <input type={showPassword ? 'text' : 'password'} value={password}
                        onChange={(e) => setPassword(e.target.value)}
                        autoComplete="new-password"
                        className={`${FIELD_CLS} pr-14`} />
                      <button type="button" onClick={() => setShowPassword((s) => !s)}
                        className="absolute right-3 top-1/2 -translate-y-1/2 font-mono text-[10px] tracking-wide2 text-pb-faint hover:text-pb-text transition-colors">
                        {showPassword ? 'HIDE' : 'SHOW'}
                      </button>
                    </div>
                  </div>
                  <div>
                    <label className="font-mono text-[10px] text-pb-faint block mb-1">Repeat password</label>
                    <div className="relative">
                      <input type={showConfirmPassword ? 'text' : 'password'} value={confirmPassword}
                        onChange={(e) => setConfirmPassword(e.target.value)}
                        autoComplete="new-password"
                        className={`${FIELD_CLS} pr-14`} />
                      <button type="button" onClick={() => setShowConfirmPassword((s) => !s)}
                        className="absolute right-3 top-1/2 -translate-y-1/2 font-mono text-[10px] tracking-wide2 text-pb-faint hover:text-pb-text transition-colors">
                        {showConfirmPassword ? 'HIDE' : 'SHOW'}
                      </button>
                    </div>
                  </div>

                  <ul className="font-mono text-[10px] space-y-0.5">
                    <li className={passwordChecks.length ? 'text-emerald-400' : 'text-pb-faintest'}>
                      {passwordChecks.length ? '✓' : '·'} At least 10 characters
                    </li>
                    <li className={passwordChecks.upper ? 'text-emerald-400' : 'text-pb-faintest'}>
                      {passwordChecks.upper ? '✓' : '·'} One uppercase letter
                    </li>
                    <li className={passwordChecks.digit ? 'text-emerald-400' : 'text-pb-faintest'}>
                      {passwordChecks.digit ? '✓' : '·'} One number
                    </li>
                    <li className={passwordChecks.special ? 'text-emerald-400' : 'text-pb-faintest'}>
                      {passwordChecks.special ? '✓' : '·'} One special character
                    </li>
                    <li className={passwordChecks.match ? 'text-emerald-400' : 'text-pb-faintest'}>
                      {passwordChecks.match ? '✓' : '·'} Passwords match
                    </li>
                  </ul>
                  </>)}

                  {submitError && <p className="font-mono text-[10px] text-pb-red">{submitError}</p>}
                </>
              )}
            </div>
          )}
        </div>

        <div className="px-5 py-3 border-t pb-hairline shrink-0 flex items-center justify-between gap-2">
          <div>
            {step === 'admin' && (
              <button
                onClick={() => setStep('club')}
                className="px-4 py-2 rounded font-mono text-[10px] border pb-hairline text-pb-faint hover:text-pb-text transition-colors"
              >
                Back
              </button>
            )}
            {step === 'verify' && (
              <button
                onClick={() => setStep('admin')}
                className="px-4 py-2 rounded font-mono text-[10px] border pb-hairline text-pb-faint hover:text-pb-text transition-colors"
              >
                Back
              </button>
            )}
            {step === 'ack' && (
              <button
                onClick={() => setStep('verify')}
                className="px-4 py-2 rounded font-mono text-[10px] border pb-hairline text-pb-faint hover:text-pb-text transition-colors"
              >
                Back
              </button>
            )}
            {step === 'submit' && (
              <button
                onClick={() => setStep('ack')}
                className="px-4 py-2 rounded font-mono text-[10px] border pb-hairline text-pb-faint hover:text-pb-text transition-colors"
              >
                Back
              </button>
            )}
          </div>
          <div className="flex items-center gap-2">
            <button
              onClick={onClose}
              className="px-4 py-2 rounded font-mono text-[10px] border pb-hairline text-pb-faint hover:text-pb-text transition-colors"
            >
              Cancel
            </button>
            {step === 'admin' && (
              <button
                onClick={() => { trackFunnelStep('admin_details_completed'); setStep('verify') }}
                disabled={!adminValid}
                title={adminValid ? '' : 'Fix the highlighted fields first'}
                className="px-4 py-2 rounded font-mono text-[10px] tracking-wide2 font-semibold transition disabled:opacity-40 disabled:cursor-not-allowed text-pb-bg"
                style={{ background: 'var(--pb-accent)' }}
              >
                CONTINUE
              </button>
            )}
            {step === 'verify' && (
              <button
                onClick={() => setStep('ack')}
                disabled={!verified}
                title={verified ? '' : 'Verify your email first'}
                className="px-4 py-2 rounded font-mono text-[10px] tracking-wide2 font-semibold transition disabled:opacity-40 disabled:cursor-not-allowed text-pb-bg"
                style={{ background: 'var(--pb-accent)' }}
              >
                CONTINUE
              </button>
            )}
            {step === 'ack' && (
              <button
                onClick={confirmAcknowledgements}
                disabled={!allAckChecked || ackSubmitting}
                title={allAckChecked ? '' : 'Accept both to continue'}
                className="px-4 py-2 rounded font-mono text-[10px] tracking-wide2 font-semibold transition disabled:opacity-40 disabled:cursor-not-allowed text-pb-bg"
                style={{ background: 'var(--pb-accent)' }}
              >
                {ackSubmitting ? 'Recording…' : 'CONTINUE'}
              </button>
            )}
            {step === 'submit' && (
              <button
                onClick={submitRegistration}
                disabled={!canSubmit || submitted}
                title={canSubmit || submitted ? '' : 'Fix the highlighted requirements first'}
                className="px-4 py-2 rounded font-mono text-[10px] tracking-wide2 font-semibold transition disabled:opacity-40 disabled:cursor-not-allowed text-pb-bg"
                style={{ background: 'var(--pb-accent)' }}
              >
                {submitted ? 'CREATED' : submitting ? 'PROCESSING…' : `START ${defaultTrialDays} DAY FREE TRIAL`}
              </button>
            )}
          </div>
        </div>
      </div>
    </div>,
    document.body,
  )
}
