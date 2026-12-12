import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { ArrowBendUpLeft, ChatCircle, Clock, DownloadSimple, File, PencilSimple, Prohibit, Trash, UserSwitch } from '@phosphor-icons/react';
import { Avatar } from '../../../app/components/ui/avatar';
import { Badge } from '../../../app/components/ui/badge';
import { Button } from '../../../app/components/ui/button';
import { Dialog, DialogBody, DialogCloseButton, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '../../../app/components/ui/dialog';
import { Label } from '../../../app/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '../../../app/components/ui/select';
import { Sheet, SheetBody, SheetContent, SheetDescription, SheetFooter, SheetHeader, SheetTitle } from '../../../app/components/ui/sheet';
import { FilterTabsList, FilterTabsTrigger, Tabs, TabsContent } from '../../../app/components/ui/tabs';
import { Textarea } from '../../../app/components/ui/textarea';
import { useToast } from '../../../app/components/ui/toast';
import { StatusChip } from '../../../app/components/ui/status-chip';
import { formatDateTime, formatDue } from '../../../app/lib/format';
import { STATUS_LABEL, type ActivityAttachment, type ActivityItem, type Me, type Task, type Transition } from '../../../app/types/types';
import { errorMessage } from '../../../services/api';
import { useAddComment, useDeleteTask, useTask, useUpdateTask } from '../hooks';
import { useMarkTaskCommentsSeen } from '../../notifications/hooks';
import { getActivityAttachmentPreview } from '../../../services/tasks';

function AttachmentMessage({ file, canOpenSlack }: { file: ActivityAttachment; canOpenSlack: boolean }) {
  const [src, setSrc] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [imageOpen, setImageOpen] = useState(false);
  const { toast } = useToast();
  const isMedia = /^(image|video|audio)\//.test(file.mimetype);
  async function download() {
    if (!file.previewUrl) return;
    setDownloading(true);
    try {
      const blob = await getActivityAttachmentPreview(`${file.previewUrl}?download=true`);
      const objectUrl = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = objectUrl;
      link.download = file.name;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
    } catch {
      toast('Could not download this file. Try again or open it in Slack.', 'danger');
    } finally {
      setDownloading(false);
    }
  }
  useEffect(() => {
    if (!isMedia || !file.previewUrl) return;
    let active = true;
    let objectUrl: string | null = null;
    getActivityAttachmentPreview(file.previewUrl)
      .then((blob) => {
        if (!active) return;
        objectUrl = URL.createObjectURL(blob);
        setSrc(objectUrl);
      })
      .catch(() => { if (active) setFailed(true); });
    return () => {
      active = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [file.previewUrl, isMedia]);

  return (
    <div className="mt-2 overflow-hidden rounded-lg border border-line bg-surface-subtle">
      {src && !failed && file.mimetype.startsWith('image/') && (
        <button
          type="button"
          aria-label={`Open image: ${file.name}`}
          onClick={() => setImageOpen(true)}
          className="flex w-full cursor-zoom-in justify-center p-2 focus-ring"
        >
          <img src={src} alt={file.name} onError={() => setFailed(true)} className="max-h-80 max-w-full object-contain" />
        </button>
      )}
      <Dialog open={imageOpen} onOpenChange={setImageOpen}>
        <DialogContent className="max-h-[96vh] w-[96vw] max-w-[1200px]">
          <DialogHeader>
            <DialogTitle>{file.name}</DialogTitle>
            <DialogCloseButton />
          </DialogHeader>
          <DialogBody className="flex items-center justify-center p-3">
            {src && <img src={src} alt={file.name} onError={() => setFailed(true)} className="max-h-[calc(96vh-6rem)] max-w-full object-contain" />}
          </DialogBody>
        </DialogContent>
      </Dialog>
      {src && !failed && file.mimetype.startsWith('video/') && <div className="flex justify-center"><video src={src} controls preload="metadata" onError={() => setFailed(true)} className="max-h-80 max-w-full" aria-label={file.name} /></div>}
      {src && !failed && file.mimetype.startsWith('audio/') && <audio src={src} controls preload="metadata" onError={() => setFailed(true)} className="w-full p-3" aria-label={file.name} />}
      {isMedia && !src && !failed && <p className="p-4 text-center text-sm text-ink-subtle">Loading preview…</p>}
      {(!isMedia || failed) && (
        <div className="flex min-w-0 flex-wrap items-center justify-center gap-3 p-3 text-center">
          <File size={22} className="shrink-0 text-ink-subtle" aria-hidden />
          <span className="min-w-0 flex-1 truncate text-sm text-ink">{file.name}</span>
          {file.previewUrl && <Button type="button" variant="default" size="sm" onClick={() => void download()} disabled={downloading} className="inline-flex shrink-0 items-center gap-1"><DownloadSimple size={16} aria-hidden />{downloading ? 'Downloading…' : 'Download'}</Button>}
          {canOpenSlack && file.permalink && <a className="shrink-0 text-sm text-ink-muted hover:underline" href={file.permalink} target="_blank" rel="noreferrer noopener">Open in Slack</a>}
        </div>
      )}
      {isMedia && failed && !file.permalink && <p className="px-3 pb-3 text-xs text-ink-subtle">Preview unavailable.</p>}
    </div>
  );
}

interface Props {
  taskId: string | null;
  me: Me;
  /** An admin reading a team they do not run: no footer actions (the comment box stays, admins may comment). */
  readOnly?: boolean;
  onClose: () => void;
  onEdit: (t: Task) => void;
  onTransition: (t: Task, tr: Transition) => void;
}

/** Plain sentence for one timeline entry. Reasons are shown verbatim beneath it. */
function describeActivity(a: ActivityItem): string {
  const who = a.actor.displayName;
  switch (a.kind) {
    case 'created': return `${who} created the task`;
    case 'status': {
      const move = `${who} moved it from ${STATUS_LABEL[a.oldValue as Task['status']] ?? a.oldValue} to ${STATUS_LABEL[a.newValue as Task['status']] ?? a.newValue}`;
      return a.source === 'standup' ? `${move} by standup submit` : move;
    }
    case 'edit': return `${who} changed ${a.field}${a.oldValue !== null || a.newValue !== null ? ` from "${a.oldValue ?? 'none'}" to "${a.newValue ?? 'none'}"` : ''}`;
    case 'reassign': return `${who} reassigned it from ${a.oldValue} to ${a.newValue}`;
    case 'comment': return `${who} commented`;
  }
}

function CommentBox({ taskId }: { taskId: string }) {
  const add = useAddComment();
  const { toast } = useToast();
  const [text, setText] = useState('');
  return (
    <form
      className="flex shrink-0 flex-col gap-2 border-t border-line pt-3"
      onSubmit={(e) => {
        e.preventDefault();
        if (!text.trim()) return;
        add.mutate({ id: taskId, body: text.trim() }, { onSuccess: () => setText(''), onError: (err) => toast(errorMessage(err), 'danger') });
      }}
    >
      <Label htmlFor="task-comment">Add a comment</Label>
      <Textarea
        id="task-comment"
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            e.currentTarget.form?.requestSubmit();
          }
        }}
        maxLength={1000}
      />
      <p className="text-xs text-ink-subtle">Press Enter to comment; Shift+Enter for a new line.</p>
      <Button type="submit" variant="outline" size="sm" className="self-end" disabled={!text.trim() || add.isPending}>Comment</Button>
    </form>
  );
}

