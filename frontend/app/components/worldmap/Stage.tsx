'use client';

import { useEffect, type ReactNode } from 'react';
import styles from './Stage.module.css';

/** Width of the artboard the page was composed on, in design pixels. */
export const STAGE_WIDTH = 1440;

/** The current stage scale: how many screen pixels one design pixel takes. */
export function stageScale(): number {
  return window.innerWidth / STAGE_WIDTH;
}

/** Keeps `--s` on `<html>` equal to the stage scale (layout.tsx sets it once before hydration). */
export function useStageScale(): void {
  useEffect(() => {
    const apply = () => document.documentElement.style.setProperty('--s', String(stageScale()));
    apply();
    window.addEventListener('resize', apply);
    return () => window.removeEventListener('resize', apply);
  }, []);
}

/**
 * A 1440 px wide stage scaled to the viewport width. Everything inside is laid out in design
 * pixels. The page uses two: one under the map (the background) and one over it (the UI).
 *
 * @param overlay - The stage sits over the map: it lets pointer events through, and children
 *                  that take input opt back in.
 */
export function Stage({ children, overlay = false }: { children: ReactNode; overlay?: boolean }) {
  return <div className={overlay ? `${styles.stage} ${styles.overlay}` : styles.stage}>{children}</div>;
}
