import type { ReactNode } from 'react';
import { Navigate, Outlet } from 'react-router-dom';
import { PageLoading } from './PageLoading';
import { useCurrentUser } from '../../hooks';

interface Props {
  children?: ReactNode;
  role: 'admin' | 'manager';
}

/** Client route guard for the area a signed-in person may open. The API remains the permission gate. */
export function RequireRole({ children, role }: Props) {
  const { data: me, isError } = useCurrentUser();
  if (isError) return <Navigate to="/login" replace />;
  if (!me) return <PageLoading />;
  const allowed = role === 'admin'
    ? me.isAdmin
    : me.isManager || !!me.isNextLevel || (me.isAdmin && (!!me.team || !!me.leadTeamIds?.length));
  if (!allowed) return <Navigate to="/" replace />;
  return children ?? <Outlet />;
}
