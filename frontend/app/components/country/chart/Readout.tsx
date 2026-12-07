'use client';

import { formatDelta, formatScore, formatConflict, MISSING, UNINVESTABLE_NOTE } from '@/app/lib/worldmap/format';
import { CATEGORIES } from '@/app/lib/worldmap/tokens';
import { CD, CS, CT } from '@/app/lib/country/animation';
import type { CountrySnapshot } from '@/app/lib/country/types';
import { CategoryMarker } from '../../worldmap/ui/CategoryMarker';
import { Code } from '../../worldmap/ui/Code';
import { CountUp } from '../../worldmap/ui/CountUp';
import { Label } from '../../worldmap/ui/Label';
import { TypeIn } from '../../worldmap/ui/TypeIn';
import { Enter } from '../Enter';
import styles from './Readout.module.css';

/** Weekly level deltas this close to zero are written `0.0` and dimmed. */
const LEVEL_ZERO = 0.05;

/** A weekly level delta: `+0.1`, `-0.1`, or `0.0` when it rounds to zero. */
const formatLevelDelta = (delta: number): string =>
  Math.abs(delta) < LEVEL_ZERO ? '0.0' : `${delta > 0 ? '+' : '-'}${Math.abs(delta).toFixed(1)}`;

/** Tone of a weekly level delta: up is the accent, down teal, flat or missing dim. */
const levelTone = (delta: number | null): 'accent' | 'teal' | 'dim' =>
  delta === null || Math.abs(delta) < LEVEL_ZERO ? 'dim' : delta > 0 ? 'accent' : 'teal';

/**
 * The chart's readout, top right: the current score with its weekly delta, the rank, the
 * distance from the world mean, the repeat spread, and the weekly move of each category.
 */
export function Readout({ readout }: { readout: CountrySnapshot['readout'] }) {
  /** No earlier week: no triangle, and the dash in the neutral tone. */
  const direction = readout.delta_wk === null ? 'none' : readout.delta_wk >= 0 ? 'true' : 'false';
  const deltaTone = direction === 'none' ? 'dim' : direction === 'true' ? 'accent' : 'teal';
  const rowAt = CT.readout + CD.fade;
  return (
    <div className={styles.readout}>
      <Enter at={CT.readout} duration={CD.fade}>
        <Label>Current risk score</Label>
      </Enter>

      <div className={styles.scoreRow}>
        <div className={styles.delta}>
          <Enter kind="pop" at={CT.readout} duration={CD.dotPop}>
            <div className={styles.triangle} data-rising={direction} />
          </Enter>
          <Enter at={CT.readout} duration={CD.fade}>
            <Code size={11} plain tone={deltaTone}>
              <CountUp value={readout.delta_wk} format={formatDelta} delay={CT.line} duration={CD.line} flash={false} />
              {' / WK'}
            </Code>
          </Enter>
        </div>
        <Enter at={CT.readout} duration={CD.fade}>
          <div className={styles.score}>
            <CountUp value={readout.score} format={formatScore} delay={CT.line} duration={CD.line} />
          </div>
        </Enter>
      </div>

      <div className={styles.metaRow}>
        <Code tone="mid">
          <TypeIn text={`RANK ${readout.rank} / ${readout.rated}`} delay={rowAt} />
        </Code>
        <Code>
          <TypeIn text={`${formatDelta(readout.vs_world)} VS WORLD`} delay={rowAt} />
        </Code>
        <Code>
          <TypeIn
            text={`REPEAT SPREAD ${readout.repeat_spread === null ? MISSING : `±${readout.repeat_spread.toFixed(2)}`}`}
            delay={rowAt}
          />
        </Code>
      </div>

      {(readout.uninvestable || readout.conflict !== null) && (
        <Enter className={styles.flags} at={rowAt} duration={CD.fade}>
          {readout.uninvestable && (
            <span className={styles.badge} title={UNINVESTABLE_NOTE}>
              Uninvestable
            </span>
          )}
          {readout.conflict !== null && <Code tone="accent">{formatConflict(readout.conflict)}</Code>}
        </Enter>
      )}

      <div className={styles.categoryRow}>
        {CATEGORIES.map((category, order) => {
          const delta = readout.category_delta_wk[category];
          return (
            <Enter key={category} className={styles.categoryDelta} at={rowAt + order * CS.categoryDelta} duration={CD.fade}>
              <CategoryMarker category={category} size={9} />
              <Code plain tone={levelTone(delta)}>
                <CountUp value={delta} format={formatLevelDelta} delay={rowAt + order * CS.categoryDelta} flash={false} />
              </Code>
            </Enter>
          );
        })}
        <Enter at={rowAt + CATEGORIES.length * CS.categoryDelta} duration={CD.fade}>
          <Code>WK Δ BY CATEGORY</Code>
        </Enter>
      </div>
    </div>
  );
}
