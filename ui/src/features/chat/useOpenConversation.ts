import { useCallback, useEffect, useState } from 'react';
import { api } from '@shared/services/api';
import type { ApiResponse, Conversation, Message, ToolCall } from '@/types';
import { useChatStore } from './useChatStore';

const POLL_INTERVAL_MS = 2000;

interface StoredConversation extends Conversation {
  messages: (Omit<Message, 'toolCalls'> & { tool_calls: ToolCall[] })[];
}

/** Show the conversation in the URL, and wait for its reply if one is still running. */
export function useOpenConversation(urlId: string | null) {
  const [loadFailed, setLoadFailed] = useState(false);

  const load = useCallback(async (id: string) => {
    const { viewId } = useChatStore.getState();
    const isOpen = () => useChatStore.getState().viewId === viewId;
    try {
      const res = await api.get<ApiResponse<StoredConversation>>(
        `/conversations/${id}`,
      );
      if (!isOpen()) return;
      const messages = res.data.messages.map(({ tool_calls, ...message }) => ({
        ...message,
        toolCalls: tool_calls,
      }));
      useChatStore.getState().setMessages(messages);
      if (messages.at(-1)?.status === 'running') {
        setTimeout(() => isOpen() && load(id), POLL_INTERVAL_MS);
      }
    } catch {
      if (isOpen()) setLoadFailed(true);
    }
  }, []);

  useEffect(() => {
    const { conversationId, openConversation } = useChatStore.getState();
    // A new conversation gets its ID while its first reply is streaming. It is already open.
    if (urlId && urlId === conversationId) return;
    setLoadFailed(false);
    openConversation(urlId);
    if (urlId) load(urlId);
  }, [urlId, load]);

  // Signing out must not leave messages behind for the next user.
  useEffect(() => () => useChatStore.getState().openConversation(null), []);

  return { loadFailed };
}
