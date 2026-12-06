import * as DropdownMenu from '@radix-ui/react-dropdown-menu';
import { Bell, Check } from '@phosphor-icons/react';
import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Badge } from '../../../app/components/ui/badge';
import { timeAgo } from '../../../app/lib/format';
import { errorMessage } from '../../../services/api';
import { useToast } from '../../../app/components/ui/toast';
import { useMarkAllNotificationsRead, useMarkNotificationRead, useUnreadNotificationCount, useUnreadNotifications } from '../hooks';

export function NotificationsBell() {
  const navigate = useNavigate();
  const { toast } = useToast();
  const [open, setOpen] = useState(false);
  const count = useUnreadNotificationCount();
  const messages = useUnreadNotifications(open);
  const markOne = useMarkNotificationRead();
  const markAll = useMarkAllNotificationsRead();

  async function openTask(notificationId: string, taskId: string) {
    try {
      await markOne.mutateAsync(notificationId);
    } catch (error) {
      toast(errorMessage(error, 'Could not mark this message read.'), 'warning');
    }
    setOpen(false);
    navigate(`/tasks/${taskId}?tab=comments&n=${notificationId}`);
  }

  return (
    <DropdownMenu.Root open={open} onOpenChange={setOpen}>
      <DropdownMenu.Trigger asChild>
        <button
          type="button"
          aria-label={count.data ? `Updates, ${count.data} unread` : 'Updates'}
          className="relative inline-flex size-9 items-center justify-center rounded-md text-ink-muted transition-colors hover:bg-surface-hover hover:text-ink focus-ring"
        >
          <Bell size={20} aria-hidden />
          {(count.data ?? 0) > 0 && (
            <span className="absolute -right-1 -top-1 inline-flex min-w-4 items-center justify-center rounded-full border border-danger-border bg-danger-subtle px-1 text-[10px] font-semibold leading-4 text-danger-ink">
              {count.data! > 99 ? '99+' : count.data}
            </span>
          )}
        </button>
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content
          align="end"
          sideOffset={8}
          collisionPadding={12}
          className="z-50 w-[min(24rem,calc(100vw-1.5rem))] overflow-hidden rounded-lg border border-line bg-surface shadow-overlay data-[state=open]:animate-scale-in data-[state=closed]:animate-scale-out"
        >
          <header className="flex items-center justify-between gap-3 border-b border-line px-4 py-3">
            <div className="flex items-center gap-2">
                <h2 className="text-base font-semibold text-ink">Updates</h2>
              {(count.data ?? 0) > 0 && <Badge tone="teal">{count.data} unread</Badge>}
            </div>
            {(count.data ?? 0) > 0 && (
              <button
                type="button"
                disabled={markAll.isPending}
                className="inline-flex items-center gap-1 rounded-sm px-2 py-1 text-sm font-medium text-ink-muted hover:bg-surface-hover hover:text-ink focus-ring disabled:opacity-50"
                onClick={() => markAll.mutate(undefined, { onError: (error) => toast(errorMessage(error, 'Could not mark messages read.'), 'warning') })}
              >
                <Check size={14} aria-hidden />Mark all read
              </button>
            )}
          </header>
          <div className="max-h-[min(65vh,28rem)] overflow-y-auto p-2">
            {messages.isPending ? (
              <p className="px-3 py-6 text-center text-sm text-ink-subtle">Loading messages…</p>
            ) : messages.isError ? (
              <p role="alert" className="px-3 py-6 text-center text-sm text-danger-ink">Could not load messages.</p>
            ) : messages.data?.length ? (
              <ul className="flex flex-col gap-1" aria-label="Unread task updates">
                {messages.data.map((item) => (
                  <li key={item.id}>
                    <DropdownMenu.Item
                      onSelect={(event) => {
                        event.preventDefault();
                        void openTask(item.id, item.taskId);
                      }}
                      className="group relative flex w-full cursor-pointer flex-col gap-1 rounded-md px-3 py-2.5 pr-7 text-left outline-none transition-colors hover:bg-surface-hover focus:bg-surface-hover data-[highlighted]:bg-surface-hover"
                    >
                      <span className="flex min-w-0 items-start justify-between gap-2">
                        <span className="truncate text-sm font-semibold text-ink">Task #{item.taskNumber} · {item.title}</span>
                        <Badge tone="teal" className="max-w-24 shrink-0 truncate">{item.team}</Badge>
                      </span>
                      <span className="line-clamp-2 text-sm text-ink-muted">
                        <span className="font-medium">{item.actorName} {item.kind === 'reply' ? 'replied:' : 'changed status:'}</span> {item.summary}
                      </span>
                      <span className="text-xs text-ink-subtle">{timeAgo(item.createdAt)}</span>
                      <span className="absolute right-3 top-1/2 size-2 -translate-y-1/2 rounded-full bg-brand" aria-hidden="true" />
                      <span className="sr-only">Unread</span>
                    </DropdownMenu.Item>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="px-3 py-8 text-center text-sm text-ink-subtle">No unread updates</p>
            )}
          </div>
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  );
}
