'use client';

import { useCallback, useEffect, useRef, useState, type RefObject } from 'react';
import maplibregl, { type Map as MapLibreMap } from 'maplibre-gl';
import { D } from '@/app/lib/worldmap/animation';
import { mapStyle } from '@/app/lib/worldmap/map-style';
import { coverFit, LAT_MAX, LAT_MIN } from '@/app/lib/worldmap/projection';
import { stageScale } from '../Stage';

/** How far past the default framing the map may zoom, in zoom levels (2 levels is 4x). */
const MAX_ZOOM_IN = 2;
/** Zoom levels added when a country is selected (1 level is 2x). */
const FOCUS_ZOOM_IN = 1;
/** Slack around the latitude range, in degrees, so rounding never forces a zoom-in at the default framing. */
const BOUNDS_SLACK = 0.5;
/**
 * The map never pans past the design's latitude range or wraps around the world.
 * The longitudes stop just short of 180: MapLibre wraps exactly 180 to -180, which makes the
 * range empty and its constraint math fail.
 */
const MAX_BOUNDS: [[number, number], [number, number]] = [
  [-179.99, LAT_MIN - BOUNDS_SLACK],
  [179.99, LAT_MAX + BOUNDS_SLACK],
];
/** If the tiles have not painted by then, reveal the map anyway. */
const READY_TIMEOUT_MS = 4000;

/**
 * Where a selected marker should sit, as an offset from the viewport center in design pixels:
 * the middle of the free region between the sidebars, under the header, above the bottom bar.
 */
const FOCUS_OFFSET: [number, number] = [10, -65];

/** The map and the camera moves the page needs. */
export type MapViewport = {
  /** The MapLibre map, once created. */
  map: MapLibreMap | null;
  /** The first frame with tiles has painted, so the map can be revealed. */
  ready: boolean;
  /** Pan and zoom so a `[lon, lat]` point sits in the free region between the panels. */
  panTo: (lngLat: [number, number]) => void;
  /** Return to the default framing (the reference picture). */
  reset: () => void;
};

/**
 * Creates the MapLibre map in `containerRef` at the design's default framing and keeps it
 * fitted on resize. Drag pans, the wheel zooms about the cursor (default to 4x), and the map
 * never shows anything outside the design's latitude range.
 */
export function useMapViewport(containerRef: RefObject<HTMLDivElement | null>): MapViewport {
  const mapRef = useRef<MapLibreMap | null>(null);
  const [map, setMap] = useState<MapLibreMap | null>(null);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    const container = containerRef.current;
    if (!container || mapRef.current) return;

    const fit = coverFit(window.innerWidth, window.innerHeight);
    const created = new maplibregl.Map({
      container,
      style: mapStyle(stageScale()),
      center: fit.center,
      zoom: fit.zoom,
      minZoom: fit.zoom,
      maxZoom: fit.zoom + MAX_ZOOM_IN,
      maxBounds: MAX_BOUNDS,
      renderWorldCopies: false,
      dragRotate: false,
      pitchWithRotate: false,
      touchPitch: false,
      doubleClickZoom: false,
      keyboard: false,
      attributionControl: false,
      fadeDuration: 0,
    });
    created.touchZoomRotate.disableRotation();
    mapRef.current = created;
    setMap(created);

    // Reveal on 'load' (tiles downloaded and drawn), not 'idle': idle also waits for label
    // placement to settle, about 0.6 s later, and the map would sit hidden for no visible gain.
    const markReady = () => setReady(true);
    created.once('load', markReady);
    const readyTimer = window.setTimeout(markReady, READY_TIMEOUT_MS);

    /** Refit to the new viewport: the default framing and the sizes that follow `--s`. */
    const onResize = () => {
      const next = coverFit(window.innerWidth, window.innerHeight);
      created.resize();
      created.setMinZoom(next.zoom);
      created.setMaxZoom(next.zoom + MAX_ZOOM_IN);
      created.jumpTo(next);
      created.setStyle(mapStyle(stageScale()));
    };
    window.addEventListener('resize', onResize);

    return () => {
      window.clearTimeout(readyTimer);
      window.removeEventListener('resize', onResize);
      created.remove();
      mapRef.current = null;
    };
  }, [containerRef]);

  const panTo = useCallback((lngLat: [number, number]) => {
    const current = mapRef.current;
    if (!current) return;
    const scale = stageScale();
    current.easeTo({
      center: lngLat,
      zoom: Math.max(current.getZoom(), current.getMinZoom() + FOCUS_ZOOM_IN),
      offset: [FOCUS_OFFSET[0] * scale, FOCUS_OFFSET[1] * scale],
      duration: D.pan,
      essential: true,
    });
  }, []);

  const reset = useCallback(() => {
    const current = mapRef.current;
    if (!current) return;
    current.easeTo({
      ...coverFit(window.innerWidth, window.innerHeight),
      duration: D.pan,
      essential: true,
    });
  }, []);

  return { map, ready, panTo, reset };
}
