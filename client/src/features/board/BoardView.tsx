import { useState } from 'react';
import { useEffect } from 'react';
import { Navigate, useLocation, useNavigate, useParams } from 'react-router-dom';
import { ChartBar, Eye, Plus, UploadSimple, UsersThree } from '@phosphor-icons/react';
import { ErrorBoundary } from '../../app/components/ErrorBoundary';
import { PageLoading } from '../../app/components/PageLoading';
import { Alert } from '../../app/components/ui/alert';
import { Button } from '../../app/components/ui/button';
import { EmptyState } from '../../app/components/ui/empty-state';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '../../app/components/ui/select';
import { useToast } from '../../app/components/ui/toast';
import { slugify } from '../../app/lib/slug';
import { setSharedTeamSelection, useSharedTeamSelection } from '../../app/lib/teamSelection';
import { STATUS_LABEL, type BoardFilter, type ColumnSizes, type Me, type Task, type TeamRecord, type Transition } from '../../app/types/types';
import { useCurrentUser } from '../../hooks';
import { errorMessage } from '../../services/api';
import { useTeams } from '../admin';
import { NoTeamPage } from '../team';
import { OrphanBanner } from './components/BoardPanels';
import { BoardSearch } from './components/BoardSearch';
import { FilterMenu } from './components/FilterMenu';
import { ImportDialog } from './components/ImportDialog';
import { KanbanBoard } from './components/KanbanBoard';
import { ReasonDialog } from './components/ReasonDialog';
import { ReportDialog } from './components/ReportDialog';
import { TaskDetailSheet } from './components/TaskDetailSheet';
import { TaskFormDialog } from './components/TaskFormDialog';
import { useBoard, useBoardParams, useMoveTask } from './hooks';

const FILTERS: BoardFilter[] = ['needs_review', 'overdue', 'blocked', 'due_week'];

const STAT_ITEMS = [
  ['todo', 'To Do'],
  ['in_progress', 'In Progress'],
  ['blocked', 'Blocked'],
  ['overdue', 'Overdue'],
  ['done', 'Done'],
] as const;

/**
 * One board per team. Managers use `/manager/:team`; admins use `/admin/teamboards/:team` for other teams.
 */
export function BoardView({ adminView = false }: { adminView?: boolean }) {
  const { data: me } = useCurrentUser();
  const params = useParams();
  if (!me) return <p className="p-8 text-base text-ink-subtle">Loading your board…</p>;
  if (adminView) return (me.isAdmin || me.isNextLevel) ? <AdminBoards me={me} /> : <Navigate to="/" replace />;
  if (me.isNextLevel || (me.isAdmin && (!!me.team || !!me.leadTeamIds?.length))) return <ManagerBoards me={me} />;
  if (!me.team) return <NoTeamPage />;
  if (params.team && params.team !== slugify(me.team.name)) return <Navigate to={`/manager/${slugify(me.team.name)}`} replace />;
  const basePath = `/manager/${slugify(me.team.name)}`;
  return <BoardInner me={me} teamId={me.team.id} routeTaskId={params.taskId ?? null} basePath={basePath} />;
}

/** Admin only: pick a team (the `?team=` URL param remembers it) and read its board. No actions. */
function AdminBoards({ me }: { me: Me }) {
  const teams = useTeams(true);
  const { team: asked, taskId } = useParams();
  const [selection] = useSharedTeamSelection();
  useEffect(() => {
    if (!teams.data) return;
    const selected = teams.data.find((t) => slugify(t.name) === asked)
      ?? teams.data.find((t) => t.id === selection)
      ?? teams.data.find((t) => t.id === me.team?.id)
      ?? teams.data[0];
    if (selected) setSharedTeamSelection(selected.id);
  }, [asked, me.team?.id, selection, teams.data]);
  if (teams.isError) return <div className="mx-auto max-w-[720px] p-8"><Alert variant="danger" title="Could not load teams">{errorMessage(teams.error)}</Alert></div>;
  if (!teams.data) return <PageLoading label="Loading teams…" />;
  if (teams.data.length === 0) {
    return <div className="mx-auto max-w-[720px] p-8"><EmptyState icon={UsersThree} title="No teams yet" description="Create a team in Manage users first." /></div>;
  }
  const team = teams.data.find((t) => slugify(t.name) === asked);
  if (!team) {
    // Their own team if they run one, else the first team.
    const pick = teams.data.find((t) => t.id === selection) ?? teams.data.find((t) => t.id === me.team?.id) ?? teams.data[0];
    return <Navigate to={`/admin/teamboards/${slugify(pick.name)}`} replace />;
  }
  return <BoardInner me={me} teams={teams.data} teamId={team.id} routeTaskId={taskId ?? null} basePath={`/admin/teamboards/${slugify(team.name)}`} />;
}

