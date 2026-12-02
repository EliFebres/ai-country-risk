'use client';

import Link from 'next/link';
import styles from './NavTabs.module.css';

/** The app's two pages. */
export type PageTab = 'map' | 'detail';

type NavTabsProps = {
  active: PageTab;
  /** ISO2 the Country Detail tab links to; null when no country is rated (the tab has nowhere to go). */
  detailIso2: string | null;
  /** Shows the previous (-1) or next (1) country; without it the two arrows are disabled. */
  onStepCountry?: (direction: -1 | 1) => void;
};

/** An arrow beside the tabs that steps to the previous or next country. */
function StepButton({ direction, onStep }: { direction: -1 | 1; onStep?: (direction: -1 | 1) => void }) {
  const label = direction === -1 ? 'Previous country' : 'Next country';
  return (
    <button
      type="button"
      className={styles.step}
      aria-label={label}
      title={label}
      disabled={!onStep}
      onClick={() => onStep?.(direction)}
    >
      <svg aria-hidden="true" viewBox="0 0 20 20" width="12" height="12">
        <path
          d={direction === -1 ? 'M12 4l-6 6 6 6' : 'M8 4l6 6-6 6'}
          fill="none"
          stroke="currentColor"
          strokeWidth="1.8"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
    </button>
  );
}

/** The two page tabs between the country arrows. The active tab is plain text with a glowing bar; the other is a link. */
export function NavTabs({ active, detailIso2, onStepCountry }: NavTabsProps) {
  const tabs: { id: PageTab; label: string; href: string | null }[] = [
    { id: 'map', label: 'World map', href: '/' },
    { id: 'detail', label: 'Country detail', href: detailIso2 === null ? null : `/country/${detailIso2}` },
  ];
  return (
    <div className={styles.group}>
      <StepButton direction={-1} onStep={onStepCountry} />
      <nav className={styles.nav} aria-label="Pages">
      {tabs.map((tab) =>
        tab.id === active ? (
          <div key={tab.id} className={`${styles.tab} ${styles.active}`} aria-current="page">
            {tab.label}
            <div className={styles.bar}>
              <div className={styles.barGlow} />
            </div>
          </div>
        ) : tab.href === null ? (
          <div key={tab.id} className={styles.tab} aria-disabled="true">
            {tab.label}
          </div>
        ) : (
          <Link key={tab.id} className={styles.tab} href={tab.href}>
            {tab.label}
            <div className={styles.hoverBar} />
          </Link>
        ),
      )}
      </nav>
      <StepButton direction={1} onStep={onStepCountry} />
    </div>
  );
}
