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
let actionReplies: (() => Response)[];
let actionRequests: string[];
let listed: { id: string; title: string }[];
let deleted: string[];

beforeEach(() => {
  sent = [];
  stored = STORED;
  actionReplies = [];
  actionRequests = [];
  listed = [STORED];
  deleted = [];
  Element.prototype.scrollIntoView = vi.fn();
  useAppStore.setState({ user: { id: 'u', email: 'a@example.com', displayName: 'A' } });
  vi.stubGlobal('fetch', vi.fn(async (url: string, options: RequestInit) => {
    if (url === '/api/conversations/') return Response.json({ data: listed });
    if (deleted.some((id) => url === `/api/conversations/${id}`)) return Response.json({}, { status: 404 });
    if (url === '/api/conversations/new') return Response.json({ data: { ...STORED, id: 'new' } });
    if (url === '/api/conversations/old') return Response.json({ data: stored });
    if (url.startsWith('/api/actions/')) {
      actionRequests.push(`${options.method} ${url}`);
      return actionReplies.shift()!();
    }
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

const ACTION = {
  id: 'a1',
  tool: 'send_email',
  arguments: { to: 'b@example.com', urgent: 'false' },
  status: 'pending',
  result: null,
};

async function openWithAction(action: object) {
  const [question, answer] = STORED.messages;
  stored = { ...STORED, messages: [question!, { ...answer!, actions: [action] } as typeof answer & object] };
  await open('/c/old');
}

it('shows what will run and runs it only after a click on Confirm', async () => {
  await open('/');
  await send('email b');
  await finish(started, { event: 'action_requested', ...ACTION }, text('Please confirm.'));
  expect(screen.getByText('b@example.com')).toBeTruthy();
  expect(screen.getByText('false')).toBeTruthy();
  expect(actionRequests).toEqual([]);

  actionReplies = [() => Response.json({ data: { ...ACTION, status: 'done', result: 'Sent to b' } })];
  await click('Confirm');

  expect(actionRequests).toEqual(['POST /api/actions/a1/confirm']);
  expect(screen.getByText('Sent to b')).toBeTruthy();
  expect(screen.queryByText('Confirm')).toBeNull();
});

it('restores a waiting action on reload and can cancel it', async () => {
  await openWithAction(ACTION);

  actionReplies = [() => Response.json({ data: { ...ACTION, status: 'cancelled' } })];
  await click('Cancel');

  expect(actionRequests).toEqual(['POST /api/actions/a1/cancel']);
  expect(screen.getByText(/You cancelled this/)).toBeTruthy();
});

it('shows what really happened when a decision is refused', async () => {
  await openWithAction(ACTION);

  actionReplies = [
    () => Response.json({ error: 'Already decided' }, { status: 409 }),
    () => Response.json({ data: { ...ACTION, status: 'expired' } }),
  ];
  await click('Confirm');

  expect(screen.getByText(/This request expired/)).toBeTruthy();
});

it('waits for an action that is still running', async () => {
  vi.useFakeTimers();
  await openWithAction({ ...ACTION, status: 'running' });
  expect(screen.getByText('Working...')).toBeTruthy();

  actionReplies = [() => Response.json({ data: { ...ACTION, status: 'done', result: 'Sent to b' } })];
  await act(() => vi.advanceTimersByTimeAsync(6000));

  expect(screen.getByText('Sent to b')).toBeTruthy();
  expect(actionRequests).toHaveLength(1);
});

it('moves a card that is asked for again instead of showing two', async () => {
  await openWithAction(ACTION);
  await send('yes, do it');
  await finish({ event: 'action_requested', ...ACTION });

  expect(screen.getAllByText('Confirm')).toHaveLength(1);
  expect(useChatStore.getState().messages.map((m) => m.actions?.length ?? 0)).toEqual([0, 0, 0, 1]);
});

it('notices an action that was decided in another tab', async () => {
  await openWithAction(ACTION);

  actionReplies = [() => Response.json({ data: { ...ACTION, status: 'done', result: 'Sent to b' } })];
  await act(async () => void window.dispatchEvent(new Event('focus')));

  expect(screen.getByText('Sent to b')).toBeTruthy();
  expect(screen.queryByText('Confirm')).toBeNull();
});

it('follows new content but stays put when a card is decided', async () => {
  await openWithAction(ACTION);
  const scrolls = vi.mocked(Element.prototype.scrollIntoView).mock.calls;
  const before = scrolls.length;

  actionReplies = [() => Response.json({ data: { ...ACTION, status: 'cancelled' } })];
  await click('Cancel');
  expect(scrolls.length).toBe(before);

  await send('next');
  expect(scrolls.length).toBeGreaterThan(before);
});

const DELETED = () => Response.json({ data: { ...ACTION, status: 'done', result: 'Conversation deleted' } });

it('leaves a conversation that an action deleted', async () => {
  await openWithAction(ACTION);

  actionReplies = [DELETED];
  [listed, deleted] = [[], ['old']];
  await click('Confirm');

  expect(screen.getByText(/start a conversation/)).toBeTruthy();
  expect(screen.queryByText('Old chat')).toBeNull();
});

it('stays in a conversation that is only missing from the list of recent ones', async () => {
  await openWithAction(ACTION);

  actionReplies = [DELETED];
  listed = [];
  await click('Confirm');

  expect(screen.getByText('old answer')).toBeTruthy();
});

it('leaves a conversation that was opened while the action deleted it', async () => {
  listed = [STORED, { id: 'new', title: 'Other chat' }];
  await openWithAction(ACTION);
  let answer = (_: Response) => {};
  actionReplies = [() => new Promise<Response>((resolve) => (answer = resolve)) as unknown as Response];
  await click('Confirm');
  await click('Other chat');

  deleted = ['new'];
  await act(async () => answer(DELETED()));

  expect(screen.getByText(/start a conversation/)).toBeTruthy();
});
