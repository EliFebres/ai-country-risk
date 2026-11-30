'use client';

import { useEffect, type ReactNode } from 'react';
import styles from './Stage.module.css';

/** Width of the artboard the page was composed on, in design pixels. */
export const STAGE_WIDTH = 1440;

/** The current stage scale: how many screen pixels one design pixel takes. */
export function stageScale(): number {
  return window.innerWidth / STAGE_WIDTH;
}

/**
 * The 1440 px wide stage the whole page is laid out on, scaled to the viewport width.
 * Keeps `--s` on `<html>` current (layout.tsx sets it once before hydration).
 */
export function Stage({ children, idle }: { children: ReactNode; idle: boolean }) {
  useEffect(() => {
    const apply = () => document.documentElement.style.setProperty('--s', String(stageScale()));
    apply();
    window.addEventListener('resize', apply);
    return () => window.removeEventListener('resize', apply);
  }, []);

  return (
    <div className={styles.stage} data-idle={idle ? 'run' : 'off'}>
      {children}
    </div>
  );
}
