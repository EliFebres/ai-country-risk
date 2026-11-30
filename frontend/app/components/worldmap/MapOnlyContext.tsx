'use client';

import { createContext, useContext } from 'react';

/**
 * Whether the page is in "map only" mode: the sidebars and the bottom bar tucked away off screen
 * so only the header and the world map show. Set by the header's map-only button.
 */
const MapOnlyContext = createContext(false);

/** Provides the map-only state to the panels. */
export const MapOnlyProvider = MapOnlyContext.Provider;

/** True while the panels are tucked away and only the map shows. */
export function useMapOnly(): boolean {
  return useContext(MapOnlyContext);
}
