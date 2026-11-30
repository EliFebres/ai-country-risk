// app/lib/worldmap/projection.ts
//
// The map's framing (handoff reference/projection.json): Web Mercator, the whole world across
// MAP_W units, latitude clipped to LAT_MIN..LAT_MAX. MapLibre does the projecting; this file
// only turns the design's "cover" fit into a MapLibre center and zoom.

/** Southern edge of the map, in degrees. */
export const LAT_MIN = -56;
/** Northern edge of the map, in degrees. */
export const LAT_MAX = 72;
/** Width of the design's map box in its own units. */
export const MAP_W = 2000;
/** Height of the design's map box in its own units. */
export const MAP_H = 964;

/** Width in CSS pixels of the whole world at MapLibre zoom 0. */
const WORLD_PX_AT_ZOOM_0 = 512;

const rad = (deg: number): number => (deg * Math.PI) / 180;
const deg = (radians: number): number => (radians * 180) / Math.PI;

/** Mercator northing of a latitude in degrees. */
const mercator = (lat: number): number => Math.log(Math.tan(Math.PI / 4 + rad(lat) / 2));
/** Latitude in degrees of a Mercator northing. */
const inverseMercator = (y: number): number => deg(2 * Math.atan(Math.exp(y)) - Math.PI / 2);

/** The latitude halfway (on screen) between the map's southern and northern edges. */
export const CENTER_LAT = inverseMercator((mercator(LAT_MAX) + mercator(LAT_MIN)) / 2);

/**
 * The default framing: the design's "cover" fit (DESIGN_SPEC section 2). The map box always
 * fills the viewport height (LAT_MIN..LAT_MAX top to bottom) and is never narrower than it.
 *
 * @param width - Viewport width in CSS pixels.
 * @param height - Viewport height in CSS pixels.
 * @returns The MapLibre camera that shows it.
 */
export function coverFit(width: number, height: number): { center: [number, number]; zoom: number } {
  const worldPx = Math.max((height * MAP_W) / MAP_H, width);
  return { center: [0, CENTER_LAT], zoom: Math.log2(worldPx / WORLD_PX_AT_ZOOM_0) };
}
