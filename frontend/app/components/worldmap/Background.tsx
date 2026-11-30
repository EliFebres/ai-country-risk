'use client';

import { useLoad } from './LoadContext';
import styles from './Background.module.css';

/**
 * The page background: the base color, two soft blue glows that drift, and the 48 px grid.
 * Everything fades up when the load sequence starts.
 */
export function Background() {
  const { started } = useLoad();
  return (
    <div className={styles.root} data-started={started}>
      <div className={styles.color} />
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
