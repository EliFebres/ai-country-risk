'use client';

import { useState, type CSSProperties } from 'react';
import dynamic from 'next/dynamic';
import { MotionConfig } from 'motion/react';
import { timelineVars } from '@/app/lib/worldmap/animation';
import type { WorldSnapshot } from '@/app/lib/worldmap/types';
import { Atmosphere, Background } from './Background';
import { LoadProvider } from './LoadContext';
import { Stage, useStageScale } from './Stage';
import { useLoadSequence } from './useLoadSequence';
import styles from './WorldMapPage.module.css';

/** MapLibre needs the browser (WebGL, window), so the map layer never renders on the server. */
const MapLayer = dynamic(() => import('./map/MapLayer'), { ssr: false });

/** The load timeline as CSS custom properties, for the CSS-driven animations. */
const TIMELINE_STYLE = timelineVars() as CSSProperties;

/**
 * The World Map page: its layers back to front (background, map, glows and grid, UI) and the
 * load sequence.
 *
 * @param initial - The snapshot the page opens on (the newest week).
 */
export function WorldMapPage({ initial }: { initial: WorldSnapshot }) {
  const { flags, load } = useLoadSequence();
  useStageScale();
  const snapshot = initial;
  const [selected, setSelected] = useState(initial.selected);

  return (
    <MotionConfig reducedMotion={load.reduced ? 'always' : 'never'}>
      <LoadProvider value={load}>
        <div className={styles.page} style={TIMELINE_STYLE} data-idle={load.idle ? 'run' : 'off'}>
          <Stage>
            <Background />
          </Stage>
          <MapLayer
            clock={flags.clock}
            countries={snapshot.countries}
            selected={selected}
            onSelect={setSelected}
          />
          <Stage overlay>
            <Atmosphere />
          </Stage>
        </div>
      </LoadProvider>
    </MotionConfig>
  );
}
