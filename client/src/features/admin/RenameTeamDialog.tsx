import { useEffect, useState } from 'react';
import { Input } from '../../app/components/ui/input';
import { Label } from '../../app/components/ui/label';
import { useToast } from '../../app/components/ui/toast';
import type { TeamRecord } from '../../app/types/types';
import { errorMessage } from '../../services/api';
import { ReasonFormDialog } from '../team';
import { useRenameTeam } from './hooks';

/** Rename a team. Audited: an admin must give a reason, the team's own manager need not. */
export function RenameTeamDialog({ team, reasonOptional = false, onClose }: { team: TeamRecord | null; reasonOptional?: boolean; onClose: () => void }) {
  const rename = useRenameTeam();
  const { toast } = useToast();
  const [name, setName] = useState('');
  useEffect(() => { setName(team?.name ?? ''); }, [team]);

  return (
    <ReasonFormDialog
      open={!!team}
      title={`Rename ${team?.name}`}
      description="The new name shows everywhere straight away. Tasks and people stay as they are."
      placeholder="Why is the team being renamed?"
      submitLabel="Save name"
      reasonOptional={reasonOptional}
      busy={rename.isPending}
      autoFocusReason={false}
      onClose={onClose}
      onSubmit={(reason, fail) => {
        const next = name.trim();
        if (!next) return fail('Give the team a name.');
        if (next === team!.name) return fail('That is already the team’s name.');
        rename.mutate(
          { teamId: team!.id, name: next, reason },
          { onSuccess: () => { toast(`Renamed to ${next}.`, 'success'); onClose(); }, onError: (e) => fail(errorMessage(e)) },
        );
      }}
    >
      <div>
        <Label htmlFor="team-rename">Team name<span aria-hidden className="text-danger"> *</span><span className="sr-only"> (required)</span></Label>
        <Input id="team-rename" className="mt-2" autoComplete="off" autoFocus value={name} onChange={(e) => setName(e.target.value)} maxLength={100} />
      </div>
    </ReasonFormDialog>
  );
}
