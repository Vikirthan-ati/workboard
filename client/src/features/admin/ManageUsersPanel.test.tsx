import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { person, team } from '../../test/fixtures';
import type { PersonRecord } from '../../app/types/types';
import { ManageUsersPanel } from './ManageUsersPanel';

const h = vi.hoisted(() => ({
  people: [] as PersonRecord[],
  changeRole: vi.fn(),
  setLeads: vi.fn(),
  toast: vi.fn(),
}));

vi.mock('./hooks', () => ({
  usePeopleDirectory: () => ({ data: h.people, isError: false }),
  useChangePersonRole: () => ({ mutate: h.changeRole, isPending: false }),
  useSetPersonLeads: () => ({ mutate: h.setLeads, isPending: false }),
}));
vi.mock('../../app/components/ui/toast', () => ({ useToast: () => ({ toast: h.toast }) }));
vi.mock('../team/RemoveMemberDialog', () => ({ RemoveMemberDialog: () => null }));
vi.mock('./PersonDialogs', () => ({ AdminToggleDialog: () => null }));

describe('ManageUsersPanel', () => {
  beforeEach(() => {
    h.people = [
      person({ id: 'p1', displayName: 'Meera Manager', role: 'manager' }),
      person({ id: 'p2', displayName: 'Nel Lead', role: 'next_level', teamId: null, teamName: null, leadTeamIds: ['t1'] }),
      person({ id: 'p3', displayName: 'Ravi Member', role: 'member' }),
    ];
    h.changeRole.mockReset();
    h.setLeads.mockReset();
    h.toast.mockReset();
  });

  it('shows role groups with the shared search and role filter, without a no-role group', () => {
    render(<ManageUsersPanel teams={[team()]} members={h.people} isAdmin />);

    expect(screen.getByText('Admins')).toBeInTheDocument();
    expect(screen.getByText('Next-level managers')).toBeInTheDocument();
    expect(screen.getByText('Managers')).toBeInTheDocument();
    expect(screen.getByText('Members')).toBeInTheDocument();
    expect(screen.queryByText('No role yet')).not.toBeInTheDocument();
    expect(screen.getByText('Person')).toBeInTheDocument();
    expect(screen.getByText('Leads')).toBeInTheDocument();
    expect(screen.getByText('Role')).toBeInTheDocument();

    fireEvent.change(screen.getByRole('searchbox', { name: 'Search people' }), { target: { value: 'Ravi' } });

    expect(screen.getByText('Ravi Member')).toBeInTheDocument();
    expect(screen.queryByText('Meera Manager')).not.toBeInTheDocument();
    expect(screen.queryByText('Nel Lead')).not.toBeInTheDocument();
  });
});
