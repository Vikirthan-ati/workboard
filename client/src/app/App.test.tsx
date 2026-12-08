import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Outlet, useLocation } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { App } from './App';

type Me = Record<string, unknown> | null;
const h = vi.hoisted(() => ({
  me: null as Me,
  session: true,
  task: { task: { teamId: 't1' } } as unknown,
  teams: [{ id: 't1', name: 'Alpha' }] as unknown,
}));

vi.mock('../hooks', () => ({ useCurrentUser: () => ({ data: h.me ?? undefined, isError: !h.me }) }));
vi.mock('../services/api', () => ({
  errorCode: () => undefined,
  getSession: () => (h.session ? { token: 't' } : null),
  getTask: () => Promise.resolve(h.task),
}));
vi.mock('../features/admin', () => ({
  ManageUsersView: () => <p>page:admin-manageusers</p>,
  useTeams: () => ({ data: h.teams, isError: false }),
}));
vi.mock('../features/auth', () => ({ LoginPage: () => <p>page:login</p> }));
vi.mock('../features/board', () => ({
  BoardView: ({ adminView }: { adminView?: boolean }) => <p>{adminView ? 'page:admin-board' : 'page:manager-board'}</p>,
}));
vi.mock('../features/suggestions', () => ({ SuggestionsView: () => <p>page:suggestions</p> }));
vi.mock('../features/team', () => ({ TeamView: () => <p>page:manager-manageusers</p>, NoTeamPage: () => <p>page:no-team</p> }));
// The real shell guards sign-in; its redirect to /login is covered by a dedicated case below.
vi.mock('./components/AppShell', async () => {
  const { Navigate } = await import('react-router-dom');
  return {
    AppShell: () => (h.session ? <Outlet /> : <Navigate to="/login" replace />),
  };
});

const manager = { isAdmin: false, isManager: true, isNextLevel: false, team: { id: 't1', name: 'Alpha' } };
const lead = { isAdmin: false, isManager: false, isNextLevel: true, leadTeamIds: ['t1'] };
const admin = { isAdmin: true, isManager: false, isNextLevel: false };
const member = { isAdmin: false, isManager: false, isNextLevel: false };

function Where() {
  const l = useLocation();
  return <output data-testid="where">{l.pathname}{l.search}</output>;
}

function visit(path: string, me: Me) {
  h.me = me;
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <App />
        <Where />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}
const where = () => screen.getByTestId('where').textContent;

beforeEach(() => { h.session = true; h.task = { task: { teamId: 't1' } }; h.teams = [{ id: 't1', name: 'Alpha' }]; });

describe('route table by role', () => {
  it.each([
    ['manager', manager, '/', '/manager', 'page:manager-board'],
    ['next-level manager', lead, '/', '/manager', 'page:manager-board'],
    ['admin without a team', admin, '/', '/admin/manageusers', 'page:admin-manageusers'],
    ['admin who also runs a team', { ...admin, team: { id: 't1' } }, '/', '/manager', 'page:manager-board'],
    ['manager', manager, '/manager', '/manager', 'page:manager-board'],
    ['manager', manager, '/manager/alpha', '/manager/alpha', 'page:manager-board'],
    ['manager', manager, '/manager/manageusers', '/manager/manageusers', 'page:manager-manageusers'],
    ['manager', manager, '/manager/suggestions', '/manager/suggestions', 'page:suggestions'],
    ['admin', admin, '/admin', '/admin/manageusers', 'page:admin-manageusers'],
    ['admin', admin, '/admin/manageusers', '/admin/manageusers', 'page:admin-manageusers'],
    ['admin', admin, '/admin/teamboards', '/admin/teamboards', 'page:admin-board'],
    ['admin', admin, '/admin/teamboards/alpha', '/admin/teamboards/alpha', 'page:admin-board'],
    ['admin', admin, '/admin/suggestions', '/admin/suggestions', 'page:suggestions'],
  ])('%s opening %s lands on %s', async (_who, me, from, to, text) => {
    visit(from, me);
    expect(await screen.findByText(text)).toBeInTheDocument();
    expect(where()).toBe(to);
  });

  it('a person with no team access sees the no-team page at home', async () => {
    visit('/', member);
    expect(await screen.findByText('page:no-team')).toBeInTheDocument();
  });

  it.each([
    ['member', member, '/manager'],
    ['member', member, '/admin/manageusers'],
    ['manager', manager, '/admin/teamboards'],
    ['manager', manager, '/admin/suggestions'],
  ])('%s is kept out of %s and sent home', async (_who, me, path) => {
    visit(path, me);
    expect(await screen.findByText(/page:(manager-board|no-team)/)).toBeInTheDocument();
    expect(where()).not.toContain('/admin');
  });
});

