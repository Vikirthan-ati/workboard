import { Navigate } from 'react-router-dom';
import { PageLoading } from './PageLoading';
import { useCurrentUser } from '../../hooks';
import { NoTeamPage } from '../../features/team';

/** Home routes team managers to their board and admins without a team to Manage users. */
export function HomeRedirect() {
  const { data: me, isError } = useCurrentUser();
  if (isError) return <Navigate to="/login" replace />;
  if (!me) return <PageLoading />;
  if (me.isManager || me.isNextLevel || (me.isAdmin && (!!me.team || !!me.leadTeamIds?.length))) {
    return <Navigate to="/manager" replace />;
  }
  if (me.isAdmin) return <Navigate to="/admin/manageusers" replace />;
  return <NoTeamPage />;
}
