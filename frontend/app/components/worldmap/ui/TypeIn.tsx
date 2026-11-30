'use client';

import { useEffect, useState } from 'react';
import { STAGGER } from '@/app/lib/worldmap/animation';
import { useLoad } from '../LoadContext';
import styles from './TypeIn.module.css';

type TypeInProps = {
  text: string;
  /** Wait before the first character, in ms. */
  delay?: number;
};

/**
 * Text that types in character by character once the load sequence starts, and again whenever
 * the text changes. The untyped rest keeps its space, so nothing around it moves.
 */
export function TypeIn({ text, delay = 0 }: TypeInProps) {
  const { started, reduced } = useLoad();
  const [typed, setTyped] = useState(0);

  useEffect(() => {
    if (!started) return;
    if (reduced) {
      setTyped(text.length);
      return;
    }
    setTyped(0);
    let interval: number | undefined;
    const timer = window.setTimeout(() => {
      interval = window.setInterval(() => {
        setTyped((count) => {
          if (count >= text.length) window.clearInterval(interval);
          return Math.min(text.length, count + 1);
        });
      }, STAGGER.modelChar);
    }, delay);
    return () => {
      window.clearTimeout(timer);
      window.clearInterval(interval);
    };
    // The delay only matters on the first run.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [text, started, reduced]);

  return (
    <span aria-label={text}>
      <span aria-hidden="true">{text.slice(0, typed)}</span>
      <span aria-hidden="true" className={styles.rest}>
        {text.slice(typed)}
      </span>
    </span>
  );
}