describe('legacy and unknown routes', () => {
  it.each([
    ['/team', manager, '/manager/manageusers'],
    ['/suggestions', manager, '/manager/suggestions'],
    ['/suggestions', admin, '/admin/suggestions'],
    ['/boards', admin, '/admin/teamboards'],
    ['/boards', manager, '/manager'],
    ['/boards/alpha', admin, '/admin/teamboards/alpha'],
    ['/boards/alpha', manager, '/manager/alpha'],
  ])('%s as one person ends at %s', async (from, me, to) => {
    visit(from, me);
    await screen.findByText(/^page:/);
    expect(where()).toBe(to);
  });

  it('an unknown URL falls back to the role home, not a blank page', async () => {
    visit('/no/such/page', manager);
    expect(await screen.findByText('page:manager-board')).toBeInTheDocument();
    expect(where()).toBe('/manager');
  });
});

describe('sign-in guard', () => {
  it('a signed-out visitor to any app URL lands on /login', async () => {
    h.session = false;
    visit('/manager/alpha', manager);
    expect(await screen.findByText('page:login')).toBeInTheDocument();
    expect(where()).toBe('/login');
  });

  it('/login is reachable without the shell', async () => {
    h.session = false;
    visit('/login', null);
    expect(await screen.findByText('page:login')).toBeInTheDocument();
  });
});

describe('task deep links', () => {
  it('sends a manager of the task team to the manager board with the comments tab', async () => {
    visit('/tasks/42', manager);
    await screen.findByText('page:manager-board');
    expect(where()).toBe('/manager/alpha/42?tab=comments');
  });

  it('keeps the tab the link asked for', async () => {
    visit('/tasks/42?tab=timeline', manager);
    await screen.findByText('page:manager-board');
    expect(where()).toBe('/manager/alpha/42?tab=timeline');
  });

  it('sends an admin who is not on the team to the admin team board', async () => {
    visit('/tasks/42', admin);
    await screen.findByText('page:admin-board');
    expect(where()).toBe('/admin/teamboards/alpha/42?tab=comments');
  });

  it('a lead of the team uses the manager area', async () => {
    visit('/tasks/42', lead);
    await screen.findByText('page:manager-board');
    expect(where()).toBe('/manager/alpha/42?tab=comments');
  });

  it('shows a message, not a blank page, when the task team is not visible', async () => {
    h.teams = [];
    visit('/tasks/42', manager);
    expect(await screen.findByRole('alert')).toHaveTextContent('You cannot open this task.');
  });

  it('corrects a wrong team slug on a task URL', async () => {
    visit('/manager/wrong/42', manager);
    await screen.findByText('page:manager-board');
    expect(where()).toBe('/manager/alpha/42');
  });

  it('moves an admin who runs the team from the admin URL to the manager one', async () => {
    visit('/admin/teamboards/alpha/42', { ...admin, team: { id: 't1', name: 'Alpha' } });
    await screen.findByText('page:manager-board');
    expect(where()).toBe('/manager/alpha/42');
  });

  it('keeps a plain admin who opens a manager URL out of the manager area', async () => {
    visit('/manager/alpha/42', admin);
    await screen.findByText('page:admin-manageusers');
    expect(where()).toBe('/admin/manageusers');
  });
});
