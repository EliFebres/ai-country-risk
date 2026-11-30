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
  /** Return to the default view (the whole world). */
  reset: () => void;
};

/** The default view for the current window. */
const currentView = () => defaultView(window.innerWidth, window.innerHeight);

/**
 * Creates the MapLibre map in `containerRef` showing the whole world, and keeps it fitted on
 * resize. Drag pans and the wheel zooms about the cursor (up to 4x); the map can not be zoomed out
 * past the whole world or panned away from it.
 */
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
      // With world copies off, MapLibre zooms in until the world covers the full screen width,
      // which on an ultrawide hides half the world. With them on it does not; the copies beside
      // the world are painted over by WorldEdges, and the camera is kept on the world below.
      renderWorldCopies: true,
      // MapLibre's maxBounds can not leave space beside the world, so the rule is applied here,
      // to every camera change (drags, zooms, animations) before it is drawn.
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

    // Reveal on 'load' (tiles downloaded and drawn), not 'idle': idle also waits for label
    // placement to settle, about 0.6 s later, and the map would sit hidden for no visible gain.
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
    const view = currentView();
    current.easeTo({ center: view.center, zoom: view.zoom, duration: D.pan, essential: true });
  }, []);

  return { map, ready, panTo, reset };
}
