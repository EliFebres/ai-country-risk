import type { CSSProperties, ReactNode } from 'react';
import { CENTER_FROM_TOP, MAP_H, MAP_W } from '@/app/lib/worldmap/projection';
import styles from './MapFrame.module.css';

/** The numbers the picture's CSS needs to sit exactly where the live map draws the world. */
const FRAME_VARS = {
  '--map-box-aspect': MAP_W / MAP_H,
  '--map-center-from-top': CENTER_FROM_TOP,
} as CSSProperties;

type MapFrameProps = {
  /** The live map has drawn its first frame; the picture fades out and the live map shows. */
  liveReady: boolean;
  /** The live map layer. */
  children: ReactNode;
};

/**
 * The server-rendered frame the map sweeps in through, from the first paint. Until the live map has drawn,
 * a label-free picture of it (`public/map/placeholder.webp`) sweeps in, then fades out over the live map.
 */
export function MapFrame({ liveReady, children }: MapFrameProps) {
  return (
    <div className={styles.frame} style={FRAME_VARS}>
      {children}
      <img
        className={styles.placeholder}
        data-live={liveReady}
        src="/map/placeholder.webp"
        alt=""
        aria-hidden="true"
        fetchPriority="high"
        decoding="sync"
      />
    </div>
  );
}
