'use client';

import Link from 'next/link';
import styles from './NavTabs.module.css';

/** The app's two pages. */
export type PageTab = 'map' | 'detail';

type NavTabsProps = {
  active: PageTab;
  /** ISO2 the Country Detail tab links to. */
  detailIso2: string;
};

/** The two page tabs. The active one is plain text with a glowing bar; the other is a link. */
export function NavTabs({ active, detailIso2 }: NavTabsProps) {
  const tabs: { id: PageTab; label: string; href: string }[] = [
    { id: 'map', label: 'World map', href: '/' },
    { id: 'detail', label: 'Country detail', href: `/country/${detailIso2}` },
  ];
  return (
    <nav className={styles.nav} aria-label="Pages">
      {tabs.map((tab) =>
        tab.id === active ? (
          <div key={tab.id} className={`${styles.tab} ${styles.active}`} aria-current="page">
            {tab.label}
            <div className={styles.bar}>
              <div className={styles.barGlow} />
            </div>
          </div>
        ) : (
          <Link key={tab.id} className={styles.tab} href={tab.href}>
            {tab.label}
            <div className={styles.hoverBar} />
          </Link>
        ),
      )}
    </nav>
  );
}
