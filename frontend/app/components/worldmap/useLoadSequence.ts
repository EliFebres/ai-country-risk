'use client';

import { useEffect, useState } from 'react';
import { useReducedMotion } from 'motion/react';
import { T } from '@/app/lib/worldmap/animation';
import type { LoadState } from './LoadContext';

/** The clock moves on this often, so the terminator and the event timeline keep up with real time. */
const CLOCK_TICK_MS = 60_000;

/**
 * Runs the page's load sequence: waits for the fonts (and for `gateOpen`), starts the entrances,
 * and switches the idle loops on when the sequence has landed (and off while the tab is hidden).
 *
 * @param gateOpen - Anything else the sequence must wait for. The World Map passes "the map has
 *                   painted its first frame", so the map always leads. Pages without a map omit it.
 * @param doneAt - When the sequence has landed, in ms from its start. Defaults to the World Map's.
 * @returns The current time (null until the page has mounted, so server and browser render the
 *          same markup) and the load state to hand to `LoadProvider`.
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
