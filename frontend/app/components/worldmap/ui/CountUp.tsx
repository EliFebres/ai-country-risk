'use client';

import { useEffect, useRef } from 'react';
import { animate } from 'motion/react';
import { D, EASE, sec } from '@/app/lib/worldmap/animation';
import { MISSING } from '@/app/lib/worldmap/format';
import { useLoad, useLoadDelay } from '../LoadContext';
import styles from './CountUp.module.css';

type CountUpProps = {
  /** The number to show; null shows the dash. */
  value: number | null;
  /** Turns the number into text, for example `(v) => v.toFixed(2)`. Never called with null. */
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
 * A missing value shows the dash at the moment the count-up would have landed, with no digits
 * before it. With reduced motion it simply shows the value.
 */
export function CountUp({ value, format, delay = 0, duration = D.count, start, flash = true, svg = false, className }: CountUpProps) {
  const load = useLoad();
  const begin = start ?? load.started;
  const firstDelay = useLoadDelay(delay);
  const ref = useRef<HTMLSpanElement & SVGTSpanElement>(null);
  /** The number on screen; null while the dash (or nothing yet) is shown. */
  const shown = useRef<number | null>(null);
  /** The first count-up (or the dash's first appearance) has begun. */
  const begun = useRef(false);
  const formatRef = useRef(format);
  formatRef.current = format;
  /** The server markup: zero for a number, a hidden dash for a missing value. Fixed after mount. */
  const initial = useRef(value === null ? null : format(0));

  useEffect(() => {
    const node = ref.current;
    if (!node || !begin) return;
    const write = (text: string) => {
      node.textContent = text;
      node.style.visibility = '';
    };
    const first = !begun.current;
    begun.current = true;

    if (value === null) {
      shown.current = null;
      node.removeAttribute('data-flash');
      if (load.reduced || !first) {
        write(MISSING);
        return;
      }
      let landed = false;
      const timer = window.setTimeout(() => {
        landed = true;
        write(MISSING);
      }, firstDelay + duration);
      return () => {
        window.clearTimeout(timer);
        if (!landed) begun.current = false;
      };
    }

    const from = first ? 0 : shown.current;
    shown.current = value;
    // Coming from the dash there is no number to count from, so the value simply appears.
    if (load.reduced || from === null || from === value) {
      write(formatRef.current(value));
      return;
    }
    if (first) write(formatRef.current(from));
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
        write(formatRef.current(v));
      },
      onComplete: () => {
        done = true;
        write(formatRef.current(value));
      },
    });
    return () => {
      controls.stop();
      if (done) return;
      // Interrupted: the next tween continues from wherever this one got to.
      shown.current = current;
      if (first && current === from) begun.current = false;
    };
    // Only a new value (or the start gate) restarts the tween.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value, begin, load.reduced]);

  const Tag = svg ? 'tspan' : 'span';
  return (
    <Tag
      ref={ref}
      className={`${styles.count} ${className ?? ''}`}
      style={initial.current === null ? { visibility: 'hidden' } : undefined}
      suppressHydrationWarning
    >
      {initial.current ?? MISSING}
    </Tag>
  );
}
