'use client';

import { motion, type Variants } from 'motion/react';
import { D, STAGGER, T } from '@/app/lib/worldmap/animation';
import { Code } from '../ui/Code';
import { CountUp } from '../ui/CountUp';
import { Label } from '../ui/Label';
import { TypeIn } from '../ui/TypeIn';
import headerStyles from './Header.module.css';
import styles from './StatusGroup.module.css';

/** The status items start once the header row itself has mostly landed. */
const STATUS_AT = T.header + STAGGER.headerChild * 6;

type StatusGroupProps = {
  coverage: { rated: number; total: number };
  model: string;
  /** The entrance each direct child plays, staggered by the header. */
  itemVariants: Variants;
};

/**
 * The header's two status items: COVERAGE (rated / total, counting up on load) and MODEL
 * (typing in on load), with their dividers.
 */
export function StatusGroup({ coverage, model, itemVariants }: StatusGroupProps) {
  return (
    <>
      <motion.div className={styles.item} variants={itemVariants}>
        <Label>Coverage</Label>
        <Code size={10} tone="mid">
          <CountUp value={coverage.rated} format={(v) => String(Math.round(v))} delay={STATUS_AT} duration={D.count} flash={false} />
          {` / ${coverage.total}`}
        </Code>
      </motion.div>
      <motion.div className={headerStyles.divider} variants={itemVariants} />
      <motion.div className={styles.item} variants={itemVariants}>
        <Label>Model</Label>
        <Code size={10} tone="mid">
          <TypeIn text={model} delay={STATUS_AT} />
        </Code>
      </motion.div>
      <motion.div className={headerStyles.divider} variants={itemVariants} />
    </>
  );
}
