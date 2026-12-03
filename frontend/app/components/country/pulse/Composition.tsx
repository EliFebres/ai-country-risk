'use client';

import { MISSING } from '@/app/lib/worldmap/format';
import type { Category } from '@/app/lib/worldmap/types';
import { CD, CS } from '@/app/lib/country/animation';
import type { CountrySnapshot } from '@/app/lib/country/types';
import { Code } from '../../worldmap/ui/Code';
import { Label } from '../../worldmap/ui/Label';
import { Enter } from '../Enter';
import { CompositionRow } from './CompositionRow';
import styles from './Composition.module.css';

type CompositionProps = {
  /** The categories, in row order. */
  categories: Category[];
  pulse: CountrySnapshot['pulse'];
  /** When the block enters, in ms from the start of the load sequence. */
  at: number;
  /** A category whose marker pulses once, with a counter that changes per pulse. */
  pulseMarker: { category: Category; count: number } | null;
};

/** The headings of the four value columns, left to right. */
const VALUE_COLUMNS = ['DATA', 'NEWS', 'LVL', 'Q'] as const;

/**
 * The score composition under the sphere: for each category the data half, the news delta and
 * the final level, then the evidence count and the data vintages.
 */
export function Composition({ categories, pulse, at, pulseMarker }: CompositionProps) {
  const footerAt = at + categories.length * CS.compositionRow;
  return (
    <div className={styles.composition}>
      <Enter className={styles.head} at={at} duration={CD.fade}>
        <Label>Score composition</Label>
        <div className={styles.rule}>RULE A</div>
        {/* One heading over each value column, so the label needs no `// DATA + NEWS` tail and the head row fits on one line. */}
        <div className={styles.key}>
          {VALUE_COLUMNS.map((heading) => (
            <Code key={heading} className={styles.keyCell}>
              {heading}
            </Code>
          ))}
        </div>
      </Enter>

      <div className={styles.rows}>
        {categories.map((category, index) => (
          <CompositionRow
            key={category}
            category={category}
            composition={pulse.composition[category]}
            index={index}
            at={at + index * CS.compositionRow}
            pulse={pulseMarker?.category === category ? pulseMarker.count : 0}
          />
        ))}
      </div>

      <div className={styles.footer}>
        <Enter className={styles.footerRule} kind="growX" at={footerAt} duration={CD.hairline} />
        <Enter at={footerAt} duration={CD.fade}>
          <Code tone="mid">{`EVIDENCE ${pulse.evidence.passed}/${pulse.evidence.total} ARTICLES PASS`}</Code>
        </Enter>
        <Enter at={footerAt} duration={CD.fade}>
          <Code>{pulse.vintages ?? MISSING}</Code>
        </Enter>
      </div>
    </div>
  );
}
