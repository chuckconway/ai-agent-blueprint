export interface User {
  id: string;
  email: string;
  displayName: string;
}

export interface ToolCall {
  id: string;
  name: string;
  status: 'running' | 'done' | 'asked' | 'failed' | 'interrupted';
}

/** An irreversible tool call that runs only if the user confirms it. */
export interface Action {
  id: string;
  tool: string;
  arguments: Record<string, string>;
  status:
    | 'pending'
    | 'running'
    | 'done'
    | 'failed'
    | 'cancelled'
    | 'expired'
    | 'unknown';
  result: string | null;
}

export interface Message {
  role: 'user' | 'assistant';
  content: string;
  status: 'running' | 'complete' | 'incomplete';
  toolCalls?: ToolCall[];
  actions?: Action[] | undefined;
}

export interface Conversation {
  id: string;
  title: string;
}

export interface ApiResponse<T> {
  status: string;
  data: T;
}
