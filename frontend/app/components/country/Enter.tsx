'use client';

import type { CSSProperties, ElementType, ReactNode } from 'react';
import { useLoadDelay } from '../worldmap/LoadContext';
import { cx } from '../worldmap/ui/Label';
import styles from './Enter.module.css';

/** The entrances an element can play; each is a keyframe in Enter.module.css. */
type EnterKind =
  | 'fade'
  | 'fadeUp'
  | 'fadeUpSmall'
  | 'pop'
  | 'popOver'
  | 'fromLeft'
  | 'fromRight'
  | 'growX'
  | 'growY'
  | 'growUp'
  | 'ringIn';

type EnterProps = {
  children?: ReactNode;
  /** Which entrance to play. */
  kind?: EnterKind;
  /** When it starts, in ms from the start of the load sequence. After the sequence has landed it starts at once. */
  at: number;
  /** How long it takes, in ms. */
  duration: number;
  /** The element to render. */
  as?: ElementType;
  className?: string;
  style?: CSSProperties;
};

/**
 * An element that plays one entrance at its place in the load timeline. It is hidden until the
 * load sequence starts, and only animates transform and opacity.
 */
export function Enter({ children, kind = 'fade', at, duration, as: Tag = 'div', className, style }: EnterProps) {
  const delay = useLoadDelay(at);
  return (
    <Tag
      className={cx(styles.enter, styles[kind], className)}
      style={{ '--enter-at': `${delay}ms`, '--enter-d': `${duration}ms`, ...style } as CSSProperties}
    >
      {children}
    </Tag>
  );
}
