'use client';

import { useEffect, useMemo, useState, type CSSProperties } from 'react';
import { AnimatePresence, motion } from 'motion/react';
import { D, EASE, STAGGER, sec } from '@/app/lib/worldmap/animation';
import { MISSING } from '@/app/lib/worldmap/format';
import { SEVERITY_COLOR } from '@/app/lib/worldmap/tokens';
import type { Alert, AlertSeverity } from '@/app/lib/worldmap/types';
import { useLoad, useLoadDelay } from '../LoadContext';
import { Code } from '../ui/Code';
import { useWholeRows } from './useWholeRows';
import styles from './AiAlerts.module.css';

/** Gap between alert rows, in design pixels. */
const ROW_GAP = 4;
/** While idle, the list advances by one row this often. */
const CYCLE_MS = 6000;

/** The severities the pane shows: only the most critical alerts (Watch-level items are left out). */
const SHOWN_SEVERITIES: readonly AlertSeverity[] = ['Critical', 'Caution'];
/** The pane never shows more than this many alerts, however many qualify. */
export const MAX_SHOWN_ALERTS = 6;
/** Every severity, most severe first, for the footer's breakdown. */
const SEVERITIES: readonly AlertSeverity[] = ['Critical', 'Caution', 'Watch'];

/**
 * The alerts the pane shows: the Critical and Caution ones, in rank order (1 is the most
 * important to the global economy), at most MAX_SHOWN_ALERTS.
 *
 * @param alerts - Every ranked alert of the week (the backend keeps the top 30).
 */
export function criticalAlerts(alerts: Alert[]): Alert[] {
  return alerts
    .filter((alert) => SHOWN_SEVERITIES.includes(alert.severity))
    .sort((a, b) => a.rank - b.rank)
    .slice(0, MAX_SHOWN_ALERTS);
}

type AiAlertsProps = {
  /** Every ranked alert of the week; the pane picks the most critical (see criticalAlerts). */
  alerts: Alert[];
  /** When the first row slides in during the load sequence, in ms. */
  at: number;
};

/**
 * The AI alerts pane: the week's most critical alerts, whole rows only. When there are more
 * than fit, the list advances one row every 6 s while the page idles. On a tall bottom bar each
 * row also shows the AI's reason for its rank, and a footer breaks the week's alerts down by
 * severity, so the extra height carries information instead of empty space.
 */
export function AiAlerts({ alerts, at }: AiAlertsProps) {
  const { started, idle } = useLoad();
  const delay = useLoadDelay(at);
  const shown = useMemo(() => criticalAlerts(alerts), [alerts]);
  const { ref, fit } = useWholeRows<HTMLDivElement>(shown.length, ROW_GAP);
  /** Index of the alert at the top of the list. */
  const [top, setTop] = useState(0);
  const overflowing = shown.length > fit;

  useEffect(() => setTop(0), [shown]);
  useEffect(() => {
    if (!idle || !overflowing) return;
    const timer = window.setInterval(() => setTop((index) => (index + 1) % shown.length), CYCLE_MS);
    return () => window.clearInterval(timer);
  }, [idle, overflowing, shown.length]);

  const visible = shown.length
    ? Array.from({ length: Math.min(fit, shown.length) }, (_, offset) => shown[(top + offset) % shown.length])
    : [];
  const counts = SEVERITIES.map((severity) => ({
    severity,
    count: alerts.filter((alert) => alert.severity === severity).length,
  }));

  return (
    <div className={styles.pane} data-started={started} style={{ '--at': `${delay}ms` } as CSSProperties}>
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
                <Code className={styles.source}>{`${alert.source ?? MISSING} // ${alert.age ?? MISSING}`}</Code>
              </div>
              <div className={styles.title}>{alert.title}</div>
              <div className={styles.why}>{alert.rationale ?? MISSING}</div>
            </motion.a>
          ))}
        </AnimatePresence>
        {visible.length === 0 && <Code className={styles.empty}>No critical alerts this week</Code>}
      </div>

      <div className={styles.footer} aria-label="This week's alerts by severity">
        <div className={styles.footerHead}>
          <Code>{`This week // ${alerts.length} ranked`}</Code>
          <Code>{`Showing ${shown.length} critical + caution`}</Code>
        </div>
        <div className={styles.severityBar}>
          {counts.map(({ severity, count }) => (
            <div
              key={severity}
              className={styles.segment}
              data-shown={SHOWN_SEVERITIES.includes(severity)}
              style={{ flexGrow: count, background: SEVERITY_COLOR[severity] } as CSSProperties}
            />
          ))}
        </div>
        <div className={styles.footerCounts}>
          {counts.map(({ severity, count }) => (
            <Code key={severity} tone={SHOWN_SEVERITIES.includes(severity) ? 'mid' : 'dim'}>
              {`${severity} ${count}`}
            </Code>
          ))}
        </div>
      </div>
    </div>
  );
}
