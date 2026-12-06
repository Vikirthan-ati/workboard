import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { NotificationsBell } from './NotificationsBell';

const h = vi.hoisted(() => ({
  navigate: vi.fn(),
  markRead: vi.fn().mockResolvedValue(undefined),
  markAll: vi.fn(),
  notifications: [{
    id: 'n1', kind: 'reply', taskId: 'task-42', taskNumber: 42, title: 'Wire harness review', actorName: 'Ravi',
    summary: 'Can we move the due date to Friday?', team: 'NPI', createdAt: '2026-12-06T08:00:00Z',
  }],
}));

vi.mock('react-router-dom', async (importOriginal) => {
  const actual = await importOriginal<typeof import('react-router-dom')>();
  return { ...actual, useNavigate: () => h.navigate };
});
vi.mock('../hooks', () => ({
  useUnreadNotificationCount: () => ({ data: 1 }),
  useUnreadNotifications: (enabled: boolean) => ({ data: enabled ? h.notifications : undefined, isPending: false, isError: false }),
  useMarkNotificationRead: () => ({ mutateAsync: h.markRead, isPending: false }),
  useMarkAllNotificationsRead: () => ({ mutate: h.markAll, isPending: false }),
}));
vi.mock('../../../app/components/ui/toast', () => ({ useToast: () => ({ toast: vi.fn() }) }));

beforeEach(() => {
  h.navigate.mockReset();
  h.markRead.mockReset().mockResolvedValue(undefined);
  h.markAll.mockReset();
  h.notifications = [{
    id: 'n1', kind: 'reply', taskId: 'task-42', taskNumber: 42, title: 'Wire harness review', actorName: 'Ravi',
    summary: 'Can we move the due date to Friday?', team: 'NPI', createdAt: '2026-12-06T08:00:00Z',
  }];
});

describe('NotificationsBell', () => {
  it('shows only unread updates with their team and opens the task after marking the item read', async () => {
    render(<MemoryRouter><NotificationsBell /></MemoryRouter>);
    await userEvent.click(screen.getByRole('button', { name: 'Updates, 1 unread' }));

    expect(screen.getByText('Updates')).toBeInTheDocument();
    expect(screen.getByText('NPI')).toBeInTheDocument();
    expect(screen.getByText(/Ravi replied:/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('menuitem', { name: /Task #42/ }));

    expect(h.markRead).toHaveBeenCalledWith('n1');
    expect(h.navigate).toHaveBeenCalledWith('/tasks/task-42?tab=comments&n=n1');
  });

  it('offers only unread updates and clears them with Mark all read', async () => {
    render(<MemoryRouter><NotificationsBell /></MemoryRouter>);
    await userEvent.click(screen.getByRole('button', { name: /Updates/ }));
    await userEvent.click(screen.getByRole('button', { name: 'Mark all read' }));

    expect(h.markAll).toHaveBeenCalledOnce();
    expect(screen.queryByRole('tab', { name: 'Read' })).not.toBeInTheDocument();
  });

  it('describes status updates with the actor and transition', async () => {
    h.notifications = [{
      id: 'n2', kind: 'status', taskId: 'task-42', taskNumber: 42, title: 'Wire harness review', actorName: 'Asha',
      summary: 'In Progress → Done', team: 'NPI', createdAt: '2026-12-06T08:00:00Z',
    }];
    render(<MemoryRouter><NotificationsBell /></MemoryRouter>);
    await userEvent.click(screen.getByRole('button', { name: 'Updates, 1 unread' }));

    expect(screen.getByText(/Asha changed status:/)).toBeInTheDocument();
    expect(screen.getByText(/In Progress → Done/)).toBeInTheDocument();
  });
});
