/** Typed-but-unsent text, kept per domain in this tab so switching pages does not lose it. */
const KEY = 'dss.drafts';

function storage(): Storage | null {
  try {
    return window.sessionStorage;
  } catch {
    return null;
  }
}

function read(): Record<string, string> {
  try {
    return JSON.parse(storage()?.getItem(KEY) ?? '{}') as Record<string, string>;
  } catch {
    return {};
  }
}

export function loadDraft(scope: string): string {
  return read()[scope] ?? '';
}

export function saveDraft(scope: string, text: string) {
  const all = read();
  if (text) all[scope] = text;
  else delete all[scope];
  try {
    storage()?.setItem(KEY, JSON.stringify(all));
  } catch {
    // storage unavailable: the draft lives only in the field
  }
}
