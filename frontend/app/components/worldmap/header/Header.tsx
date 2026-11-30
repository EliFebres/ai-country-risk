'use client';

import type { ReactNode } from 'react';
import { motion } from 'motion/react';
import { D, EASE, STAGGER, T, sec } from '@/app/lib/worldmap/animation';
import type { WorldSnapshot } from '@/app/lib/worldmap/types';
import { useLoad } from '../LoadContext';
import { GlobeIcon } from '../ui/GlobeIcon';
import { FullscreenButton } from './FullscreenButton';
import { MapOnlyButton } from './MapOnlyButton';
import { NavTabs, type PageTab } from './NavTabs';
import { StatusGroup } from './StatusGroup';
import styles from './Header.module.css';

type HeaderProps = {
  /** Title, coverage, model and repository link. */
  info: WorldSnapshot['header'];
  /** Which page tab is active. */
  active: PageTab;
  /** ISO2 the Country Detail tab links to. */
  detailIso2: string;
  /** The week picker (the World Map page passes one; the stub page has none). */
  weekPicker?: ReactNode;
  /** Changes whenever the week changes; restarts the sweep along the bottom rule. */
  sweepKey?: string;
  /** The map-only toggle (the World Map page passes one; the stub page has no panels to hide). */
  mapOnly?: { active: boolean; onToggle: () => void };
};

/** One header child, entering in its turn (40 ms apart, left to right). */
const item = {
  hidden: { opacity: 0, y: -6 },
  shown: { opacity: 1, y: 0, transition: { duration: sec(D.header), ease: EASE.enter } },
};

/**
 * The page header: globe, title and week picker on the left, the two page tabs in the middle,
 * fullscreen, coverage, model and the GitHub link on the right. Shared by both pages.
 */
export function Header({ info, active, detailIso2, weekPicker, sweepKey, mapOnly }: HeaderProps) {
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
            delay: sec(T.header),
            delayChildren: sec(T.header),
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
        {weekPicker && <motion.div variants={item}>{weekPicker}</motion.div>}
      </div>

      <motion.div variants={item}>
        <NavTabs active={active} detailIso2={detailIso2} />
      </motion.div>

      <div className={styles.right}>
        <motion.div variants={item}>
          <div className={styles.iconButtons}>
            <FullscreenButton />
            {mapOnly && <MapOnlyButton active={mapOnly.active} onToggle={mapOnly.onToggle} />}
          </div>
        </motion.div>
        <StatusGroup coverage={info.coverage} model={info.model} itemVariants={item} />
        <motion.a
          className={styles.github}
          variants={item}
          href={info.repo_url}
          target="_blank"
          rel="noopener"
          aria-label="Project repository on GitHub"
        >
          {/* GitHub's official white mark, from brand.github.com. */}
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img className={styles.githubMark} src="/brand/github-mark-white.svg" alt="" width={16} height={16} />
          GitHub
        </motion.a>
      </div>

      <div className={styles.rule} />
      {sweepKey && <div key={sweepKey} className={styles.sweep} />}
    </motion.header>
  );
}
