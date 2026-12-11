'use client';

import { AnimatePresence, motion } from 'motion/react';
import { D, EASE, STAGGER, sec } from '@/app/lib/worldmap/animation';
import { MISSING } from '@/app/lib/worldmap/format';
import type { NewsItem } from '@/app/lib/worldmap/types';
import { useDuration, useLoad, useLoadDelay } from '../LoadContext';
import { Code } from '../ui/Code';
import styles from './NewsCards.module.css';

/** The placeholder shown when an article has no image. */
function PaperIcon() {
  return (
    <svg className={styles.paper} aria-hidden="true" viewBox="0 0 64 64" width="34" height="34">
      <rect x="6" y="10" width="52" height="44" rx="4" fill="rgba(159,196,255,.08)" stroke="currentColor" strokeOpacity=".5" />
      <rect x="10" y="14" width="22" height="6" rx="1.5" fill="currentColor" opacity=".8" />
      <rect x="10" y="24" width="44" height="6" rx="1" fill="currentColor" opacity=".55" />
      <rect x="10" y="32" width="44" height="6" rx="1" fill="currentColor" opacity=".5" />
      <rect x="10" y="40" width="28" height="6" rx="1" fill="currentColor" opacity=".45" />
    </svg>
  );
}

/** How far a card slides in from the right when the country changes, in design pixels. */
const SWAP_SHIFT = 28;
/** The gap between one card's start and the next when the country changes, in ms. */
const SWAP_STAGGER = 140;
/** How many times longer a slow swap takes (the same as a Block's). */
const SLOW_SWAP = 3;

type NewsCardsProps = {
  news: NewsItem[];
  /** When the first card enters during the load sequence, in ms. */
  at: number;
  /** Identity of the country; a change slides the old cards out together and the new ones in one by one. */
  swapKey: string;
  /** Position among the blocks that swap together, which times the old cards' exit. */
  index?: number;
  /** Swap unhurried (the slideshow, keeping pace with its slow pan). */
  slow?: boolean;
};

/** The three latest news cards. On load they rise in one after another; when the country changes they come in
 *  from the right, the rightmost card first and the leftmost last. They lift on hover. */
export function NewsCards({ news, at, swapKey, index: block = 0, slow = false }: NewsCardsProps) {
  const { started, landed } = useLoad();
  const delay = useLoadDelay(at);
  const pace = slow ? SLOW_SWAP : 1;
  const swapInMs = useDuration(D.swapIn * pace);
  const swapOutMs = useDuration(D.swapOut * pace);
  const loadMs = useDuration(D.block);
  return (
    <AnimatePresence mode="wait" initial={false}>
      <motion.div
        key={swapKey}
        className={styles.row}
        exit={{ opacity: 0, x: -10, transition: { duration: sec(swapOutMs), delay: sec(block * STAGGER.swapBlock * pace) } }}
      >
      {news.map((item, index) => (
        <motion.a
          key={item.url}
          className={styles.card}
          href={item.url}
          target="_blank"
          rel="noopener"
          aria-label={`Open article: ${item.title}`}
          initial={landed ? { opacity: 0, x: SWAP_SHIFT, y: 0 } : { opacity: 0, x: 0, y: 10 }}
          animate={started ? { opacity: 1, x: 0, y: 0 } : undefined}
          transition={
            landed
              ? { duration: sec(swapInMs), delay: sec((news.length - 1 - index) * SWAP_STAGGER * pace), ease: EASE.enter }
              : { duration: sec(loadMs), delay: sec(delay + index * STAGGER.newsCard), ease: EASE.enter }
          }
        >
          <div className={styles.thumb}>
            {item.image ? (
              <img className={styles.image} src={item.image} alt="" />
            ) : (
              <div className={styles.placeholder}>
                <PaperIcon />
              </div>
            )}
          </div>
          <div className={styles.text}>
            <div className={styles.source}>{item.source}</div>
            <div className={styles.title}>{item.title}</div>
            <Code plain className={styles.age}>
              {item.age ?? MISSING}
            </Code>
          </div>
        </motion.a>
      ))}
      </motion.div>
    </AnimatePresence>
  );
}
