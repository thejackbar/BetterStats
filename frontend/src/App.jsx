import { lazy, Suspense } from 'react'
import { Routes, Route, Navigate, useLocation, useParams } from 'react-router-dom'
import { AuthProvider } from './contexts/AuthContext'
import ScoutApp from './scout/ScoutApp'
import ScoutProtectedRoute from './scout/components/ScoutProtectedRoute'
import ScoutLogin from './scout/pages/ScoutLogin'
import ScoutOverview from './scout/pages/ScoutOverview'
import ScoutDiscover from './scout/pages/ScoutDiscover'
import ScoutPlayers from './scout/pages/ScoutPlayers'
import ScoutPlayerProfile from './scout/pages/ScoutPlayerProfile'
import ScoutWatchlists from './scout/pages/ScoutWatchlists'
import ScoutWatchlistBoard from './scout/pages/ScoutWatchlistBoard'
import ScoutCompare from './scout/pages/ScoutCompare'
import ScoutMilestones from './scout/pages/ScoutMilestones'
import ScoutSettings from './scout/pages/ScoutSettings'
import ScoutSearch from './scout/pages/ScoutSearch'
import ScoutHotForm from './scout/pages/ScoutHotForm'
import ScoutAcceptInvite from './scout/pages/ScoutAcceptInvite'
import ScoutPublicShare from './scout/pages/ScoutPublicShare'
import ScoutShareComparison from './scout/pages/ScoutShareComparison'
import { ThemeProvider } from './contexts/ThemeContext'
import { ToastProvider } from './contexts/ToastContext'
import ErrorBoundary from './components/ErrorBoundary'
import ProtectedRoute from './components/ProtectedRoute'
import AssociationRedirect from './components/admin/AssociationRedirect'
import LoadingSpinner from './components/LoadingSpinner'
import Navbar from './components/Navbar'
import SponsorFooter from './components/SponsorFooter'
import SectionBanner from './components/SectionBanner'
import ScrollToTop from './components/ScrollToTop'
import FaviconManager from './components/FaviconManager'
import ClubCTABar from './components/ClubCTABar'
import { usePageView } from './hooks/usePageView'
import { useHeartbeat } from './hooks/useHeartbeat'
import { MARKETING_PATHS, isMarketingPath, rendersOwnMarketingNav } from './lib/marketingPaths'

// Marketing pages have their own MarketingNav — suppress the global Navbar on those routes.
// Also the reference list for ClubCTABar (which BetterCricket pages vs. club public
// pages get the "get your club on BetterCricket" bar shown to every visitor).
export { MARKETING_PATHS, isMarketingPath, rendersOwnMarketingNav }
// An old /avail/<token> link (pinned in a group chat, on a poster, in a QR code) opens the same page at its new address,
// keeping whatever followed it: a sub page, ?player=<id>, a hash.
function LegacyAvailRedirect() {
  const { token, '*': rest } = useParams()
  const { search, hash } = useLocation()
  return <Navigate replace to={`/playerdash/${token}${rest ? `/${rest}` : ''}${search}${hash}`} />
}

function ConditionalNavbar() {
  const { pathname } = useLocation()
  // Two lists, because /trial and /demo draw their own MarketingNav without
  // wanting the rest of what MARKETING_PATHS carries — see the note there.
  const isMarketing = isMarketingPath(pathname) || rendersOwnMarketingNav(pathname)
  // The public self-service availability page is a standalone, white-labelled
  // mobile page — it renders its own minimal header, no club nav. The BetterPosts
  // editor is a full-viewport takeover with its own header, so suppress the club
  // nav there too.
  const isStandalone = pathname.startsWith('/avail/') || pathname.startsWith('/playerdash/') || pathname.startsWith('/vote/') || pathname.startsWith('/room/') || pathname.startsWith('/fantasy/') || pathname.startsWith('/events/') || pathname.startsWith('/portal/') || pathname.startsWith('/shop/') || pathname.startsWith('/nets-checkin/') || pathname.startsWith('/rotation/') || (pathname.startsWith('/admin/betterselect/rotation/') && pathname.includes('/print/')) || (pathname.startsWith('/admin/betterselect/nets/') && pathname.endsWith('/print')) || pathname.startsWith('/admin/social-post') || pathname.startsWith('/betterscout')
  return (isMarketing || isStandalone) ? null : <Navbar />
}

// Mounted once at the App root; pings /api/usage/event whenever the
// React Router location changes so we can see what people look at.
function PageViewBeacon() {
  usePageView()
  return null
}

// Mounted alongside PageViewBeacon; keeps pinging /api/usage/heartbeat every
// ~25s while the tab is open and visible, so "Active now" on the Usage page
// reflects someone actually having a page open rather than a recent nav.
function HeartbeatBeacon() {
  useHeartbeat()
  return null
}

// Marketing — kept synchronous for instant first paint
import Landing from './pages/marketing/Landing'
import Overview from './pages/marketing/Overview'
import Features from './pages/marketing/Features'
import Pricing from './pages/marketing/Pricing'
import Compare from './pages/marketing/Compare'
import Modules from './pages/marketing/Modules'
import ModuleDetail from './pages/marketing/ModuleDetail'
import About from './pages/marketing/About'
import Contact from './pages/marketing/Contact'
import Trial from './pages/marketing/Trial'
import Demo from './pages/marketing/Demo'
import Terms from './pages/marketing/Terms'
import Privacy from './pages/marketing/Privacy'
import FAQ from './pages/marketing/FAQ'
import Blog from './pages/marketing/Blog'
import BlogPost from './pages/marketing/BlogPost'
import Videos from './pages/marketing/Videos'
import VideoDetail from './pages/marketing/VideoDetail'

// Auth
import Login from './pages/Login'

