'use client';

import type { CSSProperties, ReactNode } from 'react';
import { motion } from 'motion/react';
import { D, EASE, sec } from '@/app/lib/worldmap/animation';
import { useDuration, useLoad } from '../LoadContext';
import { CornerBrackets } from './CornerBrackets';
import { cx } from './Label';
import styles from './GlassPanel.module.css';

type GlassPanelProps = {
  children: ReactNode;
  /** The HTML element to render. */
  as?: 'aside' | 'section' | 'div';
  /** `bottom` uses the bottom bar's upward shadow. */
  variant?: 'side' | 'bottom';
  /** When the panel enters, in ms into the load sequence. */
  at: number;
  /** Where the panel enters from, in design pixels (for example `{ x: -24 }`). */
  from: { x?: number; y?: number };
  /** Seconds between idle scan lines; panels use different periods so they never sweep together. */
  scanSeconds: number;
  className?: string;
  'aria-label'?: string;
};

/**
 * A glass panel: translucent gradient, 1 px border, blur, shadow and corner brackets. It slides
 * in on load, and a faint scan line crosses it every few seconds while the page idles.
 */
export function GlassPanel({
  children,
  as = 'div',
  variant = 'side',
  at,
  from,
  scanSeconds,
  className,
  'aria-label': ariaLabel,
}: GlassPanelProps) {
  const { started } = useLoad();
  const enterMs = useDuration(D.panel);
  const Tag = motion[as];
  return (
    <Tag
      className={cx(styles.panel, variant === 'bottom' && styles.bottom, className)}
      aria-label={ariaLabel}
      data-panel-in={started}
      style={{ '--panel-at': `${at}ms`, '--scan-period': `${scanSeconds}s` } as CSSProperties}
      initial={{ opacity: 0, x: from.x ?? 0, y: from.y ?? 0 }}
      animate={started ? { opacity: 1, x: 0, y: 0 } : undefined}
      transition={{ duration: sec(enterMs), delay: sec(at), ease: EASE.enter }}
    >
      <CornerBrackets />
      <div className={styles.scan} aria-hidden="true" />
      {children}
    </Tag>
  );
}
