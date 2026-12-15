import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { App } from '@/App';
import { useAppStore } from '@shared/stores/useAppStore';
import { useChatStore } from './useChatStore';

const STORED = {
  id: 'old',
  title: 'Old chat',
  messages: [
    { role: 'user', content: 'old question', tool_calls: [], status: 'complete' },
    { role: 'assistant', content: 'old answer', tool_calls: [], status: 'complete' },
  ],
};

let stream: ReadableStreamDefaultController<Uint8Array>;
let sent: unknown[];
let stored: typeof STORED;

beforeEach(() => {
  sent = [];
  stored = STORED;
  Element.prototype.scrollIntoView = vi.fn();
  useAppStore.setState({ user: { id: 'u', email: 'a@example.com', displayName: 'A' } });
  vi.stubGlobal('fetch', vi.fn(async (url: string, options: RequestInit) => {
    if (url === '/api/conversations/') return Response.json({ data: [STORED] });
    if (url === '/api/conversations/old') return Response.json({ data: stored });
    if (url !== '/api/chat/stream') return Response.json({ error: 'Not found' }, { status: 404 });
    sent.push(JSON.parse(options.body as string));
    return new Response(new ReadableStream({ start: (controller) => void (stream = controller) }));
  }));
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

async function open(path: string) {
  await act(async () => {
    render(<MemoryRouter initialEntries={[path]}><App /></MemoryRouter>);
  });
}

async function click(name: string) {
  await act(async () => void fireEvent.click(screen.getByText(name)));
}

async function send(message: string) {
  fireEvent.change(screen.getByRole('textbox'), { target: { value: message } });
  await click('Send');
}

async function receive(...events: object[]) {
  const text = events.map((event) => `data: ${JSON.stringify(event)}\n\n`).join('');
  await act(async () => {
    // Split mid-event, as a network can.
    stream.enqueue(new TextEncoder().encode(text.slice(0, 20)));
    stream.enqueue(new TextEncoder().encode(text.slice(20)));
    await new Promise((resolve) => setTimeout(resolve));
  });
}

async function finish(...events: object[]) {
  await receive(...events, { event: 'done' });
  await act(async () => {
    stream.close();
    await new Promise((resolve) => setTimeout(resolve));
  });
}

const started = { event: 'conversation', conversation_id: 'new' };
const text = (content: string) => ({ event: 'text_delta', content });

it('continues a new conversation with the ID the server gave it', async () => {
  await open('/');
  await send('first');
  await receive(started, text('Hel'));
  await finish(text('lo'));
  expect(screen.getByText('Hello')).toBeTruthy();

  await send('second');

  expect(sent).toEqual([
    { message: 'first', conversation_id: null },
    { message: 'second', conversation_id: 'new' },
  ]);
});

it('restores the conversation in the URL', async () => {
  await open('/c/old');

  expect(screen.getByText('old answer')).toBeTruthy();
});

it('keeps a reply out of a conversation opened while it streams', async () => {
  await open('/');
  await send('first');
  await receive(started, text('Hel'));

  await click('Old chat');
  await finish(text('lo'));

  expect(useChatStore.getState().messages.map((m) => m.content)).toEqual(['old question', 'old answer']);
});

it('waits for a reply that is still running on the server', async () => {
  vi.useFakeTimers();
  const [question, answer] = STORED.messages;
  stored = { ...STORED, messages: [question!, { ...answer!, content: '', status: 'running' }] };
  await open('/c/old');
  expect(screen.getByText('Thinking...')).toBeTruthy();

  stored = STORED;
  await act(() => vi.advanceTimersByTimeAsync(2000));

  expect(screen.getByText('old answer')).toBeTruthy();
});

it('keeps the partial reply and says so when the stream fails', async () => {
  await open('/');
  await send('first');
  await finish(started, text('Hel'), { event: 'error', message: 'x' });

  expect(useChatStore.getState().messages[1]).toMatchObject({ content: 'Hel', status: 'incomplete' });
  expect(screen.getByText(/didn.t finish/)).toBeTruthy();
});

it('tracks two calls to the same tool separately', async () => {
  const call = (event: string, id: string, status: string) => ({ event, id, name: 'lookup', status });
  await open('/');
  await send('first');
  await finish(
    started,
    call('tool_call_started', '1', 'running'),
    call('tool_call_started', '2', 'running'),
    call('tool_call_completed', '1', 'done'),
    call('tool_call_completed', '2', 'failed'),
  );

  expect(useChatStore.getState().messages[1]?.toolCalls).toEqual([
    { id: '1', name: 'lookup', status: 'done' },
    { id: '2', name: 'lookup', status: 'failed' },
  ]);
});

it('says so when a conversation cannot be opened', async () => {
  await open('/c/missing');

  expect(screen.getByText(/couldn.t be opened/)).toBeTruthy();
});

it('leaves nothing behind after logging out', async () => {
  await open('/c/old');
  await click('Logout');

  expect(useChatStore.getState().messages).toEqual([]);
  expect(useChatStore.getState().conversationId).toBeNull();
});
