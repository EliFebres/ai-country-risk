'use client';

import { useLoad } from './LoadContext';
import styles from './Background.module.css';

/** The page color, under the map. It fades up from the deep color when the load sequence starts. */
export function Background() {
  const { started } = useLoad();
  return <div className={styles.color} data-started={started} />;
}

/**
 * The two soft blue glows (which drift) and the 48 px grid. Drawn over the map, because the
 * MapLibre canvas is opaque: the ocean is the page color, and this layer lights it.
 */
export function Atmosphere() {
  const { started } = useLoad();
  return (
    <div className={styles.atmosphere} data-started={started}>
      <div className={`${styles.glow} ${styles.glowA}`}>
        <div className={styles.glowFill} />
      </div>
      <div className={`${styles.glow} ${styles.glowB}`}>
        <div className={styles.glowFill} />
      </div>
      <div className={styles.grid} />
    </div>
  );
}
