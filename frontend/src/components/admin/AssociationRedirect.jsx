import { Navigate, useNavigate } from 'react-router-dom'
import { useAuth } from '../../contexts/AuthContext'
import { ASSOCIATION_HOME, isAssociationWorkspace } from './AssociationLayout'

// Club landing pages (the admin dashboard, the BetterSocials hub) have nothing
// for an association workspace, so it is taken to BetterAssociation instead.
// A BetterAssociation user who no longer holds any workspace
// (association_locked on /auth/me) is told so rather than shown a club screen
// that every request would refuse.
export default function AssociationRedirect({ children }) {
  const { user, logout } = useAuth()
  const navigate = useNavigate()
  if (user?.association_locked) {
    return (
      <div className="min-h-screen grid place-items-center p-6 bg-pb-bg">
        <div className="pb-card p-6 max-w-md text-center" data-testid="association-locked">
          <h1 className="font-display font-bold text-lg text-pb-text mb-2">No BetterAssociation workspace</h1>
          <p className="text-sm text-pb-dim mb-4">Your login no longer has access to an association workspace. Ask BetterCricket to add you back.</p>
          <button type="button" onClick={async () => { await logout(); navigate('/login') }}
            className="font-mono text-[10px] tracking-wide3 uppercase px-4 py-2 rounded border pb-hairline text-pb-text">Log out</button>
        </div>
      </div>
    )
  }
  if (isAssociationWorkspace(user)) return <Navigate to={ASSOCIATION_HOME} replace />
  return children
}
