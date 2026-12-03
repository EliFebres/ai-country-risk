'use client';

import { useMemo, useRef, type CSSProperties, type ReactNode } from 'react';
import { STAGGER, T } from '@/app/lib/worldmap/animation';
import { exchangeStatuses } from '@/app/lib/worldmap/exchanges';
import type { BottomBarData } from '@/app/lib/worldmap/types';
import { Block } from '../ui/Block';
import { Code } from '../ui/Code';
import { GlassPanel } from '../ui/GlassPanel';
import { Label } from '../ui/Label';
import { AiAlerts } from './AiAlerts';
import { LiveNews, LiveBadge } from './LiveNews';
import { UpcomingEvents } from './UpcomingEvents';
import { useFittingColumns, type FlexColumn } from './useFittingColumns';
import { WorldMarkets } from './WorldMarkets';
import styles from './BottomBar.module.css';

/** When each column enters: 80 ms apart, left to right, after the bar starts rising. */
const columnAt = (index: number): number => T.bottom + STAGGER.barToColumn + index * STAGGER.column;

type ColumnProps = {
  title: string;
  /** The right side of the head row: a meta note or the LIVE badge. */
  meta: ReactNode;
  className: string;
  at: number;
  children: ReactNode;
};

/** One column of the bar: a head row (label left, meta right) over its content. */
function Column({ title, meta, className, at, children }: ColumnProps) {
  return (
    <Block at={at} className={`${styles.column} ${className}`}>
      <div className={styles.head}>
        <Label>{title}</Label>
        {typeof meta === 'string' ? <Code>{meta}</Code> : meta}
      </div>
      {children}
    </Block>
  );
}

/**
 * The tables beside the live news box, dropped from the right when the bar is too narrow.
 * Minimum widths are the measured content plus a few px; Upcoming events may move under the video on a tall bar.
 * The bar's content box is the stage less 64 px, so Upcoming events goes once the stage is at its 1200 px minimum
 * and World markets at a stage of about 1490 px.
 */
const COLUMNS: FlexColumn[] = [
  { key: 'alerts', grow: 3, minWidth: 220 },
  { key: 'events', grow: 2, minWidth: 220, dropAtBarWidth: 1136, stackable: true },
  { key: 'markets', grow: 2, minWidth: 230, dropAtBarWidth: 1428 },
];

/** The bottom bar: live news, AI alerts, upcoming events and world markets, the only part that grows on taller screens.
 *  When narrow, the video shrinks first, then tables leave from the right. */
export function BottomBar({ data, clock }: { data: BottomBarData; clock: Date | null }) {
  const statuses = useMemo(() => (clock ? exchangeStatuses(clock) : null), [clock]);
  const open = statuses ? `${statuses.filter((status) => status.open).length}/${statuses.length} open` : '';
  const measureRef = useRef<HTMLDivElement>(null);
  const fit = useFittingColumns(measureRef, COLUMNS);
  const show = (key: string) => COLUMNS.findIndex((column) => column.key === key) < fit.count;
  const eventsUnderVideo = fit.stacked === 'events';
  return (
    <GlassPanel
      as="section"
      variant="bottom"
      className={styles.bar}
      aria-label="Bottom bar"
      at={T.bottom}
      from={{ y: 20 }}
      tuckTo="down"
      style={{ '--live-max': `${fit.liveMax}px` } as CSSProperties}
    >
      <div ref={measureRef} className={styles.measure} aria-hidden="true" />
      <Column
        title="Live news"
        meta={<LiveBadge live={data.live_news.live} channel={data.live_news.channels[0]} />}
        className={styles.live}
        at={columnAt(0)}
      >
        <LiveNews channels={data.live_news.channels} at={columnAt(0)} />
        {eventsUnderVideo && (
          <div className={styles.stacked}>
            <div className={styles.head}>
              <Label>Upcoming events</Label>
              <Code>Your local time</Code>
            </div>
            <UpcomingEvents events={data.events} clock={clock} at={columnAt(2)} />
          </div>
        )}
      </Column>
      <Column title="AI alerts" meta="Most critical // ranked by global importance" className={styles.alerts} at={columnAt(1)}>
        <AiAlerts alerts={data.alerts} at={columnAt(1)} />
      </Column>
      {show('events') && (
        <Column title="Upcoming events" meta="Your local time" className={styles.events} at={columnAt(2)}>
          <UpcomingEvents events={data.events} clock={clock} at={columnAt(2)} />
        </Column>
      )}
      {show('markets') && (
        <Column title="World markets" meta={open} className={styles.markets} at={columnAt(3)}>
          <WorldMarkets statuses={statuses} at={columnAt(3)} />
        </Column>
      )}
    </GlassPanel>
  );
}
