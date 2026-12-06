import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { RequireRole } from './RequireRole';

const h = vi.hoisted(() => ({ me: null as null | Record<string, unknown> }));
vi.mock('../../hooks', () => ({ useCurrentUser: () => ({ data: h.me, isError: false }) }));

function at(me: Record<string, unknown> | null) {
  h.me = me;
  return render(
    <MemoryRouter initialEntries={['/manager/manageusers']}>
      <Routes>
        <Route path="/manager" element={<RequireRole role="manager" />}>
          <Route path="manageusers" element={<p>Manage users</p>} />
        </Route>
        <Route path="/" element={<p>Home</p>} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('RequireRole', () => {
  it('allows a next-level manager into the manager area', () => {
    at({ isAdmin: false, isManager: false, isNextLevel: true });
    expect(screen.getByText('Manage users')).toBeInTheDocument();
  });

  it('sends a person without manager access home', () => {
    at({ isAdmin: false, isManager: false, isNextLevel: false });
    expect(screen.getByText('Home')).toBeInTheDocument();
  });
});
