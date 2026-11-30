'use client';

import { useEffect, useState, type ReactNode } from 'react';
import { uiScale } from '@/app/lib/worldmap/scale';
import styles from './Stage.module.css';

/** The current UI scale: how many CSS pixels one design pixel takes (see lib/worldmap/scale.ts). */
export function stageScale(): number {
  return uiScale(window.innerWidth, window.innerHeight);
}

/** Keeps `--s` on `<html>` equal to the UI scale (layout.tsx sets it once before the first paint). */
export function useStageScale(): void {
  useEffect(() => {
    const apply = () => document.documentElement.style.setProperty('--s', String(stageScale()));
    apply();
    window.addEventListener('resize', apply);
    return () => window.removeEventListener('resize', apply);
  }, []);
}

/**
 * A stage that covers the viewport, laid out in design pixels and drawn at the UI scale `--s`.
 * On a bigger screen the stage gets more design pixels, not bigger ones. The page uses two: one
 * under the map (the background) and one over it (the UI).
 *
 * @param overlay - The stage sits over the map: it lets pointer events through, and children
 *                  that take input opt back in.
 * @param breath - Changes when fullscreen is entered or left; the content then breathes once
 *                 (scale .995 to 1). Even and odd values alternate two identical keyframes so
 *                 the animation restarts.
 */
export function Stage({ children, overlay = false, breath }: { children: ReactNode; overlay?: boolean; breath?: number }) {
  return (
    <div className={overlay ? `${styles.stage} ${styles.overlay}` : styles.stage}>
      <div className={styles.content} data-breath={breath ? (breath % 2 ? 'odd' : 'even') : undefined}>
        {children}
      </div>
    </div>
  );
}

/** Counts fullscreen changes, for the stage's breath. */
export function useFullscreenChanges(): number {
  const [changes, setChanges] = useState(0);
  useEffect(() => {
    const onChange = () => setChanges((count) => count + 1);
    document.addEventListener('fullscreenchange', onChange);
    return () => document.removeEventListener('fullscreenchange', onChange);
  }, []);
  return changes;
}
