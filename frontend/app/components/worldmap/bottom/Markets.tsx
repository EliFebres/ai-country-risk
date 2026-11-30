'use client';

import { useEffect, useState, type CSSProperties } from 'react';
import { STAGGER } from '@/app/lib/worldmap/animation';
import { formatPercent } from '@/app/lib/worldmap/format';
import { seededRandom } from '@/app/lib/worldmap/perturb';
import type { Market } from '@/app/lib/worldmap/types';
import { useLoad, useLoadDelay } from '../LoadContext';
import { Code } from '../ui/Code';
import { CountUp } from '../ui/CountUp';
import { useWholeRows } from './useWholeRows';
import styles from './Markets.module.css';

/** A fake tick moves one market's change by this much, in percentage points. */
const TICK_STEP = 0.1;
/** Fake ticks arrive this far apart, in ms. */
const TICK_MIN_MS = 5000;
const TICK_MAX_MS = 9000;

/** One fake tick: which market moved, by how much in total so far, and which way last. */
type Tick = { ticker: string; offset: number; up: boolean; id: number };

/**
 * Design-mode price movement: while the page idles, a seeded tick hits a random market every
 * 5 to 9 s. WIRE-UP: replace this hook with the real price feed; the row animation stays.
 */
function useFakeTicks(markets: Market[], idle: boolean): Record<string, Tick> {
  const [ticks, setTicks] = useState<Record<string, Tick>>({});
  useEffect(() => setTicks({}), [markets]);
  useEffect(() => {
    if (!idle || markets.length === 0) return;
    const random = seededRandom('market-ticks');
    let timer: number;
    let id = 0;
    const schedule = () => {
      timer = window.setTimeout(() => {
        const ticker = markets[Math.floor(random() * markets.length)].ticker;
        const up = random() >= 0.5;
        id += 1;
        const tickId = id;
        setTicks((current) => ({
          ...current,
          [ticker]: {
            ticker,
            up,
            id: tickId,
            offset: (current[ticker]?.offset ?? 0) + (up ? TICK_STEP : -TICK_STEP),
          },
        }));
        schedule();
      }, TICK_MIN_MS + random() * (TICK_MAX_MS - TICK_MIN_MS));
    };
    schedule();
    return () => window.clearTimeout(timer);
  }, [idle, markets]);
  return ticks;
}

type MarketsProps = {
  markets: Market[];
  /** When the first row fades in during the load sequence, in ms. */
  at: number;
};

/** The markets list: ticker, name, last price and the day's change, which counts and flashes when it moves. */
export function Markets({ markets, at }: MarketsProps) {
  const { started, idle } = useLoad();
  const delay = useLoadDelay(at);
  const { ref, fit } = useWholeRows<HTMLDivElement>(markets.length);
  const ticks = useFakeTicks(markets, idle);
  return (
    <div ref={ref} className={styles.list} data-started={started} style={{ '--at': `${delay}ms` } as CSSProperties}>
      {markets.slice(0, fit).map((market, index) => {
        const tick = ticks[market.ticker];
        const change = market.change_pct + (tick?.offset ?? 0);
        return (
          <div key={market.ticker} className={styles.row} style={{ '--i': index } as CSSProperties}>
            <Code size={10} tone="bright" plain className={styles.ticker}>
              {market.ticker}
            </Code>
            <div className={styles.name}>{market.name}</div>
            <Code size={10} tone="mid" plain className={styles.last}>
              {market.last}
            </Code>
            <Code size={10} tone={change >= 0 ? 'teal' : 'high'} plain className={styles.change}>
              {tick && <span key={tick.id} className={styles.flash} data-up={tick.up} />}
              <CountUp value={change} format={formatPercent} delay={at + index * STAGGER.row} flash={false} />
            </Code>
          </div>
        );
      })}
    </div>
  );
}
