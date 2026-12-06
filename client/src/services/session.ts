import type { Session } from '../app/types/types';

const KEY = 'wb_session';

// Slack and email links open a new tab. Authentication must be shared by tabs on this origin, while board filters
// remain tab-local in sessionStorage. Keep the existing session once when upgrading from the older storage location.
try {
  if (!localStorage.getItem(KEY)) {
    const previous = sessionStorage.getItem(KEY);
    if (previous) localStorage.setItem(KEY, previous);
  }
} catch { /* storage may be unavailable */ }

export function getSession(): Session | null {
  try {
    return JSON.parse(localStorage.getItem(KEY) || 'null');
  } catch {
    return null;
  }
}
/** The board's remembered view (`useBoardParams`) belongs to whoever was signed in, so it goes with the session. */
function clearBoardViews() {
  Object.keys(sessionStorage).filter((k) => k.startsWith('wb_board:')).forEach((k) => sessionStorage.removeItem(k));
}
export function saveSession(s: Session) {
  try { clearBoardViews(); localStorage.setItem(KEY, JSON.stringify(s)); sessionStorage.removeItem(KEY); } catch { /* storage unavailable */ }
}
export function clearSession() {
  try { clearBoardViews(); localStorage.removeItem(KEY); sessionStorage.removeItem(KEY); } catch { /* ignore */ }
}
