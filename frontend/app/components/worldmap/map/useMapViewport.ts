'use client';

import { useCallback, useEffect, useRef, useState, type RefObject } from 'react';
import maplibregl, { type Map as MapLibreMap } from 'maplibre-gl';
import { D } from '@/app/lib/worldmap/animation';
import { mapStyle } from '@/app/lib/worldmap/map-style';
import { constrainCenter, defaultView } from '@/app/lib/worldmap/projection';
import { stageScale } from '../Stage';

/** How far past the default view the map may zoom, in zoom levels (2 levels is 4x). */
const MAX_ZOOM_IN = 2;
/** Zoom levels added when a country is selected (1 level is 2x). */
const FOCUS_ZOOM_IN = 1;
/** Pans at least this long (ms) ease in as well as out. */
const GLIDE_FROM_MS = 2000;
/** Ease in and out (a quintic): no speed at either end, so a long pan neither jolts off nor stops dead. */
const glide = (t: number): number => (t < 0.5 ? 16 * t ** 5 : 1 - (-2 * t + 2) ** 5 / 2);
/** If the tiles have not painted by then, reveal the map anyway. */
const READY_TIMEOUT_MS = 4000;

/** Offset from the viewport center (design px) that puts a selected marker in the middle of the free region. */
const FOCUS_OFFSET: [number, number] = [10, -65];

/** The map and the camera moves the page needs. */
type MapViewport = {
  /** The MapLibre map, once created. */
  map: MapLibreMap | null;
  /** The first frame with tiles has painted, so the map can be revealed. */
  ready: boolean;
  /** Pan and zoom so a `[lon, lat]` point sits in the free region between the panels. `duration` (ms) defaults
   *  to the usual pan, and `zoomIn` (zoom levels past the whole world) to a selected country's. */
  panTo: (lngLat: [number, number], duration?: number, zoomIn?: number) => void;
  /** Return to the default view (the whole world). */
  reset: () => void;
};

/** The default view for the current window. */
const currentView = () => defaultView(window.innerWidth, window.innerHeight);

/** Creates the MapLibre map in `containerRef` showing the whole world, refitted on resize.
 *  It zooms in up to 4x and can never be zoomed out past, or panned away from, the whole world. */
export function useMapViewport(containerRef: RefObject<HTMLDivElement | null>): MapViewport {
  const mapRef = useRef<MapLibreMap | null>(null);
  const [map, setMap] = useState<MapLibreMap | null>(null);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    const container = containerRef.current;
    if (!container || mapRef.current) return;

    let view = currentView();
    const created = new maplibregl.Map({
      container,
      style: mapStyle(stageScale()),
      center: view.center,
      zoom: view.zoom,
      minZoom: view.zoom,
      maxZoom: view.zoom + MAX_ZOOM_IN,
      // Without copies MapLibre zooms until the world fills the width, hiding half of it on an ultrawide;
      // WorldEdges paints the copies over.
      renderWorldCopies: true,
      // maxBounds cannot leave space beside the world, so every camera change is constrained here instead.
      transformCameraUpdate: ({ center, zoom }) => {
        const [lng, lat] = constrainCenter(
          [center.lng, center.lat],
          zoom,
          container.clientWidth,
          container.clientHeight,
          view.band,
        );
        return { center: new maplibregl.LngLat(lng, lat) };
      },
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

    // 'load', not 'idle': idle also waits ~0.6 s for label placement, hiding the map for no visible gain.
    const markReady = () => setReady(true);
    created.once('load', markReady);
    const readyTimer = window.setTimeout(markReady, READY_TIMEOUT_MS);

    /** Refit to the new viewport: the whole world again, and the sizes that follow `--s`. */
    const onResize = () => {
      view = currentView();
      created.resize();
      created.setMinZoom(view.zoom);
      created.setMaxZoom(view.zoom + MAX_ZOOM_IN);
      created.jumpTo({ center: view.center, zoom: view.zoom });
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

  const panTo = useCallback((lngLat: [number, number], duration: number = D.pan, zoomIn: number = FOCUS_ZOOM_IN) => {
    const current = mapRef.current;
    if (!current) return;
    const scale = stageScale();
    current.easeTo({
      // A long pan sets off and lands gently; a short one keeps MapLibre's own quick start, which answers a click at once.
      ...(duration >= GLIDE_FROM_MS && { easing: glide }),
      center: lngLat,
      zoom: Math.max(current.getZoom(), current.getMinZoom() + Math.min(zoomIn, MAX_ZOOM_IN)),
      offset: [FOCUS_OFFSET[0] * scale, FOCUS_OFFSET[1] * scale],
      duration,
      essential: true,
    });
  }, []);

  const reset = useCallback(() => {
    const current = mapRef.current;
    if (!current) return;
    const view = currentView();
    current.easeTo({ center: view.center, zoom: view.zoom, duration: D.pan, essential: true });
  }, []);

  return { map, ready, panTo, reset };
}
