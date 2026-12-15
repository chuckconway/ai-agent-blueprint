import { create } from 'zustand';
import { api } from '@shared/services/api';
import type { ApiResponse, Conversation } from '@/types';

interface ConversationListState {
  conversations: Conversation[];
  refresh: () => Promise<void>;
  clear: () => void;
}

export const useConversationList = create<ConversationListState>((set) => ({
  conversations: [],

  refresh: async () => {
    try {
      const res =
        await api.get<ApiResponse<Conversation[]>>('/conversations/');
      set({ conversations: res.data });
    } catch {
      // Keep the list we have. It refreshes again with the next message.
    }
  },

  clear: () => set({ conversations: [] }),
}));
