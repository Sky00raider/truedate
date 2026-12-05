import { useCallback, useEffect, useRef, useState } from "react";
import { API, get, type Status } from "./api";

/** One SSE connection for the app. `version` bumps on every new agent event so screens refetch. */
export function useLiveFeed() {
  const [status, setStatus] = useState<Status | null>(null);
  const [version, setVersion] = useState(0);
  const [connected, setConnected] = useState(false);
  const [apiError, setApiError] = useState<string | null>(null);  // why /status failed, if it did

  useEffect(() => {
    let es: EventSource | null = null;
    let retry: number | undefined;
    const open = () => {
      es = new EventSource(`${API}/events/stream`);
      es.onopen = () => setConnected(true);
      es.addEventListener("status", (e) => {
        setStatus(JSON.parse((e as MessageEvent).data));
        setVersion((v) => v + 1);
      });
      es.onerror = () => {
        setConnected(false);
        es?.close();
        retry = window.setTimeout(open, 2000);
      };
    };
    open();
    return () => { es?.close(); window.clearTimeout(retry); };
  }, []);

  const refresh = useCallback(async () => {
    try { setStatus(await get<Status>("/status")); setApiError(null); }
    catch (e) { setApiError(String((e as Error).message ?? e)); }  // api down: keep last frame
    setVersion((v) => v + 1);
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);  // don't wait for the stream to paint the first frame

  // While we have no status at all, keep polling /status (the SSE retry alone can stall behind a proxy).
  useEffect(() => {
    if (status) return;
    const t = window.setInterval(() => { void refresh(); }, 3000);
    return () => window.clearInterval(t);
  }, [status, refresh]);

  return { status, version, connected, refresh, apiError };
}

/** Fetch on mount and whenever `version` changes; keeps the previous data while refetching. */
export function useData<T>(path: string | null, version: number) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const seq = useRef(0);
  useEffect(() => {
    if (!path) return;
    const mine = ++seq.current;
    setLoading(true);
    get<T>(path)
      .then((d) => { if (mine === seq.current) { setData(d); setError(null); } })
      .catch((e) => { if (mine === seq.current) setError(String(e.message ?? e)); })
      .finally(() => { if (mine === seq.current) setLoading(false); });
  }, [path, version]);
  return { data, error, loading };
}
