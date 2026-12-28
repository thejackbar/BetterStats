// Better HQ (super-admin) navigation, grouped into sections.
//
// Each section has a hub landing page at /admin/super/hub/:key that lists its
// items as tiles; the sidebar shows one button per section (a single-item
// section links straight to its one item instead of a hub, so it stays one
// click away). Platform Overview stays a standalone top link.
//
// Sections are kept in ALPHABETICAL order by label, and items within a section
// are kept in ALPHABETICAL order by label — keep it that way when adding links.
// `flag` on an item hides it until the matching platform flag is on (same
// convention as the old flat SUPER_LINKS). `badge` drives the count pill.

export const SUPER_OVERVIEW = { to: '/admin/super', label: 'Platform Overview', exact: true }

// The seven sales tools collapsed into one "Sales Management" tile in the CRM
// hub — its own landing page (SalesManagement.jsx, /admin/super/crm/sales-
// management) lists these as tiles, same visual language as a hub page. Kept
// as a separate export (not folded into SUPER_SECTIONS.crm.items) so
// AdminLayout's bookmark-label map can still resolve each of these paths to
// its own name even though they no longer render as individual hub tiles.
export const SALES_MANAGEMENT_ITEMS = [
  { to: '/admin/super/crm/wizard-clubs', label: 'Clubs Searched or Selected in the Wizard', blurb: 'Warm prospects from the trial signup wizard, and the outreach sent to them.' },
  { to: '/admin/super/crm/automation', label: 'Sales Automation', blurb: 'Automated outreach and follow-up rules.' },
  { to: '/admin/super/crm/commissions', label: 'Sales Commissions', blurb: "Commission forecast per rep, what they have earned, and what has been paid." },
  { to: '/admin/super/crm/follow-ups', label: 'Sales Follow-ups', blurb: 'Overdue, due today and upcoming callbacks.' },
  { to: '/admin/super/crm/sales-lists', label: 'Sales Lists', blurb: 'Imported batches of clubs, ready to assign.' },
  { to: '/admin/super/crm/performance', label: 'Sales Performance', blurb: 'Call volume, conversion funnel and results by salesperson.' },
  { to: '/admin/super/crm/targets', label: 'Sales Targets', blurb: 'Revenue and signup goals.' },
  { to: '/admin/super/crm/workspace', label: 'Sales Workspace', blurb: 'Call queue, contacts and engagement intel for the clubs assigned to you.' },
]