/** Next-level managers and admins with team access choose a board from the teams they may manage. */
function ManagerBoards({ me }: { me: Me }) {
  const teams = useTeams(true);
  const { team: asked, taskId } = useParams();
  const navigate = useNavigate();
  const available = (teams.data ?? []).filter((t) => !me.isAdmin || t.id === me.team?.id || me.leadTeamIds?.includes(t.id));
  useEffect(() => {
    if (!teams.data) return;
    const requested = available.find((t) => slugify(t.name) === asked);
    const own = available.find((t) => t.id === me.team?.id);
    const selected = requested ?? own ?? available[0];
    if (selected) setSharedTeamSelection(selected.id);
    if (!asked && selected) navigate(`/manager/${slugify(selected.name)}`, { replace: true });
  }, [asked, available, me.team?.id, navigate, teams.data]);
  if (teams.isError) return <div className="mx-auto max-w-[720px] p-8"><Alert variant="danger" title="Could not load teams">{errorMessage(teams.error)}</Alert></div>;
  if (!teams.data) return <PageLoading label="Loading teams…" />;
  if (!available.length) return <NoTeamPage />;
  const team = available.find((t) => slugify(t.name) === asked) ?? available.find((t) => t.id === me.team?.id) ?? available[0];
  if (asked && !available.some((t) => slugify(t.name) === asked)) return <Navigate to={`/manager/${slugify(team.name)}`} replace />;
  return <BoardInner me={me} teams={available} teamId={team.id} routeTaskId={taskId ?? null} basePath={`/manager/${slugify(team.name)}`} />;
}

/** "NPI (Asha Rao)": the team, then the manager who runs it. */
const teamOption = (t: TeamRecord) => `${t.name} (${t.manager?.displayName ?? 'No manager'})`;

