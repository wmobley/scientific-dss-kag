/**
 * A per-key serial queue. The search pod takes one request at a time, so the "papers whose notes match" calls for an
 * exploration's parts run one after another (service.js awaited them in a loop). The queue also remembers which parts
 * are in flight, so a refetch of the exploration cannot erase the "running" state the page shows.
 */
type Task = () => Promise<void>;

const queues = new Map<string, Promise<void>>();
const inFlight = new Map<string, Set<string>>();
const listeners = new Set<() => void>();

function notify() {
  for (const l of listeners) l();
}

export function onInFlightChange(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

const EMPTY: ReadonlySet<string> = new Set();

/** Stable between calls when nothing is in flight, so useSyncExternalStore does not see a new value every render. */
export function inFlightFor(key: string): ReadonlySet<string> {
  return inFlight.get(key) ?? EMPTY;
}

function mark(key: string, item: string, on: boolean) {
  // A new Set each change, so subscribers see a new value exactly when something changed.
  const set = new Set(inFlight.get(key) ?? []);
  if (on) set.add(item);
  else set.delete(item);
  if (set.size) inFlight.set(key, set);
  else inFlight.delete(key);
  notify();
}

/**
 * Run `task` for `item` after everything already queued under `key`. Returns when this task is done. Items are marked in
 * flight from the moment they are queued, so the page shows them as waiting or running.
 */
export function enqueue(key: string, item: string, task: Task): Promise<void> {
  mark(key, item, true);
  const previous = queues.get(key) ?? Promise.resolve();
  const run = previous
    .catch(() => undefined)
    .then(task)
    .finally(() => mark(key, item, false));
  queues.set(key, run);
  return run;
}

/** Mark items as running without serialising them (answers run in parallel, as service.js did). */
export async function track<T>(key: string, items: string[], work: () => Promise<T>): Promise<T> {
  for (const item of items) mark(key, item, true);
  try {
    return await work();
  } finally {
    for (const item of items) mark(key, item, false);
  }
}
