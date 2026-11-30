'use client';

import { useEffect, useMemo, useRef, useState, type CSSProperties } from 'react';
import { formatPrice, formatPriceChange } from '@/app/lib/worldmap/format';
import { seededRandom } from '@/app/lib/worldmap/perturb';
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

/** A fake tick moves a price's day change by this much: percent for prices, points for yields. */
const TICK_STEP = { price: 0.1, yield: 0.01 } as const;
/** Fake ticks arrive this far apart, in ms. */
const TICK_MIN_MS = 5000;
const TICK_MAX_MS = 9000;

/** One fake tick: how far a row's day change has moved so far, and which way it moved last. */
type Tick = { offset: number; up: boolean; id: number };

/**
 * Design-mode price movement: while the page idles, a seeded tick hits a random row every 5 to
 * 9 s. WIRE-UP: replace this hook with the real price feed (the old pane polled /api/prices every
 * 5 minutes); the row flash stays.
 */
function useFakeTicks(markets: MarketPrice[], idle: boolean): Record<string, Tick> {
  const [ticks, setTicks] = useState<Record<string, Tick>>({});
  useEffect(() => setTicks({}), [markets]);
  useEffect(() => {
    const live = markets.filter((market) => market.chg !== null);
    if (!idle || live.length === 0) return;
    const random = seededRandom('market-ticks');
    let timer: number;
    let id = 0;
    const schedule = () => {
      timer = window.setTimeout(() => {
        const market = live[Math.floor(random() * live.length)];
        const up = random() >= 0.5;
        const step = market.is_yield ? TICK_STEP.yield : TICK_STEP.price;
        id += 1;
        const tickId = id;
        setTicks((current) => ({
          ...current,
          [market.symbol]: { up, id: tickId, offset: (current[market.symbol]?.offset ?? 0) + (up ? step : -step) },
        }));
        schedule();
      }, TICK_MIN_MS + random() * (TICK_MAX_MS - TICK_MIN_MS));
    };
    schedule();
    return () => window.clearTimeout(timer);
  }, [idle, markets]);
  return ticks;
}

/** A market row as it stands after any fake ticks: the day change moved, the price with it. */
function withTick(market: MarketPrice, tick: Tick | undefined): MarketPrice {
  if (!tick || market.chg === null) return market;
  const chg = market.chg + tick.offset;
  if (market.px === null) return { ...market, chg };
  // A yield moves by the points themselves; a price by the percent.
  const px = market.is_yield ? market.px + tick.offset : market.px * (1 + tick.offset / 100);
  return { ...market, chg, px };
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
  const { started, idle } = useLoad();
  const delay = useLoadDelay(at);
  const ticks = useFakeTicks(markets, idle);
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
              const row = withTick(market, tick);
              index += 1;
              return (
                <div
                  key={market.symbol}
                  className={`${styles.cols} ${styles.row}`}
                  role="row"
                  style={{ '--i': index } as CSSProperties}
                >
                  <span role="cell" className={styles.asset}>
                    {row.label}
                  </span>
                  <span role="cell" className={styles.last}>
                    {formatPrice(row.px, row.is_yield)}
                  </span>
                  <span role="cell" className={`${styles.change} ${tone(row.chg)}`}>
                    {tick && <span key={tick.id} className={styles.flash} data-up={tick.up} />}
                    {formatPriceChange(row.chg, row.is_yield)}
                  </span>
                  <span role="cell" className={`${styles.change} ${tone(row.q)}`}>
                    {formatPriceChange(row.q, row.is_yield)}
                  </span>
                  <span role="cell" className={`${styles.change} ${tone(row.ytd)}`}>
                    {formatPriceChange(row.ytd, row.is_yield)}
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
