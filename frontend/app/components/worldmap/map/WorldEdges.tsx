'use client';

import { useEffect, useRef } from 'react';
import type { Map as MapLibreMap } from 'maplibre-gl';
import { MERCATOR_LAT_LIMIT } from '@/app/lib/worldmap/projection';
import styles from './WorldEdges.module.css';

/**
 * Paints everything outside the world in the page color. The map shows the whole world, so on
 * screens wider than the world (ultrawide) there is space beside it, which MapLibre would fill
 * with its land color. This box sits exactly over the world, following the camera, and its
 * outward shadow covers the rest.
 */
export function WorldEdges({ map }: { map: MapLibreMap }) {
  const boxRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    /** Move the box onto the world's current screen rectangle. Written straight to the DOM. */
    const place = () => {
      const box = boxRef.current;
      if (!box) return;
      const northWest = map.project([-180, MERCATOR_LAT_LIMIT]);
      const southEast = map.project([180, -MERCATOR_LAT_LIMIT]);
      box.style.left = `${northWest.x}px`;
      box.style.top = `${northWest.y}px`;
      box.style.width = `${southEast.x - northWest.x}px`;
      box.style.height = `${southEast.y - northWest.y}px`;
    };
    place();
    map.on('move', place);
    map.on('resize', place);
    return () => {
      map.off('move', place);
      map.off('resize', place);
    };
  }, [map]);

  return <div ref={boxRef} className={styles.world} aria-hidden="true" />;
}
