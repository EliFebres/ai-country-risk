'use client';

import { useEffect, useMemo, useRef } from 'react';
import type { Map as MapLibreMap } from 'maplibre-gl';
import { terminatorLine } from '@/app/lib/worldmap/terminator';
import styles from './Terminator.module.css';

/**
 * The day/night line, computed for `clock` and drawn as an SVG overlay that follows the map's
 * camera. It draws west to east on load, then breathes, and a bright dash travels it every 12 s.
 *
 * @param map - The map to follow.
 * @param clock - The moment to draw the line for (frozen in the design phase).
 * @param revealed - The map has been revealed, so the line may draw in.
 */
export function Terminator({ map, clock, revealed }: { map: MapLibreMap; clock: Date; revealed: boolean }) {
  const lineRef = useRef<SVGPathElement>(null);
  const dashRef = useRef<SVGPathElement>(null);
  const points = useMemo(() => terminatorLine(clock), [clock]);

  useEffect(() => {
    /** Re-project the line into screen pixels; written straight to the DOM, once per camera frame. */
    const draw = () => {
      const d = `M${points
        .map((point) => {
          const { x, y } = map.project(point);
          return `${x.toFixed(1)} ${y.toFixed(1)}`;
        })
        .join('L')}`;
      lineRef.current?.setAttribute('d', d);
      dashRef.current?.setAttribute('d', d);
    };
    draw();
    map.on('move', draw);
    map.on('resize', draw);
    return () => {
      map.off('move', draw);
      map.off('resize', draw);
    };
  }, [map, points]);

  return (
    <svg className={styles.root} data-revealed={revealed} aria-hidden="true">
      <path ref={lineRef} className={styles.line} pathLength={1} />
      <path ref={dashRef} className={styles.dash} pathLength={1} />
    </svg>
  );
}
