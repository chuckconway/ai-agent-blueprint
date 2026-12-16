import { create } from 'zustand';
import type { Action, Message, ToolCall } from '@/types';

interface ChatState {
  /** The open conversation, or null for a new one. */
  conversationId: string | null;
  messages: Message[];
  /** Changes each time another conversation is opened, so late events for the old one can be dropped. */
  viewId: number;
  loadFailed: boolean;
  openConversation: (id: string | null) => void;
  setConversationId: (id: string) => void;
  setMessages: (messages: Message[]) => void;
  setLoadFailed: () => void;
  addMessage: (msg: Message) => void;
  appendToLastMessage: (content: string) => void;
  setLastMessageStatus: (status: Message['status']) => void;
  addToolCall: (toolCall: ToolCall) => void;
  /** Show an action under the last message. If an earlier message shows it, it moves. */
  addAction: (action: Action) => void;
  updateAction: (action: Pick<Action, 'id'> & Partial<Action>) => void;
}

function updateLast(
  messages: Message[],
  update: (last: Message) => Message,
): Message[] {
  return messages.map((message, i) =>
    i === messages.length - 1 ? update(message) : message,
  );
}

function upsertToolCall(
  toolCalls: ToolCall[] = [],
  toolCall: ToolCall,
): ToolCall[] {
  return toolCalls.some((tc) => tc.id === toolCall.id)
    ? toolCalls.map((tc) => (tc.id === toolCall.id ? toolCall : tc))
    : [...toolCalls, toolCall];
}

export const useChatStore = create<ChatState>((set) => ({
  conversationId: null,
  messages: [],
  viewId: 0,
  loadFailed: false,

  openConversation: (id) =>
    set((state) => ({
      conversationId: id,
      messages: [],
      viewId: state.viewId + 1,
      loadFailed: false,
    })),

  setConversationId: (id) => set({ conversationId: id }),

  setMessages: (messages) => set({ messages }),

  setLoadFailed: () => set({ loadFailed: true }),

  addMessage: (msg) =>
    set((state) => ({ messages: [...state.messages, msg] })),

  appendToLastMessage: (content) =>
    set((state) => ({
      messages: updateLast(state.messages, (last) => ({
        ...last,
        content: last.content + content,
      })),
    })),

  setLastMessageStatus: (status) =>
    set((state) => ({
      messages: updateLast(state.messages, (last) => ({ ...last, status })),
    })),

  addToolCall: (toolCall) =>
    set((state) => ({
      messages: updateLast(state.messages, (last) => ({
        ...last,
        toolCalls: upsertToolCall(last.toolCalls, toolCall),
      })),
    })),

  addAction: (action) =>
    set((state) => ({
      messages: updateLast(
        state.messages.map((message) => ({
          ...message,
          actions: message.actions?.filter(({ id }) => id !== action.id),
        })),
        (last) => ({ ...last, actions: [...(last.actions ?? []), action] }),
      ),
    })),

  updateAction: (update) =>
    set((state) => ({
      messages: state.messages.map((message) => ({
        ...message,
        actions: message.actions?.map((action) =>
          action.id === update.id ? { ...action, ...update } : action,
        ),
      })),
    })),
}));
