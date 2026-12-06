import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { person, team } from '../../test/fixtures';
import type { PersonRecord } from '../../app/types/types';
import { ManageUsersPanel } from './ManageUsersPanel';

const h = vi.hoisted(() => ({
  people: [] as PersonRecord[],
  changeRole: vi.fn(),
  setLeads: vi.fn(),
  removeNextLevel: vi.fn(),
  setPersonReadOnly: vi.fn(),
  toast: vi.fn(),
}));

vi.mock('./hooks', () => ({
  usePeopleDirectory: () => ({ data: h.people, isError: false }),
  useChangePersonRole: () => ({ mutate: h.changeRole, isPending: false }),
  useSetPersonLeads: () => ({ mutate: h.setLeads, isPending: false }),
  useRemoveNextLevelManager: () => ({ mutate: h.removeNextLevel, isPending: false }),
  useSetPersonReadOnly: () => ({ mutate: h.setPersonReadOnly, isPending: false }),
}));
vi.mock('../../app/components/ui/toast', () => ({ useToast: () => ({ toast: h.toast }) }));
vi.mock('../team/RemoveMemberDialog', () => ({ RemoveMemberDialog: () => null }));
vi.mock('./PersonDialogs', () => ({ AdminToggleDialog: () => null }));
vi.mock('./AddUserDialog', () => ({ AddUserDialog: () => null }));

describe('ManageUsersPanel', () => {
  beforeEach(() => {
    h.people = [
      person({ id: 'p1', displayName: 'Meera Manager', role: 'manager' }),
      person({ id: 'p2', displayName: 'Nel Lead', role: 'next_level', teamId: null, teamName: null, leadTeamIds: ['t1'] }),
      person({ id: 'p3', displayName: 'Ravi Member', role: 'member' }),
    ];
    h.changeRole.mockReset();
    h.setLeads.mockReset();
    h.removeNextLevel.mockReset();
    h.setPersonReadOnly.mockReset();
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

  it('lets an admin soft-remove a next-level manager and requires an audit reason', () => {
    render(<ManageUsersPanel teams={[team()]} members={h.people} isAdmin />);

    fireEvent.click(screen.getByRole('button', { name: 'Remove Nel Lead' }));
    expect(screen.getByRole('heading', { name: 'Remove Nel Lead?' })).toBeInTheDocument();

    const reason = screen.getByLabelText(/Reason/);
    fireEvent.change(reason, { target: { value: 'No longer leading teams' } });
    fireEvent.click(screen.getByRole('button', { name: 'Remove next-level manager' }));

    expect(h.removeNextLevel).toHaveBeenCalledWith(
      { personId: 'p2', reason: 'No longer leading teams' },
      expect.objectContaining({ onSuccess: expect.any(Function), onError: expect.any(Function) }),
    );
  });

  it('does not allow removing a next-level manager who leads no teams', () => {
    h.people = [person({ id: 'p2', displayName: 'Nel Lead', role: 'next_level', teamId: null, teamName: null, leadTeamIds: [] })];
    render(<ManageUsersPanel teams={[team()]} members={h.people} isAdmin />);

    expect(screen.getByRole('button', { name: 'Remove Nel Lead' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Remove Nel Lead' })).toHaveAttribute('title', 'Assign at least one team before removing');
  });

  it('lets an admin toggle read-only for a next-level manager', () => {
    render(<ManageUsersPanel teams={[team()]} members={h.people} isAdmin />);

    fireEvent.click(screen.getByRole('checkbox', { name: 'Read-only for Nel Lead' }));

    expect(h.setPersonReadOnly).toHaveBeenCalledWith(
      { personId: 'p2', readOnly: true },
      expect.objectContaining({ onSuccess: expect.any(Function), onError: expect.any(Function) }),
    );
  });

  it('hides people editing controls from a read-only next-level manager', () => {
    render(<ManageUsersPanel teams={[team()]} members={h.people} isAdmin={false} leadTeamIds={['t1']} readOnly />);

    expect(screen.queryByRole('button', { name: 'Add user' })).not.toBeInTheDocument();
    expect(screen.queryByRole('combobox', { name: /Change role for/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Remove Ravi Member from team' })).not.toBeInTheDocument();
  });
});
