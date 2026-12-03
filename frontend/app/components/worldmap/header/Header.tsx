'use client';

import type { ReactNode } from 'react';
import { motion } from 'motion/react';
import { D, EASE, STAGGER, T, sec } from '@/app/lib/worldmap/animation';
import type { WorldSnapshot } from '@/app/lib/worldmap/types';
import { useLoad } from '../LoadContext';
import { GlobeIcon } from '../ui/GlobeIcon';
import { CountryChip } from './CountryChip';
import { FullscreenButton } from './FullscreenButton';
import { MapOnlyButton } from './MapOnlyButton';
import { NavTabs, type PageTab } from './NavTabs';
import { SlideshowButton } from './SlideshowButton';
import { StatusGroup } from './StatusGroup';
import styles from './Header.module.css';

type HeaderProps = {
  /** Title, coverage, model and repository link. */
  info: WorldSnapshot['header'];
  /** Which page tab is active. */
  active: PageTab;
  /** ISO2 the Country Detail tab links to; null when no country is rated. */
  detailIso2: string | null;
  /** Shows the previous (-1) or next (1) country, from the arrows beside the tabs. */
  onStepCountry?: (direction: -1 | 1) => void;
  /** The country shown, for the chip after the title (the Country Detail page passes one). */
  country?: { iso2: string; name: string };
  /** When the header enters, in ms from the start of the load sequence. Defaults to the World Map's. */
  at?: number;
  /** The week picker. */
  weekPicker?: ReactNode;
  /** Changes whenever the week changes; restarts the sweep along the bottom rule. */
  sweepKey?: string;
  /** The map-only toggle (the World Map page passes one; Country Detail has no map to show alone). */
  mapOnly?: { active: boolean; onToggle: () => void };
  /** The slideshow toggle (the World Map page passes one; Country Detail has no map to tour). */
  slideshow?: { active: boolean; onToggle: () => void };
};

/** One header child, entering in its turn (40 ms apart, left to right). */
const item = {
  hidden: { opacity: 0, y: -6 },
  shown: { opacity: 1, y: 0, transition: { duration: sec(D.header), ease: EASE.enter } },
};

/** The header both pages share: title, country chip, week picker and icon buttons left, page tabs middle, status right. */
export function Header({ info, active, detailIso2, onStepCountry, country, at = T.header, weekPicker, sweepKey, mapOnly, slideshow }: HeaderProps) {
  const { started } = useLoad();
  return (
    <motion.header
      className={styles.header}
      data-started={started}
      initial="hidden"
      animate={started ? 'shown' : 'hidden'}
      variants={{
        hidden: { opacity: 0, y: -12 },
        shown: {
          opacity: 1,
          y: 0,
          transition: {
            duration: sec(D.header),
            ease: EASE.enter,
            delay: sec(at),
            delayChildren: sec(at),
            staggerChildren: sec(STAGGER.headerChild),
          },
        },
      }}
    >
      <div className={styles.left}>
        <motion.div variants={item}>
          <GlobeIcon />
        </motion.div>
        <motion.h1 className={styles.title} variants={item}>
          {info.title}
        </motion.h1>
        <motion.div className={styles.divider} variants={item} />
        {country && (
          <motion.div variants={item}>
            <CountryChip iso2={country.iso2} name={country.name} at={at + D.header} />
          </motion.div>
        )}
        {weekPicker && <motion.div variants={item}>{weekPicker}</motion.div>}
        <motion.div variants={item}>
          <div className={styles.iconButtons}>
            {mapOnly && <MapOnlyButton active={mapOnly.active} onToggle={mapOnly.onToggle} />}
            <FullscreenButton />
            {slideshow && <SlideshowButton active={slideshow.active} onToggle={slideshow.onToggle} />}
          </div>
        </motion.div>
      </div>

      <motion.div variants={item}>
        <NavTabs active={active} detailIso2={detailIso2} onStepCountry={onStepCountry} />
      </motion.div>

      <div className={styles.right}>
        <StatusGroup coverage={info.coverage} model={info.model} itemVariants={item} at={at} />
        <motion.a
          className={styles.github}
          variants={item}
          href={info.repo_url}
          target="_blank"
          rel="noopener"
          aria-label="Project repository on GitHub"
        >
          {/* GitHub's official white mark, from brand.github.com. */}
          <img className={styles.githubMark} src="/brand/github-mark-white.svg" alt="" width={16} height={16} />
          GitHub
        </motion.a>
      </div>

      <div className={styles.rule} />
      {sweepKey && <div key={sweepKey} className={styles.sweep} />}
    </motion.header>
  );
}
