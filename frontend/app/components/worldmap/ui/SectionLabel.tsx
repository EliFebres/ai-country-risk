'use client';

import type { CSSProperties } from 'react';
import { useLoad } from '../LoadContext';
import { Code } from './Code';
import { InfoIcon } from './InfoIcon';
import { Label } from './Label';
import styles from './SectionLabel.module.css';

type SectionLabelProps = {
  /** The section's name, on the tinted bar. */
  title: string;
  /** A short note on the right. */
  meta: string;
  /** When the bar wipes in during the load sequence, in ms. */
  at: number;
  /** Shows an info button after the title; called when it is clicked. */
  onInfo?: () => void;
  /** What the info button opens, shown as its tooltip and read by screen readers, for example "About the categories". */
  infoLabel?: string;
};

/** A section heading: the title on a tinted bar covering 58 % of the width, an optional info button, and a meta note. */
export function SectionLabel({ title, meta, at, onInfo, infoLabel }: SectionLabelProps) {
  const { started } = useLoad();
  const info = infoLabel ?? `About ${title}`;
  return (
    <div className={styles.section} data-started={started} style={{ '--at': `${at}ms` } as CSSProperties}>
      <div className={styles.titleRow}>
        <Label tracking={14} tone="bright" className={styles.text}>
          {title}
        </Label>
        {onInfo && (
          <button type="button" className={styles.info} onClick={onInfo} aria-label={info}>
            <InfoIcon size={13} />
            <span className={styles.tip} aria-hidden="true">
              {info}
            </span>
          </button>
        )}
      </div>
      <Code className={styles.meta}>{meta}</Code>
    </div>
  );
}
