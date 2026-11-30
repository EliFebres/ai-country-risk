'use client';

import { createContext, useContext } from 'react';

/** Where the page is in its load sequence, and how it should move. */
export type LoadState = {
  /** The load sequence has started (fonts are ready). Entrances key off this. */
  started: boolean;
  /** The load sequence has landed and idle loops may run. Never true with `?still=1`. */
  idle: boolean;
  /** Reduced motion: no loops, no count-ups, short fades only. */
  reduced: boolean;
};

const LoadContext = createContext<LoadState>({ started: false, idle: false, reduced: false });

/** Provides the load state to every component of the page. */
export const LoadProvider = LoadContext.Provider;

/** The page's load state: whether entrances may play, loops may run, and motion is reduced. */
export function useLoad(): LoadState {
  return useContext(LoadContext);
}
