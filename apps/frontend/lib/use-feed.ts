'use client';
import { useCallback, useEffect, useRef, useState } from 'react';
import { errorStatus, fetchFeed, type FeedResponse } from './api';
type Params = Parameters<typeof fetchFeed>[0];
export function useFeed(params: Params, viewerId?: string) {
  const key = JSON.stringify({ ...params, viewerId });
  const [feed, setFeed] = useState<FeedResponse | null>(null), [loading, setLoading] = useState(true), [loadingMore, setLoadingMore] = useState(false), [error, setError] = useState('');
  // False once the server refused the cursor (400: expired after 24 h, or from
  // another feed): "Try again" must then reload the feed, not resend the cursor.
  const [canResume, setCanResume] = useState(true);
  const [refresh, setRefresh] = useState(0);
  const state = useRef<{ controller: AbortController; cursor: string | null; next?: Promise<FeedResponse>; busy: boolean; params: Params } | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    const current = { controller, cursor: null as string | null, busy: false, params } as NonNullable<typeof state.current>;
    state.current = current; setFeed(null); setLoading(true); setError(''); setLoadingMore(false); setCanResume(true);
    function prefetch() {
      if (current.cursor) {
        current.next = fetchFeed({ ...params, cursor: current.cursor, signal: controller.signal });
        // Attach a handler immediately; a failed prefetch is retried when requested.
        void current.next.catch(() => undefined);
      }
    }
    fetchFeed({ ...params, signal: controller.signal }).then(result => {
      if (controller.signal.aborted) return;
      current.cursor = result.next_cursor; setFeed(result); prefetch();
    }).catch(e => { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : 'Could not load posts.'); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
    // The serialized query is the feed identity; stale requests are aborted.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, refresh]);
  const loadMore = useCallback(async () => {
    const current = state.current;
    if (!current?.cursor || current.busy || current.controller.signal.aborted) return;
    current.busy = true; setLoadingMore(true); setError('');
    try {
      let result: FeedResponse;
      try { result = await (current.next ?? fetchFeed({ ...current.params, cursor: current.cursor, signal: current.controller.signal })); }
      catch { result = await fetchFeed({ ...current.params, cursor: current.cursor, signal: current.controller.signal }); }
      if (current.controller.signal.aborted) return;
      setFeed(previous => {
        if (!previous) return result;
        const ids = new Set(previous.posts.map(p => p.id));
        return { ...previous, next_cursor: result.next_cursor, posts: [...previous.posts, ...result.posts.filter(p => !ids.has(p.id))] };
      });
      current.cursor = result.next_cursor; current.next = undefined;
      if (current.cursor) { current.next = fetchFeed({ ...current.params, cursor: current.cursor, signal: current.controller.signal }); void current.next.catch(() => undefined); }
    } catch (e) {
      if (!current.controller.signal.aborted) {
        setError(e instanceof Error ? e.message : 'Could not load more posts.');
        if (errorStatus(e) === 400) setCanResume(false);
      }
      current.next = undefined;
    }
    finally { current.busy = false; if (!current.controller.signal.aborted) setLoadingMore(false); }
  }, []);
  return { feed, setFeed, loading, loadingMore, error, canResume, loadMore, retry: () => setRefresh(v => v + 1) };
}

