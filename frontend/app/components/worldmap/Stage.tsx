'use client';

import { useEffect, useLayoutEffect, useState, type ReactNode } from 'react';
import { scaleForPath, uiScale } from '@/app/lib/worldmap/scale';
import styles from './Stage.module.css';

/** The current UI scale: how many CSS pixels one design pixel takes (see lib/worldmap/scale.ts). */
export function stageScale(): number {
  return uiScale(window.innerWidth, window.innerHeight);
}

/** Keeps `--s` on `<html>` equal to the current path's UI scale, across resizes.
 *  A layout effect, so arriving from a page with another scale never paints a frame at the old size. */
export function useStageScale(): void {
  useLayoutEffect(() => {
    const apply = () =>
      document.documentElement.style.setProperty(
        '--s',
        String(scaleForPath(window.location.pathname, window.innerWidth, window.innerHeight)),
      );
    apply();
    window.addEventListener('resize', apply);
    return () => window.removeEventListener('resize', apply);
  }, []);
}

/** A viewport-covering layer laid out in design pixels and drawn at the UI scale `--s`.
 *  `overlay` lets pointer events through to the map; a new `breath` value replays the content's breath
 *  (odd/even alternate two identical keyframes so the animation restarts). */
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
