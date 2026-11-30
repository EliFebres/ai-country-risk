'use client';

import styles from './controls.module.css';

type MapOnlyButtonProps = {
  /** The panels are tucked away and only the map shows. */
  active: boolean;
  onToggle: () => void;
};

/**
 * The "map only" toggle: tucks the sidebars and the bottom bar away so only the world map shows,
 * and brings them back. Its icon is the standard sidebar pair: "close panel" while the panels
 * show, "open panel" (and the button lit) while they are tucked away.
 */
export function MapOnlyButton({ active, onToggle }: MapOnlyButtonProps) {
  const label = active ? 'Show panels' : 'Map only';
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
      {/* The standard sidebar icons: Lucide's panel-left-close (hide) and panel-left-open (show),
          https://lucide.dev, ISC license. */}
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
        <rect width="18" height="18" x="3" y="3" rx="2" />
        <path d="M9 3v18" />
        <path d={active ? 'm14 9 3 3-3 3' : 'm16 15-3-3 3-3'} />
      </svg>
    </button>
  );
}
