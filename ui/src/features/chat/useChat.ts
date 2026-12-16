import { useNavigate } from 'react-router-dom';
import { api } from '@shared/services/api';
import type { Action, ToolCall } from '@/types';
import { useChatStore } from './useChatStore';
import { useConversationList } from './useConversationList';

type StreamEvent = { event: string; [key: string]: unknown };

function showEvent(event: StreamEvent) {
  const { appendToLastMessage, addToolCall, addAction, setLastMessageStatus } =
    useChatStore.getState();
  if (event.event === 'text_delta') {
    appendToLastMessage(event.content as string);
  } else if (
    event.event === 'tool_call_started' ||
    event.event === 'tool_call_completed'
  ) {
    addToolCall({
      id: event.id as string,
      name: event.name as string,
      status: event.status as ToolCall['status'],
    });
  } else if (event.event === 'action_requested') {
    addAction({
      id: event.id as string,
      tool: event.tool as string,
      arguments: event.arguments as Action['arguments'],
      status: event.status as Action['status'],
      result: event.result as string | null,
    });
  } else if (event.event === 'error') {
    setLastMessageStatus('incomplete');
  }
}

export function useChat() {
  const navigate = useNavigate();
  const messages = useChatStore((s) => s.messages);

  const sendMessage = async (content: string) => {
    const store = useChatStore.getState();
    const { conversationId, viewId } = store;
    // The user can open another conversation while this reply is still streaming.
    const isOpen = () => useChatStore.getState().viewId === viewId;
    const { refresh } = useConversationList.getState();

    store.addMessage({ role: 'user', content, status: 'complete' });
    store.addMessage({ role: 'assistant', content: '', status: 'running' });
    try {
      for await (const event of api.stream('/chat/stream', {
        message: content,
        conversation_id: conversationId,
      })) {
        if (event.event === 'conversation') {
          refresh();
          if (!conversationId && isOpen()) {
            const id = event.conversation_id as string;
            store.setConversationId(id);
            navigate(`/c/${id}`, { replace: true });
          }
        } else if (isOpen()) {
          showEvent(event);
        }
      }
    } catch {
      if (isOpen()) store.setLastMessageStatus('incomplete');
    }
    if (isOpen() && useChatStore.getState().messages.at(-1)?.status === 'running') {
      store.setLastMessageStatus('complete');
    }
  };

  return {
    messages,
    sendMessage,
    isStreaming: messages.at(-1)?.status === 'running',
  };
}
