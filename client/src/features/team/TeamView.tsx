import { ErrorBoundary } from '../../app/components/ErrorBoundary';
import { PageLoading } from '../../app/components/PageLoading';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '../../app/components/ui/select';
import { setSharedTeamSelection, useSharedTeamSelection } from '../../app/lib/teamSelection';
import { useCurrentUser } from '../../hooks';
import { useTeams } from '../admin';
import { NoTeamPage } from './NoTeamPage';
import { TeamMembersPanel } from './TeamMembersPanel';

/** Manage users for the signed-in manager's team or a team they lead. */
export function TeamView() {
  const { data: me } = useCurrentUser();
  const teams = useTeams(!!me && (!!me.isNextLevel || !!me.leadTeamIds?.length));
  const [sharedTeam] = useSharedTeamSelection();
  if (!me) return <PageLoading />;
  const canChoose = !!me.isNextLevel || !!me.leadTeamIds?.length;
  const available = canChoose
    ? (teams.data ?? []).filter((t) => !me.isAdmin || t.id === me.team?.id || me.leadTeamIds?.includes(t.id))
    : [];
  const team = me.team
    ? available.find((t) => t.id === me.team?.id) ?? { id: me.team.id, name: me.team.name }
    : available.find((t) => t.id === sharedTeam) ?? available[0];
  if (canChoose && teams.isError) return <p role="alert" className="p-8 text-base text-danger-ink">Could not load the teams you manage.</p>;
  if (canChoose && !teams.data) return <PageLoading label="Loading teams…" />;
  if (!team) return <NoTeamPage />;

  return (
    <div className="mx-auto flex w-full max-w-[1600px] flex-col gap-5 px-6 py-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="font-display text-xl font-semibold text-ink">Manage users</h1>
          <p className="mt-0.5 text-base text-ink-muted">The people on {team.name}.</p>
        </div>
        {canChoose && available.length > 0 && (
          <div className="w-[300px]">
            <Select value={team.id} onValueChange={setSharedTeamSelection}>
              <SelectTrigger aria-label="Team" className="py-2"><SelectValue /></SelectTrigger>
              <SelectContent>{available.map((t) => <SelectItem key={t.id} value={t.id}>{t.name}</SelectItem>)}</SelectContent>
            </Select>
          </div>
        )}
      </div>
      <ErrorBoundary label="The team list">
        <TeamMembersPanel team={team} canEdit={!me.readOnly} />
      </ErrorBoundary>
    </div>
  );
}
