'use client';

import type { CSSProperties } from 'react';
import { formatDelta, MISSING } from '@/app/lib/worldmap/format';
import type { Category, Conflict } from '@/app/lib/worldmap/types';
import { CD, CS } from '@/app/lib/country/animation';
import type { CountrySnapshot } from '@/app/lib/country/types';
import { Code } from '../../worldmap/ui/Code';
import { Label } from '../../worldmap/ui/Label';
import { Enter } from '../Enter';
import { CompositionRow } from './CompositionRow';
import styles from './Composition.module.css';

/** The most a conflict adds to the score: a major one at home. */
const MAX_CONFLICT_POINTS = 0.3;
/** The sizes' steps along the bar for a conflict at home, in percent. */
const CONFLICT_TICKS = [33.3, 66.7];

/**
 * The conflict row, under the categories: what the week's conflict added to the score after the
 * categories were combined, as a bar out of the largest addition, with its size and where its damage lands.
 */
function ConflictRow({ conflict, at }: { conflict: Conflict | null; at: number }) {
  const points = conflict?.points ?? 0;
  return (
    <Enter className={conflict === null ? styles.conflict : `${styles.conflict} ${styles.conflictActive}`} at={at} duration={CD.fade}>
      <div className={styles.conflictName}>
        <div className={styles.conflictMarker} />
        <Label size={10} tracking={10} tone="mid">
          Conflict
        </Label>
      </div>
      <div className={styles.conflictBar}>
        <div className={styles.conflictAt} style={{ width: `${Math.min(100, (points / MAX_CONFLICT_POINTS) * 100).toFixed(1)}%` } as CSSProperties}>
          <Enter className={styles.conflictFill} kind="growX" at={at + CD.fade / 2} duration={CD.bar} />
        </div>
        {CONFLICT_TICKS.map((tick) => (
          <div key={tick} className={styles.conflictTick} style={{ left: `${tick}%` }} />
        ))}
      </div>
      <Code size={12} tone={conflict === null ? 'dim' : 'accent'} className={styles.conflictValue}>
        {conflict === null ? 'NONE' : `${conflict.size} ${conflict.theatre === 'home' ? 'AT HOME' : 'ABROAD'} ${formatDelta(points)}`}
      </Code>
      <div className={styles.conflictExplain} role="tooltip">
        <div>{conflict === null ? "NO CONFLICT READ IN THIS WEEK'S NEWS" : `${formatDelta(points)} ADDED TO THE SCORE AFTER THE CATEGORIES`}</div>
        <div>ARMED OR CYBER // ABROAD +0.05 TO +0.15 // AT HOME +0.10 TO +0.30</div>
      </div>
    </Enter>
  );
}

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
 * the final level, then what a conflict added on top, the evidence count and the data vintages.
 */
export function Composition({ categories, pulse, at, pulseMarker }: CompositionProps) {
  const conflictAt = at + categories.length * CS.compositionRow;
  const footerAt = conflictAt + CS.compositionRow;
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
        <ConflictRow conflict={pulse.conflict} at={conflictAt} />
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
