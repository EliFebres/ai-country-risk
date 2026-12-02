'use client';

import type { CSSProperties } from 'react';
import { useLoad } from '../LoadContext';
import { Code } from './Code';
import { Label } from './Label';
import styles from './SectionLabel.module.css';

type SectionLabelProps = {
  /** The section's name, on the tinted bar. */
  title: string;
  /** A short note on the right. */
  meta: string;
  /** When the bar wipes in during the load sequence, in ms. */
  at: number;
};

/** A section heading: the title on a tinted bar covering 58 % of the width, and a meta note. */
export function SectionLabel({ title, meta, at }: SectionLabelProps) {
  const { started } = useLoad();
  return (
    <div className={styles.section} data-started={started} style={{ '--at': `${at}ms` } as CSSProperties}>
      <Label tracking={14} tone="bright" className={styles.text}>
        {title}
      </Label>
      <Code className={styles.meta}>{meta}</Code>
    </div>
  );
}
