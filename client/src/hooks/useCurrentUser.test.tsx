import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, Link, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { useCurrentUser } from './useCurrentUser';

const h = vi.hoisted(() => ({ getMe: vi.fn() }));
vi.mock('../services/api', () => ({ getMe: h.getMe, getSession: () => ({ token: 'test' }) }));

function Page() {
  const { data } = useCurrentUser();
  return <div>{data?.user.displayName}<Link to="/second">Next page</Link></div>;
}

describe('useCurrentUser session cache', () => {
  beforeEach(() => {
    h.getMe.mockReset().mockResolvedValue({ user: { displayName: 'Manager One' } });
  });

  it('does not fetch /me again when navigating between guarded pages', async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={['/first']}>
          <Routes>
            <Route path="/first" element={<Page />} />
            <Route path="/second" element={<Page />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );

    expect(await screen.findByText('Manager One')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('link', { name: 'Next page' }));
    expect(await screen.findByText('Manager One')).toBeInTheDocument();
    expect(h.getMe).toHaveBeenCalledTimes(1);
  });
});
