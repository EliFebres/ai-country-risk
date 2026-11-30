'use client';

import { useEffect, useRef } from 'react';
import { animate } from 'motion/react';
import { D, EASE, sec } from '@/app/lib/worldmap/animation';
import { useLoad, useLoadDelay } from '../LoadContext';
import styles from './CountUp.module.css';

type CountUpProps = {
  /** The number to show. */
  value: number;
  /** Turns the number into text, for example `(v) => v.toFixed(2)`. */
  format: (value: number) => string;
  /** Wait before the first count-up, in ms (its place in the load timeline). */
  delay?: number;
  /** Length of the first count-up, in ms. */
  duration?: number;
  /** When the first count-up may begin. Defaults to the start of the load sequence. */
  start?: boolean;
  /** Flash the direction color when the value changes after the first count-up. */
  flash?: boolean;
  /** Render a `<tspan>` instead of a `<span>`, for use inside SVG text. */
  svg?: boolean;
  className?: string;
};

/**
 * A number that counts up from zero on load and tweens from its old value when it changes,
 * flashing the accent color when it rose and teal when it fell (ANIMATION_SPEC section 3).
 * With reduced motion it simply shows the value.
 */
export function CountUp({ value, format, delay = 0, duration = D.count, start, flash = true, svg = false, className }: CountUpProps) {
  const load = useLoad();
  const begin = start ?? load.started;
  const firstDelay = useLoadDelay(delay);
  const ref = useRef<HTMLSpanElement & SVGTSpanElement>(null);
  /** The value currently on screen; null until the first count-up has begun. */
  const shown = useRef<number | null>(null);
  const formatRef = useRef(format);
  formatRef.current = format;

  useEffect(() => {
    const node = ref.current;
    if (!node || !begin) return;
    const write = (v: number) => {
      node.textContent = formatRef.current(v);
    };
    const first = shown.current === null;
    const from = shown.current ?? 0;
    shown.current = value;
    if (load.reduced || from === value) {
      write(value);
      return;
    }
    if (!first && flash) {
      // Restart the flash keyframes even when the direction repeats.
      node.removeAttribute('data-flash');
      void node.offsetWidth;
      node.setAttribute('data-flash', value > from ? 'up' : 'down');
    }
    let current = from;
    let done = false;
    const controls = animate(from, value, {
      duration: sec(first ? duration : D.update),
      delay: sec(first ? firstDelay : 0),
      ease: EASE.count,
      onUpdate: (v) => {
        current = v;
        write(v);
      },
      onComplete: () => {
        done = true;
        write(value);
      },
    });
    return () => {
      controls.stop();
      // Interrupted: the next tween continues from wherever this one got to.
      if (!done) shown.current = first && current === from ? null : current;
    };
    // Only a new value (or the start gate) restarts the tween.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value, begin, load.reduced]);

  const Tag = svg ? 'tspan' : 'span';
  return (
    <Tag ref={ref} className={`${styles.count} ${className ?? ''}`} suppressHydrationWarning>
      {format(0)}
    </Tag>
  );
}
