import { useMatch } from 'react-router-dom';
import { Layout } from '@shared/components/ui';
import { useAuth } from '@features/auth/useAuth';
import { ConversationList } from './ConversationList';
import { MessageList } from './MessageList';
import { ChatInput } from './ChatInput';
import { useChat } from './useChat';
import { useOpenConversation } from './useOpenConversation';

export function ChatPage() {
  const { logout } = useAuth();
  const conversationId = useMatch('/c/:id')?.params.id ?? null;
  const { loadFailed } = useOpenConversation(conversationId);
  const { messages, sendMessage, isStreaming } = useChat();

  return (
    <Layout onLogout={logout}>
      <div className="flex flex-1 flex-col overflow-hidden md:flex-row">
        <ConversationList />
        <div className="flex flex-1 flex-col overflow-hidden">
          {loadFailed ? (
            <div className="flex flex-1 items-center justify-center">
              <p className="text-sm text-slate-400">
                This conversation couldn&apos;t be opened.
              </p>
            </div>
          ) : (
            <>
              <MessageList messages={messages} />
              <ChatInput onSend={sendMessage} disabled={isStreaming} />
            </>
          )}
        </div>
      </div>
    </Layout>
  );
}
