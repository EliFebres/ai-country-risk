// app/lib/worldmap/map-style.ts
//
// The MapLibre style of the basemap: the same OpenFreeMap vector tiles the old dashboard used
// (its `dark` style), reduced to land, water, country borders and country names, in the
// dashboard's colors (DESIGN_SPEC section 4).

import type { StyleSpecification } from 'maplibre-gl';

/** Colors of the basemap. They mirror `--bg`, `--land`, `--land-border` and `--map-label`. */
const MAP_COLOR = {
  water: '#060b17',
  land: '#151d31',
  border: 'rgba(159,196,255,0.30)',
  label: '#8ea4cc',
} as const;

/** Opacity of the country names. */
const LABEL_OPACITY = 0.85;
/** Width of country borders, in design pixels. */
const BORDER_WIDTH = 1.1;
/** Country name sizes in design pixels: the largest countries, the middle ones, the rest. */
const LABEL_SIZES = { large: 13.5, medium: 11.5, small: 10 } as const;

/**
 * The basemap style.
 *
 * @param scale - The stage scale (`--s`). The map is not inside the scaled stage (a scaled WebGL
 *                canvas would blur), so line widths and text sizes are multiplied here instead.
 */
export function mapStyle(scale: number): StyleSpecification {
  return {
    version: 8,
    glyphs: 'https://tiles.openfreemap.org/fonts/{fontstack}/{range}.pbf',
    sources: {
      openmaptiles: {
        type: 'vector',
        url: 'https://tiles.openfreemap.org/planet',
        attribution: 'OpenFreeMap, OpenMapTiles, OpenStreetMap contributors',
      },
    },
    layers: [
      { id: 'land', type: 'background', paint: { 'background-color': MAP_COLOR.land } },
      {
        id: 'water',
        type: 'fill',
        source: 'openmaptiles',
        'source-layer': 'water',
        // The outline of the water polygons is the coastline.
        paint: { 'fill-color': MAP_COLOR.water, 'fill-outline-color': MAP_COLOR.border },
      },
      {
        id: 'country-borders',
        type: 'line',
        source: 'openmaptiles',
        'source-layer': 'boundary',
        filter: ['all', ['==', ['get', 'admin_level'], 2], ['!=', ['get', 'maritime'], 1]],
        layout: { 'line-join': 'round' },
        paint: { 'line-color': MAP_COLOR.border, 'line-width': BORDER_WIDTH * scale },
      },
      {
        id: 'country-names',
        type: 'symbol',
        source: 'openmaptiles',
        'source-layer': 'place',
        filter: ['==', ['get', 'class'], 'country'],
        layout: {
          'text-field': ['coalesce', ['get', 'name_en'], ['get', 'name:en'], ['get', 'name:latin'], ['get', 'name']],
          'text-font': ['Noto Sans Bold'],
          'text-transform': 'uppercase',
          'text-letter-spacing': 0.08,
          'text-max-width': 8,
          'text-size': [
            'step',
            ['get', 'rank'],
            LABEL_SIZES.large * scale,
            2,
            LABEL_SIZES.medium * scale,
            4,
            LABEL_SIZES.small * scale,
          ],
        },
        paint: { 'text-color': MAP_COLOR.label, 'text-opacity': LABEL_OPACITY },
      },
    ],
  };
}
