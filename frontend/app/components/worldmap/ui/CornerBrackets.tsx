import styles from './CornerBrackets.module.css';

const CORNERS = ['topLeft', 'topRight', 'bottomLeft', 'bottomRight'] as const;

/**
 * The four L-shaped brackets on a glass panel's corners. Each is two 10 px arms lying on the
 * panel's border; the arms draw from the corner when the panel lands and dim in turn while idle.
 */
export function CornerBrackets() {
  return (
    <>
      {CORNERS.map((corner) => (
        <div key={corner} className={`${styles.bracket} ${styles[corner]}`} aria-hidden="true">
          <div className={styles.armX} />
          <div className={styles.armY} />
        </div>
      ))}
    </>
  );
}
