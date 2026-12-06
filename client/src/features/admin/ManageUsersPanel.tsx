import { useMemo, useState } from 'react';
import { CaretDown, Plus, Trash } from '@phosphor-icons/react';
import { Avatar } from '../../app/components/ui/avatar';
import { Badge } from '../../app/components/ui/badge';
import { Button } from '../../app/components/ui/button';
import { Checkbox, CheckboxField } from '../../app/components/ui/checkbox';
import { Dialog, DialogBody, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '../../app/components/ui/dialog';
import { Input } from '../../app/components/ui/input';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '../../app/components/ui/select';
import type { PersonRecord, TeamRecord, TeamRole } from '../../app/types/types';
import { errorMessage } from '../../services/api';
import { useToast } from '../../app/components/ui/toast';
import { useChangePersonRole, usePeopleDirectory, useRemoveNextLevelManager, useSetPersonLeads, useSetPersonReadOnly } from './hooks';
import { RemoveMemberDialog } from '../team/RemoveMemberDialog';
import { ReasonFormDialog } from '../team/ReasonFormDialog';
import { AdminToggleDialog } from './PersonDialogs';
import { AddUserDialog } from './AddUserDialog';
import { PeopleFilters } from '../team/PeopleFilters';
import type { RoleFilter } from '../team/memberFilter';
import { filterMembers } from '../team/memberFilter';

const ROLE_LABEL: Record<TeamRole, string> = { none: 'No role yet', member: 'Member', manager: 'Manager', next_level: 'Next-level manager', admin: 'Admin' };
const NEXT_ROLE: Record<TeamRole, TeamRole[]> = {
  none: ['member', 'manager'], member: ['manager'], manager: ['member', 'next_level'], next_level: ['manager', 'admin'], admin: ['next_level'],
};

export function ManageUsersPanel({ teams, members, isAdmin, leadTeamIds = [], readOnly = false }: {
  teams: TeamRecord[];
  members: PersonRecord[];
  isAdmin: boolean;
  leadTeamIds?: string[];
  readOnly?: boolean;
}) {
  const peopleQuery = usePeopleDirectory();
  const changeRole = useChangePersonRole();
  const setLeads = useSetPersonLeads();
  const removeNextLevel = useRemoveNextLevelManager();
  const setReadOnly = useSetPersonReadOnly();
  const { toast } = useToast();
  const [target, setTarget] = useState<PersonRecord | null>(null);
  const [role, setRole] = useState<TeamRole>('member');
  const [teamId, setTeamId] = useState('');
  const [replacementId, setReplacementId] = useState('');
  const [reason, setReason] = useState('');
  const [leadTarget, setLeadTarget] = useState<PersonRecord | null>(null);
  const [selectedLeads, setSelectedLeads] = useState<string[]>([]);
  const [leadReason, setLeadReason] = useState('');
  const [removing, setRemoving] = useState<PersonRecord | null>(null);
  const [removingNextLevel, setRemovingNextLevel] = useState<PersonRecord | null>(null);
  const [revokingAdmin, setRevokingAdmin] = useState<PersonRecord | null>(null);
  const [addingUser, setAddingUser] = useState(false);
  const [search, setSearch] = useState('');
  const [roleFilter, setRoleFilter] = useState<RoleFilter>('all');
  const [openGroups, setOpenGroups] = useState<Record<string, boolean>>({ admins: true, next_level: true, managers: true, members: true });

  const all = peopleQuery.data ?? [];
  const allowedTeamIds = isAdmin ? null : new Set(leadTeamIds);
  const visible = all.filter((p) => isAdmin || (p.teamId !== null && allowedTeamIds?.has(p.teamId)));
  const filtered = filterMembers(visible, search, roleFilter);
  const byRole = useMemo(() => ({
    admins: filtered.filter((p) => p.isAdmin),
    next_level: filtered.filter((p) => p.role === 'next_level'),
    managers: filtered.filter((p) => p.role === 'manager'),
    members: filtered.filter((p) => p.role === 'member'),
  }), [filtered]);

  function beginRoleChange(person: PersonRecord, to: TeamRole) {
    setTarget(person);
    setRole(to);
    setTeamId(person.teamId ?? '');
    setReplacementId('');
    setReason('');
  }

  const oldTeamMembers = target?.teamId ? members.filter((p) => p.teamId === target.teamId && p.id !== target.id && p.role === 'member' && p.active) : [];
  const needsTeam = !!target && !target.teamId && (
    role === 'member' || role === 'manager' || (role === 'next_level' && target.role === 'admin')
  );
  const needsReplacement = target?.role === 'manager' && oldTeamMembers.length > 0;
  const roleBusy = changeRole.isPending;

  function submitRole() {
    if (!target) return;
    if (needsTeam && !teamId) return;
    if (needsReplacement && !replacementId) return;
    changeRole.mutate({
      personId: target.id,
      role: role === 'none' ? 'member' : role,
      teamId: needsTeam ? teamId : undefined,
      replacementId: needsReplacement ? replacementId : undefined,
      reason: reason.trim() || undefined,
    }, {
      onSuccess: () => { toast(`${target.displayName}'s role updated.`, 'success'); setTarget(null); },
      onError: (error) => toast(errorMessage(error), 'warning'),
    });
  }

  function beginLeads(person: PersonRecord) {
    setLeadTarget(person);
    setSelectedLeads(person.leadTeamIds ?? []);
    setLeadReason('');
  }

  function submitLeads() {
    if (!leadTarget) return;
    setLeads.mutate({ personId: leadTarget.id, teamIds: selectedLeads, reason: leadReason.trim() || undefined }, {
      onSuccess: () => { toast(`Teams updated for ${leadTarget.displayName}.`, 'success'); setLeadTarget(null); },
      onError: (error) => toast(errorMessage(error), 'warning'),
    });
  }

  if (peopleQuery.isError) return <p role="alert" className="text-sm text-danger-ink">{errorMessage(peopleQuery.error, 'Could not load people.')}</p>;
  if (!peopleQuery.data) return <p className="py-8 text-center text-sm text-ink-subtle">Loading people…</p>;

  const sections: [keyof typeof byRole, string][] = [['admins', 'Admins'], ['next_level', 'Next-level managers'], ['managers', 'Managers'], ['members', 'Members']];
  return (
    <div className="flex flex-col gap-3">
      <div className="overflow-hidden rounded-lg border border-line bg-surface shadow-raised">
        <div className="flex items-center justify-between gap-3 border-b border-line px-5 py-3">
          <div>
            <p className="font-semibold text-ink">People and roles</p>
            <p className="text-sm text-ink-subtle">Sync people from Slack, then assign team access or admin access.</p>
          </div>
          {!readOnly && <Button variant="outline" size="sm" onClick={() => setAddingUser(true)}><Plus size={14} aria-hidden />Add user</Button>}
        </div>
        <PeopleFilters search={search} onSearch={setSearch} role={roleFilter} onRole={setRoleFilter} />
        <div className="flex items-center gap-4 border-b border-line px-5 py-2 text-sm text-ink-subtle" aria-hidden><span className="flex-1 pl-12">Person</span><span className="w-[230px] text-center">Leads</span><span className="w-[130px]">Role</span><span className="size-9" /></div>
      {sections.map(([key, label]) => (
        <section key={key} className="border-t border-line first:border-t-0">
          <button type="button" aria-expanded={openGroups[key]} onClick={() => setOpenGroups((s) => ({ ...s, [key]: !s[key] }))} className="flex w-full items-center justify-between bg-surface-subtle px-5 py-3 text-left font-semibold text-ink">
            <span className="flex items-center gap-2"><CaretDown size={14} aria-hidden className={openGroups[key] ? 'text-ink-subtle' : '-rotate-90 text-ink-subtle'} />{label}</span><span className="text-sm font-normal tabular-nums text-ink-subtle">{byRole[key].length}</span>
          </button>
          {openGroups[key] && <ul>{byRole[key].map((person) => {
            const next = NEXT_ROLE[person.isAdmin && person.role === 'none' ? 'admin' : person.role];
            const adminRow = key === 'admins';
            const roleLabel = adminRow || (person.isAdmin && person.role === 'none') ? 'Admin' : ROLE_LABEL[person.role];
            const removeDisabled = adminRow
              ? false
              : person.role === 'next_level'
                ? !isAdmin || (person.leadTeamIds ?? []).length === 0
                : person.role === 'manager' || !person.teamId;
            const removeTitle = adminRow
              ? 'Revoke admin access'
              : person.role === 'next_level'
                ? (person.leadTeamIds ?? []).length === 0 ? 'Assign at least one team before removing' : 'Remove next-level manager'
                : person.role === 'manager'
                  ? 'Replace the team manager first'
                  : person.teamId ? 'Remove from team' : 'No team membership to remove';
            return <li key={person.id} className="flex flex-wrap items-center gap-3 border-t border-line px-5 py-3 first:border-t-0">
              <div className="flex min-w-0 flex-1 items-center gap-3"><Avatar size="md" name={person.displayName} /><div className="min-w-0"><span className="block truncate font-medium text-ink">{person.displayName} {!person.active && <Badge tone="neutral" className="ml-1">Inactive</Badge>}</span><span className="block truncate text-sm text-ink-subtle">{person.email}{person.teamName ? ` · ${person.teamName}` : ''}</span></div></div>
              <div className="flex w-[230px] shrink-0 items-center justify-center gap-2 whitespace-nowrap">
                {isAdmin && person.role === 'next_level' && !person.isAdmin && <label
                  className="inline-flex cursor-pointer items-center gap-1.5 whitespace-nowrap text-xs text-ink-muted"
                  title="Can view led teams, but cannot change tasks or people."
                >
                  <Checkbox
                    className="size-3"
                    aria-label={`Read-only for ${person.displayName}`}
                    checked={person.readOnly ?? false}
                    disabled={setReadOnly.isPending}
                    onCheckedChange={(checked) => setReadOnly.mutate({ personId: person.id, readOnly: checked === true }, {
                      onSuccess: () => toast(`${person.displayName} is now ${checked === true ? 'read-only' : 'able to edit'} on led teams.`, 'success'),
                      onError: (error) => toast(errorMessage(error), 'warning'),
                    })}
                  />
                  Read-only
                </label>}
                {person.role === 'next_level' && (isAdmin
                  ? <Button variant="outline" size="sm" onClick={() => beginLeads(person)}>Leads · {(person.leadTeamIds ?? []).length} teams</Button>
                  : <span className="text-sm text-ink-subtle">Leads · {(person.leadTeamIds ?? []).length} teams</span>)}
              </div>
              <div className="flex w-[130px] items-center">
                {!readOnly && person.active && next.length > 0 && <Select value="current" onValueChange={(v) => beginRoleChange(person, v as TeamRole)}>
                  <SelectTrigger aria-label={`Change role for ${person.displayName}`} className="w-[130px] py-1.5 text-sm"><SelectValue>{roleLabel}</SelectValue></SelectTrigger>
                  <SelectContent>{next.map((r) => <SelectItem key={r} value={r}>{ROLE_LABEL[r]}</SelectItem>)}</SelectContent>
                </Select>}
              </div>
              {!readOnly && <div className="flex size-9 items-center justify-center">
                <Button
                  variant="ghost"
                  size="icon"
                  disabled={removeDisabled}
                  aria-label={adminRow ? `Revoke admin access from ${person.displayName}` : person.role === 'next_level' ? `Remove ${person.displayName}` : person.role === 'manager' ? `Replace ${person.displayName} before removing them` : `Remove ${person.displayName} from ${person.teamName ?? 'team'}`}
                  title={removeTitle}
                  onClick={() => adminRow ? setRevokingAdmin(person) : person.role === 'next_level' ? setRemovingNextLevel(person) : setRemoving(person)}
                ><Trash size={16} aria-hidden /></Button>
              </div>}
            </li>;
          })}{byRole[key].length === 0 && <li className="px-5 py-5 text-sm text-ink-subtle">No people in this group.</li>}</ul>}
        </section>
      ))}
      </div>

      <Dialog open={!!target} onOpenChange={(open) => !open && setTarget(null)}>
        <DialogContent>
          <DialogHeader><div><DialogTitle>Change role for {target?.displayName}</DialogTitle><DialogDescription>This change is audited. The reason is optional.</DialogDescription></div></DialogHeader>
          <DialogBody className="flex flex-col gap-4">
            {needsTeam && <div><label className="mb-1 block text-sm font-medium text-ink" htmlFor="role-team">Team</label><Select value={teamId} onValueChange={setTeamId}><SelectTrigger id="role-team"><SelectValue placeholder="Choose a team" /></SelectTrigger><SelectContent>{teams.map((team) => <SelectItem key={team.id} value={team.id}>{team.name}</SelectItem>)}</SelectContent></Select></div>}
            {needsReplacement && <div><label className="mb-1 block text-sm font-medium text-ink" htmlFor="role-replacement">Replacement manager</label><Select value={replacementId} onValueChange={setReplacementId}><SelectTrigger id="role-replacement"><SelectValue placeholder="Choose a team member" /></SelectTrigger><SelectContent>{oldTeamMembers.map((person) => <SelectItem key={person.id} value={person.id}>{person.displayName}</SelectItem>)}</SelectContent></Select></div>}
            <div><label className="mb-1 block text-sm font-medium text-ink" htmlFor="role-reason">Reason (optional)</label><Input id="role-reason" value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} /></div>
          </DialogBody>
          <DialogFooter><Button variant="ghost" onClick={() => setTarget(null)}>Cancel</Button><Button disabled={roleBusy || (needsTeam && !teamId) || (needsReplacement && !replacementId)} onClick={submitRole}>Save role</Button></DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog open={!!leadTarget} onOpenChange={(open) => !open && setLeadTarget(null)}>
        <DialogContent>
          <DialogHeader><div><DialogTitle>Teams led by {leadTarget?.displayName}</DialogTitle><DialogDescription>Select every team this next-level manager leads.</DialogDescription></div></DialogHeader>
          <DialogBody className="flex flex-col gap-3">
            {teams.map((team) => <CheckboxField key={team.id} label={team.name} checked={selectedLeads.includes(team.id)} onCheckedChange={(checked) => setSelectedLeads((ids) => checked ? [...ids, team.id] : ids.filter((id) => id !== team.id))} />)}
            <div><label className="mb-1 block text-sm font-medium text-ink" htmlFor="leads-reason">Reason (optional)</label><Input id="leads-reason" value={leadReason} onChange={(e) => setLeadReason(e.target.value)} maxLength={500} /></div>
          </DialogBody>
          <DialogFooter><Button variant="ghost" onClick={() => setLeadTarget(null)}>Cancel</Button><Button disabled={setLeads.isPending} onClick={submitLeads}>Save teams</Button></DialogFooter>
        </DialogContent>
      </Dialog>

      {removingNextLevel && <ReasonFormDialog
        open
        title={`Remove ${removingNextLevel.displayName}?`}
        description="Their active team-lead assignments will end. Their role and task history stay intact; open tasks will appear in Needs reassignment."
        placeholder="Why is this person being removed?"
        submitLabel="Remove next-level manager"
        destructive
        busy={removeNextLevel.isPending}
        onClose={() => setRemovingNextLevel(null)}
        onSubmit={(reason, fail) => removeNextLevel.mutate(
          { personId: removingNextLevel.id, reason },
          {
            onSuccess: () => { toast(`${removingNextLevel.displayName} removed.`, 'success'); setRemovingNextLevel(null); },
            onError: (error) => fail(errorMessage(error)),
          },
        )}
      />}
      <AddUserDialog open={addingUser} teams={teams} members={members} isAdmin={isAdmin} onClose={() => setAddingUser(false)} />

      {revokingAdmin && <AdminToggleDialog person={revokingAdmin} isAdmin={false} onClose={() => setRevokingAdmin(null)} />}

      {removing?.teamId && <RemoveMemberDialog team={{ id: removing.teamId, name: removing.teamName ?? teams.find((t) => t.id === removing.teamId)?.name ?? 'team' }} person={removing} reasonOptional onClose={() => setRemoving(null)} />}
    </div>
  );
}
