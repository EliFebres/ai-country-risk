import type { ReactNode } from 'react';
import styles from './MapFrame.module.css';

type MapFrameProps = {
  /** The live map has drawn its first frame; the picture fades out and the live map shows. */
  liveReady: boolean;
  /** The live map layer. */
  children: ReactNode;
};

/**
 * The frame the map sweeps in through. It is server rendered, so the sweep starts at the first
 * paint: until the live map (which needs its script and tiles) has drawn, a picture of the same
 * map without country names (`public/map/placeholder.webp`, made by
 * `scripts/design/make-map-placeholder.mjs`) is what sweeps in. The live map then takes over under
 * it and the picture fades out, which reads as the country names fading in.
 */
export function MapFrame({ liveReady, children }: MapFrameProps) {
  return (
    <div className={styles.frame}>
      {children}
      {/* eslint-disable-next-line @next/next/no-img-element */}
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
