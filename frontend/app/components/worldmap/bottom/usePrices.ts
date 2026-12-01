'use client';

import { useEffect, useState } from 'react';
import type { MarketPrice } from '@/app/lib/worldmap/types';

/** The quotes behind /api/prices refresh once a minute, so polling faster would show nothing new. */
const POLL_MS = 60_000;

/** A parsed /api/prices body is a markets table only when it is an array of rows with a symbol. */
function isMarkets(body: unknown): body is MarketPrice[] {
  return Array.isArray(body) && body.every((row) => typeof row === 'object' && row !== null && 'symbol' in row);
}

/**
 * The markets table, kept current: it starts from the snapshot's rows and polls `/api/prices`
 * every minute while the tab is visible. A failed poll keeps the rows already shown.
 *
 * @param initial - The rows the snapshot arrived with.
 */
export function usePrices(initial: MarketPrice[]): MarketPrice[] {
  const [markets, setMarkets] = useState(initial);
  useEffect(() => setMarkets(initial), [initial]);

  useEffect(() => {
    let timer: number | undefined;
    let controller: AbortController | null = null;
    const poll = async () => {
      controller = new AbortController();
      try {
        const response = await fetch('/api/prices', { signal: controller.signal, cache: 'no-store' });
        if (!response.ok) return;
        const body: unknown = await response.json();
        if (isMarkets(body)) setMarkets(body);
      } catch {
        // A failed or aborted poll leaves the table as it is; the next one tries again.
      }
    };
    const start = () => {
      window.clearInterval(timer);
      timer = window.setInterval(poll, POLL_MS);
    };
    const onVisibility = () => {
      if (document.visibilityState === 'visible') {
        void poll();
        start();
      } else {
        window.clearInterval(timer);
        controller?.abort();
      }
    };
    if (document.visibilityState === 'visible') start();
    document.addEventListener('visibilitychange', onVisibility);
    return () => {
      window.clearInterval(timer);
      controller?.abort();
      document.removeEventListener('visibilitychange', onVisibility);
    };
  }, []);

  return markets;
}
