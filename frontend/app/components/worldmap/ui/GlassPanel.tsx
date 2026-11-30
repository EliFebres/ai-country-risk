'use client';

import type { CSSProperties, ReactNode } from 'react';
import { motion } from 'motion/react';
import { D, EASE, sec } from '@/app/lib/worldmap/animation';
import { useDuration, useLoad } from '../LoadContext';
import { useMapOnly } from '../MapOnlyContext';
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
  /** The screen edge the panel slides off toward in map-only mode. Omitted: it never tucks away. */
  tuckTo?: 'left' | 'right' | 'down';
  className?: string;
  /** Extra inline style, for example CSS custom properties the panel's content reads. */
  style?: CSSProperties;
  'aria-label'?: string;
};

/**
 * A glass panel: translucent gradient, 1 px border, blur, shadow and corner brackets. It slides
 * in on load. In map-only mode it slides off screen toward `tuckTo`, and cannot be reached by
 * keyboard there.
 */
export function GlassPanel({
  children,
  as = 'div',
  variant = 'side',
  at,
  from,
  tuckTo,
  className,
  style,
  'aria-label': ariaLabel,
}: GlassPanelProps) {
  const { started } = useLoad();
  const tucked = useMapOnly() && tuckTo !== undefined;
  const enterMs = useDuration(D.panel);
  const Tag = motion[as];
  return (
    <Tag
      className={cx(styles.panel, variant === 'bottom' && styles.bottom, className)}
      aria-label={ariaLabel}
      data-panel-in={started}
      data-tuck={tuckTo}
      data-tucked={tucked}
      aria-hidden={tucked || undefined}
      inert={tucked || undefined}
      style={{ ...style, '--panel-at': `${at}ms` } as CSSProperties}
      initial={{ opacity: 0, x: from.x ?? 0, y: from.y ?? 0 }}
      animate={started ? { opacity: 1, x: 0, y: 0 } : undefined}
      transition={{ duration: sec(enterMs), delay: sec(at), ease: EASE.enter }}
    >
      <CornerBrackets />
      {children}
    </Tag>
  );
}
