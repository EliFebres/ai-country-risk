'use client';

import { useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties } from 'react';
import { iso2ForName } from '@/app/lib/country-coords';
import { formatClockTime, formatRelativeDay, localDayKey } from '@/app/lib/worldmap/format';
import { IMPORTANCE_COLOR } from '@/app/lib/worldmap/tokens';
import type { CalendarEvent } from '@/app/lib/worldmap/types';
import { useLoad, useLoadDelay } from '../LoadContext';
import { Code } from '../ui/Code';
import { useScrollEdges } from './useScrollEdges';
import styles from './UpcomingEvents.module.css';

/** While the page idles, the clock (and so the NOW line) moves on this often. */
const TICK_MS = 30_000;
/** Room left above the TODAY header (or the NOW line) when the list first scrolls to it, in design pixels. */
const OPEN_SCROLL_MARGIN = 2;

/** One line of the timeline: a day header, the NOW line, or an event. */
type Line =
  | { kind: 'day'; key: string; name: string; date: string; today: boolean }
  | { kind: 'now'; key: string; time: string }
  | { kind: 'event'; key: string; event: CalendarEvent; when: Date; past: boolean; next: boolean };

/**
 * The timeline's lines in time order: events grouped under their (local) day, with the NOW line
 * placed between the last event that has happened and the first that has not.
 */
function buildLines(events: CalendarEvent[], now: Date): Line[] {
  const sorted = events
    .map((event) => ({ event, when: new Date(event.event_time) }))
    .sort((a, b) => a.when.getTime() - b.when.getTime());
  const nowDay = localDayKey(now);
  const lines: Line[] = [];
  let day: string | null = null;
  let nowPlaced = false;
  const placeNow = () => {
    lines.push({ kind: 'now', key: 'now', time: formatClockTime(now) });
    nowPlaced = true;
  };
  for (const { event, when } of sorted) {
    const past = when.getTime() <= now.getTime();
    const eventDay = localDayKey(when);
    if (eventDay !== day) {
      // NOW belongs to its own day: if today's events are all over, it closes today's group.
      if (!past && !nowPlaced && day === nowDay) placeNow();
      day = eventDay;
      lines.push({ kind: 'day', key: `day-${eventDay}`, today: eventDay === nowDay, ...formatRelativeDay(when, now) });
    }
    if (!past && !nowPlaced) placeNow();
    const next = !past && !lines.some((line) => line.kind === 'event' && line.next);
    lines.push({ kind: 'event', key: `${event.event_time}-${event.event}`, event, when, past, next });
  }
  if (!nowPlaced) placeNow();
  return lines;
}

/**
 * The page's "now": the given clock, moving on between its updates while the page idles (so the
 * NOW line and the dimming keep up). Null until the page has a clock.
 */
function useNow(clock: Date | null, running: boolean): Date | null {
  const [now, setNow] = useState(clock);
  useEffect(() => {
    setNow(clock);
    if (!running || clock === null) return;
    const startedAt = Date.now();
    const timer = window.setInterval(() => setNow(new Date(clock.getTime() + Date.now() - startedAt)), TICK_MS);
    return () => window.clearInterval(timer);
  }, [clock, running]);
  return now;
}

type UpcomingEventsProps = {
  events: CalendarEvent[];
  /** The page's clock; null until the page has mounted (times depend on the visitor's time zone). */
  clock: Date | null;
  /** When the timeline draws in during the load sequence, in ms. */
  at: number;
};

/**
 * The upcoming events as a timeline: grouped by day in the visitor's time zone, a rail with one
 * node per event (sized and colored by importance), a NOW line, past events dimmed, and the
 * next one highlighted. It opens with TODAY at the top (or NOW, when today has no events) and
 * scrolls with soft edges.
 */
export function UpcomingEvents({ events, clock, at }: UpcomingEventsProps) {
  const { started, idle } = useLoad();
  const delay = useLoadDelay(at);
  const now = useNow(clock, idle);
  const ready = now !== null;
  const lines = useMemo(() => (now ? buildLines(events, now) : []), [events, now]);
  /** Countries whose flag file failed to load; they show the flagless mark instead. */
  const [noFlag, setNoFlag] = useState<ReadonlySet<string>>(() => new Set());

  const scrollRef = useRef<HTMLDivElement>(null);
  const todayRef = useRef<HTMLDivElement>(null);
  const nowRef = useRef<HTMLDivElement>(null);
  const edges = useScrollEdges(scrollRef);

  // Open with today's header at the top (earlier days scrolled out of view above); when today has
  // no events, open on the NOW line instead.
  useLayoutEffect(() => {
    const area = scrollRef.current;
    const marker = todayRef.current ?? nowRef.current;
    if (!area || !marker) return;
    area.scrollTop = Math.max(0, marker.offsetTop - OPEN_SCROLL_MARGIN);
    // Only when the list first appears; later ticks leave the visitor's scroll alone.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready, events]);

  let index = 0;
  return (
    <div
      ref={scrollRef}
      className={styles.timeline}
      data-started={started}
      data-more-above={edges.above}
      data-more-below={edges.below}
      style={{ '--at': `${delay}ms` } as CSSProperties}
    >
      {lines.map((line) => {
        index += 1;
        const order = { '--i': index } as CSSProperties;
        if (line.kind === 'day') {
          return (
            <div
              key={line.key}
              ref={line.today ? todayRef : undefined}
              className={`${styles.line} ${styles.day}`}
              style={order}
            >
              <span className={styles.rail} />
              <span className={styles.dayHead}>
                <span className={styles.dayName}>{line.name}</span>
                <Code size={8}>{line.date}</Code>
              </span>
            </div>
          );
        }
        if (line.kind === 'now') {
          return (
            <div key={line.key} ref={nowRef} className={`${styles.line} ${styles.now}`} style={order}>
              <span className={styles.rail}>
                <span className={styles.nowTick} />
              </span>
              <span className={styles.nowLabel}>Now</span>
              <span className={styles.nowRule}>
                <span className={styles.nowTime}>{line.time}</span>
              </span>
            </div>
          );
        }
        const { event, when, past, next } = line;
        const iso2 = iso2ForName(event.country);
        return (
          <div
            key={line.key}
            className={`${styles.line} ${styles.event}`}
            data-past={past}
            data-next={next}
            data-importance={event.importance}
            style={{ ...order, '--importance': IMPORTANCE_COLOR[event.importance] } as CSSProperties}
          >
            <Code size={10} tone="bright" plain className={styles.time}>
              {formatClockTime(when)}
            </Code>
            <span className={styles.rail}>
              <span className={styles.node} aria-label={`${event.importance} importance`} />
            </span>
            <div className={styles.what}>
              <div className={styles.name}>{event.event}</div>
              <div className={styles.country}>
                {iso2 && !noFlag.has(iso2) ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img
                    className={styles.flag}
                    src={`/flags/${iso2}.svg`}
                    alt=""
                    width={12}
                    height={8}
                    onError={() => setNoFlag((current) => new Set(current).add(iso2))}
                  />
                ) : (
                  <span className={styles.flagless} />
                )}
                <Code size={8}>{event.country}</Code>
              </div>
            </div>
          </div>
        );
      })}
    </div>
  );
}
