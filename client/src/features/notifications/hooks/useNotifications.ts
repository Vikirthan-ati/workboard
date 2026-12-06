import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { BOARD_KEY, UNREAD_NOTIFICATION_COUNT_KEY, UNREAD_NOTIFICATIONS_KEY } from '../../../app/constants/queryKeys';
import { getUnreadNotificationCount, getUnreadNotifications, markAllNotificationsRead, markNotificationRead, markTaskCommentsSeen } from '../../../services/api';

const POLL_MS = 10_000;

export function useUnreadNotificationCount() {
  return useQuery({
    queryKey: UNREAD_NOTIFICATION_COUNT_KEY,
    queryFn: getUnreadNotificationCount,
    staleTime: POLL_MS,
    refetchInterval: POLL_MS,
  });
}

export function useUnreadNotifications(enabled: boolean) {
  return useQuery({
    queryKey: UNREAD_NOTIFICATIONS_KEY,
    queryFn: getUnreadNotifications,
    enabled,
    staleTime: POLL_MS,
    refetchInterval: enabled ? POLL_MS : false,
  });
}

function useRefreshNotificationViews() {
  const queryClient = useQueryClient();
  return () => Promise.all([
    queryClient.invalidateQueries({ queryKey: UNREAD_NOTIFICATIONS_KEY }),
    queryClient.invalidateQueries({ queryKey: UNREAD_NOTIFICATION_COUNT_KEY }),
    queryClient.invalidateQueries({ queryKey: BOARD_KEY }),
  ]);
}

export function useMarkNotificationRead() {
  const refresh = useRefreshNotificationViews();
  return useMutation({ mutationFn: markNotificationRead, onSuccess: refresh });
}

export function useMarkAllNotificationsRead() {
  const refresh = useRefreshNotificationViews();
  return useMutation({ mutationFn: markAllNotificationsRead, onSuccess: refresh });
}

export function useMarkTaskCommentsSeen() {
  const refresh = useRefreshNotificationViews();
  return useMutation({ mutationFn: markTaskCommentsSeen, onSuccess: refresh });
}
