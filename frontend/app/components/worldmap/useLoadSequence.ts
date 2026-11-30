'use client';

import { useEffect, useState } from 'react';
import { useReducedMotion } from 'motion/react';
import { T } from '@/app/lib/worldmap/animation';
import { DEFAULT_FLAGS, readFlags, type Flags } from '@/app/lib/worldmap/flags';
import type { LoadState } from './LoadContext';

/**
 * Runs the page's load sequence: reads the URL flags, waits for the fonts (and for `gateOpen`),
 * starts the entrances, and switches the idle loops on when the sequence has landed (and off
 * while the tab is hidden).
 *
 * @param gateOpen - Anything else the sequence must wait for. The World Map passes "the map has
 *                   painted its first frame", so the map always leads. Pages without a map omit it.
 * @param doneAt - When the sequence has landed, in ms from its start. Defaults to the World Map's.
 * @returns The URL flags and the load state to hand to `LoadProvider`.
 */
export function useLoadSequence(gateOpen: boolean = true, doneAt: number = T.done): { flags: Flags; load: LoadState } {
  const prefersReduced = useReducedMotion() ?? false;
  const [flags, setFlags] = useState<Flags>(DEFAULT_FLAGS);
  const [fontsReady, setFontsReady] = useState(false);
  const [landed, setLanded] = useState(false);
  const [visible, setVisible] = useState(true);
  const started = fontsReady && gateOpen;

  useEffect(() => {
    let cancelled = false;
    setFlags(readFlags(window.location.search));
    document.fonts.ready.then(() => {
      if (!cancelled) setFontsReady(true);
    });
    const onVisibility = () => setVisible(document.visibilityState === 'visible');
    document.addEventListener('visibilitychange', onVisibility);
    return () => {
      cancelled = true;
      document.removeEventListener('visibilitychange', onVisibility);
    };
  }, []);

  useEffect(() => {
    if (!started) return;
    const timer = window.setTimeout(() => setLanded(true), doneAt);
    return () => window.clearTimeout(timer);
  }, [started, doneAt]);

  const reduced = prefersReduced || flags.nomotion;
  const idle = landed && visible && !flags.still && !reduced;
  return { flags, load: { started, landed, idle, reduced } };
}
