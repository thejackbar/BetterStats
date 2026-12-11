import { Navigate } from 'react-router-dom'
import { useAuth } from '../../contexts/AuthContext'
import { ASSOCIATION_HOME, isAssociationWorkspace } from './AssociationLayout'

// Club landing pages (the admin dashboard, the BetterSocials hub) have nothing
// for an association workspace, so it is taken to BetterAssociation instead.
export default function AssociationRedirect({ children }) {
  const { user } = useAuth()
  if (isAssociationWorkspace(user)) return <Navigate to={ASSOCIATION_HOME} replace />
  return children
}
