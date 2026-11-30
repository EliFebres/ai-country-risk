'use client';

import { useRef } from 'react';
import 'maplibre-gl/dist/maplibre-gl.css';
import type { CountrySummary } from '@/app/lib/worldmap/types';
import { useLoad } from '../LoadContext';
import { Markers } from './Markers';
import { Terminator } from './Terminator';
import { useMapViewport } from './useMapViewport';
import styles from './MapLayer.module.css';

type MapLayerProps = {
  /** The moment the terminator is drawn for. */
  clock: Date;
  /** Every rated country, by ISO2. */
  countries: Record<string, CountrySummary>;
  /** ISO2 of the selected country. */
  selected: string;
  onSelect: (iso2: string) => void;
};

/**
 * The map layer: the MapLibre basemap with the terminator and the markers over it.
 * It fills the viewport and sits outside the scaled stage (a scaled WebGL canvas would blur);
 * everything drawn over the map multiplies its sizes by `--s` instead.
 *
 */
export default function MapLayer({ clock, countries, selected, onSelect }: MapLayerProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const { started } = useLoad();
  const { map, ready } = useMapViewport(containerRef);
  const revealed = started && ready;

  return (
    <div className={styles.layer} data-revealed={revealed}>
      <div ref={containerRef} className={styles.map} />
      {map && <Terminator map={map} clock={clock} revealed={revealed} />}
      {map && (
        <Markers map={map} countries={countries} selected={selected} revealed={revealed} onSelect={onSelect} />
      )}
    </div>
  );
}
