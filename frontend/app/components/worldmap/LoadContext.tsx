'use client';

import { createContext, useContext } from 'react';
import { D } from '@/app/lib/worldmap/animation';

/** Length of every animation under reduced motion. */
const REDUCED_MS = D.reduced;

/** Where the page is in its load sequence, and how it should move. */
export type LoadState = {
  /** The load sequence has started (fonts are ready). Entrances key off this. */
  started: boolean;
  /** The load sequence has finished (about 2.4 s after it started). Later animations are updates. */
  landed: boolean;
  /** The load sequence has landed and idle loops may run (not while the tab is hidden). */
  idle: boolean;
  /** Reduced motion: no loops, no count-ups, short fades only. */
  reduced: boolean;
};

const LoadContext = createContext<LoadState>({ started: false, landed: false, idle: false, reduced: false });

/** Provides the load state to every component of the page. */
export const LoadProvider = LoadContext.Provider;

/** The page's load state: whether entrances may play, loops may run, and motion is reduced. */
export function useLoad(): LoadState {
  return useContext(LoadContext);
}

/** Returns `ms` while the page is loading and 0 once it has landed.
 *  After landing, animations are updates and start at once. */
export function useLoadDelay(ms: number): number {
  return useContext(LoadContext).landed ? 0 : ms;
}

/** Returns `ms`, or the short reduced-motion fade when motion is reduced. */
export function useDuration(ms: number): number {
  return useContext(LoadContext).reduced ? REDUCED_MS : ms;
}
