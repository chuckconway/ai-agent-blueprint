import { useNavigate } from 'react-router-dom';
import { api, ApiError } from '@shared/services/api';
import type { Action, ApiResponse } from '@/types';
import { useChatStore } from './useChatStore';
import { useConversationList } from './useConversationList';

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

const cancel = (id: string) => decide(id, 'cancel');

async function isDeleted(conversationId: string) {
  try {
    await api.get(`/conversations/${conversationId}`);
    return false;
  } catch (error) {
    return error instanceof ApiError && error.status === 404;
  }
}

export function useActions() {
  const navigate = useNavigate();

  const confirm = async (id: string) => {
    await decide(id, 'confirm');
    // The action may have deleted conversations, including the one that is open now.
    useConversationList.getState().refresh();
    const { conversationId } = useChatStore.getState();
    if (
      conversationId &&
      (await isDeleted(conversationId)) &&
      useChatStore.getState().conversationId === conversationId
    ) {
      navigate('/');
    }
  };

  return { confirm, cancel, refresh };
}
