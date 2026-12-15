import { act, renderHook } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { useChat } from './useChat';
import { useChatStore } from './useChatStore';

afterEach(() => {
  vi.unstubAllGlobals();
  useChatStore.setState({ messages: [], isStreaming: false });
});

/** Serve an SSE body in the given network chunks. */
function stubStream(...chunks: string[]) {
  const body = new ReadableStream({
    start(controller) {
      const encoder = new TextEncoder();
      chunks.forEach((chunk) => controller.enqueue(encoder.encode(chunk)));
      controller.close();
    },
  });
  vi.stubGlobal('fetch', vi.fn(async () => new Response(body)));
}

async function send() {
  const { result } = renderHook(() => useChat());
  await act(() => result.current.sendMessage('hi'));
  return result.current;
}

it('joins deltas, even when an event is split across network chunks', async () => {
  stubStream(
    'data: {"event": "text_delta", "content": "Hel',
    'lo "}\n\ndata: {"event": "text_delta", "content": "there"}\n\ndata: {"event": "done"}\n\n',
  );

  const chat = await send();

  expect(chat.messages.map((m) => m.content)).toEqual(['hi', 'Hello there']);
  expect(chat.isStreaming).toBe(false);
});

it('keeps the partial reply and shows an error when the stream fails', async () => {
  stubStream(
    'data: {"event": "text_delta", "content": "Hel"}\n\ndata: {"event": "error", "message": "x"}\n\n',
  );

  const chat = await send();

  expect(chat.messages[1]?.content).toBe('Hel\n\n[Error: Failed to get response]');
  expect(chat.isStreaming).toBe(false);
});

it('tracks two calls to the same tool separately', async () => {
  const events = [
    { event: 'tool_call_started', id: '1', name: 'lookup', status: 'running' },
    { event: 'tool_call_started', id: '2', name: 'lookup', status: 'running' },
    { event: 'tool_call_completed', id: '1', name: 'lookup', status: 'done' },
    { event: 'tool_call_completed', id: '2', name: 'lookup', status: 'failed' },
  ];
  stubStream(...events.map((event) => `data: ${JSON.stringify(event)}\n\n`));

  const chat = await send();

  expect(chat.messages[1]?.toolCalls).toEqual([
    { id: '1', name: 'lookup', status: 'done' },
    { id: '2', name: 'lookup', status: 'failed' },
  ]);
});
