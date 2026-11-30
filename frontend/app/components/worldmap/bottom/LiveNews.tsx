'use client';

import { motion } from 'motion/react';
import { D, EASE, STAGGER, sec } from '@/app/lib/worldmap/animation';
import { useLoad, useLoadDelay } from '../LoadContext';
import { Code } from '../ui/Code';
import { Label } from '../ui/Label';
import styles from './LiveNews.module.css';

/** The LIVE badge in the column's head row: a pulsing accent dot and its label. */
export function LiveBadge({ live }: { live: boolean }) {
  if (!live) return null;
  return (
    <div className={styles.badge}>
      <div className={styles.dot} />
      <Label tone="warm">Live</Label>
    </div>
  );
}

type LiveNewsProps = {
  /** Caption in the box's corner, for example `STREAM // [SOURCE]`. */
  label: string;
  /** When the play triangle scales in during the load sequence, in ms. */
  at: number;
};

/** The live stream's placeholder box: a play triangle and a caption. The real embed comes at wire-up. */
export function LiveNews({ label, at }: LiveNewsProps) {
  const { started } = useLoad();
  const delay = useLoadDelay(at);
  return (
    <div className={styles.box}>
      <motion.div
        className={styles.play}
        initial={{ scale: 0, opacity: 0 }}
        animate={started ? { scale: 1, opacity: 1 } : undefined}
        transition={{ duration: sec(D.block), delay: sec(delay + STAGGER.playButton), ease: EASE.enter }}
      >
        <div className={styles.playGlow} />
        <div className={styles.triangle} />
      </motion.div>
      <Code className={styles.caption}>{label}</Code>
    </div>
  );
}
