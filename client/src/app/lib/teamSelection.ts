import { useEffect, useState } from 'react';

const KEY = 'workboard:selected-team';
const EVENT = 'workboard:selected-team-change';

export function getSharedTeamSelection(): string {
  try { return sessionStorage.getItem(KEY) ?? 'all'; } catch { return 'all'; }
}

export function setSharedTeamSelection(teamId: string) {
  try { sessionStorage.setItem(KEY, teamId); } catch { /* selection remains usable for this render */ }
  window.dispatchEvent(new Event(EVENT));
}

/** Board and Suggestions share a team choice for the current browser tab. */
export function useSharedTeamSelection() {
  const [teamId, setTeamId] = useState(getSharedTeamSelection);
  useEffect(() => {
    const sync = () => setTeamId(getSharedTeamSelection());
    window.addEventListener(EVENT, sync);
    window.addEventListener('storage', sync);
    return () => { window.removeEventListener(EVENT, sync); window.removeEventListener('storage', sync); };
  }, []);
  return [teamId, setSharedTeamSelection] as const;
}
