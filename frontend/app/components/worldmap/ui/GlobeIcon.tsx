import styles from './GlobeIcon.module.css';

/** The dashboard's globe mark, 22 px. Its meridian slowly narrows and widens while the page idles. */
export function GlobeIcon() {
  return (
    <svg className={styles.globe} aria-hidden="true" viewBox="0 0 24 24" width="22" height="22">
      <circle cx="12" cy="12" r="10" fill="rgba(159,196,255,.08)" stroke="#9fc4ff" strokeWidth="1.2" />
      <ellipse className={styles.meridian} cx="12" cy="12" rx="4.2" ry="10" fill="none" stroke="#9fc4ff" strokeWidth="1" strokeOpacity=".85" />
      <line x1="2" y1="12" x2="22" y2="12" stroke="#9fc4ff" strokeWidth="1" strokeOpacity=".85" />
      <path d="M3.6 7.2 Q12 9.6 20.4 7.2" fill="none" stroke="#9fc4ff" strokeWidth="1" strokeOpacity=".7" />
      <path d="M3.6 16.8 Q12 14.4 20.4 16.8" fill="none" stroke="#9fc4ff" strokeWidth="1" strokeOpacity=".7" />
      <line x1="12" y1="2" x2="12" y2="22" stroke="#9fc4ff" strokeWidth=".8" strokeOpacity=".5" />
      <circle cx="12" cy="12" r="1.4" fill="#ffffff" />
    </svg>
  );
}
