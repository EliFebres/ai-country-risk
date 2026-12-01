'use client';

import { useRef, type CSSProperties, type ReactNode } from 'react';
import { STAGGER, T } from '@/app/lib/worldmap/animation';
import type { BottomBarData } from '@/app/lib/worldmap/types';
import { Block } from '../ui/Block';
import { Code } from '../ui/Code';
import { GlassPanel } from '../ui/GlassPanel';
import { Label } from '../ui/Label';
import { AiAlerts } from './AiAlerts';
import { LiveNews, LiveBadge } from './LiveNews';
import { Markets, marketsUp } from './Markets';
import { UpcomingEvents } from './UpcomingEvents';
import { usePrices } from './usePrices';
import { useFittingColumns, type FlexColumn } from './useFittingColumns';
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
 * The tables beside the live news box, left to right, with their share of the room and the
 * narrowest each can be. When the bar is too narrow they are dropped from the right: Markets
 * first, then Upcoming events. AI alerts (like the live news box) always stays.
 *
 * Minimum widths were measured from the content at the sidebars' text size, plus a few px:
 * Markets 321 (Asset, Last, 1D, 1Q, YTD with "Brent Crude Oil", the longest asset name), Upcoming
 * events 216 (time, rail and the longest event name), AI alerts 213 (an alert's label line).
 *
 * Window breaks (Eli): at 1790 px wide and under, Markets leaves; at 1344 px and under, Upcoming
 * events leaves too. Under 1200 px the narrow-screen gate takes over.
 *
 * Upcoming events is stackable: on a tall bar, where the 16:9 video would leave empty height under
 * it, the events move under the video instead of standing (or being dropped) as a column.
 */
const COLUMNS: FlexColumn[] = [
  { key: 'alerts', grow: 3, minWidth: 220 },
  { key: 'events', grow: 2, minWidth: 220, dropAtWindowWidth: 1344, stackable: true },
  { key: 'markets', grow: 3, minWidth: 325, dropAtWindowWidth: 1790 },
];

/**
 * The bottom bar: live news, AI alerts, upcoming events and markets. It spans the page under
 * the sidebars and is the only element that grows on taller screens. On a narrow bar the live
 * news box shrinks first, then tables that still would not fit are left out, from the right;
 * on a tall, narrow bar Upcoming events moves under the video rather than going.
 */
export function BottomBar({ data, clock }: { data: BottomBarData; clock: Date | null }) {
  const markets = usePrices(data.markets);
  const { up, total } = marketsUp(markets);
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
        <Column title="Markets" meta={`${up}/${total} up`} className={styles.markets} at={columnAt(3)}>
          <Markets markets={markets} at={columnAt(3)} />
        </Column>
      )}
    </GlassPanel>
  );
}
