import { CAP } from '../../lib/capabilities'
import { useAuth } from '../../contexts/AuthContext'
import ModuleLayout from './ModuleLayout'
import AssociationLayout, { isAssociationWorkspace } from './AssociationLayout'

// BetterSocials runs as its own module surface: the post designer. In an
// association workspace the same screens (and the Round Tracker) wear the
// BetterAssociation module instead, which has its own sidebar and landing page.
const NAV = [
  { to: '/admin/social-post', label: 'Post Designer', icon: 'share', cap: CAP.MANAGE_SOCIAL, exact: true },
  // A club's season so far, read live, turned into a carousel (routers/season_review.py).
  { to: '/admin/season-review', label: 'Mid Season Review', icon: 'trend', cap: CAP.MANAGE_SOCIAL, exact: true },
]

export default function BetterSocialsLayout({ children, title, actions }) {
  const { user } = useAuth()
  if (isAssociationWorkspace(user)) {
    return <AssociationLayout title={title} actions={actions}>{children}</AssociationLayout>
  }
  return (
    <ModuleLayout moduleName="Socials" nav={NAV} title={title} actions={actions}>
      {children}
    </ModuleLayout>
  )
}
