import { useEffect, useState } from 'react';
import { CheckboxField } from '../../app/components/ui/checkbox';
import { Label } from '../../app/components/ui/label';
import { Select, SelectContent, SelectItem, SelectSearchInput, SelectTrigger, SelectValue } from '../../app/components/ui/select';
import type { PersonRecord, TeamRecord } from '../../app/types/types';
import { errorMessage } from '../../services/api';
import { useToast } from '../../app/components/ui/toast';
import { ReasonFormDialog } from '../team/ReasonFormDialog';
import { useAddMember } from '../team/hooks';
import { useAdminCandidates, useChangePersonRole, useSetAdmin } from './hooks';

type AddRole = 'member' | 'manager' | 'next_level' | 'admin';

const ROLE_LABEL: Record<AddRole, string> = {
  member: 'Member', manager: 'Manager', next_level: 'Next-level manager', admin: 'Admin',
};

/** Assign a Slack-synced person their first Work Board role in one place. */
export function AddUserDialog({ open, teams, members, isAdmin, onClose }: { open: boolean; teams: TeamRecord[]; members: PersonRecord[]; isAdmin: boolean; onClose: () => void }) {
  const [query, setQuery] = useState('');
  const [person, setPerson] = useState<PersonRecord | null>(null);
  const [role, setRole] = useState<AddRole>('member');
  const [teamId, setTeamId] = useState('');
  const [teamIds, setTeamIds] = useState<string[]>([]);
  const [replacementId, setReplacementId] = useState('');
  const [replacementAcknowledged, setReplacementAcknowledged] = useState(false);
  const people = useAdminCandidates(open, query);
  const addMember = useAddMember(teamId);
  const changeRole = useChangePersonRole();
  const setAdmin = useSetAdmin();
  const { toast } = useToast();
  const team = teams.find((item) => item.id === teamId) ?? null;
  const candidates = (people.data ?? []).filter((item) => item.role === 'none' || (role === 'next_level' && item.role === 'manager'));
  const roles: AddRole[] = isAdmin ? ['member', 'manager', 'next_level', 'admin'] : ['member'];
  const busy = addMember.isPending || changeRole.isPending || setAdmin.isPending;
  const promotingManager = role === 'next_level' && person?.role === 'manager';
  const needsTeam = role === 'member' || role === 'manager';
  const needsLeadTeams = role === 'next_level';
  const needsReplacementAcknowledgement = role === 'manager' && !!team?.manager;
  const replacementOptions = promotingManager
    ? members.filter((item) => item.teamId === person?.teamId && item.role === 'member' && item.active)
    : [];
  const needsNextLevelReplacement = promotingManager && replacementOptions.length > 0;

  useEffect(() => {
    if (open) {
      setQuery('');
      setPerson(null);
      setRole('member');
      setTeamId('');
      setTeamIds([]);
      setReplacementId('');
      setReplacementAcknowledged(false);
    }
  }, [open]);

  function finish(name: string) {
    toast(`${name} added as ${ROLE_LABEL[role]}.`, 'success');
    onClose();
  }

  function submit(reason: string, fail: (message: string) => void) {
    if (!person) return fail('Choose a person from the Slack directory.');
    if (needsTeam && !teamId) return fail(`Choose a team for the ${ROLE_LABEL[role].toLowerCase()}.`);
    if (needsLeadTeams && teamIds.length === 0) return fail('Choose at least one team for the next-level manager to lead.');
    if (needsReplacementAcknowledgement && !replacementAcknowledged) return fail('Confirm who will replace the current manager.');
    if (needsNextLevelReplacement && !replacementId) return fail('Choose who will replace this manager.');

    if (role === 'admin') {
      setAdmin.mutate({ personId: person.id, isAdmin: true, reason }, {
        onSuccess: () => finish(person.displayName),
        onError: (error) => fail(errorMessage(error)),
      });
    } else if (role === 'member') {
      addMember.mutate({ personId: person.id, reason }, {
        onSuccess: () => finish(person.displayName),
        onError: (error) => fail(errorMessage(error)),
      });
    } else {
      changeRole.mutate({
        personId: person.id,
        role,
        teamId: role === 'member' || role === 'manager' ? teamId : undefined,
        teamIds: needsLeadTeams ? teamIds : undefined,
        replacementId: role === 'manager' ? team?.manager?.id : promotingManager ? replacementId || undefined : undefined,
        reason,
      }, {
        onSuccess: () => finish(person.displayName),
        onError: (error) => fail(errorMessage(error)),
      });
    }
  }

  return (
    <ReasonFormDialog
      open={open}
      title="Add user"
      description="Choose a person synced from Slack, then assign their Work Board role."
      placeholder="Why is this person being added?"
      submitLabel={`Add as ${ROLE_LABEL[role]}`}
      submitDisabled={!person || (needsTeam && !teamId) || (needsLeadTeams && teamIds.length === 0) || (needsReplacementAcknowledgement && !replacementAcknowledged) || (needsNextLevelReplacement && !replacementId)}
      reasonOptional={role === 'member'}
      busy={busy}
      autoFocusReason={false}
      onClose={onClose}
      onSubmit={submit}
    >
      <div>
        <Label htmlFor="add-user-person">Person</Label>
        <Select value={person?.id ?? ''} onValueChange={(id) => {
          const selected = candidates.find((item) => item.id === id) ?? null;
          setPerson(selected);
          setTeamId('');
          setTeamIds(role === 'next_level' && selected?.role === 'manager' && selected.teamId ? [selected.teamId] : []);
          setReplacementId('');
          setReplacementAcknowledged(false);
        }}>
          <SelectTrigger id="add-user-person"><SelectValue placeholder="Choose a person">{person ? `${person.displayName} (${person.email})` : undefined}</SelectValue></SelectTrigger>
          <SelectContent>
            <SelectSearchInput value={query} onValueChange={setQuery} placeholder="Search by name or email" aria-label="Search people" />
            {candidates.map((item) => <SelectItem key={item.id} value={item.id}>{item.displayName} ({item.email})</SelectItem>)}
            {candidates.length === 0 && <p className="px-3 py-2 text-sm text-ink-subtle">{people.isError ? errorMessage(people.error) : people.data ? 'No eligible Slack people match. Sync people from Slack first.' : 'Loading people…'}</p>}
          </SelectContent>
        </Select>
      </div>
      <div>
        <Label htmlFor="add-user-role">Role</Label>
        <Select value={role} onValueChange={(value) => {
          const next = value as AddRole;
          if (person?.role === 'manager' && next !== 'next_level') setPerson(null);
          setRole(next);
          setTeamId('');
          setTeamIds(next === 'next_level' && person?.role === 'manager' && person.teamId ? [person.teamId] : []);
          setReplacementId('');
          setReplacementAcknowledged(false);
        }}>
          <SelectTrigger id="add-user-role" className="mt-2"><SelectValue /></SelectTrigger>
          <SelectContent>
            {roles.map((value) => <SelectItem key={value} value={value}>{ROLE_LABEL[value]}</SelectItem>)}
          </SelectContent>
        </Select>
      </div>
      {promotingManager && person && <p className="text-sm text-ink-muted">{person.displayName} currently manages {person.teamName ?? 'their team'}. Their current team is selected and will remain among the teams they lead.</p>}
      {needsTeam && <div>
        <Label htmlFor="add-user-team">Team</Label>
        <Select value={teamId} onValueChange={(value) => { setTeamId(value); setReplacementAcknowledged(false); }}>
          <SelectTrigger id="add-user-team" className="mt-2"><SelectValue placeholder="Choose a team" /></SelectTrigger>
          <SelectContent>{teams.map((item) => <SelectItem key={item.id} value={item.id}>{item.name}</SelectItem>)}</SelectContent>
        </Select>
      </div>}
      {needsLeadTeams && <fieldset className="flex flex-col gap-2">
        <legend className="mb-1 text-sm font-medium text-ink">Teams to lead</legend>
        {teams.map((item) => <CheckboxField
          key={item.id}
          label={item.name}
          checked={teamIds.includes(item.id)}
          disabled={promotingManager && item.id === person?.teamId}
          onCheckedChange={(checked) => setTeamIds((ids) => checked ? [...ids, item.id] : ids.filter((id) => id !== item.id))}
        />)}
      </fieldset>}
      {needsReplacementAcknowledgement && team?.manager && <CheckboxField
        checked={replacementAcknowledged}
        onCheckedChange={(checked) => setReplacementAcknowledged(checked === true)}
        label={`Confirm ${person?.displayName} will replace ${team.manager.displayName} as manager of ${team.name}; ${team.manager.displayName} will become a member.`}
      />}
      {needsNextLevelReplacement && person?.teamName && <div>
        <Label htmlFor="add-user-replacement">Who should replace {person.displayName} as manager of {person.teamName}?</Label>
        <Select value={replacementId} onValueChange={setReplacementId}>
          <SelectTrigger id="add-user-replacement" className="mt-2"><SelectValue placeholder="Choose a replacement manager" /></SelectTrigger>
          <SelectContent>{replacementOptions.map((item) => <SelectItem key={item.id} value={item.id}>{item.displayName}</SelectItem>)}</SelectContent>
        </Select>
      </div>}
      {promotingManager && replacementOptions.length === 0 && <p className="text-sm text-ink-muted">This team has no active members available to take over, so its manager role will remain open.</p>}
    </ReasonFormDialog>
  );
}
