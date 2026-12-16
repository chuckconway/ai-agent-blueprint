import { useEffect } from 'react';
import { Button } from '@shared/components/ui';
import type { Action } from '@/types';
import { useActions } from './useActions';

const POLL_INTERVAL_MS = 2000;

const OUTCOMES: Record<Action['status'], string> = {
  pending: 'Nothing happens until you confirm.',
  running: 'Working...',
  done: 'Done.',
  failed: "This didn't go through.",
  cancelled: 'You cancelled this. Nothing happened.',
  expired: 'This request expired. Ask again if you still want it.',
  unknown: 'No clear result.',
};

function outcomeOf({ status, result }: Action) {
  // A process can die before it records a result, so "unknown" may come without one.
  if (status === 'unknown' && !result) {
    return 'This may or may not have happened. Check before you try again.';
  }
  return OUTCOMES[status];
}

/** Shows an irreversible action exactly as it would run, and lets the user decide. */
export function ActionCard({ action }: { action: Action }) {
  const { confirm, cancel, refresh } = useActions();
  const { id, status } = action;
  const name = action.tool.replaceAll('_', ' ');

  useEffect(() => {
    if (status !== 'running') return;
    const timer = setInterval(() => refresh(id), POLL_INTERVAL_MS);
    return () => clearInterval(timer);
  }, [id, status, refresh]);

  // It may have been decided in another tab, or have expired.
  useEffect(() => {
    if (status !== 'pending') return;
    const check = () => void refresh(id);
    window.addEventListener('focus', check);
    return () => window.removeEventListener('focus', check);
  }, [id, status, refresh]);

  return (
    <section
      aria-label={`Confirm: ${name}`}
      className={`flex flex-col gap-3 rounded-lg border bg-slate-900 px-4 py-3 text-sm ${
        status === 'pending' ? 'border-amber-500/60' : 'border-slate-700'
      }`}
    >
      <h3 className="font-medium text-slate-200 first-letter:uppercase">
        {name}
      </h3>
      <dl className="flex max-h-64 flex-col gap-2 overflow-y-auto">
        {Object.entries(action.arguments).map(([key, value]) => (
          <div key={key}>
            <dt className="text-xs text-slate-500">
              {key.replaceAll('_', ' ')}
            </dt>
            <dd className="break-words whitespace-pre-wrap text-slate-300">
              {value}
            </dd>
          </div>
        ))}
      </dl>
      <p role="status" className="text-slate-400">
        {outcomeOf(action)}
      </p>
      {action.result && (
        <p className="break-words whitespace-pre-wrap text-slate-300">
          {action.result}
        </p>
      )}
      {status === 'pending' && (
        <div className="flex gap-2">
          <Button variant="primary" onClick={() => confirm(id)}>
            Confirm
          </Button>
          <Button onClick={() => cancel(id)}>Cancel</Button>
        </div>
      )}
    </section>
  );
}
