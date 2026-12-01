'use client';

import { motion } from 'motion/react';
import { D, EASE, STAGGER, sec } from '@/app/lib/worldmap/animation';
import { MISSING } from '@/app/lib/worldmap/format';
import type { NewsItem } from '@/app/lib/worldmap/types';
import { useLoad, useLoadDelay } from '../LoadContext';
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

/** The three latest news cards. They rise in one after another and lift on hover. */
export function NewsCards({ news, at }: { news: NewsItem[]; at: number }) {
  const { started } = useLoad();
  const delay = useLoadDelay(at);
  return (
    <div className={styles.row}>
      {news.map((item, index) => (
        <motion.a
          key={item.url}
          className={styles.card}
          href={item.url}
          target="_blank"
          rel="noopener"
          aria-label={`Open article: ${item.title}`}
          initial={{ opacity: 0, y: 10 }}
          animate={started ? { opacity: 1, y: 0 } : undefined}
          transition={{ duration: sec(D.block), delay: sec(delay + index * STAGGER.newsCard), ease: EASE.enter }}
        >
          <div className={styles.thumb}>
            {item.image ? (
              // eslint-disable-next-line @next/next/no-img-element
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
    </div>
  );
}
