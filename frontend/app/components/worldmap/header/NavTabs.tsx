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

/** Where the country is kept for the moment between leaving Country Detail and the World Map opening. */
const HANDOFF_KEY = 'handoff-country';

/** The country Country Detail handed over, read once: a reload of the World Map finds nothing. */
export function takeHandedCountry(): string | null {
  try {
    const iso2 = window.sessionStorage.getItem(HANDOFF_KEY);
    window.sessionStorage.removeItem(HANDOFF_KEY);
    return iso2;
  } catch {
    return null;
  }
}

/** Leave `iso2` for the World Map to pick up when it opens. */
function handCountry(iso2: string): void {
  try {
    window.sessionStorage.setItem(HANDOFF_KEY, iso2);
  } catch {
    // Storage is blocked: the map opens on its default country.
  }
}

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
          <Link
            key={tab.id}
            className={styles.tab}
            href={tab.href}
            // From Country Detail the map opens on the same country.
            onClick={tab.id === 'map' && detailIso2 !== null ? () => handCountry(detailIso2) : undefined}
          >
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
