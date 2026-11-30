'use client';

import styles from './controls.module.css';

/** Enter fullscreen, or leave it when already there. */
function toggleFullscreen(): void {
  if (document.fullscreenElement) void document.exitFullscreen();
  else void document.documentElement.requestFullscreen();
}

/** The fullscreen toggle: a 28 px control with four corner brackets. */
export function FullscreenButton() {
  return (
    <button type="button" className={styles.iconButton} aria-label="Full screen" onClick={toggleFullscreen}>
      <svg aria-hidden="true" viewBox="0 0 20 20" width="16" height="16">
        <path
          d="M3 8V3h5M12 3h5v5M17 12v5h-5M8 17H3v-5"
          fill="none"
          stroke="#9fc4ff"
          strokeWidth="1.6"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
    </button>
  );
}
