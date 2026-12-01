import styles from './Background.module.css';

/** The page color, under the map. It is there from the first paint. */
export function Background() {
  return <div className={styles.color} />;
}

/** The two soft blue glows (which drift while idle) and the 48 px grid, there from the first paint.
 *  Drawn over the map because the MapLibre canvas is opaque: this layer lights its ocean. */
export function Atmosphere() {
  return (
    <div className={styles.atmosphere}>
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