/** Conversation and history kept apart: comments open first, the audit trail is one tab away. */
function Discussion({ task, entries, me, selectedTab, onTabChange }: { task: Task; entries: ActivityItem[]; me: Me; selectedTab: string; onTabChange: (tab: string) => void }) {
  const comments = entries.filter((a) => a.kind === 'comment');
  const history = entries.filter((a) => a.kind !== 'comment');
  const commentsScroller = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const scroller = commentsScroller.current;
    if (scroller) scroller.scrollTop = scroller.scrollHeight;
  }, [task.id, comments.at(-1)?.id]);
  return (
    <Tabs value={selectedTab} onValueChange={onTabChange} className="flex min-h-0 flex-1 flex-col">
      <FilterTabsList aria-label="Comments and timeline" className="shrink-0">
        <FilterTabsTrigger value="comments" className="inline-flex items-center gap-1.5"><ChatCircle size={14} aria-hidden />Comments<Badge>{comments.length}</Badge></FilterTabsTrigger>
        <FilterTabsTrigger value="timeline" className="inline-flex items-center gap-1.5"><Clock size={14} aria-hidden />Timeline<Badge>{history.length}</Badge></FilterTabsTrigger>
      </FilterTabsList>

      <TabsContent value="comments" className="mt-0 hidden min-h-0 flex-1 flex-col data-[state=active]:flex">
        <div ref={commentsScroller} data-testid="task-comments-scroll" className="min-h-0 flex-1 overflow-y-auto py-3">
          {comments.length === 0 ? (
            <div className="flex min-h-full flex-col items-center justify-center gap-2 text-ink-subtle">
              <ChatCircle size={28} weight="light" aria-hidden />
              <p className="text-base">No comments yet.</p>
            </div>
          ) : (
            <ul className="flex flex-col gap-4">
              {comments.map((a) => (
                <li key={a.id} className="flex gap-2.5">
                  <Avatar size="sm" name={a.actor.displayName} className="mt-0.5" />
                  <div className="min-w-0 flex-1">
                    <p className="text-base"><span className="font-medium text-ink">{a.actor.displayName}</span> <span className="text-xs text-ink-subtle tabular-nums">{formatDateTime(a.createdAt)}</span>{a.source === 'slack' && <Badge className="ml-2">Slack</Badge>}</p>
                    {a.note && <p className="mt-0.5 whitespace-pre-wrap text-base text-ink-muted">{a.note}</p>}
                    {(a.attachments ?? []).map((file) => <AttachmentMessage key={file.id} file={file} canOpenSlack={a.actor.id === me.user.id} />)}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>
        {task.actions.canComment ? (
          <CommentBox taskId={task.id} />
        ) : (
          task.status === 'done' && <p className="mt-4 text-sm text-ink-subtle">Comments are closed on Done tasks.</p>
        )}
      </TabsContent>

      <TabsContent value="timeline" className="mt-0 hidden min-h-0 flex-1 overflow-y-auto data-[state=active]:block">
        <ol className="relative flex flex-col gap-4 border-l border-line py-3 pl-4">
          {history.map((a) => (
            <li key={a.id} className="relative">
              <span aria-hidden className="absolute -left-[21px] top-1.5 size-1.5 rounded-full bg-ink-subtle" />
              <p className="text-base text-ink">{describeActivity(a)}</p>
              {a.note && <p className="mt-1 rounded-sm bg-surface-subtle px-2 py-1.5 text-sm text-ink-muted">“{a.note}”</p>}
              <p className="mt-0.5 text-xs text-ink-subtle tabular-nums">{formatDateTime(a.createdAt)}</p>
            </li>
          ))}
        </ol>
        
      </TabsContent>
    </Tabs>
  );
}

export function TaskDetailSheet({ taskId, me, readOnly = false, onClose, onEdit, onTransition }: Props) {
  const [searchParams, setSearchParams] = useSearchParams();
  const detail = useTask(taskId);
  const del = useDeleteTask();
  const markCommentsSeen = useMarkTaskCommentsSeen();
  const { toast } = useToast();
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [reassign, setReassign] = useState(false);
  const task = detail.data?.task;
  const selectedTab = searchParams.get('tab') === 'timeline' ? 'timeline' : 'comments';
  useEffect(() => {
    if (taskId && detail.data?.task.id && selectedTab === 'comments') markCommentsSeen.mutate(taskId);
  }, [taskId, detail.data?.task.id, selectedTab]);
  function changeTab(tab: string) {
    const next = new URLSearchParams(searchParams);
    next.set('tab', tab);
    setSearchParams(next, { replace: true });
  }

  return (
    <Sheet open={!!taskId} onOpenChange={(o) => !o && onClose()}>
      <SheetContent aria-describedby={undefined}>
        {detail.isError ? (
          <>
            <SheetHeader><SheetTitle className="text-md font-semibold text-ink">Task not found</SheetTitle></SheetHeader>
            <SheetBody><p className="text-base text-ink-muted">This task does not exist or you cannot see it.</p></SheetBody>
          </>
        ) : !task ? (
          <>
            <SheetHeader><SheetTitle className="text-md font-semibold text-ink">Loading…</SheetTitle></SheetHeader>
            <SheetBody />
          </>
        ) : (
          <>
            <SheetHeader>
              <SheetTitle className="text-md font-semibold text-ink">{task.title}</SheetTitle>
              <SheetDescription asChild>
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  {/* The short id, shown only when a task is opened; the same one the Slack card carries. */}
                  <span className="text-sm font-semibold tabular-nums text-ink-muted">Task #{task.number}</span>
                  <StatusChip status={task.status} />
                  {task.overdue && <Badge className="border-danger-border bg-danger-subtle text-danger-ink">Overdue</Badge>}
                  {task.dueSoon && <Badge className="border-warning-border bg-warning-subtle text-warning-ink">Due soon</Badge>}
                  {task.returned && <Badge tone="teal">Returned{task.returnedCount > 1 ? ` ×${task.returnedCount}` : ''}</Badge>}
                  {task.needsReassignment && <Badge className="border-warning-border bg-warning-subtle text-warning-ink">Needs reassignment</Badge>}
                </div>
              </SheetDescription>
            </SheetHeader>

            <SheetBody className="flex min-h-0 flex-1 flex-col overflow-hidden">
              <div className="max-h-[42%] shrink-0 overflow-y-auto py-5">
              <div className="flex flex-col gap-4">
              {task.latestReason && (
                <div className="rounded-lg border border-line bg-surface-subtle px-3.5 py-3 text-base">
                  <p className="mb-1 flex items-center gap-1.5 font-semibold text-ink">
                    {task.latestReason.kind === 'blocked' ? <Prohibit size={14} aria-hidden /> : <ArrowBendUpLeft size={14} aria-hidden />}
                    {{ blocked: 'Blocked', sent_back: 'Sent back', reopened: 'Reopened' }[task.latestReason.kind]} by {task.latestReason.actorName}
                  </p>
                  <p className="text-ink-muted">{task.latestReason.note}</p>
                </div>
              )}

              {task.description && <p className="whitespace-pre-wrap text-base text-ink-muted">{task.description}</p>}

              <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2.5 text-base">
                <dt className="text-ink-subtle">Assignee</dt>
                <dd className="flex items-center gap-2 text-ink">{task.assignee.displayName} ({task.assignee.email}){!task.assignee.active && <span className="text-sm text-warning-ink">(inactive)</span>}</dd>
                {task.support && (
                  <>
                    <dt className="text-ink-subtle">Support</dt>
                    <dd className="flex items-center gap-2 text-ink">{task.support.displayName} ({task.support.email}){!task.support.active && <span className="text-sm text-warning-ink">(inactive)</span>}</dd>
                  </>
                )}
                <dt className="text-ink-subtle">Created by</dt>
                <dd className="text-ink">{task.creator.displayName} ({task.creator.email})</dd>
                <dt className="text-ink-subtle">Priority</dt>
                <dd className="capitalize text-ink">{task.priority}</dd>
                <dt className="text-ink-subtle">Due</dt>
                <dd className="text-ink tabular-nums">{formatDue(task.dueAt, task.status === 'done')}</dd>
              </dl>
              </div>
              </div>
              <Discussion key={task.id} task={task} entries={detail.data!.timeline} me={me} selectedTab={selectedTab} onTabChange={changeTab} />
            </SheetBody>

            {!readOnly && <SheetFooter className="justify-between">
              <div className="flex items-center gap-1">
                {task.status === 'done' && <p className="text-sm text-ink-subtle">Note: Completed tasks cannot be edited.</p>}
                {task.actions.canEdit && <Button variant="ghost" size="sm" onClick={() => onEdit(task)}><PencilSimple size={14} />Edit</Button>}
                {task.actions.canDelete && <Button variant="ghost" size="sm" onClick={() => setConfirmDelete(true)}><Trash size={14} />Delete</Button>}
                {task.actions.canChangeAssignee && <Button variant="ghost" size="sm" onClick={() => setReassign(true)}><UserSwitch size={14} />Reassign</Button>}
              </div>
              {/* Cards move by dragging. The one button is Resume on a blocked task, which has no obvious column to drop on. */}
              <div className="flex flex-wrap justify-end gap-2">
                {task.actions.transitions.filter((tr) => tr.kind === 'resume').map((tr) => (
                  <Button key={tr.to} size="sm" onClick={() => onTransition(task, tr)}>{tr.label}</Button>
                ))}
              </div>
            </SheetFooter>}

            <Dialog open={confirmDelete} onOpenChange={setConfirmDelete}>
              <DialogContent>
                <DialogHeader><div><DialogTitle>Delete this task?</DialogTitle><DialogDescription>{task.title}</DialogDescription></div></DialogHeader>
                <DialogBody><p className="text-base text-ink-muted">The task and its timeline are removed. This cannot be undone.</p></DialogBody>
                <DialogFooter>
                  <Button variant="ghost" onClick={() => setConfirmDelete(false)}>Cancel</Button>
                  <Button variant="destructive" disabled={del.isPending} onClick={() => del.mutate(task.id, { onSuccess: () => { setConfirmDelete(false); onClose(); toast('Task deleted.'); }, onError: (e) => toast(errorMessage(e), 'danger') })}>Delete</Button>
                </DialogFooter>
              </DialogContent>
            </Dialog>

            <ReassignDialog open={reassign} task={task} me={me} onClose={() => setReassign(false)} />
          </>
        )}
      </SheetContent>
    </Sheet>
  );
}

function ReassignDialog({ open, task, me, onClose }: { open: boolean; task: Task; me: Me; onClose: () => void }) {
  const update = useUpdateTask();
  const { toast } = useToast();
  const options = me.assignable;
  const [to, setTo] = useState('');

  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader><div><DialogTitle>Reassign task</DialogTitle><DialogDescription>{task.title}</DialogDescription></div></DialogHeader>
        <DialogBody>
          <Label htmlFor="reassign-to">New assignee</Label>
          <Select value={to} onValueChange={setTo}>
            <SelectTrigger id="reassign-to" className="mt-2"><SelectValue placeholder="Choose a person" /></SelectTrigger>
            <SelectContent>{options.filter((p) => p.id !== task.assignee.id).map((p) => <SelectItem key={p.id} value={p.id}>{p.displayName}</SelectItem>)}</SelectContent>
          </Select>
        </DialogBody>
        <DialogFooter>
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button
            disabled={!to || update.isPending}
            onClick={() => update.mutate({ id: task.id, patch: { assigneeId: to } }, { onSuccess: () => { onClose(); setTo(''); toast('Task reassigned.', 'success'); }, onError: (e) => toast(errorMessage(e), 'danger') })}
          >
            Reassign
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
