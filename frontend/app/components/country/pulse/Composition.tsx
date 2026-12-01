'use client';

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

/**
 * The score composition under the sphere: for each category the data half, the news delta and
 * the final level, then the evidence count and the data vintages.
 */
export function Composition({ categories, pulse, at, pulseMarker }: CompositionProps) {
  const footerAt = at + categories.length * CS.compositionRow;
  return (
    <div className={styles.composition}>
      <Enter className={styles.head} at={at} duration={CD.fade}>
        <Label>Score composition // data + news</Label>
        <div className={styles.key}>
          {/* Shorter than the reference's key, which overflowed and pushed RULE A out of the cell. Single spaces: the spec's double-spaced key is 16 px too wide for the cell at 1440. */}
          <Code>DATA NEWS LVL Q</Code>
          <div className={styles.rule}>RULE A</div>
        </div>
      </Enter>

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

      <div className={styles.footer}>
        <Enter className={styles.footerRule} kind="growX" at={footerAt} duration={CD.hairline} />
        <Enter at={footerAt} duration={CD.fade}>
          <Code tone="mid">{`EVIDENCE ${pulse.evidence.passed}/${pulse.evidence.total} ARTICLES PASS`}</Code>
        </Enter>
        <Enter at={footerAt} duration={CD.fade}>
          <Code>{pulse.vintages}</Code>
        </Enter>
      </div>
    </div>
  );
}
