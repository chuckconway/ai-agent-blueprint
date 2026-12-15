export interface User {
  id: string;
  email: string;
  displayName: string;
}

export interface ToolCall {
  id: string;
  name: string;
  status: 'running' | 'done' | 'failed' | 'interrupted';
}

export interface Message {
  role: 'user' | 'assistant';
  content: string;
  status: 'running' | 'complete' | 'incomplete';
  toolCalls?: ToolCall[];
}

export interface Conversation {
  id: string;
  title: string;
}

export interface ApiResponse<T> {
  status: string;
  data: T;
}
