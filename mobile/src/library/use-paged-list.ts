import { useCallback, useEffect, useRef, useState } from 'react';

import { toApiError, userMessage } from '@/api/errors';

/** One page of a library list (PageMeta + items) */
export type Page<T> = { items: T[]; total: number };

export type PagedList<T> = {
  status: 'loading' | 'error' | 'ready';
  /** While a new query loads, the rows of the previous one */
  items: T[];
  total: number;
  message: string | null;
  /** A next page is being loaded; the list stays on screen */
  loadingMore: boolean;
  /** Loads the next page when there is one; safe to call many times (onEndReached) */
  loadMore: () => void;
  retry: () => void;
};

/** Wait after the last key before a new search starts */
export const SEARCH_DELAY_MS = 300;

type Result<T> = { key: string; items: T[]; total: number } | { key: string; error: string };

/**
 * A library list loaded page by page (FR-P8, M-09). `key` names the query (search text and
 * filters) and `fetchPage` is memoised with the same filters. A new key loads the first page
 * again after a short wait, so typing does not send a request per letter. Rows are kept once by
 * id when the server's order shifts between pages.
 */
export function usePagedList<T extends { id: number }>(
  key: string,
  fetchPage: (offset: number) => Promise<Page<T>>,
): PagedList<T> {
  const [result, setResult] = useState<Result<T> | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const [moreError, setMoreError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const busy = useRef(false);
  /** A retry loads at once; a new query waits for the typing to stop */
  const immediate = useRef(false);

  useEffect(() => {
    let current = true;
    const timer = setTimeout(
      () => {
        fetchPage(0)
          .then((page) => current && setResult({ key, items: page.items, total: page.total }))
          .catch((error) => current && setResult({ key, error: userMessage(toApiError(error)) }));
      },
      immediate.current ? 0 : SEARCH_DELAY_MS,
    );
    immediate.current = false;
    return () => {
      current = false;
      clearTimeout(timer);
    };
    // fetchPage changes with the query; callers keep it stable with useCallback
  }, [key, fetchPage, attempt]);

  const ready = result !== null && result.key === key && 'items' in result ? result : null;

  const loadMore = useCallback(() => {
    if (!ready || busy.current || ready.items.length >= ready.total) {
      return;
    }
    busy.current = true;
    setLoadingMore(true);
    setMoreError(null);
    fetchPage(ready.items.length)
      .then((page) => {
        setResult((now) => {
          if (!now || now.key !== ready.key || !('items' in now)) return now;
          const known = new Set(now.items.map((item) => item.id));
          const added = page.items.filter((item) => !known.has(item.id));
          // An empty page means the list got shorter: stop asking for more
          return { ...now, items: [...now.items, ...added], total: added.length > 0 ? page.total : now.items.length };
        });
      })
      .catch((error) => setMoreError(userMessage(toApiError(error))))
      .finally(() => {
        busy.current = false;
        setLoadingMore(false);
      });
  }, [ready, fetchPage]);

  const retry = useCallback(() => {
    setMoreError(null);
    setResult(null);
    immediate.current = true;
    setAttempt((n) => n + 1);
  }, []);

  if (result === null || result.key !== key) {
    // The rows of the last query stay on screen until the new ones arrive, so typing does not blank the list
    const stale = result !== null && 'items' in result ? result.items : [];
    return { status: 'loading', items: stale, total: 0, message: null, loadingMore: false, loadMore, retry };
  }
  if ('error' in result) {
    return { status: 'error', items: [], total: 0, message: result.error, loadingMore: false, loadMore, retry };
  }
  return {
    status: 'ready',
    items: result.items,
    total: result.total,
    message: moreError,
    loadingMore,
    loadMore,
    retry,
  };
}
