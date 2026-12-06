import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { TeamView } from './TeamView';

const h = vi.hoisted(() => ({
  me: {
    user: { id: 'lead-1', displayName: 'Manager 1', email: 'lead@example.test', active: true },
    isAdmin: false,
    isManager: false,
    isNextLevel: true,
    leadTeamIds: ['validation-id'],
    team: null,
    assignable: [],
    counts: { needsReview: 0 },
  },
  teams: [{ id: 'validation-id', name: 'Validation', manager: null, memberCount: 2, standupChannelId: null }],
}));

vi.mock('../../hooks', () => ({ useCurrentUser: () => ({ data: h.me }) }));
vi.mock('../admin', () => ({ useTeams: () => ({ data: h.teams, isError: false }) }));
vi.mock('./TeamMembersPanel', () => ({
  TeamMembersPanel: ({ team }: { team: { id: string; name: string } }) => <div>{team.name} ({team.id})</div>,
}));

describe('TeamView', () => {
  beforeEach(() => sessionStorage.clear());

  it('shows a next-level manager the selected team they lead', () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <TeamView />
      </QueryClientProvider>,
    );

    expect(screen.getByText('Validation (validation-id)')).toBeInTheDocument();
    expect(screen.queryByText('You are not on any team yet')).not.toBeInTheDocument();
  });
});
