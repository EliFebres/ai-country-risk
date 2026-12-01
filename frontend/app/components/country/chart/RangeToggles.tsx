'use client';

import { CD, CT } from '@/app/lib/country/animation';
import type { RangeKey, RangeOption } from '@/app/lib/country/types';
import { Enter } from '../Enter';
import styles from './RangeToggles.module.css';

type RangeTogglesProps = {
  /** The ranges, in button order; one the history is too short for is disabled. */
  ranges: RangeOption[];
  /** The active range. */
  active: RangeKey;
  onChange: (range: RangeKey) => void;
};

/** The chart's range buttons (3M, 6M, 1Y, ALL). The active one is bright. */
export function RangeToggles({ ranges, active, onChange }: RangeTogglesProps) {
  return (
    <Enter className={styles.toggles} at={CT.readout} duration={CD.fade}>
      {ranges.map(({ key, enabled }) => (
        <button
          key={key}
          type="button"
          className={styles.toggle}
          aria-pressed={key === active}
          disabled={!enabled}
          onClick={() => onChange(key)}
        >
          {key}
        </button>
      ))}
    </Enter>
  );
}
