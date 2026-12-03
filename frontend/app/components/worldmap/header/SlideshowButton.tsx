'use client';

import styles from './controls.module.css';

type SlideshowButtonProps = {
  /** The slideshow is on. */
  active: boolean;
  onToggle: () => void;
};

/** The slideshow toggle: while on, the map moves from country to country whenever the page is left alone. */
export function SlideshowButton({ active, onToggle }: SlideshowButtonProps) {
  const label = active ? 'Stop slideshow' : 'Play slideshow';
  return (
    <button
      type="button"
      className={styles.iconButton}
      data-active={active}
      aria-pressed={active}
      aria-label={label}
      title={label}
      onClick={onToggle}
    >
      {/* Lucide's play / pause icons (https://lucide.dev, ISC license). */}
      <svg
        aria-hidden="true"
        viewBox="0 0 24 24"
        width="16"
        height="16"
        fill="none"
        stroke="#9fc4ff"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
      >
        {active ? (
          <>
            <rect x="14" y="4" width="4" height="16" rx="1" />
            <rect x="6" y="4" width="4" height="16" rx="1" />
          </>
        ) : (
          <polygon points="6 3 20 12 6 21 6 3" />
        )}
      </svg>
    </button>
  );
}
