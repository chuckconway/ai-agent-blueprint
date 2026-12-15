import { api } from '@shared/services/api';
import type { Action, ApiResponse } from '@/types';
import { useChatStore } from './useChatStore';

async function refresh(id: string) {
  try {
    const res = await api.get<ApiResponse<Action>>(`/actions/${id}`);
    useChatStore.getState().updateAction(res.data);
  } catch {
    // Keep what we have. A running action is checked again shortly.
  }
}

async function decide(id: string, decision: 'confirm' | 'cancel') {
  // Hides the buttons at once. If the request fails, `refresh` brings back the truth.
  useChatStore.getState().updateAction({ id, status: 'running' });
  try {
    const res = await api.post<ApiResponse<Action>>(
      `/actions/${id}/${decision}`,
    );
    useChatStore.getState().updateAction(res.data);
  } catch {
    await refresh(id);
  }
}

const confirm = (id: string) => decide(id, 'confirm');
const cancel = (id: string) => decide(id, 'cancel');

export function useActions() {
  return { confirm, cancel, refresh };
}
