import { useEffect, useMemo, useState } from 'react';
import type { BoardFilter, BoardQuery } from '../../../app/types/types';

const FILTERS: BoardFilter[] = ['overdue', 'due_week', 'blocked', 'needs_review'];

interface View {
  attention: boolean;
  personId: string | null;
  filters: BoardFilter[];
  search: string;
}

const EMPTY: View = { attention: false, personId: null, filters: [], search: '' };

function load(key: string): View {
  try {
    const v = JSON.parse(sessionStorage.getItem(key) ?? '{}') as Partial<View>;
    return {
      attention: typeof v.attention === 'boolean' ? v.attention : EMPTY.attention,
      personId: typeof v.personId === 'string' ? v.personId : EMPTY.personId,
      filters: Array.isArray(v.filters) ? v.filters.filter((f: BoardFilter) => FILTERS.includes(f)) : EMPTY.filters,
      search: typeof v.search === 'string' ? v.search : EMPTY.search,
    };
  } catch {
    return EMPTY;
  }
}

/**
 * Team, filters and search stay in sessionStorage per team. The open task is carried by the route so a link can open it.
 * Nothing here grants access: the server checks every request.
 */
export function useBoardParams(teamId: string | null = null, routeTaskId: string | null = null) {
  const key = `wb_board:${teamId ?? 'own'}`;
  const [stored, setStored] = useState(() => ({ key, view: load(key) }));
  // Switch to that team's saved filters synchronously with the team id, so a task sheet from the previous board
  // is never queried against the new page while its data is transitioning.
  const view = stored.key === key ? stored.view : load(key);

  useEffect(() => {
    if (stored.key !== key) {
      setStored({ key, view: load(key) });
      return;
    }
    try {
      sessionStorage.setItem(key, JSON.stringify(view));
    } catch {
      /* storage blocked: the view just won't survive a refresh */
    }
  }, [key, stored, view]);

  const patch = (changes: Partial<View>) => setStored((s) => ({ key, view: { ...(s.key === key ? s.view : view), ...changes } }));

  // The route resolves team slugs to ids; the server still checks which teams the caller may access.
  const query: BoardQuery = useMemo(
    () => ({ teamId, attention: view.attention, personId: view.personId, filters: view.filters, search: view.search }),
    [teamId, view.attention, view.personId, view.filters, view.search],
  );

  return {
    query,
    taskId: routeTaskId,
    setAttention: (attention: boolean) => patch({ attention }),
    setPerson: (personId: string | null) => patch({ personId }),
    setSearch: (search: string) => patch({ search }),
    toggleFilter: (f: BoardFilter) => patch({ filters: view.filters.includes(f) ? view.filters.filter((x) => x !== f) : [...view.filters, f] }),
    clearFilters: () => patch({ filters: [], attention: false }), // "Needs attention" is one of the filters
  };
}
