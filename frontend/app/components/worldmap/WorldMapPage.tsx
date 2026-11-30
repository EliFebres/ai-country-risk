'use client';

import { MotionConfig } from 'motion/react';
import type { WorldSnapshot } from '@/app/lib/worldmap/types';
import { Background } from './Background';
import { LoadProvider } from './LoadContext';
import { Stage } from './Stage';
import { useLoadSequence } from './useLoadSequence';

/**
 * The World Map page: the scaled stage, its layers back to front, and the load sequence.
 *
 * @param initial - The snapshot the page opens on (the newest week).
 */
export function WorldMapPage({ initial }: { initial: WorldSnapshot }) {
  const { load } = useLoadSequence();
  void initial;

  return (
    <MotionConfig reducedMotion={load.reduced ? 'always' : 'never'}>
      <LoadProvider value={load}>
        <Stage idle={load.idle}>
          <Background />
        </Stage>
      </LoadProvider>
    </MotionConfig>
  );
}
