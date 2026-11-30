// app/lib/worldmap/projection.ts
//
// The map's framing: Web Mercator, the design's map box spanning longitude -180..180 and
// latitude LAT_MIN..LAT_MAX (handoff reference/projection.json). MapLibre does the projecting;
// this file turns "show the whole world" into a MapLibre camera and pan limits.

/** Southern edge of the design's map box, in degrees. */
export const LAT_MIN = -56;
/** Northern edge of the design's map box, in degrees. */
export const LAT_MAX = 72;
/** Width of the design's map box in its own units. */
export const MAP_W = 2000;
/** Height of the design's map box in its own units. */
export const MAP_H = 964;

/** Width in CSS pixels of the whole world at MapLibre zoom 0. */
const WORLD_PX_AT_ZOOM_0 = 512;

const rad = (deg: number): number => (deg * Math.PI) / 180;
const deg = (radians: number): number => (radians * 180) / Math.PI;

/** Mercator northing of a latitude in degrees (the whole Web Mercator world spans -pi..pi). */
const mercator = (lat: number): number => Math.log(Math.tan(Math.PI / 4 + rad(lat) / 2));
/** Latitude in degrees of a Mercator northing. */
const inverseMercator = (y: number): number => deg(2 * Math.atan(Math.exp(y)) - Math.PI / 2);

/** The northern and southern limit of the Web Mercator world (about 85.05 degrees). */
export const MERCATOR_LAT_LIMIT = inverseMercator(Math.PI);

/** The latitude halfway (on screen) between the map box's southern and northern edges. */
export const CENTER_LAT = inverseMercator((mercator(LAT_MAX) + mercator(LAT_MIN)) / 2);

/**
 * Where `CENTER_LAT` sits in the square Web Mercator world, as a fraction of its height from the
 * top. Used to place the picture of the map exactly where the live map draws it.
 */
export const CENTER_FROM_TOP = (Math.PI - mercator(CENTER_LAT)) / (2 * Math.PI);

/** The latitudes the visitor may see: the design's map box, or more when the screen is taller. */
export type LatBand = { north: number; south: number };

/** A MapLibre camera, and the band of latitudes the visitor may pan within. */
export type MapView = {
  center: [number, number];
  zoom: number;
  band: LatBand;
};

/** Pixel x of a longitude, and pixel y of a latitude, in a world `worldPx` wide (and tall). */
const worldX = (lng: number, worldPx: number): number => ((lng + 180) / 360) * worldPx;
const worldY = (lat: number, worldPx: number): number => ((Math.PI - mercator(lat)) / (2 * Math.PI)) * worldPx;

/**
 * The default view: the whole world in view. The design's map box (every longitude, latitude
 * LAT_MIN..LAT_MAX) is fitted inside the viewport and centered. When the screen is wider than
 * the box (ultrawide), the sides beyond the world are left empty; when it is taller, more of the
 * Arctic and the Southern Ocean shows.
 *
 * @param width - Viewport width in CSS pixels.
 * @param height - Viewport height in CSS pixels.
 */
export function defaultView(width: number, height: number): MapView {
  const worldPx = Math.min(width, (height * MAP_W) / MAP_H);
  const centerY = mercator(CENTER_LAT);
  const halfHeight = (height / worldPx) * Math.PI;
  const visibleNorth = inverseMercator(Math.min(Math.PI, centerY + halfHeight));
  const visibleSouth = inverseMercator(Math.max(-Math.PI, centerY - halfHeight));
  return {
    center: [0, CENTER_LAT],
    zoom: Math.log2(worldPx / WORLD_PX_AT_ZOOM_0),
    band: { north: Math.max(LAT_MAX, visibleNorth), south: Math.min(LAT_MIN, visibleSouth) },
  };
}

/**
 * Keeps the world on screen: the camera center the map may have, given the one it is about to
 * take. Along each axis, when the world (or the latitude band) is smaller than the screen it stays
 * centered; when it is larger, the camera may move only as far as keeps it covering the screen.
 *
 * @param center - The proposed camera center, `[lon, lat]`.
 * @param zoom - The proposed zoom.
 * @param width - Viewport width in CSS pixels.
 * @param height - Viewport height in CSS pixels.
 * @param band - The latitudes the visitor may see.
 * @returns The allowed center, `[lon, lat]`.
 */
export function constrainCenter(
  [lng, lat]: [number, number],
  zoom: number,
  width: number,
  height: number,
  band: LatBand,
): [number, number] {
  const worldPx = WORLD_PX_AT_ZOOM_0 * 2 ** zoom;
  /** The allowed position along one axis of something `size` long seen through a `view` long window. */
  const keep = (position: number, start: number, end: number, view: number): number =>
    end - start <= view ? (start + end) / 2 : Math.min(end - view / 2, Math.max(start + view / 2, position));

  const x = keep(worldX(lng, worldPx), 0, worldPx, width);
  const y = keep(worldY(lat, worldPx), worldY(band.north, worldPx), worldY(band.south, worldPx), height);
  return [(x / worldPx) * 360 - 180, inverseMercator(Math.PI - (y / worldPx) * 2 * Math.PI)];
}
