'use client';

import { createContext, useContext } from 'react';

/** Whether "map only" mode is on: sidebars and bottom bar tucked off screen, set by the header button. */
const MapOnlyContext = createContext(false);

/** Provides the map-only state to the panels. */
export const MapOnlyProvider = MapOnlyContext.Provider;

/** True while the panels are tucked away and only the map shows. */
export function useMapOnly(): boolean {
  return useContext(MapOnlyContext);
}
