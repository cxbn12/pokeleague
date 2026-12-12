import { useEffect, useState } from "react";

export type ApiState<T> = { data?: T; error?: Error; loading: boolean };

/** Run `load` whenever `key` changes; aborts the previous request so a slow, stale response
 *  can never overwrite a newer one. */
export function useApi<T>(load: (signal: AbortSignal) => Promise<T>, key: string): ApiState<T> {
  const [state, setState] = useState<ApiState<T>>({ loading: true });
  useEffect(() => {
    const ctrl = new AbortController();
    setState((s) => ({ data: s.data, loading: true }));
    load(ctrl.signal).then(
      (data) => setState({ data, loading: false }),
      (error: Error) => {
        if (error.name !== "AbortError") setState({ error, loading: false });
      },
    );
    return () => ctrl.abort();
    // `key` stands for everything `load` depends on
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return state;
}

/** `value`, but only after it has stopped changing for `ms` (typing in the search box). */
export function useDebounced<T>(value: T, ms = 250): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setDebounced(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return debounced;
}
