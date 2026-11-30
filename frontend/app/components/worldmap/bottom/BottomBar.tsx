'use client';

import type { ReactNode } from 'react';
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
 * The bottom bar: live news, AI alerts, upcoming events and markets. It spans the page under
 * the sidebars and is the only element that grows on taller screens.
 */
export function BottomBar({ data, clock }: { data: BottomBarData; clock: Date }) {
  const { up, total } = marketsUp(data.markets);
  return (
    <GlassPanel
      as="section"
      variant="bottom"
      className={styles.bar}
      aria-label="Bottom bar"
      at={T.bottom}
      from={{ y: 20 }}
      scanSeconds={13}
    >
      <Column
        title="Live news"
        meta={<LiveBadge live={data.live_news.live} channel={data.live_news.channels[0]} />}
        className={styles.live}
        at={columnAt(0)}
      >
        <LiveNews channels={data.live_news.channels} at={columnAt(0)} />
      </Column>
      <Column title="AI alerts" meta="Most critical // ranked by global importance" className={styles.alerts} at={columnAt(1)}>
        <AiAlerts alerts={data.alerts} at={columnAt(1)} />
      </Column>
      <Column title="Upcoming events" meta="Your local time" className={styles.events} at={columnAt(2)}>
        <UpcomingEvents events={data.events} clock={clock} at={columnAt(2)} />
      </Column>
      <Column title="Markets" meta={`${up}/${total} up`} className={styles.markets} at={columnAt(3)}>
        <Markets markets={data.markets} at={columnAt(3)} />
      </Column>
    </GlassPanel>
  );
}
