import { useSyncExternalStore } from "react";

export function store<T>(initial: T) {
  let snapshot = initial;
  const listeners = new Set<() => void>();
  const subscribe = (listener: () => void) => {
    listeners.add(listener);
    return () => {
      listeners.delete(listener);
    };
  };
  const get = () => snapshot;
  return {
    get,
    useValue: () => useSyncExternalStore(subscribe, get),
    set(value: T) {
      snapshot = value;
      for (const listener of listeners) listener();
    },
  };
}
export const notice = store<{ text: string; source: string } | null>(null);

export function notify(text: string, source = "page") {
  notice.set({ text, source });
}

export function clearNotice(source: string) {
  if (notice.get()?.source === source) notice.set(null);
}
