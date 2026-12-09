"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { api, errorMessage } from "@/lib/api";

interface Snapshot<T> {
  path: string | null;
  data: T | null;
  error: string | null;
}

/** Minimal GET hook with loading/error state and manual reload. Pass `null` to skip. */
export function useApi<T>(path: string | null, { intervalMs }: { intervalMs?: number } = {}) {
  const [snap, setSnap] = useState<Snapshot<T>>({ path: null, data: null, error: null });
  const [refreshing, setRefreshing] = useState(false);
  const seq = useRef(0);

  const fetchPath = useCallback(async (p: string) => {
    const id = ++seq.current;
    try {
      const res = await api.get<T>(p);
      if (id === seq.current) setSnap({ path: p, data: res, error: null });
    } catch (e) {
      if (id === seq.current) setSnap((s) => ({ path: p, data: s.path === p ? s.data : null, error: errorMessage(e) }));
    } finally {
      if (id === seq.current) setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    if (!path) return;
    void fetchPath(path);
    if (!intervalMs) return;
    const t = setInterval(() => void fetchPath(path), intervalMs);
    return () => clearInterval(t);
  }, [path, intervalMs, fetchPath]);

  const reload = useCallback(
    async (silent = false) => {
      if (!path) return;
      if (!silent) setRefreshing(true);
      await fetchPath(path);
    },
    [path, fetchPath],
  );

  const setData = useCallback((data: T) => setSnap({ path, data, error: null }), [path]);
  const current = path !== null && snap.path === path;

  return {
    data: current ? snap.data : null,
    error: current ? snap.error : null,
    loading: path !== null && (!current || refreshing),
    reload,
    setData,
  };
}