// Admin — lazy loaded (behind auth, not needed on first paint)
const AdminDashboard = lazy(() => import('./pages/admin/AdminDashboard'))
const BetterStatsHome = lazy(() => import('./pages/admin/BetterStatsHome'))
const ClubManagerApp = lazy(() => import('./pages/admin/clubmanager/redesign/ClubManagerApp'))
const ClubhouseToday = lazy(() => import('./pages/admin/clubhouse/ClubhouseToday'))
const ClubhouseSegments = lazy(() => import('./pages/admin/clubhouse/SegmentsRoute'))
const ClubhouseIntegrations = lazy(() => import('./pages/admin/clubhouse/ClubhouseIntegrations'))
const ClubhousePayments = lazy(() => import('./pages/admin/clubhouse/ClubhousePayments'))
const ClubhousePaymentsReport = lazy(() => import('./pages/admin/clubhouse/ClubhousePaymentsReport'))
const ClubhouseDeposits = lazy(() => import('./pages/admin/clubhouse/ClubhouseDeposits'))
const ClubhouseReports = lazy(() => import('./pages/admin/clubhouse/ClubhouseReports'))
const ClubhouseSettings = lazy(() => import('./pages/admin/clubhouse/ClubhouseSettings'))
const SetupWizard = lazy(() => import('./pages/admin/setup/SetupWizard'))
const AdminPlayers = lazy(() => import('./pages/admin/AdminPlayers'))
const AdminGames = lazy(() => import('./pages/admin/AdminGames'))
const AdminSeasons = lazy(() => import('./pages/admin/AdminSeasons'))
const AdminSettings = lazy(() => import('./pages/admin/AdminSettings'))
const AdminNotifications = lazy(() => import('./pages/admin/AdminNotifications'))
const AdminAccount = lazy(() => import('./pages/admin/AdminAccount'))
const AdminAwards = lazy(() => import('./pages/admin/AdminAwards'))
const AdminAwardDefinitions = lazy(() => import('./pages/admin/AdminAwardDefinitions'))
const AdminMerge = lazy(() => import('./pages/admin/AdminMerge'))
const AdminFamilies = lazy(() => import('./pages/admin/AdminFamilies'))
const AdminGrades = lazy(() => import('./pages/admin/AdminGrades'))
const AdminVenues = lazy(() => import('./pages/admin/AdminVenues'))
const AdminCaptains = lazy(() => import('./pages/admin/AdminCaptains'))
const AdminFillIns = lazy(() => import('./pages/admin/AdminFillIns'))
const AdminSync = lazy(() => import('./pages/admin/AdminSync'))
const AdminPartnershipRecords = lazy(() => import('./pages/admin/AdminPartnershipRecords'))
const AdminPremierships = lazy(() => import('./pages/admin/AdminPremierships'))
const AdminManualEntries = lazy(() => import('./pages/admin/AdminManualEntries'))
const AdminCardReview = lazy(() => import('./pages/admin/AdminCardReview'))
const AdminCardReviewList = lazy(() => import('./pages/admin/AdminCardReviewList'))
const AdminCardReviewMatch = lazy(() => import('./pages/admin/AdminCardReviewMatch'))
const AdminPlayerGames = lazy(() => import('./pages/admin/AdminPlayerGames'))
const AdminCardReviewDoubles = lazy(() => import('./pages/admin/AdminCardReviewDoubles'))
const AdminCardReviewFind = lazy(() => import('./pages/admin/AdminCardReviewFind'))
const AdminCardReviewHistory = lazy(() => import('./pages/admin/AdminCardReviewHistory'))
const AdminScorecardUpload = lazy(() => import('./pages/admin/AdminScorecardUpload'))
const AdminImport = lazy(() => import('./pages/admin/AdminImport'))
const AdminPlayerImport = lazy(() => import('./pages/admin/AdminPlayerImport'))
const AdminMilestones = lazy(() => import('./pages/admin/AdminMilestones'))
const AdminActivityLog = lazy(() => import('./pages/admin/AdminActivityLog'))
const AdminChangelog = lazy(() => import('./pages/admin/AdminChangelog'))
const AdminUsage = lazy(() => import('./pages/admin/AdminUsage'))
const AdminUsers = lazy(() => import('./pages/admin/AdminUsers'))
const AdminReports = lazy(() => import('./pages/admin/AdminReports'))
const AdminFeesMembers = lazy(() => import('./pages/admin/AdminFeesMembers'))
const AdminFeeMemberDetail = lazy(() => import('./pages/admin/AdminFeeMemberDetail'))
const AdminFeeSchedule = lazy(() => import('./pages/admin/AdminFeeSchedule'))
const AdminFeePayments = lazy(() => import('./pages/admin/AdminFeePayments'))
const AdminFeePaymentImport = lazy(() => import('./pages/admin/AdminFeePaymentImport'))
const AdminFeeBulkPayment = lazy(() => import('./pages/admin/AdminFeeBulkPayment'))
const AdminFeeReports = lazy(() => import('./pages/admin/AdminFeeReports'))
const AdminFeesSquare = lazy(() => import('./pages/admin/AdminFeesSquare'))
const AdminFeesXero = lazy(() => import('./pages/admin/AdminFeesXero'))
const AdminMembershipTypes = lazy(() => import('./pages/admin/AdminMembershipTypes'))
const AdminCommittee = lazy(() => import('./pages/admin/AdminCommittee'))
const MeetingRoom = lazy(() => import('./pages/admin/MeetingRoom'))
const AdminVolunteers = lazy(() => import('./pages/admin/AdminVolunteers'))
const AdminRoles = lazy(() => import('./pages/admin/AdminRoles'))
const AdminActivities = lazy(() => import('./pages/admin/AdminActivities'))
const AdminQualifications = lazy(() => import('./pages/admin/AdminQualifications'))
const AdminEvents = lazy(() => import('./pages/admin/AdminEvents'))
const AdminAssets = lazy(() => import('./pages/admin/AdminAssets'))
const AdminMemberPortal = lazy(() => import('./pages/admin/AdminMemberPortal'))
const AdminClubDiary = lazy(() => import('./pages/admin/AdminClubDiary'))
const BetterMerchHome = lazy(() => import('./pages/admin/bettermerch/BetterMerchHome'))
const MerchStock = lazy(() => import('./pages/admin/bettermerch/MerchStock'))
const MerchDashboard = lazy(() => import('./pages/admin/bettermerch/MerchDashboard'))
const MerchActivity = lazy(() => import('./pages/admin/bettermerch/MerchActivity'))
const MerchReports = lazy(() => import('./pages/admin/bettermerch/MerchReports'))
const MerchSquare = lazy(() => import('./pages/admin/bettermerch/MerchSquare'))
const MerchOrders = lazy(() => import('./pages/admin/bettermerch/MerchOrders'))
const TeamwearHome = lazy(() => import('./pages/admin/teamwear/TeamwearHome'))
const TeamwearCampaign = lazy(() => import('./pages/admin/teamwear/TeamwearCampaign'))
const BetterCrmHome = lazy(() => import('./pages/admin/bettercrm/BetterCrmHome'))
const BetterCrmTracker = lazy(() => import('./pages/admin/bettercrm/BetterCrmTracker'))
const BetterCrmPeople = lazy(() => import('./pages/admin/bettercrm/BetterCrmPeople'))
const SuperCrm = lazy(() => import('./pages/admin/SuperCrm'))
const SuperCrmTargets = lazy(() => import('./pages/admin/SuperCrmTargets'))
const SuperCrmAutomation = lazy(() => import('./pages/admin/SuperCrmAutomation'))
const SuperEngagementParams = lazy(() => import('./pages/admin/SuperEngagementParams'))
const SalesWorkspace = lazy(() => import('./pages/admin/SalesWorkspace'))
const SalesFollowUps = lazy(() => import('./pages/admin/SalesFollowUps'))
const SalesPerformance = lazy(() => import('./pages/admin/SalesPerformance'))
const SalesCommissions = lazy(() => import('./pages/admin/SalesCommissions'))
const SalesLists = lazy(() => import('./pages/admin/SalesLists'))
const SalesManagement = lazy(() => import('./pages/admin/SalesManagement'))
const SuperWizardClubs = lazy(() => import('./pages/admin/SuperWizardClubs'))
const AdminSponsors = lazy(() => import('./pages/admin/AdminSponsors'))
const AdminPlayerCards = lazy(() => import('./pages/admin/AdminPlayerCards'))
const AdminPlayerDashboard = lazy(() => import('./pages/admin/AdminPlayerDashboard'))
const AdminPlayerRegistrations = lazy(() => import('./pages/admin/AdminPlayerRegistrations'))
const AdminClubRoom = lazy(() => import('./pages/admin/AdminClubRoom'))
const ClubRoomPlayer = lazy(() => import('./pages/admin/ClubRoomPlayer'))
const AdminSocialPost = lazy(() => import('./pages/admin/AdminSocialPost'))
const AdminPerformanceTracker = lazy(() => import('./pages/admin/AdminPerformanceTracker'))
const AdminSeasonReview = lazy(() => import('./pages/admin/AdminSeasonReview'))
const AssociationHome = lazy(() => import('./pages/admin/AssociationHome'))
const AssociationPlayers = lazy(() => import('./pages/admin/AssociationPlayers'))
const AdminYearbook = lazy(() => import('./pages/admin/AdminYearbook'))
const AdminYearbookDetail = lazy(() => import('./pages/admin/AdminYearbookDetail'))
const SuperOverview = lazy(() => import('./pages/admin/SuperOverview'))
const SuperHub = lazy(() => import('./pages/admin/SuperHub'))
const SuperClubs = lazy(() => import('./pages/admin/SuperClubs'))
const SuperClubMerge = lazy(() => import('./pages/admin/SuperClubMerge'))
const SuperAssociationWorkspaces = lazy(() => import('./pages/admin/SuperAssociationWorkspaces'))
const SuperClubLinks = lazy(() => import('./pages/admin/SuperClubLinks'))
const SuperPrivacyRequests = lazy(() => import('./pages/admin/SuperPrivacyRequests'))
const SuperUsers = lazy(() => import('./pages/admin/SuperUsers'))
const SuperOnboarding = lazy(() => import('./pages/admin/SuperOnboarding'))
const SuperUnpauseRequests = lazy(() => import('./pages/admin/SuperUnpauseRequests'))
const SuperBackups = lazy(() => import('./pages/admin/SuperBackups'))
const SuperCoupons = lazy(() => import('./pages/admin/SuperCoupons'))
const SuperDiscountReport = lazy(() => import('./pages/admin/SuperDiscountReport'))
const SuperRevenues = lazy(() => import('./pages/admin/SuperRevenues'))
const SuperWizardAnalytics = lazy(() => import('./pages/admin/SuperWizardAnalytics'))
const SuperSelfServeTrial = lazy(() => import('./pages/admin/SuperSelfServeTrial'))
const SuperMetaAds = lazy(() => import('./pages/admin/SuperMetaAds'))
const SuperFantasyCompetitions = lazy(() => import('./pages/admin/SuperFantasyCompetitions'))
const SuperLoginAttempts = lazy(() => import('./pages/admin/SuperLoginAttempts'))
const SuperTrialSummary = lazy(() => import('./pages/admin/SuperTrialSummary'))
const SuperModuleRequests = lazy(() => import('./pages/admin/SuperModuleRequests'))
const SuperCommsLimits = lazy(() => import('./pages/admin/SuperCommsLimits'))
const SuperMarketing = lazy(() => import('./pages/admin/SuperMarketing'))
const SuperAnnounce = lazy(() => import('./pages/admin/SuperAnnounce'))
const SuperBroadcasts = lazy(() => import('./pages/admin/SuperBroadcasts'))
const SuperProductUpdates = lazy(() => import('./pages/admin/SuperProductUpdates'))
const KlubproMigration = lazy(() => import('./pages/admin/klubpro/KlubproMigration'))
const BetterSelectHome = lazy(() => import('./pages/admin/betterselect/BetterSelectHome'))
const BsPlayers = lazy(() => import('./pages/admin/betterselect/BetterSelectPlayers'))
const BsFixtures = lazy(() => import('./pages/admin/betterselect/AdminFixtures'))
const BsTeams = lazy(() => import('./pages/admin/betterselect/AdminTeams'))
const BsAvailability = lazy(() => import('./pages/admin/betterselect/AdminAvailability'))
const BsSelection = lazy(() => import('./pages/admin/betterselect/AdminSelection'))
const BsSelectionOverview = lazy(() => import('./pages/admin/betterselect/AdminSelectionOverview'))
const BsSelectionDraftTable = lazy(() => import('./pages/admin/betterselect/AdminSelectionDraftTable'))
const BsAuditHistory = lazy(() => import('./pages/admin/betterselect/AuditHistory'))
const BsPastLineups = lazy(() => import('./pages/admin/betterselect/PastLineups'))
const BsLadders = lazy(() => import('./pages/admin/betterselect/AdminLadders'))
const BsNets = lazy(() => import('./pages/admin/betterselect/Nets'))
const BsNetSession = lazy(() => import('./pages/admin/betterselect/NetSession'))
const BsRotation = lazy(() => import('./pages/admin/betterselect/Rotation'))
const BsRotationGroup = lazy(() => import('./pages/admin/betterselect/RotationGroup'))
const BsRotationPrint = lazy(() => import('./pages/admin/betterselect/rotation/RotationPrint'))
const BsNetPrint = lazy(() => import('./pages/admin/betterselect/NetPrint'))
const BsVotes = lazy(() => import('./pages/admin/betterselect/AdminVotes'))
const BsRules = lazy(() => import('./pages/admin/betterselect/AdminSelectionRules'))
const BsSettings = lazy(() => import('./pages/admin/betterselect/AdminSelectSettings'))
const BsFines = lazy(() => import('./pages/admin/betterselect/AdminFines'))
const BetterIQHome = lazy(() => import('./pages/admin/betteriq/BetterIQHome'))
const IqOpposition = lazy(() => import('./pages/admin/betteriq/OppositionScout'))
const IqOppositionPlayer = lazy(() => import('./pages/admin/betteriq/OppositionPlayer'))
const IqSelection = lazy(() => import('./pages/admin/betteriq/SelectionAnalysis'))
const IqTrends = lazy(() => import('./pages/admin/betteriq/PlayerTrends'))
const IqTeammates = lazy(() => import('./pages/admin/betteriq/Teammates'))
const IqPlayerHub = lazy(() => import('./pages/admin/betteriq/PlayerHub'))
const IqAsk = lazy(() => import('./pages/admin/betteriq/AskIQ'))
const IqTeam = lazy(() => import('./pages/admin/betteriq/TeamAnalysis'))
const IqReview = lazy(() => import('./pages/admin/betteriq/MatchReview'))
const IqPreview = lazy(() => import('./pages/admin/betteriq/MatchPreview'))
const IqCheatSheet = lazy(() => import('./pages/admin/betteriq/CheatSheet'))
// BetterFantasyCricket (admin surface)
const FantasyHome = lazy(() => import('./pages/admin/fantasy/FantasyHome'))
const FantasySettings = lazy(() => import('./pages/admin/fantasy/FantasySettings'))
const FantasyScoring = lazy(() => import('./pages/admin/fantasy/FantasyScoring'))
const FantasyPool = lazy(() => import('./pages/admin/fantasy/FantasyPool'))
const FantasyPrices = lazy(() => import('./pages/admin/fantasy/FantasyPrices'))
const FantasyWinners = lazy(() => import('./pages/admin/fantasy/FantasyWinners'))
const FantasyPlayers = lazy(() => import('./pages/admin/fantasy/FantasyPlayers'))
const FantasyLeagues = lazy(() => import('./pages/admin/fantasy/FantasyLeagues'))

