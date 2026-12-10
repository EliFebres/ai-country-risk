'use client';

import { useEffect, useRef } from 'react';
import 'maplibre-gl/dist/maplibre-gl.css';
import { COUNTRY_COORDS } from '@/app/lib/country-coords';
import type { CountrySummary } from '@/app/lib/worldmap/types';
import { useLoad } from '../LoadContext';
import { Markers } from './Markers';
import { Terminator } from './Terminator';
import { useMapViewport } from './useMapViewport';
import { WorldEdges } from './WorldEdges';
import styles from './MapLayer.module.css';

type MapLayerProps = {
  /** The moment the terminator is drawn for; null until the page has mounted. */
  clock: Date | null;
  /** Every rated country, by ISO2. */
  countries: Record<string, CountrySummary>;
  /** ISO2 of the selected country; null when none. */
  selected: string | null;
  /** ISO2 the visitor picked, which the camera moves to; null is the default framing. */
  focus: string | null;
  /** How long the camera takes to reach `focus`, in ms; the usual pan when omitted (the slideshow pans slower). */
  focusPanMs?: number;
  /** How far the camera zooms in on `focus`, in zoom levels past the whole world; the usual amount when omitted (the slideshow zooms closer). */
  focusZoomIn?: number;
  onSelect: (iso2: string) => void;
  /** The visitor clicked the empty map or pressed Escape. */
  onDeselect: () => void;
  /** The map has painted its first frame with tiles. The page's load sequence starts from it. */
  onReady: () => void;
};

/**
 * The MapLibre basemap with the terminator and markers over it, outside the scaled stage (a scaled
 * WebGL canvas would blur), so overlays multiply their sizes by `--s` instead.
 * Double-click or Escape resets the camera; Escape or a click on the empty map also deselects.
 */
export default function MapLayer({ clock, countries, selected, focus, focusPanMs, focusZoomIn, onSelect, onDeselect, onReady }: MapLayerProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const { started } = useLoad();
  const { map, ready, panTo, reset } = useMapViewport(containerRef);
  const revealed = started && ready;

  useEffect(() => {
    if (ready) onReady();
  }, [ready, onReady]);

  // The camera follows the picked country. Skipped on mount: the page opens on the default framing.
  const mounted = useRef(false);
  const focusPanRef = useRef(focusPanMs);
  focusPanRef.current = focusPanMs;
  const focusZoomRef = useRef(focusZoomIn);
  focusZoomRef.current = focusZoomIn;
  useEffect(() => {
    if (!mounted.current) {
      mounted.current = true;
      return;
    }
    if (focus && COUNTRY_COORDS[focus]) panTo(COUNTRY_COORDS[focus], focusPanRef.current, focusZoomRef.current);
    else reset();
  }, [focus, panTo, reset]);

  useEffect(() => {
    if (!map) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      reset();
      onDeselect();
    };
    map.on('click', onDeselect);
    map.on('dblclick', reset);
    window.addEventListener('keydown', onKey);
    return () => {
      map.off('click', onDeselect);
      map.off('dblclick', reset);
      window.removeEventListener('keydown', onKey);
    };
  }, [map, reset, onDeselect]);

  return (
    <div className={styles.layer}>
      <div ref={containerRef} className={styles.map} />
      {map && <WorldEdges map={map} />}
      {map && clock && <Terminator map={map} clock={clock} revealed={revealed} />}
      {map && (
        <Markers map={map} countries={countries} selected={selected} revealed={revealed} onSelect={onSelect} />
      )}
    </div>
  );
}
