import { CAP } from '../../lib/capabilities'
import { useAuth } from '../../contexts/AuthContext'
import ModuleLayout from './ModuleLayout'

// BetterAssociation: an association socials workspace's own module. A workspace
// has no club behind it, so it never sees the club dashboard; everything it does
// is here. Associations holds the saved play.cricket.com.au association pages;
// Player Spotlight reads one player of a club in them (career or a season) and
// makes posts from it;
// Round Tracker pulls a weekend across the ticked grades; the Post Designer
// makes posts from the same weekend. Branding is the workspace's crest, colours,
// fonts and sponsors (the club settings screen, which a workspace shares).
//
// Every item carries MANAGE_SOCIAL, the capability its routers enforce
// (routers/association.py, routers/performance.py, the /admin/social routes).
export const ASSOCIATION_NAV = [
  { heading: 'Each weekend' },
  { to: '/admin/performance', label: 'Round Tracker', icon: 'list', cap: CAP.MANAGE_SOCIAL, exact: true },
  { to: '/admin/social-post', label: 'Post Designer', icon: 'share', cap: CAP.MANAGE_SOCIAL, exact: true },
  { heading: 'Players' },
  { to: '/admin/association/players', label: 'Player Spotlight', icon: 'player', cap: CAP.MANAGE_SOCIAL, exact: true },
  { heading: 'Set up' },
  { to: '/admin/association', label: 'Associations', icon: 'ladders', cap: CAP.MANAGE_SOCIAL, exact: true },
  { to: '/admin/settings', label: 'Branding', icon: 'image', cap: CAP.MANAGE_SETTINGS, exact: true },
]

// A super admin leaves the workspace for their own club from the sidebar, since
// the club switcher lives on the club dashboard a workspace no longer shows.
function LeaveWorkspace() {
  const { user, switchClub } = useAuth()
  if (!user?.can_switch_clubs) return null
  return (
    <button type="button" onClick={() => switchClub(null)} data-testid="leave-workspace"
      className="w-full mb-2.5 text-left font-mono text-[10px] tracking-wide2 text-pb-faint hover:text-pb-text">
      ← LEAVE THIS WORKSPACE
    </button>
  )
}

// Someone who holds more than one workspace (Users → BetterAssociation users)
// moves between them here; the server checks the grant on the switch.
function WorkspacePicker() {
  const { user, switchClub } = useAuth()
  const list = user?.association_workspaces || []
  if (list.length < 2) return null
  return (
    <label className="block mb-2.5">
      <span className="block font-mono text-[9px] tracking-wide2 text-pb-faintest uppercase mb-1">Workspace</span>
      <select value={user.club_id || ''} data-testid="workspace-picker"
        onChange={(e) => { if (e.target.value && e.target.value !== user.club_id) switchClub(e.target.value, 'admin/association') }}
        className="w-full min-w-0 bg-pb-surface2 border pb-hairline rounded px-2 py-1 text-xs text-pb-text">
        {list.map(w => <option key={w.id} value={w.id}>{w.name}</option>)}
      </select>
    </label>
  )
}

export default function AssociationLayout({ children, ...rest }) {
  return (
    <ModuleLayout moduleName="Association" nav={ASSOCIATION_NAV} sidebarFooterTop={<><WorkspacePicker /><LeaveWorkspace /></>} {...rest}>
      {children}
    </ModuleLayout>
  )
}

// The workspace's landing page, used wherever a club would land on its dashboard.
export const ASSOCIATION_HOME = '/admin/association'

export const isAssociationWorkspace = (user) => user?.workspace_kind === 'association'

// Where BetterAssociation's entry in a module list goes: its home inside a
// workspace; for a nominated super admin in a club (Users → Set BetterAssociation
// users, `association_workspace_ids` on /auth/me), the workspace list to open one
// from. Nobody else reaches it, so they get null. The server is the gate
// (services/association_access.py); this only presents it.
export const ASSOCIATION_WORKSPACES = '/admin/super/association-socials'
export function associationModuleLink(user) {
  if (isAssociationWorkspace(user)) return { to: ASSOCIATION_HOME, paths: [ASSOCIATION_HOME, '/admin/association/players', '/admin/performance', '/admin/social-post'] }
  if (user?.role === 'super_admin' && (user.association_workspace_ids || []).length > 0) {
    return { to: ASSOCIATION_WORKSPACES, paths: [ASSOCIATION_WORKSPACES] }
  }
  return null
}