// BetterAdmin umbrella (BetterFees + BetterComms + future BetterMerch)
// BetterSocials umbrella (Website + Post Designer)
const BetterSocialsHome = lazy(() => import('./pages/admin/BetterSocialsHome'))
// Emails is one master-detail screen on two URLs: the list, and the list with
// one email open beside it. /admin/comms/:id is unchanged as a deep link.
const CommsCampaigns = lazy(() => import('./pages/admin/bettercomms/CommsCampaigns'))
const CommsContacts = lazy(() => import('./pages/admin/bettercomms/CommsContacts'))
const CommsTemplates = lazy(() => import('./pages/admin/bettercomms/CommsTemplates'))
const CommsSettings = lazy(() => import('./pages/admin/bettercomms/CommsSettings'))
const CommsSequences = lazy(() => import('./pages/admin/bettercomms/CommsSequences'))

// Public club pages — lazy loaded (not needed for marketing visitors)
const Dashboard = lazy(() => import('./pages/Dashboard'))
const Players = lazy(() => import('./pages/Players'))
const PlayerProfile = lazy(() => import('./pages/PlayerProfile'))
const PlayerComparison = lazy(() => import('./pages/PlayerComparison'))
const Leaderboard = lazy(() => import('./pages/Leaderboard'))
const Records = lazy(() => import('./pages/Records'))
const Premierships = lazy(() => import('./pages/Premierships'))
const HonourBoard = lazy(() => import('./pages/HonourBoard'))
const Ladders = lazy(() => import('./pages/Ladders'))
const ShareCard = lazy(() => import('./pages/ShareCard'))
const StatLab = lazy(() => import('./pages/StatLab'))
const Yearbook = lazy(() => import('./pages/Yearbook'))
const GamesPage = lazy(() => import('./pages/GamesPage'))
const CompetitionsPage = lazy(() => import('./pages/CompetitionsPage'))
const FixturesPage = lazy(() => import('./pages/FixturesPage'))
const LineupsPage = lazy(() => import('./pages/LineupsPage'))
const MatchScorecard = lazy(() => import('./pages/MatchScorecard'))
const ClubInactive = lazy(() => import('./pages/ClubInactive'))
const Onboard = lazy(() => import('./pages/Onboard'))

// Front-end Website (public club site) — lazy loaded
const WebsiteHome = lazy(() => import('./pages/website/WebsiteHome'))
const WebsiteNews = lazy(() => import('./pages/website/WebsiteNews'))
const WebsiteArticle = lazy(() => import('./pages/website/WebsiteArticle'))
const WebsitePage = lazy(() => import('./pages/website/WebsitePage'))
const WebsiteHonours = lazy(() => import('./pages/website/WebsiteHonours'))
const WebsiteCommittee = lazy(() => import('./pages/website/WebsiteCommittee'))
const WebsiteGallery = lazy(() => import('./pages/website/WebsiteGallery'))
const AdminWebsite = lazy(() => import('./pages/admin/website/AdminWebsite'))

// Public, login-free self-service availability (BetterSelect magic link + PIN)
const PublicAvailability = lazy(() => import('./pages/PublicAvailability'))
const PublicVoting = lazy(() => import('./pages/PublicVoting'))
const TeaserPreview = lazy(() => import('./pages/marketing/TeaserPreview'))
const TeaserCard = lazy(() => import('./pages/marketing/TeaserCard'))
const TeaserDashboardCapture = lazy(() => import('./pages/marketing/TeaserPreview').then((m) => ({ default: m.TeaserDashboardCapture })))
// Public, login-free net check-in — the QR code on the fence and the NFC tag
// beside it hold this same URL.
const PublicNetCheckIn = lazy(() => import('./pages/PublicNetCheckIn'))
const PublicRotation = lazy(() => import('./pages/PublicRotation'))
const PublicClubRoom = lazy(() => import('./pages/PublicClubRoom'))
// Public, login-free fantasy play (BetterFantasyCricket magic link + PIN)
const PublicFantasy = lazy(() => import('./pages/PublicFantasy'))
// Public, login-free event registration (Events/Ticketing — event-id link)
const PublicEventRegister = lazy(() => import('./pages/PublicEventRegister'))
// Public, login-free member self-service portal (emailed magic link)
const PublicMemberPortal = lazy(() => import('./pages/PublicMemberPortal'))
// Public, login-free merch storefront
const PublicMerchStore = lazy(() => import('./pages/PublicMerchStore'))

