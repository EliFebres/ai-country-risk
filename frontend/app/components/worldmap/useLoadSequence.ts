'use client';

import { useEffect, useState } from 'react';
import { useReducedMotion } from 'motion/react';
import { T } from '@/app/lib/worldmap/animation';
import { DEFAULT_FLAGS, readFlags, type Flags } from '@/app/lib/worldmap/flags';
import type { LoadState } from './LoadContext';

/**
 * Runs the page's load sequence: reads the URL flags, waits for the fonts, starts the entrances,
 * and switches the idle loops on when the sequence has landed (and off while the tab is hidden).
 *
 * @returns The URL flags and the load state to hand to `LoadProvider`.
 */
export function useLoadSequence(): { flags: Flags; load: LoadState } {
  const prefersReduced = useReducedMotion() ?? false;
  const [flags, setFlags] = useState<Flags>(DEFAULT_FLAGS);
  const [started, setStarted] = useState(false);
  const [landed, setLanded] = useState(false);
  const [visible, setVisible] = useState(true);

  useEffect(() => {
    let cancelled = false;
    let landTimer: number | undefined;
    setFlags(readFlags(window.location.search));
    document.fonts.ready.then(() => {
      if (cancelled) return;
      setStarted(true);
      landTimer = window.setTimeout(() => setLanded(true), T.done);
    });
    const onVisibility = () => setVisible(document.visibilityState === 'visible');
    document.addEventListener('visibilitychange', onVisibility);
    return () => {
      cancelled = true;
      window.clearTimeout(landTimer);
      document.removeEventListener('visibilitychange', onVisibility);
    };
  }, []);

  const reduced = prefersReduced || flags.nomotion;
  const idle = landed && visible && !flags.still && !reduced;
  return { flags, load: { started, landed, idle, reduced } };
}
