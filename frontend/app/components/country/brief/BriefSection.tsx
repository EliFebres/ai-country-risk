'use client';

import type { CSSProperties, ReactNode } from 'react';
import { MISSING } from '@/app/lib/worldmap/format';
import { CD } from '@/app/lib/country/animation';
import { Code } from '../../worldmap/ui/Code';
import { Label } from '../../worldmap/ui/Label';
import { Enter } from '../Enter';
import styles from './BriefSection.module.css';

type BriefSectionProps = {
  title: string;
  /** The code at the right of the header (`WK 16 // +0.01`). */
  meta: string;
  /** Width of the header's bar, in percent; null draws it at zero width. */
  barPct: number | null;
  /** When the section enters, in ms from the start of the load sequence. */
  at: number;
  /** The section's body: a paragraph or the watch list. */
  children: ReactNode;
};

/**
 * One section of the brief: a header whose bar wipes in to its percentage, with the title on it
 * and a meta code at the right, then the body.
 */
export function BriefSection({ title, meta, barPct, at, children }: BriefSectionProps) {
  return (
    <div className={styles.section}>
      <div className={styles.header}>
        {/* The bar re-wipes when the meta changes (a new week). */}
        <Enter key={`bar:${meta}`} className={styles.bar} kind="growX" at={at} duration={CD.sectionWipe} style={{ width: `${barPct ?? 0}%` } as CSSProperties}>
          <div className={styles.barEdge} />
        </Enter>
        <Enter className={styles.title} at={at} duration={CD.fade}>
          <Label size={10} tracking={14} tone="bright">
            {title}
          </Label>
        </Enter>
        <Enter key={`meta:${meta}`} className={styles.meta} at={at + CD.sectionWipe / 2} duration={CD.fade}>
          <Code tone="mid">{meta}</Code>
        </Enter>
      </div>
      <div className={styles.body}>{children}</div>
    </div>
  );
}

/** A paragraph of the brief. A new text fades up in place of the old one. */
export function BriefParagraph({ text, at }: { text: string | null; at: number }) {
  const shown = text ?? MISSING;
  return (
    <Enter key={shown} as="p" className={styles.paragraph} kind="fadeUp" at={at} duration={CD.paragraph}>
      {shown}
    </Enter>
  );
}
