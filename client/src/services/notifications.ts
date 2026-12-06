import type { TaskUpdateNotification } from '../app/types/types';
import type { WireTaskUpdateNotification, WireUnreadCount } from './backendTypes';
import { apiClient } from './axiosInstance';
import { mapTaskUpdateNotification } from './mappers';

export async function getUnreadNotifications(): Promise<TaskUpdateNotification[]> {
  const { data } = await apiClient.get<WireTaskUpdateNotification[]>('/notifications');
  return data.map(mapTaskUpdateNotification);
}

export async function getUnreadNotificationCount(): Promise<number> {
  const { data } = await apiClient.get<WireUnreadCount>('/notifications/unread-count');
  return data.count;
}

export async function markNotificationRead(id: string): Promise<void> {
  await apiClient.post(`/notifications/${id}/read`);
}

export async function markAllNotificationsRead(): Promise<void> {
  await apiClient.post('/notifications/read-all');
}

export async function markTaskCommentsSeen(taskId: string): Promise<void> {
  await apiClient.post(`/tasks/${taskId}/comments-seen`);
}