// A redirect that keeps the query string, so an old link with ?date= still lands on that day.
function RedirectKeepingSearch({ to }) {
  const { search } = useLocation()
  return <Navigate to={`${to}${search}`} replace />
}

const PageLoader = () => (
  <div className="flex justify-center py-24">
    <LoadingSpinner size="lg" />
  </div>
)

// Legacy /:clubSlug/dashboard → canonical /:clubSlug
function DashboardRedirect() {
  const { clubSlug } = useParams()
  return <Navigate to={`/${clubSlug}`} replace />
}

// Multi-sport: when this build is an AFL silo (VITE_SPORT=afl, the
// bs-afl-frontend service), mount the AFL app tree instead of the cricket
// one. import.meta.env.VITE_SPORT is statically replaced at build time, so
// the cricket bundle carries none of the AFL pages and vice versa — see
// docs/afl-betterstats-plan.md.
const AflApp = lazy(() => import('./afl/AflApp'))

export default function App() {
  if (import.meta.env.VITE_SPORT === 'afl') {
    return (
      <Suspense fallback={<PageLoader />}>
        <AflApp />
      </Suspense>
    )
  }
  return (
    <AuthProvider>
      <ThemeProvider>
      <ToastProvider>
      <ErrorBoundary>
      <div className="min-h-screen bg-pb-bg">
        <ScrollToTop />
        <PageViewBeacon />
        <HeartbeatBeacon />
        <ClubCTABar />
        <FaviconManager />
        <ConditionalNavbar />
        <SectionBanner />
        <Suspense fallback={<PageLoader />}>
        <Routes>
          {/* Marketing site */}
          <Route path="/" element={<Landing />} />
          <Route path="/overview" element={<Overview />} />
          <Route path="/features" element={<Features />} />
          <Route path="/pricing" element={<Pricing />} />
          <Route path="/compare" element={<Compare />} />
          <Route path="/modules" element={<Modules />} />
          {/* Legacy module slug → BetterAdmin umbrella */}
          <Route path="/modules/betterfees" element={<Navigate to="/modules/betteradmin" replace />} />
          <Route path="/modules/:slug" element={<ModuleDetail />} />
          <Route path="/about" element={<About />} />
          <Route path="/contact" element={<Contact />} />
          <Route path="/trial" element={<Trial />} />
          {/* Webinar registration — the Meta campaign's destination. Fires the
              CompleteRegistration pixel the ad set optimises for, which cannot
              fire on StreamYard's own domain. Turns itself into the recording
              page after the event (src/data/webinar.js). */}
          <Route path="/demo" element={<Demo />} />
          <Route path="/faq" element={<FAQ />} />
          <Route path="/terms" element={<Terms />} />
          <Route path="/privacy" element={<Privacy />} />
          <Route path="/blog" element={<Blog />} />
          <Route path="/blog/:slug" element={<BlogPost />} />
          <Route path="/videos" element={<Videos />} />
          <Route path="/videos/:slug" element={<VideoDetail />} />

          {/* Auth */}
          <Route path="/login" element={<Login />} />

          {/* BetterScout's read-only public share link — no login, no
              ScoutAuthProvider, deliberately NOT nested inside ScoutApp
              below. The token itself is the credential. */}
          <Route path="/betterscout/share/:token" element={<ScoutPublicShare />} />
          <Route path="/betterscout/share-compare/:token" element={<ScoutShareComparison />} />

          {/* BetterScout — a completely separate tenant type/login (Scout
              Org, not a club Organisation), living inside this same app.
              ScoutApp is a pathless layout route: it scopes ScoutAuthProvider
              to just these routes with no URL segment of its own. The bare
              /betterscout redirect matters because /:clubSlug below would
              otherwise be the next-best match and render "club not found". */}
          <Route element={<ScoutApp />}>
            <Route path="/betterscout" element={<Navigate to="/betterscout/app" replace />} />
            <Route path="/betterscout/login" element={<ScoutLogin />} />
            {/* Every /betterscout/app/* screen is now the flat, self-wrapping-
                layout pattern every other Better module uses — each page
                wraps <ScoutModuleLayout> itself and passes its own title/
                caption/filters/stats/actions. ScoutLayout's nested-Outlet
                wrapper is retired now that nothing mounts through it. */}
            <Route path="/betterscout/app" element={<ScoutProtectedRoute><ScoutOverview /></ScoutProtectedRoute>} />
            <Route path="/betterscout/app/discover" element={<ScoutProtectedRoute><ScoutDiscover /></ScoutProtectedRoute>} />
            <Route path="/betterscout/app/search" element={<ScoutProtectedRoute><ScoutSearch /></ScoutProtectedRoute>} />
            <Route path="/betterscout/app/hot-form" element={<ScoutProtectedRoute><ScoutHotForm /></ScoutProtectedRoute>} />
            <Route path="/betterscout/app/settings" element={<ScoutProtectedRoute><ScoutSettings /></ScoutProtectedRoute>} />
            <Route path="/betterscout/app/players/:id" element={<ScoutProtectedRoute><ScoutPlayerProfile /></ScoutProtectedRoute>} />
            <Route path="/betterscout/app/milestones" element={<ScoutProtectedRoute><ScoutMilestones /></ScoutProtectedRoute>} />
            <Route path="/betterscout/app/compare" element={<ScoutProtectedRoute><ScoutCompare /></ScoutProtectedRoute>} />
            <Route path="/betterscout/app/players" element={<ScoutProtectedRoute><ScoutPlayers /></ScoutProtectedRoute>} />
            <Route path="/betterscout/app/watchlists" element={<ScoutProtectedRoute><ScoutWatchlists /></ScoutProtectedRoute>} />
            <Route path="/betterscout/app/watchlists/:id" element={<ScoutProtectedRoute><ScoutWatchlistBoard /></ScoutProtectedRoute>} />
            <Route path="/betterscout/accept-invite/:token" element={<ScoutAcceptInvite />} />
          </Route>

          {/* Public self-service availability (no login — magic link + PIN) */}
          {/* The player dashboard. /avail is the address players already have pinned in group chats and on posters, so it stays
              as an alias that moves on to the same page at its new address. */}
          <Route path="/playerdash/:token/*" element={<PublicAvailability />} />
          <Route path="/avail/:token/*" element={<LegacyAvailRedirect />} />
          <Route path="/vote/:token" element={<PublicVoting />} />
          <Route path="/preview/:token" element={<TeaserPreview />} />
          {/* The picture the renderer screenshots; see TeaserCard.jsx. */}
          <Route path="/preview/:token/card/:fmt" element={<TeaserCard />} />
          {/* The email picture: the season page in capture mode (TeaserPreview.jsx). */}
          <Route path="/preview/:token/dashboard" element={<TeaserDashboardCapture />} />
          {/* Public net check-in (no login — QR code / NFC tag + optional PIN) */}
          <Route path="/nets-checkin/:token" element={<PublicNetCheckIn />} />
          <Route path="/rotation/:token" element={<PublicRotation />} />
          <Route path="/room/:token" element={<PublicClubRoom />} />
          {/* Public fantasy play (no login — magic link + PIN) */}
          <Route path="/fantasy/:token" element={<PublicFantasy />} />
          {/* Public event registration (no login — event-id link) */}
          <Route path="/events/:eventId" element={<PublicEventRegister />} />
          {/* Public member self-service portal (no login — emailed magic link) */}
          <Route path="/portal/:slug" element={<PublicMemberPortal />} />
          {/* Public merch storefront (no login) */}
          <Route path="/shop/:slug" element={<PublicMerchStore />} />

          {/* Admin (protected) */}
          <Route path="/admin" element={<ProtectedRoute><AssociationRedirect><AdminDashboard /></AssociationRedirect></ProtectedRoute>} />
          <Route path="/admin/betterstats" element={<ProtectedRoute requireCore><BetterStatsHome /></ProtectedRoute>} />
          <Route path="/admin/betterstats/:group" element={<ProtectedRoute requireCore><BetterStatsHome /></ProtectedRoute>} />
          {/* BetterAdmin — the merged back office. Today is its front door;
              every other tool kept the URL it already had (see
              components/admin/BetterClubhouseLayout.jsx for the merged nav). */}
          <Route path="/admin/clubhouse" element={<ProtectedRoute><ClubhouseToday /></ProtectedRoute>} />
          {/* The segment editor's own URL is /admin/comms/segments, below. This
              one is kept live only so an existing bookmark still lands. */}
          <Route path="/admin/clubhouse/audiences" element={<Navigate to="/admin/comms/segments" replace />} />
          <Route path="/admin/clubhouse/integrations" element={<ProtectedRoute><ClubhouseIntegrations /></ProtectedRoute>} />
          <Route path="/admin/clubhouse/payments" element={<ProtectedRoute><ClubhousePayments /></ProtectedRoute>} />
          <Route path="/admin/clubhouse/payments/report" element={<ProtectedRoute><ClubhousePaymentsReport /></ProtectedRoute>} />
          <Route path="/admin/clubhouse/payments/deposits" element={<ProtectedRoute><ClubhouseDeposits /></ProtectedRoute>} />
          <Route path="/admin/clubhouse/reports" element={<ProtectedRoute><ClubhouseReports /></ProtectedRoute>} />
          <Route path="/admin/clubhouse/settings" element={<ProtectedRoute><ClubhouseSettings /></ProtectedRoute>} />
          <Route path="/admin/clubhouse/directory" element={<ProtectedRoute><ClubManagerApp initialScreen="directory" /></ProtectedRoute>} />
          <Route path="/admin/clubhouse/roster" element={<ProtectedRoute><ClubManagerApp initialScreen="roster" /></ProtectedRoute>} />
          <Route path="/admin/clubhouse/areas-roles" element={<ProtectedRoute><ClubManagerApp initialScreen="setup" /></ProtectedRoute>} />
          <Route path="/admin/clubhouse/role-programs" element={<ProtectedRoute><ClubManagerApp initialScreen="role_programs" /></ProtectedRoute>} />
          {/* BetterCricket's own directory, shown in place of the club Directory
              while a super admin is acting as the outreach org. requireRole is
              the real gate — the nav item only appears in internal mode, but a
              typed URL must be refused too. */}
          <Route path="/admin/clubhouse/internal/directory" element={<ProtectedRoute requireRole="super_admin"><ClubManagerApp initialScreen="internal_directory" /></ProtectedRoute>} />
          {/* The full editors behind the read-only BetterAdmin screens. They lost
              their routes when the redesign screens took /admin/committee,
              /admin/events and friends, which left their CRUD unreachable.
              Each viewer links here until the two are folded together. */}
          <Route path="/admin/clubhouse/committee/manage" element={<ProtectedRoute><AdminCommittee /></ProtectedRoute>} />
          {/* The live meeting screen — the agenda is the spine and everything
              raised attaches to the item being discussed. */}
          <Route path="/admin/clubhouse/committee/meeting/:meetingId" element={<ProtectedRoute><MeetingRoom /></ProtectedRoute>} />
          <Route path="/admin/clubhouse/events/manage" element={<ProtectedRoute><AdminEvents /></ProtectedRoute>} />
          <Route path="/admin/clubhouse/facilities/manage" element={<ProtectedRoute><AdminAssets /></ProtectedRoute>} />
          <Route path="/admin/clubhouse/diary/manage" element={<ProtectedRoute><AdminClubDiary /></ProtectedRoute>} />
          {/* Families moved back into BetterStats (/admin/families); the old
              BetterAdmin URL redirects so bookmarks and links still land. */}
          <Route path="/admin/clubhouse/directory/families" element={<Navigate to="/admin/families" replace />} />
          <Route path="/admin/clubhouse/directory/qualifications" element={<ProtectedRoute><AdminQualifications /></ProtectedRoute>} />
          <Route path="/admin/clubhouse/directory/volunteers" element={<ProtectedRoute><AdminVolunteers /></ProtectedRoute>} />
          {/* Old entry points, kept so bookmarks and links still land somewhere. */}
          <Route path="/admin/betteradmin" element={<Navigate to="/admin/clubhouse" replace />} />
          <Route path="/admin/betterclub" element={<Navigate to="/admin/clubhouse" replace />} />
          <Route path="/admin/betterclub/roster" element={<Navigate to="/admin/clubhouse/roster" replace />} />
          {/* The segment editor lives at the URL its menu item names. Today
              deep-links here too, carrying a preset in router state. */}
          <Route path="/admin/comms/segments" element={<ProtectedRoute requireModule="comms"><ClubhouseSegments /></ProtectedRoute>} />
          <Route path="/admin/setup" element={<ProtectedRoute requireActivePlan><SetupWizard /></ProtectedRoute>} />
          <Route path="/admin/setup/:stepKey" element={<ProtectedRoute requireActivePlan><SetupWizard /></ProtectedRoute>} />
          <Route path="/admin/players" element={<ProtectedRoute requireCore><AdminPlayers /></ProtectedRoute>} />
          <Route path="/admin/players/import" element={<ProtectedRoute requireCore><AdminPlayerImport /></ProtectedRoute>} />
          <Route path="/admin/games" element={<ProtectedRoute requireCore><AdminGames /></ProtectedRoute>} />
          <Route path="/admin/seasons" element={<ProtectedRoute requireCore><AdminSeasons /></ProtectedRoute>} />
          <Route path="/admin/awards" element={<ProtectedRoute requireCore><AdminAwards /></ProtectedRoute>} />
          <Route path="/admin/award-definitions" element={<ProtectedRoute requireCore><AdminAwardDefinitions /></ProtectedRoute>} />
          <Route path="/admin/merge" element={<ProtectedRoute requireCore><AdminMerge /></ProtectedRoute>} />
          <Route path="/admin/families" element={<ProtectedRoute requireCore><AdminFamilies /></ProtectedRoute>} />
          <Route path="/admin/committee" element={<ProtectedRoute><ClubManagerApp initialScreen="committee" /></ProtectedRoute>} />
          <Route path="/admin/volunteers" element={<ProtectedRoute><ClubManagerApp initialScreen="directory" /></ProtectedRoute>} />
          <Route path="/admin/roles" element={<ProtectedRoute><ClubManagerApp initialScreen="setup" /></ProtectedRoute>} />
          <Route path="/admin/activities" element={<ProtectedRoute><ClubManagerApp initialScreen="setup" /></ProtectedRoute>} />
          <Route path="/admin/qualifications" element={<ProtectedRoute><ClubManagerApp initialScreen="directory" /></ProtectedRoute>} />
          <Route path="/admin/events" element={<ProtectedRoute><ClubManagerApp initialScreen="events" /></ProtectedRoute>} />
          <Route path="/admin/assets" element={<ProtectedRoute><ClubManagerApp initialScreen="facilities" /></ProtectedRoute>} />
          <Route path="/admin/member-portal" element={<ProtectedRoute requireRole="super_admin"><AdminMemberPortal /></ProtectedRoute>} />
          <Route path="/admin/club-diary" element={<ProtectedRoute><ClubManagerApp initialScreen="diary" /></ProtectedRoute>} />
          <Route path="/admin/grades" element={<ProtectedRoute requireCore><AdminGrades /></ProtectedRoute>} />
          <Route path="/admin/opposition" element={<ProtectedRoute requireCore><AdminVenues key="opposition" defaultTab="opposition" /></ProtectedRoute>} />
          <Route path="/admin/venues" element={<ProtectedRoute requireCore><AdminVenues key="venues" defaultTab="missing" /></ProtectedRoute>} />
          <Route path="/admin/captains" element={<ProtectedRoute requireCore><AdminCaptains /></ProtectedRoute>} />
          <Route path="/admin/fill-ins" element={<ProtectedRoute requireCore><AdminFillIns /></ProtectedRoute>} />
          <Route path="/admin/sync" element={<ProtectedRoute requireCore><AdminSync /></ProtectedRoute>} />
          <Route path="/admin/partnerships" element={<ProtectedRoute requireCore><AdminPartnershipRecords /></ProtectedRoute>} />
          <Route path="/admin/premierships" element={<ProtectedRoute requireCore><AdminPremierships /></ProtectedRoute>} />
          <Route path="/admin/manual-entries" element={<ProtectedRoute requireCore><AdminManualEntries /></ProtectedRoute>} />
          <Route path="/admin/player-games" element={<ProtectedRoute requireCore><AdminPlayerGames /></ProtectedRoute>} />
          <Route path="/admin/player-games/:playerId" element={<ProtectedRoute requireCore><AdminPlayerGames /></ProtectedRoute>} />
          <Route path="/admin/card-review" element={<ProtectedRoute requireCore><AdminCardReview /></ProtectedRoute>} />
          <Route path="/admin/card-review/match/:matchId" element={<ProtectedRoute requireCore><AdminCardReviewMatch /></ProtectedRoute>} />
          <Route path="/admin/card-review/doubles" element={<ProtectedRoute requireCore><AdminCardReviewDoubles /></ProtectedRoute>} />
          <Route path="/admin/card-review/history" element={<ProtectedRoute requireCore><AdminCardReviewHistory /></ProtectedRoute>} />
          <Route path="/admin/card-review/find" element={<ProtectedRoute requireCore><AdminCardReviewFind /></ProtectedRoute>} />
          <Route path="/admin/card-review/:group" element={<ProtectedRoute requireCore><AdminCardReviewList /></ProtectedRoute>} />
          <Route path="/admin/upload-scorecard" element={<ProtectedRoute requireCore><AdminScorecardUpload /></ProtectedRoute>} />
          <Route path="/admin/import" element={<ProtectedRoute requireCore><AdminImport /></ProtectedRoute>} />
          <Route path="/admin/milestones" element={<ProtectedRoute requireCore><AdminMilestones /></ProtectedRoute>} />
          <Route path="/admin/activity" element={<ProtectedRoute requireActivePlan><AdminActivityLog /></ProtectedRoute>} />
          <Route path="/admin/changelog" element={<ProtectedRoute><AdminChangelog /></ProtectedRoute>} />
          <Route path="/admin/users" element={<ProtectedRoute><AdminUsers /></ProtectedRoute>} />
          <Route path="/admin/reports" element={<ProtectedRoute requireCore><AdminReports /></ProtectedRoute>} />
          <Route path="/admin/fees" element={<ProtectedRoute requireModule="fees"><AdminFeesMembers /></ProtectedRoute>} />
          <Route path="/admin/fees/schedule" element={<ProtectedRoute requireModule="fees"><AdminFeeSchedule /></ProtectedRoute>} />
          <Route path="/admin/fees/payments" element={<ProtectedRoute requireModule="fees"><AdminFeePayments /></ProtectedRoute>} />
          <Route path="/admin/fees/payments/import" element={<ProtectedRoute requireModule="fees"><AdminFeePaymentImport /></ProtectedRoute>} />
          <Route path="/admin/fees/payments/bulk" element={<ProtectedRoute requireModule="fees"><AdminFeeBulkPayment /></ProtectedRoute>} />
          <Route path="/admin/fees/reports" element={<ProtectedRoute requireModule="fees"><AdminFeeReports /></ProtectedRoute>} />
          <Route path="/admin/fees/square" element={<ProtectedRoute requireModule="fees"><AdminFeesSquare /></ProtectedRoute>} />
          <Route path="/admin/fees/xero" element={<ProtectedRoute requireModule="fees"><AdminFeesXero /></ProtectedRoute>} />
          <Route path="/admin/fees/membership-types" element={<ProtectedRoute requireModule="fees"><AdminMembershipTypes /></ProtectedRoute>} />
          <Route path="/admin/fees/member/:memberId" element={<ProtectedRoute requireModule="fees"><AdminFeeMemberDetail /></ProtectedRoute>} />
          <Route path="/admin/merch" element={<ProtectedRoute requireModule="merch"><BetterMerchHome /></ProtectedRoute>} />
          <Route path="/admin/merch/stock" element={<ProtectedRoute requireModule="merch"><MerchStock /></ProtectedRoute>} />
          <Route path="/admin/merch/dashboard" element={<ProtectedRoute requireModule="merch"><MerchDashboard /></ProtectedRoute>} />
          {/* Equipment is an asset, not stock (migration 279). The register is
              one thing now and lives in core Facilities & Assets, so the old
              Stock URL redirects rather than 404ing on a bookmark. */}
          <Route path="/admin/merch/equipment" element={<Navigate to="/admin/assets" replace />} />
          <Route path="/admin/merch/activity" element={<ProtectedRoute requireModule="merch"><MerchActivity /></ProtectedRoute>} />
          <Route path="/admin/merch/reports" element={<ProtectedRoute requireModule="merch"><MerchReports /></ProtectedRoute>} />
          <Route path="/admin/merch/square" element={<ProtectedRoute requireModule="merch"><MerchSquare /></ProtectedRoute>} />
          <Route path="/admin/merch/orders" element={<ProtectedRoute requireModule="merch"><MerchOrders /></ProtectedRoute>} />
          <Route path="/admin/teamwear" element={<ProtectedRoute requireModule="merch"><TeamwearHome /></ProtectedRoute>} />
          <Route path="/admin/teamwear/campaigns/:id" element={<ProtectedRoute requireModule="merch"><TeamwearCampaign /></ProtectedRoute>} />
          <Route path="/admin/crm" element={<ProtectedRoute requireModule="crm"><BetterCrmHome /></ProtectedRoute>} />
          <Route path="/admin/crm/people" element={<ProtectedRoute requireModule="crm"><BetterCrmPeople /></ProtectedRoute>} />
          <Route path="/admin/crm/:pipelineId" element={<ProtectedRoute requireModule="crm"><BetterCrmTracker /></ProtectedRoute>} />
          <Route path="/admin/super/crm" element={<ProtectedRoute requireRole="super_admin"><SuperCrm /></ProtectedRoute>} />
          <Route path="/admin/super/crm/revenues" element={<ProtectedRoute requireRole="super_admin"><SuperRevenues /></ProtectedRoute>} />
          <Route path="/admin/super/crm/targets" element={<ProtectedRoute requireRole="super_admin"><SuperCrmTargets /></ProtectedRoute>} />
          <Route path="/admin/super/crm/automation" element={<ProtectedRoute requireRole="super_admin"><SuperCrmAutomation /></ProtectedRoute>} />
          <Route path="/admin/super/crm/engagement-params" element={<ProtectedRoute requireRole="super_admin"><SuperEngagementParams /></ProtectedRoute>} />
          <Route path="/admin/super/crm/wizard-clubs" element={<ProtectedRoute requireRole="super_admin"><SuperWizardClubs /></ProtectedRoute>} />
          {/* Sales Workspace is the ONLY page a 'sales' role account can reach
              (see ProtectedRoute.jsx's own note) — Follow-ups, Performance and
              Sales Lists stay super-admin-only management surfaces. */}
          <Route path="/admin/super/crm/workspace" element={<ProtectedRoute requireRole={["super_admin", "sales"]}><SalesWorkspace /></ProtectedRoute>} />
          <Route path="/admin/super/crm/follow-ups" element={<ProtectedRoute requireRole="super_admin"><SalesFollowUps /></ProtectedRoute>} />
          <Route path="/admin/super/crm/performance" element={<ProtectedRoute requireRole="super_admin"><SalesPerformance /></ProtectedRoute>} />
          <Route path="/admin/super/crm/commissions" element={<ProtectedRoute requireRole="super_admin"><SalesCommissions /></ProtectedRoute>} />
          <Route path="/admin/super/crm/sales-lists" element={<ProtectedRoute requireRole="super_admin"><SalesLists /></ProtectedRoute>} />
          <Route path="/admin/super/crm/sales-management" element={<ProtectedRoute requireRole="super_admin"><SalesManagement /></ProtectedRoute>} />
          <Route path="/admin/fantasy" element={<ProtectedRoute requireModule="fantasy"><FantasyHome /></ProtectedRoute>} />
          <Route path="/admin/fantasy/settings" element={<ProtectedRoute requireModule="fantasy"><FantasySettings /></ProtectedRoute>} />
          <Route path="/admin/fantasy/scoring" element={<ProtectedRoute requireModule="fantasy"><FantasyScoring /></ProtectedRoute>} />
          <Route path="/admin/fantasy/pool" element={<ProtectedRoute requireModule="fantasy"><FantasyPool /></ProtectedRoute>} />
          <Route path="/admin/fantasy/prices" element={<ProtectedRoute requireModule="fantasy"><FantasyPrices /></ProtectedRoute>} />
          <Route path="/admin/fantasy/winners" element={<ProtectedRoute requireModule="fantasy"><FantasyWinners /></ProtectedRoute>} />
          <Route path="/admin/fantasy/players" element={<ProtectedRoute requireModule="fantasy"><FantasyPlayers /></ProtectedRoute>} />
          <Route path="/admin/fantasy/leagues" element={<ProtectedRoute requireModule="fantasy"><FantasyLeagues /></ProtectedRoute>} />
          <Route path="/admin/settings" element={<ProtectedRoute requireActivePlan><AdminSettings /></ProtectedRoute>} />
          <Route path="/admin/account" element={<ProtectedRoute><AdminAccount /></ProtectedRoute>} />
          {/* Any admin may choose what reaches their own inbox; the club-wide
              half of the screen is gated on MANAGE_SETTINGS inside the page and
              on the server, so the route itself needs no capability. */}
          <Route path="/admin/notifications" element={<ProtectedRoute><AdminNotifications /></ProtectedRoute>} />
          <Route path="/admin/sponsors" element={<ProtectedRoute requireCore><AdminSponsors /></ProtectedRoute>} />
          <Route path="/admin/player-cards" element={<ProtectedRoute requireCore><AdminPlayerCards /></ProtectedRoute>} />
          <Route path="/admin/player-dashboard" element={<ProtectedRoute requireCore><AdminPlayerDashboard /></ProtectedRoute>} />
          <Route path="/admin/player-registrations" element={<ProtectedRoute requireCore><AdminPlayerRegistrations /></ProtectedRoute>} />
          <Route path="/admin/club-room" element={<ProtectedRoute requireCore><AdminClubRoom /></ProtectedRoute>} />
          {/* Standalone full-screen player, no surrounding sidebar — same pattern as
              /admin/yearbook: a club leaves this open on a TV, so a refresh must land
              straight back on the stage, not inside the app chrome. */}
          <Route path="/admin/club-room/play" element={<ProtectedRoute requireCore><ClubRoomPlayer /></ProtectedRoute>} />
          <Route path="/admin/website" element={<ProtectedRoute requireCore><AdminWebsite /></ProtectedRoute>} />
          <Route path="/admin/social-post" element={<ProtectedRoute requireModule="socials"><AdminSocialPost /></ProtectedRoute>} />
          <Route path="/admin/performance" element={<ProtectedRoute requireModule="socials"><AdminPerformanceTracker /></ProtectedRoute>} />
          <Route path="/admin/season-review" element={<ProtectedRoute requireModule="socials"><AdminSeasonReview /></ProtectedRoute>} />
          <Route path="/admin/association" element={<ProtectedRoute requireModule="socials"><AssociationHome /></ProtectedRoute>} />
          <Route path="/admin/association/players" element={<ProtectedRoute requireModule="socials"><AssociationPlayers /></ProtectedRoute>} />
          <Route path="/admin/podcast" element={<Navigate to="/admin/performance" replace />} />
          <Route path="/admin/yearbook" element={<ProtectedRoute requireCore><AdminYearbook /></ProtectedRoute>} />
          <Route path="/admin/yearbook/:seasonId" element={<ProtectedRoute requireCore><AdminYearbookDetail /></ProtectedRoute>} />
          <Route path="/admin/usage" element={<ProtectedRoute requireRole="super_admin"><AdminUsage /></ProtectedRoute>} />
          <Route path="/admin/super" element={<ProtectedRoute requireRole="super_admin"><SuperOverview /></ProtectedRoute>} />
          <Route path="/admin/super/hub/:sectionKey" element={<ProtectedRoute requireRole="super_admin"><SuperHub /></ProtectedRoute>} />
          <Route path="/admin/super/clubs" element={<ProtectedRoute requireRole="super_admin"><SuperClubs /></ProtectedRoute>} />
          <Route path="/admin/super/club-links" element={<ProtectedRoute requireRole="super_admin"><SuperClubLinks /></ProtectedRoute>} />
          <Route path="/admin/super/privacy-requests" element={<ProtectedRoute requireRole="super_admin"><SuperPrivacyRequests /></ProtectedRoute>} />
          <Route path="/admin/super/merge-clubs" element={<ProtectedRoute requireRole="super_admin"><SuperClubMerge /></ProtectedRoute>} />
          <Route path="/admin/super/association-socials" element={<ProtectedRoute requireRole="super_admin"><SuperAssociationWorkspaces /></ProtectedRoute>} />
          <Route path="/admin/super/users" element={<ProtectedRoute requireRole="super_admin"><SuperUsers /></ProtectedRoute>} />
          <Route path="/admin/super/onboarding" element={<ProtectedRoute requireRole="super_admin"><SuperOnboarding /></ProtectedRoute>} />
          <Route path="/admin/super/unpause-requests" element={<ProtectedRoute requireRole="super_admin"><SuperUnpauseRequests /></ProtectedRoute>} />
          <Route path="/admin/super/backups" element={<ProtectedRoute requireRole="super_admin"><SuperBackups /></ProtectedRoute>} />
          <Route path="/admin/super/coupons" element={<ProtectedRoute requireRole="super_admin"><SuperCoupons /></ProtectedRoute>} />
          <Route path="/admin/super/discount-report" element={<ProtectedRoute requireRole="super_admin"><SuperDiscountReport /></ProtectedRoute>} />
          <Route path="/admin/super/wizard-analytics" element={<ProtectedRoute requireRole="super_admin"><SuperWizardAnalytics /></ProtectedRoute>} />
          <Route path="/admin/super/self-serve" element={<ProtectedRoute requireRole="super_admin"><SuperSelfServeTrial /></ProtectedRoute>} />
          <Route path="/admin/super/meta-ads" element={<ProtectedRoute requireRole="super_admin"><SuperMetaAds /></ProtectedRoute>} />
          <Route path="/admin/super/fantasy" element={<ProtectedRoute requireRole="super_admin"><SuperFantasyCompetitions /></ProtectedRoute>} />
          <Route path="/admin/super/login-attempts" element={<ProtectedRoute requireRole="super_admin"><SuperLoginAttempts /></ProtectedRoute>} />
          <Route path="/admin/super/trial-summary" element={<ProtectedRoute requireRole="super_admin"><SuperTrialSummary /></ProtectedRoute>} />
          <Route path="/admin/super/module-requests" element={<ProtectedRoute requireRole="super_admin"><SuperModuleRequests /></ProtectedRoute>} />
          <Route path="/admin/super/comms-limits" element={<ProtectedRoute requireRole="super_admin"><SuperCommsLimits /></ProtectedRoute>} />
          <Route path="/admin/super/marketing" element={<ProtectedRoute requireRole="super_admin"><SuperMarketing /></ProtectedRoute>} />
          {/* The directory segment builder is a BetterAdmin screen now —
              /admin/comms/segments mounts it while acting as the outreach org.
              Kept live so an existing bookmark still lands. */}
          <Route path="/admin/super/directory-audiences" element={<Navigate to="/admin/comms/segments" replace />} />
          <Route path="/admin/super/announce" element={<ProtectedRoute requireRole="super_admin"><SuperAnnounce /></ProtectedRoute>} />
          <Route path="/admin/super/broadcasts" element={<ProtectedRoute requireRole="super_admin"><SuperBroadcasts /></ProtectedRoute>} />
          <Route path="/admin/super/product-updates" element={<ProtectedRoute requireRole="super_admin"><SuperProductUpdates /></ProtectedRoute>} />
          <Route path="/admin/super/migration" element={<ProtectedRoute requireRole="super_admin"><KlubproMigration /></ProtectedRoute>} />

          {/* BetterSelect module */}
          <Route path="/admin/betterselect" element={<ProtectedRoute requireModule="select"><BetterSelectHome /></ProtectedRoute>} />
          {/* Sub-module group page (Your Squad / Match Day / Club Life) — a
              dynamic segment, but React Router ranks the specific tool routes
              below it higher, so /players, /fixtures etc. always win over it. */}
          <Route path="/admin/betterselect/:group" element={<ProtectedRoute requireModule="select"><BetterSelectHome /></ProtectedRoute>} />
          <Route path="/admin/betterselect/players" element={<ProtectedRoute requireModule="select"><BsPlayers /></ProtectedRoute>} />
          <Route path="/admin/betterselect/fixtures" element={<ProtectedRoute requireModule="select"><BsFixtures /></ProtectedRoute>} />
          <Route path="/admin/betterselect/teams" element={<ProtectedRoute requireModule="select"><BsTeams /></ProtectedRoute>} />
          <Route path="/admin/betterselect/availability" element={<ProtectedRoute requireModule="select"><BsAvailability /></ProtectedRoute>} />
          <Route path="/admin/betterselect/selection" element={<ProtectedRoute requireModule="select"><BsSelectionOverview /></ProtectedRoute>} />
          <Route path="/admin/betterselect/whiteboard" element={<ProtectedRoute requireModule="select"><BsSelectionDraftTable /></ProtectedRoute>} />
          <Route path="/admin/betterselect/past-lineups" element={<ProtectedRoute requireModule="select"><BsPastLineups /></ProtectedRoute>} />
          <Route path="/admin/betterselect/audit" element={<ProtectedRoute requireModule="select"><BsAuditHistory /></ProtectedRoute>} />
          {/* Its old address, from before it had its own place in the menu. */}
          <Route path="/admin/betterselect/selection/draft-table" element={<RedirectKeepingSearch to="/admin/betterselect/whiteboard" />} />
          <Route path="/admin/betterselect/select/:fixtureId" element={<ProtectedRoute requireModule="select"><BsSelection /></ProtectedRoute>} />
          <Route path="/admin/betterselect/nets" element={<ProtectedRoute requireModule="select"><BsNets /></ProtectedRoute>} />
          <Route path="/admin/betterselect/nets/:id" element={<ProtectedRoute requireModule="select"><BsNetSession /></ProtectedRoute>} />
          <Route path="/admin/betterselect/nets/:id/print" element={<ProtectedRoute requireModule="select"><BsNetPrint /></ProtectedRoute>} />
          <Route path="/admin/betterselect/rotation" element={<ProtectedRoute requireModule="select"><BsRotation /></ProtectedRoute>} />
          <Route path="/admin/betterselect/rotation/:groupId" element={<ProtectedRoute requireModule="select"><BsRotationGroup /></ProtectedRoute>} />
          <Route path="/admin/betterselect/rotation/:groupId/print/:roundId" element={<ProtectedRoute requireModule="select"><BsRotationPrint /></ProtectedRoute>} />
          <Route path="/admin/betterselect/ladders" element={<ProtectedRoute requireModule="select"><BsLadders /></ProtectedRoute>} />
          <Route path="/admin/betterselect/votes" element={<ProtectedRoute requireModule="select"><BsVotes /></ProtectedRoute>} />
          <Route path="/admin/betterselect/settings" element={<ProtectedRoute requireModule="select"><BsSettings /></ProtectedRoute>} />
          <Route path="/admin/betterselect/fines" element={<ProtectedRoute requireModule="select"><BsFines /></ProtectedRoute>} />
          <Route path="/admin/betterselect/rules" element={<ProtectedRoute requireModule="select"><BsRules /></ProtectedRoute>} />

          {/* BetterIQ module */}
          <Route path="/admin/betteriq" element={<ProtectedRoute requireModule="iq"><BetterIQHome /></ProtectedRoute>} />
          <Route path="/admin/betteriq/opposition" element={<ProtectedRoute requireModule="iq"><IqOpposition /></ProtectedRoute>} />
          <Route path="/admin/betteriq/opposition/cheatsheet" element={<ProtectedRoute requireModule="iq"><IqCheatSheet /></ProtectedRoute>} />
          <Route path="/admin/betteriq/opposition-player" element={<ProtectedRoute requireModule="iq"><IqOppositionPlayer /></ProtectedRoute>} />
          <Route path="/admin/betteriq/selection" element={<ProtectedRoute requireModule="iq"><IqSelection /></ProtectedRoute>} />
          <Route path="/admin/betteriq/player" element={<ProtectedRoute requireModule="iq"><IqPlayerHub /></ProtectedRoute>} />
          <Route path="/admin/betteriq/ask" element={<ProtectedRoute requireModule="iq"><IqAsk /></ProtectedRoute>} />
          <Route path="/admin/betteriq/trends" element={<ProtectedRoute requireModule="iq"><IqTrends /></ProtectedRoute>} />
          <Route path="/admin/betteriq/teammates" element={<ProtectedRoute requireModule="iq"><IqTeammates /></ProtectedRoute>} />
          <Route path="/admin/betteriq/team" element={<ProtectedRoute requireModule="iq"><IqTeam /></ProtectedRoute>} />
          <Route path="/admin/betteriq/review" element={<ProtectedRoute requireModule="iq"><IqReview /></ProtectedRoute>} />
          <Route path="/admin/betteriq/preview" element={<ProtectedRoute requireModule="iq"><IqPreview /></ProtectedRoute>} />

          {/* BetterSocials umbrella (Website + Post Designer) — Website is Core, so the hub is open to all */}
          <Route path="/admin/bettersocials" element={<ProtectedRoute requireCore><AssociationRedirect><BetterSocialsHome /></AssociationRedirect></ProtectedRoute>} />

          {/* BetterComms (bulk email) — the Comms section of BetterAdmin.
              Segments and Lists are both on the sidebar and are the two things
              an email's audience can be. Contacts stays reachable but is off
              the sidebar, since the person spine is the Directory. */}
          <Route path="/admin/comms" element={<ProtectedRoute requireModule="comms"><CommsCampaigns /></ProtectedRoute>} />
          <Route path="/admin/comms/contacts" element={<ProtectedRoute requireModule="comms"><CommsContacts /></ProtectedRoute>} />
          {/* Lists merged into Segments — the old URL still lands somewhere useful. */}
          <Route path="/admin/comms/lists" element={<Navigate to="/admin/comms/segments" replace />} />
          <Route path="/admin/comms/templates" element={<ProtectedRoute requireModule="comms"><CommsTemplates /></ProtectedRoute>} />
          <Route path="/admin/comms/settings" element={<ProtectedRoute requireModule="comms"><CommsSettings /></ProtectedRoute>} />
          {/* Campaigns (automated sequences): BetterCricket internal for now, so super admin only.
              These static paths sit above /admin/comms/:id, which is the Emails detail route. */}
          <Route path="/admin/comms/campaigns" element={<ProtectedRoute requireModule="comms" requireRole="super_admin"><CommsSequences /></ProtectedRoute>} />
          <Route path="/admin/comms/campaigns/:id" element={<ProtectedRoute requireModule="comms" requireRole="super_admin"><CommsSequences /></ProtectedRoute>} />
          <Route path="/admin/comms/:id" element={<ProtectedRoute requireModule="comms"><CommsCampaigns /></ProtectedRoute>} />

          {/* Game-level pages */}
          <Route path="/games/:gameId" element={<MatchScorecard />} />

          {/* Public club pages (slug-based) */}
          <Route path="/club-inactive" element={<ClubInactive />} />
          <Route path="/onboard" element={<ProtectedRoute><Onboard /></ProtectedRoute>} />
          <Route path="/:clubSlug" element={<Dashboard />} />
          <Route path="/:clubSlug/dashboard" element={<DashboardRedirect />} />
          <Route path="/:clubSlug/players" element={<Players />} />
          <Route path="/:clubSlug/compare" element={<PlayerComparison />} />
          <Route path="/:clubSlug/leaderboard" element={<Leaderboard />} />
          <Route path="/:clubSlug/records" element={<Records />} />
          <Route path="/:clubSlug/premierships" element={<Premierships />} />
          <Route path="/:clubSlug/honour-board" element={<HonourBoard />} />
          <Route path="/:clubSlug/ladders" element={<Ladders />} />
          <Route path="/:clubSlug/statlab" element={<StatLab />} />
          <Route path="/:clubSlug/statlab/r/:reportSlug" element={<StatLab />} />
          <Route path="/:clubSlug/games" element={<GamesPage />} />
          <Route path="/:clubSlug/competitions" element={<CompetitionsPage />} />
          <Route path="/:clubSlug/fixtures" element={<FixturesPage />} />
          <Route path="/:clubSlug/lineups" element={<LineupsPage />} />
          <Route path="/:clubSlug/yearbook" element={<Yearbook />} />

          {/* Front-end Website (public club site) */}
          <Route path="/:clubSlug/website" element={<WebsiteHome />} />
          <Route path="/:clubSlug/website/news" element={<WebsiteNews />} />
          <Route path="/:clubSlug/website/news/:newsSlug" element={<WebsiteArticle />} />
          <Route path="/:clubSlug/website/page/:pageSlug" element={<WebsitePage />} />
          <Route path="/:clubSlug/website/honours" element={<WebsiteHonours />} />
          <Route path="/:clubSlug/website/committee" element={<WebsiteCommittee />} />
          <Route path="/:clubSlug/website/gallery" element={<WebsiteGallery />} />
          <Route path="/:clubSlug/website/gallery/:albumId" element={<WebsiteGallery />} />
          <Route path="/:clubSlug/yearbook/:seasonSlug" element={<Yearbook />} />
          <Route path="/players/:playerId" element={<PlayerProfile />} />
          <Route path="/players/:playerId/share" element={<ShareCard />} />

          {/* Fallback */}
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
        </Suspense>
        <SponsorFooter />
      </div>
      </ErrorBoundary>
      </ToastProvider>
      </ThemeProvider>
    </AuthProvider>
  )
}
