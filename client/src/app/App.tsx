import { useQuery } from '@tanstack/react-query';
import { Navigate, Route, Routes, useLocation, useParams } from 'react-router-dom';
import { ManageUsersView, useTeams } from '../features/admin';
import { LoginPage } from '../features/auth';
import { BoardView } from '../features/board';
import { SuggestionsView } from '../features/suggestions';
import { TeamView } from '../features/team';
import { PageLoading } from './components/PageLoading';
import { AppShell } from './components/AppShell';
import { HomeRedirect } from './components/HomeRedirect';
import { RequireRole } from './components/RequireRole';
import { getTaskKey } from './constants/queryKeys';
import { slugify } from './lib/slug';
import { useCurrentUser } from '../hooks';
import { errorCode, getTask } from '../services/api';

function boardHome(me: NonNullable<ReturnType<typeof useCurrentUser>['data']>): string {
  return me.isManager || me.isNextLevel || !!me.team || !!me.leadTeamIds?.length
    ? '/manager'
    : '/admin/teamboards';
}

/* AppShell guards sign-in; these layouts guard the manager and admin areas from the cached identity. */
export function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route element={<AppShell />}>
        <Route index element={<HomeRedirect />} />
        <Route path="manager" element={<RequireRole role="manager" />}>
          <Route index element={<BoardView />} />
          <Route path=":team" element={<BoardView />} />
          <Route path=":team/:taskId" element={<RoutedTaskBoard />} />
          <Route path="manageusers" element={<TeamView />} />
          <Route path="suggestions" element={<SuggestionsView />} />
        </Route>
        <Route path="admin" element={<RequireRole role="admin" />}>
          <Route index element={<Navigate to="manageusers" replace />} />
          <Route path="manageusers" element={<ManageUsersView />} />
          <Route path="teamboards" element={<BoardView adminView />} />
          <Route path="teamboards/:team" element={<BoardView adminView />} />
          <Route path="teamboards/:team/:taskId" element={<RoutedTaskBoard adminView />} />
          <Route path="suggestions" element={<SuggestionsView />} />
        </Route>
        <Route path="tasks/:taskId" element={<TaskDeepLink />} />
        <Route path="boards" element={<LegacyRoute to="/admin/teamboards" />} />
        <Route path="boards/:team" element={<LegacyTeamBoard />} />
        <Route path="team" element={<Navigate to="/manager/manageusers" replace />} />
        <Route path="suggestions" element={<SuggestionsRedirect />} />
        <Route path="*" element={<HomeRedirect />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

function TaskDeepLink() {
  const { taskId = '' } = useParams();
  const location = useLocation();
  const { data: me } = useCurrentUser();
  const task = useQuery({ queryKey: getTaskKey(taskId), queryFn: () => getTask(taskId), enabled: !!taskId && !!me, staleTime: 10_000 });
  const teams = useTeams(!!me);

  if (!me) {
    if (task.isError || teams.isError) return <p role="alert" className="p-8 text-base text-ink-muted">You cannot open this task.</p>;
    return <PageLoading label="Opening task…" />;
  }
  if (task.isError && errorCode(task.error) === 'task_not_found') return <Navigate to={boardHome(me)} replace />;
  if (!teams.data) {
    if (task.isError || teams.isError) return <p role="alert" className="p-8 text-base text-ink-muted">You cannot open this task.</p>;
    return <PageLoading label="Opening task…" />;
  }
  if (task.isError) return <p role="alert" className="p-8 text-base text-ink-muted">You cannot open this task.</p>;
  if (!task.data) return <PageLoading label="Opening task…" />;
  const team = teams.data.find((t) => t.id === task.data.task.teamId);
  if (!team) return <p role="alert" className="p-8 text-base text-ink-muted">You cannot open this task.</p>;

  const usesManagerArea = (!!me.team && me.team.id === team.id) || !!me.leadTeamIds?.includes(team.id);
  const base = me.isAdmin && !usesManagerArea
    ? `/admin/teamboards/${slugify(team.name)}/${taskId}`
    : `/manager/${slugify(team.name)}/${taskId}`;
  const query = new URLSearchParams(location.search);
  if (!query.has('tab')) query.set('tab', 'comments');
  return <Navigate to={`${base}?${query.toString()}`} replace state={{ seedTask: task.data }} />;
}

function RoutedTaskBoard({ adminView = false }: { adminView?: boolean }) {
  const { team: requestedSlug = '', taskId = '' } = useParams();
  const location = useLocation();
  const { data: me } = useCurrentUser();
  const task = useQuery({ queryKey: getTaskKey(taskId), queryFn: () => getTask(taskId), enabled: !!taskId && !!me, staleTime: 10_000 });
  const teams = useTeams(!!me);
  if (!me) {
    if (task.isError || teams.isError) return <p role="alert" className="p-8 text-base text-ink-muted">You cannot open this task.</p>;
    return <PageLoading label="Opening task…" />;
  }
  if (task.isError && errorCode(task.error) === 'task_not_found') return <Navigate to={boardHome(me)} replace />;
  if (!teams.data) {
    if (task.isError || teams.isError) return <p role="alert" className="p-8 text-base text-ink-muted">You cannot open this task.</p>;
    return <PageLoading label="Opening task…" />;
  }
  if (task.isError) return <p role="alert" className="p-8 text-base text-ink-muted">You cannot open this task.</p>;
  if (!task.data) return <PageLoading label="Opening task…" />;
  const team = teams.data.find((t) => t.id === task.data.task.teamId);
  if (!team) return <p role="alert" className="p-8 text-base text-ink-muted">You cannot open this task.</p>;
  const usesManagerArea = (!!me.team && me.team.id === team.id) || !!me.leadTeamIds?.includes(team.id);
  const prefix = me.isAdmin && !usesManagerArea ? '/admin/teamboards' : '/manager';
  const destination = `${prefix}/${slugify(team.name)}/${taskId}`;
  if (requestedSlug !== slugify(team.name) || (adminView ? prefix !== '/admin/teamboards' : prefix !== '/manager')) {
    return <Navigate to={`${destination}${location.search}`} replace state={{ seedTask: task.data }} />;
  }
  return <BoardView adminView={adminView} />;
}

function LegacyRoute({ to }: { to: string }) {
  const { data: me } = useCurrentUser();
  if (!me) return <PageLoading />;
  if (me.isAdmin) return <Navigate to={to} replace />;
  if (me.isManager || me.isNextLevel || (me.isAdmin && (!!me.team || !!me.leadTeamIds?.length))) {
    return <Navigate to="/manager" replace />;
  }
  return <Navigate to={to} replace />;
}

function LegacyTeamBoard() {
  const { team = '' } = useParams();
  const { data: me } = useCurrentUser();
  if (!me) return <PageLoading />;
  return <Navigate to={me.isAdmin ? `/admin/teamboards/${team}` : `/manager/${team}`} replace />;
}

function SuggestionsRedirect() {
  const { data: me } = useCurrentUser();
  if (!me) return <PageLoading />;
  return <Navigate to={me.isAdmin && !me.isManager && !me.isNextLevel ? '/admin/suggestions' : '/manager/suggestions'} replace />;
}
