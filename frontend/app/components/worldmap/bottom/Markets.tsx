'use client';

import { useEffect, useMemo, useRef, useState, type CSSProperties } from 'react';
import { formatPrice, formatPriceChange } from '@/app/lib/worldmap/format';
import type { AssetClass, MarketPrice } from '@/app/lib/worldmap/types';
import { useLoad, useLoadDelay } from '../LoadContext';
import { useScrollEdges } from './useScrollEdges';
import styles from './Markets.module.css';

/** The asset classes in display order, as the original dashboard's Prices pane grouped them. */
const CLASSES: { key: AssetClass; label: string }[] = [
  { key: 'stocks', label: 'Stocks' },
  { key: 'bonds', label: 'Bonds' },
  { key: 'crypto', label: 'Crypto' },
  { key: 'commodities', label: 'Commodities' },
];

/** A row's last move between two polls: which way it went, and an id that restarts the flash. */
type Tick = { up: boolean; id: number };

/** The direction a row moved between two polls: by its price, else by its day change; null when unmoved. */
function moved(before: MarketPrice, after: MarketPrice): boolean | null {
  if (before.px !== null && after.px !== null && before.px !== after.px) return after.px > before.px;
  if (before.chg !== null && after.chg !== null && before.chg !== after.chg) return after.chg > before.chg;
  return null;
}

/** The rows whose price or day change moved since the previous table, each with its latest move. */
function useTicks(markets: MarketPrice[]): Record<string, Tick> {
  const [ticks, setTicks] = useState<Record<string, Tick>>({});
  const previous = useRef(markets);
  const nextId = useRef(0);
  useEffect(() => {
    const before = new Map(previous.current.map((market) => [market.symbol, market]));
    previous.current = markets;
    const moves: Record<string, Tick> = {};
    for (const market of markets) {
      const old = before.get(market.symbol);
      const up = old ? moved(old, market) : null;
      if (up === null) continue;
      nextId.current += 1;
      moves[market.symbol] = { up, id: nextId.current };
    }
    if (Object.keys(moves).length > 0) setTicks((current) => ({ ...current, ...moves }));
  }, [markets]);
  return ticks;
}

/** The tone of a change: rising is teal, falling is red, unknown is dim. */
const tone = (change: number | null): string =>
  change === null ? styles.flat : change >= 0 ? styles.up : styles.down;

/** How many rows rose on the day, out of those with a day change: the column head's "N/M UP". */
export function marketsUp(markets: MarketPrice[]): { up: number; total: number } {
  const known = markets.filter((market) => market.chg !== null);
  return { up: known.filter((market) => (market.chg ?? 0) >= 0).length, total: known.length };
}

type MarketsProps = {
  markets: MarketPrice[];
  /** When the first row fades in during the load sequence, in ms. */
  at: number;
};

/**
 * The markets table, laid out like the original dashboard's Prices pane: Asset, Last, 1D, 1Q
 * and YTD, grouped into stocks, bonds, crypto and commodities. The column head stays put; the
 * groups scroll beneath it and fade out at the edges where there is more to see. A row's day
 * change flashes when it moves.
 */
export function Markets({ markets, at }: MarketsProps) {
  const { started } = useLoad();
  const delay = useLoadDelay(at);
  const ticks = useTicks(markets);
  const scrollRef = useRef<HTMLDivElement>(null);
  const edges = useScrollEdges(scrollRef);
  const groups = useMemo(
    () =>
      CLASSES.map(({ key, label }) => ({
        key,
        label,
        rows: markets.filter((market) => market.asset_class === key).sort((a, b) => a.sort_order - b.sort_order),
      })).filter((group) => group.rows.length > 0),
    [markets],
  );

  let index = 0;
  return (
    <div
      className={styles.table}
      role="table"
      aria-label="Markets"
      data-started={started}
      style={{ '--at': `${delay}ms` } as CSSProperties}
    >
      <div className={`${styles.cols} ${styles.head}`} role="row">
        <span role="columnheader" className={styles.assetHead}>
          Asset
        </span>
        <span role="columnheader">Last</span>
        <span role="columnheader">1D</span>
        <span role="columnheader">1Q</span>
        <span role="columnheader">YTD</span>
      </div>
      <div
        ref={scrollRef}
        className={styles.scroll}
        data-more-above={edges.above}
        data-more-below={edges.below}
        role="rowgroup"
      >
        {groups.map((group) => (
          <div key={group.key} className={styles.group}>
            <div className={styles.groupLabel}>{group.label}</div>
            {group.rows.map((market) => {
              const tick = ticks[market.symbol];
              index += 1;
              return (
                <div
                  key={market.symbol}
                  className={`${styles.cols} ${styles.row}`}
                  role="row"
                  style={{ '--i': index } as CSSProperties}
                >
                  <span role="cell" className={styles.asset}>
                    {market.label}
                  </span>
                  <span role="cell" className={styles.last}>
                    {formatPrice(market.px, market.is_yield)}
                  </span>
                  <span role="cell" className={`${styles.change} ${tone(market.chg)}`}>
                    {tick && <span key={tick.id} className={styles.flash} data-up={tick.up} />}
                    {formatPriceChange(market.chg, market.is_yield)}
                  </span>
                  <span role="cell" className={`${styles.change} ${tone(market.q)}`}>
                    {formatPriceChange(market.q, market.is_yield)}
                  </span>
                  <span role="cell" className={`${styles.change} ${tone(market.ytd)}`}>
                    {formatPriceChange(market.ytd, market.is_yield)}
                  </span>
                </div>
              );
            })}
          </div>
        ))}
      </div>
    </div>
  );
}
