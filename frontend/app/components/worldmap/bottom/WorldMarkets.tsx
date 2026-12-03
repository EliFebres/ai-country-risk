'use client';

import { useRef, type CSSProperties } from 'react';
import { EXCHANGES, type ExchangeStatus } from '@/app/lib/worldmap/exchanges';
import { MISSING } from '@/app/lib/worldmap/format';
import { useLoad, useLoadDelay } from '../LoadContext';
import { useScrollEdges } from './useScrollEdges';
import styles from './WorldMarkets.module.css';

type WorldMarketsProps = {
  /** Every exchange's status at the page clock, in table order; null until the page has mounted. */
  statuses: ExchangeStatus[] | null;
  /** When the first row fades in during the load sequence, in ms. */
  at: number;
};

/** The world markets table (Exchange, session in the visitor's local time, Open or Closed), scrolling under a fixed head. */
export function WorldMarkets({ statuses, at }: WorldMarketsProps) {
  const { started } = useLoad();
  const delay = useLoadDelay(at);
  const scrollRef = useRef<HTMLDivElement>(null);
  const edges = useScrollEdges(scrollRef);

  return (
    <div
      className={styles.table}
      role="table"
      aria-label="World markets"
      data-started={started}
      style={{ '--at': `${delay}ms`, '--rows': EXCHANGES.length } as CSSProperties}
    >
      <div className={`${styles.cols} ${styles.head}`} role="row">
        <span role="columnheader" className={styles.exchangeHead}>
          Exchange
        </span>
        <span role="columnheader">Local</span>
        <span role="columnheader">Status</span>
      </div>
      <div
        ref={scrollRef}
        className={styles.scroll}
        data-more-above={edges.above}
        data-more-below={edges.below}
        role="rowgroup"
      >
        {EXCHANGES.map((exchange, index) => {
          const status = statuses?.[index];
          return (
            <div
              key={exchange.code}
              className={`${styles.cols} ${styles.row}`}
              role="row"
              title={`${exchange.name} · ${exchange.country}`}
              style={{ '--i': index + 1 } as CSSProperties}
            >
              <span role="cell" className={styles.exchange}>
                <img className={styles.flag} src={`/flags/${exchange.iso2}.svg`} alt="" width={12} height={8} />
                <span className={styles.code}>{exchange.code}</span>
                <span className={styles.name}>{exchange.name}</span>
              </span>
              <span role="cell" className={styles.session}>
                {status ? status.session : MISSING}
              </span>
              <span role="cell" className={styles.status} data-open={status ? status.open : undefined}>
                {status ? (status.open ? 'Open' : 'Closed') : MISSING}
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
}
