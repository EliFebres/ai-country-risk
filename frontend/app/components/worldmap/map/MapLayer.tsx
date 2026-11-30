'use client';

import { useRef } from 'react';
import 'maplibre-gl/dist/maplibre-gl.css';
import { useLoad } from '../LoadContext';
import { Terminator } from './Terminator';
import { useMapViewport } from './useMapViewport';
import styles from './MapLayer.module.css';

/**
 * The map layer: the MapLibre basemap with the terminator and the markers over it.
 * It fills the viewport and sits outside the scaled stage (a scaled WebGL canvas would blur);
 * everything drawn over the map multiplies its sizes by `--s` instead.
 *
 * @param clock - The moment the terminator is drawn for.
 */
export default function MapLayer({ clock }: { clock: Date }) {
  const containerRef = useRef<HTMLDivElement>(null);
  const { started } = useLoad();
  const { map, ready } = useMapViewport(containerRef);
  const revealed = started && ready;

  return (
    <div className={styles.layer} data-revealed={revealed}>
      <div ref={containerRef} className={styles.map} />
      {map && <Terminator map={map} clock={clock} revealed={revealed} />}
    </div>
  );
}
