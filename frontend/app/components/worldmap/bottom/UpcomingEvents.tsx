'use client';

import type { CSSProperties } from 'react';
import { IMPORTANCE_COLOR, IMPORTANCE_DOTS } from '@/app/lib/worldmap/tokens';
import type { CalendarEvent } from '@/app/lib/worldmap/types';
import { useLoad, useLoadDelay } from '../LoadContext';
import { Code } from '../ui/Code';
import { useWholeRows } from './useWholeRows';
import styles from './UpcomingEvents.module.css';

const DOTS = [0, 1, 2];

type UpcomingEventsProps = {
  /** The events, soonest first. Times are preformatted on the 12-hour clock. */
  events: CalendarEvent[];
  /** When the first row fades in during the load sequence, in ms. */
  at: number;
};

/** The upcoming events list: time and day, event and country, and three importance dots. Whole rows only. */
export function UpcomingEvents({ events, at }: UpcomingEventsProps) {
  const { started } = useLoad();
  const delay = useLoadDelay(at);
  const { ref, fit } = useWholeRows<HTMLDivElement>(events.length);
  return (
    <div ref={ref} className={styles.list} data-started={started} style={{ '--at': `${delay}ms` } as CSSProperties}>
      {events.slice(0, fit).map((event, index) => (
        <div
          key={`${event.day}-${event.time}-${event.event}`}
          className={styles.row}
          data-next={index === 0}
          style={{ '--i': index, '--importance': IMPORTANCE_COLOR[event.importance] } as CSSProperties}
        >
          <div className={styles.when}>
            <Code size={10} tone="bright" plain>
              {event.time}
            </Code>
            <Code size={8}>{event.day}</Code>
          </div>
          <div className={styles.what}>
            <div className={styles.event}>{event.event}</div>
            <Code size={8}>{event.country}</Code>
          </div>
          <div className={styles.dots} aria-label={`${event.importance} importance`}>
            {DOTS.map((dot) => (
              <div
                key={dot}
                className={styles.dot}
                data-lit={dot < IMPORTANCE_DOTS[event.importance]}
                style={{ '--d': dot } as CSSProperties}
              />
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}