function BoardInner({ me, teams, teamId, routeTaskId, basePath }: { me: Me; teams?: TeamRecord[]; teamId: string; routeTaskId: string | null; basePath: string }) {
  const p = useBoardParams(teamId, routeTaskId);
  const navigate = useNavigate();
  const location = useLocation();
  const [sizes, setSizes] = useState<ColumnSizes>({});
  const board = useBoard(p.query, sizes);
  const move = useMoveTask();
  const { toast } = useToast();

  const [form, setForm] = useState<{ task?: Task } | null>(null);
  const [pending, setPending] = useState<{ task: Task; transition: Transition } | null>(null);
  const [reasonError, setReasonError] = useState<string | null>(null);
  const [reportOpen, setReportOpen] = useState(false);
  const [importOpen, setImportOpen] = useState(false);

  function openTask(id: string | null) {
    const query = id ? location.search : '';
    navigate(id ? `${basePath}/${id}${query}` : basePath, { replace: !id });
  }

  function runTransition(task: Task, tr: Transition) {
    if (tr.needsReason) {
      setReasonError(null);
      setPending({ task, transition: tr });
      return;
    }
    move.mutate(
      { id: task.id, to: tr.to },
      {
        onSuccess: () => toast(`“${task.title}” moved to ${STATUS_LABEL[tr.to]}.`, 'success'),
        onError: (e) => toast(errorMessage(e), 'danger'),
      },
    );
  }

  function confirmReason(note: string, completedOn?: string) {
    if (!pending) return;
    move.mutate(
      { id: pending.task.id, to: pending.transition.to, note, completedOn },
      {
        onSuccess: () => {
          toast(`“${pending.task.title}” moved to ${STATUS_LABEL[pending.transition.to]}.`, 'success');
          setPending(null);
        },
        onError: (e) => setReasonError(errorMessage(e)),
      },
    );
  }

  function rejectDrop(task: Task, to: string) {
    const from = STATUS_LABEL[task.status];
    const target = STATUS_LABEL[to as keyof typeof STATUS_LABEL];
    const hint = task.actions.transitions.length
      ? `From ${from} you can move it to ${task.actions.transitions.map((t) => STATUS_LABEL[t.to]).join(' or ')}.`
      : `You have no moves on it right now.`;
    toast(`Can't move “${task.title}” from ${from} to ${target}. ${hint}`, 'warning');
  }

  // First load only (later loads keep the previous board on screen): wait for the
  // data so the filters, person dropdown and columns appear together, not one by one.
  if (!board.data) {
    return board.isError
      ? <p role="alert" className="p-8 text-base text-danger-ink">{errorMessage(board.error, 'Could not load the board.')}</p>
      : <PageLoading label="Loading board…" />;
  }
  const tasks = board.data.tasks;
  const teamName = board.data.team.name;
  const readOnly = board.data.readOnly;

  return (
    <div className="mx-auto flex w-full max-w-[1800px] flex-col gap-4 px-6 py-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="font-display text-xl font-semibold text-ink">{teamName} board</h1>
          <p className="mt-0.5 text-base text-ink-muted">
            {p.query.attention
              ? `Only what needs ${readOnly ? 'attention' : 'you'}: overdue, blocked, waiting in Review, or without an owner.`
              : 'Every task on the team.'}
          </p>
          {readOnly && (
            <p className="mt-1.5 flex items-center gap-1.5 text-sm font-medium text-ink-muted">
              <Eye size={14} aria-hidden />
              Read-only view of {teamName}
              {board.data.team.manager && <span className="font-normal text-ink-subtle">· managed by {board.data.team.manager.displayName}</span>}
            </p>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {teams && (
            <div className="w-[300px]">
              <Select value={board.data.team.id} onValueChange={(id) => {
                const next = teams.find((t) => t.id === id);
                if (!next) return;
                setSharedTeamSelection(id);
                const prefix = basePath.startsWith('/admin/') ? '/admin/teamboards' : '/manager';
                navigate(`${prefix}/${slugify(next.name)}`);
              }}>
              <SelectTrigger aria-label="Team" className="py-2"><SelectValue /></SelectTrigger>
              <SelectContent>
                  {teams.map((t) => <SelectItem key={t.id} value={t.id}>{teamOption(t)}</SelectItem>)}
                </SelectContent>
              </Select>
            </div>
          )}
          <Button variant="outline" onClick={() => setReportOpen(true)}>
            <ChartBar size={14} aria-hidden />
            Report
          </Button>
          {!readOnly && (
            <Button variant="outline" onClick={() => setImportOpen(true)}>
              <UploadSimple size={14} aria-hidden />
              Import
            </Button>
          )}
          {!readOnly && (
            <Button onClick={() => setForm({})}>
              <Plus size={14} aria-hidden />
              Add task
            </Button>
          )}
        </div>
      </div>

      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-5" aria-label="Task counts">
        {STAT_ITEMS.map(([key, label]) => (
          <div key={key} className="rounded-lg border border-line bg-surface px-4 py-3">
            <dt className="text-sm text-ink-muted">{label}</dt>
            <dd className="font-display text-xl font-semibold text-ink">{board.data.stats[key]}</dd>
          </div>
        ))}
      </dl>

      <div className="flex flex-wrap items-center gap-x-4 gap-y-3">
        <BoardSearch value={p.query.search} onChange={p.setSearch} />

        {board.data.people.length > 0 && (
          <div className="w-[200px]">
            <Select value={p.query.personId ?? 'everyone'} onValueChange={(v) => p.setPerson(v === 'everyone' ? null : v)}>
              <SelectTrigger aria-label="Person" className="py-2"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="everyone">Everyone</SelectItem>
                {board.data.people.map((person) => <SelectItem key={person.id} value={person.id}>{person.displayName}{person.id === me.user.id ? ' (You)' : ''}</SelectItem>)}
              </SelectContent>
            </Select>
          </div>
        )}

        <FilterMenu
          options={FILTERS}
          selected={p.query.filters}
          counts={board.data.filterCounts}
          attention={{ checked: p.query.attention, count: board.data.attentionCount, onChange: p.setAttention }}
          onToggle={p.toggleFilter}
          onClear={p.clearFilters}
        />
      </div>

      <OrphanBanner tasks={board.data.orphans} onOpen={openTask} readOnly={readOnly} />

      {board.isError && <p role="alert" className="text-base text-danger-ink">{errorMessage(board.error, 'Could not load the board.')}</p>}

      <ErrorBoundary label="The board">
        <KanbanBoard
          tasks={tasks}
          columnTotals={board.data.columnTotals}
          sizes={sizes}
          onSizesChange={setSizes}
          onOpen={openTask}
          onTransition={runTransition}
          onBlockedDrop={rejectDrop}
          readOnly={readOnly}
        />
      </ErrorBoundary>

      <TaskDetailSheet
        taskId={p.taskId}
        me={me}
        readOnly={readOnly}
        onClose={() => openTask(null)}
        onEdit={(t) => setForm({ task: t })}
        onTransition={runTransition}
      />
      <TaskFormDialog
        open={!!form}
        me={me}
        task={form?.task}
        defaultAssigneeId={p.query.personId}
        assignable={board.data.people}
        teamId={board.data.team.id}
        onClose={(saved) => {
          setForm(null);
          if (saved) toast(form?.task ? 'Task updated.' : 'Task added.', 'success');
        }}
      />
      <ImportDialog
        open={importOpen}
        teamId={board.data.team.id}
        onClose={(created) => {
          setImportOpen(false);
          if (created) toast(`${created} ${created === 1 ? 'task' : 'tasks'} added.`, 'success');
        }}
      />
      <ReportDialog open={reportOpen} query={p.query} canAllTeams={me.isAdmin} onClose={() => setReportOpen(false)} />
      <ReasonDialog pending={pending} busy={move.isPending} error={reasonError} onCancel={() => setPending(null)} onConfirm={confirmReason} />
    </div>
  );
}
