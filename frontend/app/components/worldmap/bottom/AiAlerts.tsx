'use client';

import { useEffect, useState, type CSSProperties } from 'react';
import { AnimatePresence, motion } from 'motion/react';
import { D, EASE, STAGGER, sec } from '@/app/lib/worldmap/animation';
import { SEVERITY_COLOR } from '@/app/lib/worldmap/tokens';
import type { Alert } from '@/app/lib/worldmap/types';
import { useLoad, useLoadDelay } from '../LoadContext';
import { Code } from '../ui/Code';
import { useWholeRows } from './useWholeRows';
import styles from './AiAlerts.module.css';

/** Gap between alert rows, in design pixels. */
const ROW_GAP = 4;
/** While idle, the list advances by one row this often. */
const CYCLE_MS = 6000;

type AiAlertsProps = {
  /** The alerts, most important first. */
  alerts: Alert[];
  /** When the first row slides in during the load sequence, in ms. */
  at: number;
};

/**
 * The AI alerts list. Only whole rows are shown; when there are more alerts than fit, the list
 * advances one row every 6 s while the page idles, and loops.
 */
export function AiAlerts({ alerts, at }: AiAlertsProps) {
  const { started, idle } = useLoad();
  const delay = useLoadDelay(at);
  const { ref, fit } = useWholeRows<HTMLDivElement>(alerts.length, ROW_GAP);
  /** Index of the alert at the top of the list. */
  const [top, setTop] = useState(0);
  const overflowing = alerts.length > fit;

  useEffect(() => setTop(0), [alerts]);
  useEffect(() => {
    if (!idle || !overflowing) return;
    const timer = window.setInterval(() => setTop((index) => (index + 1) % alerts.length), CYCLE_MS);
    return () => window.clearInterval(timer);
  }, [idle, overflowing, alerts.length]);

  const visible = Array.from({ length: fit }, (_, offset) => alerts[(top + offset) % alerts.length]);

  return (
    <div ref={ref} className={styles.list}>
      <AnimatePresence initial mode="popLayout">
        {visible.map((alert, index) => (
          <motion.a
            key={alert.url}
            layout="position"
            className={styles.row}
            href={alert.url}
            target="_blank"
            rel="noopener"
            aria-label={`Open alert: ${alert.title}`}
            style={{ '--severity': SEVERITY_COLOR[alert.severity] } as CSSProperties}
            initial={delay ? { opacity: 0, x: -12 } : { opacity: 0, y: 12 }}
            animate={started ? { opacity: 1, x: 0, y: 0 } : undefined}
            exit={{ opacity: 0, transition: { duration: sec(D.listSwap) } }}
            transition={{
              duration: sec(D.block),
              delay: sec(delay ? delay + index * STAGGER.alertRow : 0),
              ease: EASE.enter,
              layout: { duration: sec(D.listLayout), ease: EASE.enter },
            }}
          >
            <span className={styles.flash} />
            <div className={styles.meta}>
              <Code plain>{`#${alert.rank}`}</Code>
              <div className={styles.severity}>{alert.severity}</div>
              <Code tone="mid" className={styles.fixed}>
                {alert.topic}
              </Code>
              <Code tone="bright" plain>
                {alert.iso2}
              </Code>
              <Code className={styles.source}>{`${alert.source} // ${alert.age}`}</Code>
            </div>
            <div className={styles.title}>{alert.title}</div>
          </motion.a>
        ))}
      </AnimatePresence>
    </div>
  );
}
