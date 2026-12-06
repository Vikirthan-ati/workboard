import { useState } from 'react';
import { PageLoading } from '../../app/components/PageLoading';
import { Alert } from '../../app/components/ui/alert';
import { useToast } from '../../app/components/ui/toast';
import type { PersonRecord, TeamRecord } from '../../app/types/types';
import { errorMessage } from '../../services/api';
import { EditStandupChannelDialog, RenameTeamDialog, useStandupChannels, useTeams } from '../admin';
import { AddMemberDialog } from './AddMemberDialog';
import { filterMembers, type RoleFilter } from './memberFilter';
import { PeopleFilters } from './PeopleFilters';
import { PeopleHeader } from './PeopleHeader';
import { PullFromSlackDialog } from './PullFromSlackDialog';
import { RemoveMemberDialog } from './RemoveMemberDialog';
import { TeamSection } from './TeamSection';
import { useTeamMembers } from './hooks';

/**
 * The manager's own team: search, add from the directory, remove with the dustbin. Roles and admin access are the
 * admin's to change, so those controls are not drawn here. A manager need not give a reason for either change.
 */
export function TeamMembersPanel({ team, canEdit = true }: { team: { id: string; name: string }; canEdit?: boolean }) {
  const members = useTeamMembers(team.id);
  const [search, setSearch] = useState('');
  const [role, setRole] = useState<RoleFilter>('all');
  const [adding, setAdding] = useState(false);
  const [removing, setRemoving] = useState<PersonRecord | null>(null);
  const [editingChannel, setEditingChannel] = useState(false);
  const [renaming, setRenaming] = useState(false);
  const [pulling, setPulling] = useState(false);
  const { toast } = useToast();
  const channelId = useTeams().data?.find((t) => t.id === team.id)?.standupChannelId ?? null;
  const channelName = useStandupChannels(true).data?.find((c) => c.id === channelId)?.name;

  if (members.isError) return <Alert variant="danger" title="Could not load the team">{errorMessage(members.error)}</Alert>;
  if (!members.data) return <PageLoading label="Loading the team…" />;
  const all = members.data;
  const manager = all.find((p) => p.role === 'manager');
  const record: TeamRecord = {
    id: team.id,
    name: team.name,
    manager: manager ? { id: manager.id, displayName: manager.displayName, email: manager.email, active: manager.active } : null,
    memberCount: all.length,
    standupChannelId: channelId,
  };

  return (
    <div className="overflow-hidden rounded-lg border border-line bg-surface shadow-raised">
      <PeopleFilters search={search} onSearch={setSearch} role={role} onRole={setRole} />
      <PeopleHeader adminControls={false} />
      <TeamSection team={record} members={filterMembers(all, search, role)} totalMembers={all.length} onAdd={() => setAdding(true)} onPullFromSlack={() => setPulling(true)} onRemove={setRemoving} onEditChannel={() => setEditingChannel(true)} onRename={() => setRenaming(true)} channelName={channelName} canEdit={canEdit} />
      {canEdit && <RenameTeamDialog team={renaming ? record : null} reasonOptional onClose={() => setRenaming(false)} />}
      {canEdit && <EditStandupChannelDialog team={editingChannel ? record : null} reasonOptional onClose={() => setEditingChannel(false)} />}
      {canEdit && <PullFromSlackDialog
        team={pulling ? team : null}
        reasonOptional
        onClose={(added) => {
          setPulling(false);
          if (added) toast(`${added} ${added === 1 ? 'person' : 'people'} added to ${team.name}.`, 'success');
        }}
      />}
      {canEdit && <AddMemberDialog open={adding} teamId={team.id} teamName={team.name} reasonOptional onClose={() => setAdding(false)} />}
      {canEdit && removing && <RemoveMemberDialog team={team} person={removing} reasonOptional onClose={() => setRemoving(null)} />}
    </div>
  );
}
