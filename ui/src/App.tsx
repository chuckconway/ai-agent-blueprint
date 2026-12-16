import { Routes, Route, Navigate } from 'react-router-dom';
import { LoginPage } from '@features/auth/LoginPage';
import { AuthGuard } from '@features/auth/AuthGuard';
import { ChatPage } from '@features/chat/ChatPage';

export function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route
        element={
          <AuthGuard>
            <ChatPage />
          </AuthGuard>
        }
      >
        {/* One page for both, so it stays mounted when a new chat gets its URL. */}
        <Route path="/" element={null} />
        <Route path="/c/:id" element={null} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
