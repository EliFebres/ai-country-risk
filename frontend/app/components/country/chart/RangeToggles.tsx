'use client';

import { CD, CT } from '@/app/lib/country/animation';
import type { RangeKey } from '@/app/lib/country/types';
import { Enter } from '../Enter';
import styles from './RangeToggles.module.css';

type RangeTogglesProps = {
  /** The ranges on offer, in button order. */
  ranges: RangeKey[];
  /** The active range. */
  active: RangeKey;
  onChange: (range: RangeKey) => void;
};

/** The chart's range buttons (3M, 6M, 1Y, ALL). The active one is bright. */
export function RangeToggles({ ranges, active, onChange }: RangeTogglesProps) {
  return (
    <Enter className={styles.toggles} at={CT.readout} duration={CD.fade}>
      {ranges.map((range) => (
        <button
          key={range}
          type="button"
          className={styles.toggle}
          aria-pressed={range === active}
          onClick={() => onChange(range)}
        >
          {range}
        </button>
      ))}
    </Enter>
  );
}
