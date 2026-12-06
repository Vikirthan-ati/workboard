import { useQuery } from '@tanstack/react-query';
import { ME_KEY } from '../app/constants/queryKeys';
import { getMe, getSession } from '../services/api';

/** Who is signed in. The role stays cached for this tab's login session. */
export function useCurrentUser() {
  return useQuery({
    queryKey: ME_KEY,
    queryFn: getMe,
    enabled: !!getSession(),
    staleTime: Infinity,
    gcTime: Infinity,
    refetchOnMount: false,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });
}
