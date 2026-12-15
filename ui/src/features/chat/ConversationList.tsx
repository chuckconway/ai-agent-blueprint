import { useEffect } from 'react';
import { NavLink, useNavigate } from 'react-router-dom';
import { Button } from '@shared/components/ui';
import { useConversationList } from './useConversationList';

export function ConversationList() {
  const navigate = useNavigate();
  const { conversations, refresh, clear } = useConversationList();

  useEffect(() => {
    refresh();
    return clear;
  }, [refresh, clear]);

  return (
    <aside className="flex max-h-48 flex-col gap-3 border-b border-slate-800 bg-slate-900 p-3 md:max-h-none md:w-64 md:border-r md:border-b-0">
      <Button onClick={() => navigate('/')}>New chat</Button>
      <nav
        aria-label="Conversations"
        className="flex flex-col gap-1 overflow-y-auto"
      >
        {conversations.map(({ id, title }) => (
          <NavLink
            key={id}
            to={`/c/${id}`}
            title={title}
            className={({ isActive }) =>
              `shrink-0 truncate rounded-md px-3 py-2 text-sm transition-colors ${
                isActive
                  ? 'bg-slate-800 text-slate-100'
                  : 'text-slate-400 hover:bg-slate-800/50'
              }`
            }
          >
            {title}
          </NavLink>
        ))}
      </nav>
    </aside>
  );
}
