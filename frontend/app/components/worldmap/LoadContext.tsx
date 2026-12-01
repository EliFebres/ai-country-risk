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

/**
 * A delay from the load timeline that only applies while the page is loading: once the
 * sequence has landed, animations are updates and start at once.
 *
 * @param ms - The delay during the load sequence, in ms.
 */
export function useLoadDelay(ms: number): number {
  return useContext(LoadContext).landed ? 0 : ms;
}

/**
 * A duration that collapses to the short reduced-motion fade when motion is reduced.
 *
 * @param ms - The normal duration, in ms.
 */
export function useDuration(ms: number): number {
  return useContext(LoadContext).reduced ? REDUCED_MS : ms;
}
