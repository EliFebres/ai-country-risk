'use client';

import { motion, type Variants } from 'motion/react';
import { D, STAGGER } from '@/app/lib/worldmap/animation';
import { MISSING } from '@/app/lib/worldmap/format';
import { Code } from '../ui/Code';
import { CountUp } from '../ui/CountUp';
import { Label } from '../ui/Label';
import { TypeIn } from '../ui/TypeIn';
import headerStyles from './Header.module.css';
import styles from './StatusGroup.module.css';

/** The status items start this many header children after the header, once the row has mostly landed. */
const STATUS_AFTER_CHILDREN = 6;

type StatusGroupProps = {
  coverage: { rated: number; total: number };
  model: string | null;
  /** The entrance each direct child plays, staggered by the header. */
  itemVariants: Variants;
  /** When the header enters, in ms from the start of the load sequence. */
  at: number;
};

/**
 * The header's two status items: COVERAGE (rated / total, counting up on load) and MODEL
 * (typing in on load), with their dividers.
 */
export function StatusGroup({ coverage, model, itemVariants, at }: StatusGroupProps) {
  const statusAt = at + STAGGER.headerChild * STATUS_AFTER_CHILDREN;
  return (
    <>
      <motion.div className={styles.item} variants={itemVariants}>
        <Label>Coverage</Label>
        <Code size={10} tone="mid">
          <CountUp value={coverage.rated} format={(v) => String(Math.round(v))} delay={statusAt} duration={D.count} flash={false} />
          {` / ${coverage.total}`}
        </Code>
      </motion.div>
      <motion.div className={headerStyles.divider} variants={itemVariants} />
      <motion.div className={styles.item} variants={itemVariants}>
        <Label>Model</Label>
        <Code size={10} tone="mid">
          <TypeIn text={model ?? MISSING} delay={statusAt} />
        </Code>
      </motion.div>
      <motion.div className={headerStyles.divider} variants={itemVariants} />
    </>
  );
}
