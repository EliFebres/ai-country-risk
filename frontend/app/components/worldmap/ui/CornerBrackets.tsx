import styles from './CornerBrackets.module.css';

const CORNERS = ['topLeft', 'topRight', 'bottomLeft', 'bottomRight'] as const;

/** The four L-shaped brackets on a glass panel's corners, drawn in when the panel lands. */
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
