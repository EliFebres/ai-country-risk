// app/lib/worldmap/terminator.ts
//
// The day/night line (DESIGN_SPEC section 4): where the sun is on the horizon at a given moment.

const rad = (deg: number): number => (deg * Math.PI) / 180;
const deg = (radians: number): number => (radians * 180) / Math.PI;

const MS_PER_DAY = 86_400_000;
/** Longitude step of the polyline, in degrees. */
const LON_STEP = 1;

/**
 * The point on Earth directly under the sun.
 *
 * @param date - The moment, read in UTC.
 * @returns Latitude (the solar declination) and longitude in degrees, longitude in -180..180.
 */
export function subsolarPoint(date: Date): { lat: number; lon: number } {
  const startOfYear = Date.UTC(date.getUTCFullYear(), 0, 1);
  const dayOfYear = Math.floor((date.getTime() - startOfYear) / MS_PER_DAY) + 1;
  const hours = date.getUTCHours() + date.getUTCMinutes() / 60 + date.getUTCSeconds() / 3600;
  const g = ((2 * Math.PI) / 365.25) * (dayOfYear - 1 + hours / 24);

  const declination = deg(
    0.006918 -
      0.399912 * Math.cos(g) +
      0.070257 * Math.sin(g) -
      0.006758 * Math.cos(2 * g) +
      0.000907 * Math.sin(2 * g) -
      0.002697 * Math.cos(3 * g) +
      0.00148 * Math.sin(3 * g),
  );
  /** Equation of time, in minutes. */
  const eot =
    229.18 *
    (0.000075 +
      0.001868 * Math.cos(g) -
      0.032077 * Math.sin(g) -
      0.014615 * Math.cos(2 * g) -
      0.040849 * Math.sin(2 * g));
  const lon = -15 * (hours + eot / 60 - 12);
  return { lat: declination, lon: ((((lon + 180) % 360) + 360) % 360) - 180 };
}

/** Latitude of the terminator at a longitude, for a given subsolar point (all in degrees). */
export function terminatorLat(lon: number, sun: { lat: number; lon: number }): number {
  return deg(Math.atan(-Math.cos(rad(lon - sun.lon)) / Math.tan(rad(sun.lat))));
}

/** Highest latitude a Web Mercator map can place a point at. */
const MAX_MERCATOR_LAT = 85;

/**
 * The terminator as `[lon, lat]` points, west to east across the whole world.
 * Near the poles the latitude clamps to what a Mercator map can show.
 */
export function terminatorLine(date: Date): [number, number][] {
  const sun = subsolarPoint(date);
  const points: [number, number][] = [];
  for (let lon = -180; lon <= 180; lon += LON_STEP) {
    const lat = terminatorLat(lon, sun);
    points.push([lon, Math.max(-MAX_MERCATOR_LAT, Math.min(MAX_MERCATOR_LAT, lat))]);
  }
  return points;
}