export const SUPER_SECTIONS = [
  {
    key: 'access',
    label: 'Access',
    blurb: 'Staff and club-admin accounts.',
    items: [
      { to: '/admin/super/users', label: 'Users', blurb: 'Staff and club-admin accounts, roles and password resets.' },
    ],
  },
  {
    key: 'billing',
    label: 'Billing',
    blurb: 'Coupons, discounts and subscription requests.',
    items: [
      { to: '/admin/super/coupons', label: 'Discount Coupons', blurb: 'Create and manage discount codes.' },
      { to: '/admin/super/discount-report', label: 'Discount Report', blurb: 'Redemptions and discount totals.' },
      { to: '/admin/super/module-requests', label: 'Module Requests', blurb: 'Approve subscribe, trial and cancel requests.', badge: 'moduleRequests' },
      { to: '/admin/super/self-serve', label: 'Self-Serve Trial (Internal)', blurb: 'Register a club on a trial from the inside.', flag: 'selfServeRegistration' },
    ],
  },
  {
    key: 'clubs-data',
    label: 'Clubs & Data',
    blurb: 'Backups, merges, migration and onboarding enquiries.',
    items: [
      { to: '/admin/super/association-socials', label: 'Association Socials', blurb: 'BetterSocials workspaces for an association, building posts for a whole grade from a match link.' },
      { to: '/admin/super/backups', label: 'Backups', blurb: 'Database backups and restore points.' },
      { to: '/admin/super/fantasy', label: 'Fantasy Competitions', blurb: 'Every club running a BetterFantasyCricket competition, with the current scores.' },
      { to: '/admin/super/migration', label: 'KlubPro Migration', blurb: 'Import player profiles and sponsors from a legacy KlubPro club.' },
      { to: '/admin/super/club-links', label: 'Linked Clubs', blurb: 'Link clubs so their Club Admins can switch between them.' },
      { to: '/admin/super/privacy-requests', label: 'Privacy Requests', blurb: 'Find a person and download a PDF of the personal information we hold about them.' },
      { to: '/admin/super/merge-clubs', label: 'Merge Clubs', blurb: 'Combine two club records into one.' },
      { to: '/admin/super/onboarding', label: 'Onboarding Requests', blurb: 'Enquiries from the public contact form.' },
      { to: '/admin/super/unpause-requests', label: 'Unpause Requests', blurb: "Leads from a lapsed-trial club's password-protected page.", badge: 'unpauseRequests' },
    ],
  },
  {
    key: 'comms',
    label: 'Comms',
    blurb: 'Email send limits, club announcements and dashboard messages.',
    items: [
      { to: '/admin/super/comms-limits', label: 'BetterComms Limits', blurb: 'Email send tiers and suspended clubs.', badge: 'commsRequests' },
      { to: '/admin/super/announce', label: 'Club Announcements', blurb: 'Post a notice to every club.' },
      { to: '/admin/super/product-updates', label: 'Daily Update', blurb: 'The 9am "what\'s new" note in every club\'s notifications: start or stop it, preview, and take a post down.' },
      { to: '/admin/super/broadcasts', label: 'Dashboard Messages', blurb: 'A message at the top of club admin dashboards, for every club, chosen clubs or chosen people.' },
    ],
  },
  {
    key: 'crm',
    label: 'CRM',
    blurb: 'Clubs, directory and the sales pipeline.',
    items: [
      { to: '/admin/super/clubs', label: 'All Clubs', blurb: 'Onboard clubs, edit plans and subscriptions, sync or remove them.' },
      { to: '/admin/super/marketing', label: 'Club Directory', blurb: 'Prospect clubs, outreach lists and engagement scoring.' },
      { to: '/admin/comms/segments', label: 'Directory Segments', blurb: 'Outreach segments built from prospect activity. Opens in BetterAdmin; switch to BetterCricket internal to see the directory fields.' },
      { to: '/admin/super/crm/engagement-params', label: 'Engagement Score Parameters', blurb: 'What the CRM treats as a warm club, and which clubs reach the pipeline at all.' },
      { to: '/admin/super/crm/revenues', label: 'Revenues', blurb: 'What clubs have paid, by year, module and club, with ARR and MRR.', flag: 'revenues' },
      { to: '/admin/super/crm/sales-management', label: 'Sales Management', blurb: 'Workspace, lists, follow-ups, performance, targets and automation.' },
      { to: '/admin/super/crm', label: 'Sales Pipeline', blurb: 'Trials, demos and deal stages.', exact: true },
    ],
  },
  {
    key: 'reporting',
    label: 'Reporting',
    blurb: 'Changelog, sign-ins, ad performance, trials and usage.',
    items: [
      { to: '/admin/changelog', label: 'Changelog', blurb: 'Release history across the platform.' },
      { to: '/admin/super/login-attempts', label: 'Login Attempts', blurb: 'Recent sign-in activity and failures.' },
      { to: '/admin/super/meta-ads', label: 'Meta Ads', blurb: 'Campaign performance and ad signups.', badge: 'metaToken' },
      { to: '/admin/super/wizard-analytics', label: 'Setup Wizard Analytics', blurb: 'How clubs move through setup.' },
      { to: '/admin/super/trial-summary', label: 'Trial Summary', blurb: 'Every club that signed up: what it is trialling, how much it has used, and when the trial ends.' },
      { to: '/admin/usage', label: 'Usage', blurb: 'Traffic, features and per-club engagement.' },
    ],
  },
]

// Runtime flags decide which items are visible (e.g. the self-serve trial page
// is hidden until its platform flag is on, and Revenues shows only to the people
// /auth/me says may open it). An item with a flag nobody passed stays hidden.
export function visibleSectionItems(section, { selfServeEnabled, canViewRevenues } = {}) {
  const on = { selfServeRegistration: !!selfServeEnabled, revenues: !!canViewRevenues }
  return section.items.filter(i => !i.flag || on[i.flag])
}

// Aggregate badge count for a section's sidebar button — sums the counts of
// whichever badge-bearing items it contains.
export function sectionBadgeCount(section, { moduleReqCount = 0, commsReqCount = 0, unpauseReqCount = 0, metaTokenAlert = 0 } = {}) {
  return section.items.reduce((n, i) => {
    if (i.badge === 'moduleRequests') return n + moduleReqCount
    if (i.badge === 'commsRequests') return n + commsReqCount
    if (i.badge === 'unpauseRequests') return n + unpauseReqCount
    if (i.badge === 'metaToken') return n + metaTokenAlert
    return n
  }, 0)
}

export function findSection(key) {
  return SUPER_SECTIONS.find(s => s.key === key) || null
}
