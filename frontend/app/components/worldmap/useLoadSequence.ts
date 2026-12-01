'use client';

import { useEffect, useState } from 'react';
import { useReducedMotion } from 'motion/react';
import { T } from '@/app/lib/worldmap/animation';
import type { LoadState } from './LoadContext';

/** The clock moves on this often, so the terminator and the event timeline keep up with real time. */
const CLOCK_TICK_MS = 60_000;

/**
 * Runs the load sequence and returns a minute clock plus the load state for `LoadProvider`.
 * The sequence waits for the fonts and `gateOpen` (the World Map passes "map painted", so the map
 * leads); `doneAt` is when it lands. The clock is null until mount so server and browser markup match.
 */
export function useLoadSequence(gateOpen: boolean = true, doneAt: number = T.done): { clock: Date | null; load: LoadState } {
  const prefersReduced = useReducedMotion() ?? false;
  const [clock, setClock] = useState<Date | null>(null);
  const [fontsReady, setFontsReady] = useState(false);
  const [landed, setLanded] = useState(false);
  const [visible, setVisible] = useState(true);
  const started = fontsReady && gateOpen;

  useEffect(() => {
    let cancelled = false;
    setClock(new Date());
    const tick = window.setInterval(() => setClock(new Date()), CLOCK_TICK_MS);
    document.fonts.ready.then(() => {
      if (!cancelled) setFontsReady(true);
    });
    const onVisibility = () => setVisible(document.visibilityState === 'visible');
    document.addEventListener('visibilitychange', onVisibility);
    return () => {
      cancelled = true;
      window.clearInterval(tick);
      document.removeEventListener('visibilitychange', onVisibility);
    };
  }, []);

  useEffect(() => {
    if (!started) return;
    const timer = window.setTimeout(() => setLanded(true), doneAt);
    return () => window.clearTimeout(timer);
  }, [started, doneAt]);

  const idle = landed && visible && !prefersReduced;
  return { clock, load: { started, landed, idle, reduced: prefersReduced } };
}
