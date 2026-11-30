import type { CSSProperties } from 'react';
import { STATE_COLOR } from '@/app/lib/worldmap/tokens';
import type { RiskState } from '@/app/lib/worldmap/types';
import { Label } from './Label';
import styles from './StateDot.module.css';

type StateDotProps = {
  state: RiskState;
  /** Lit: full color with a glow and a readable label. Unlit: dimmed (the legend's other items). */
  lit?: boolean;
  /** Label letter-spacing in hundredths of an em. */
  tracking?: 16 | 12;
  /** Label tone when lit. */
  tone?: 'mid' | 'bright';
};

/** A risk state: a 7 px dot in the state's color and the state's name. */
export function StateDot({ state, lit = true, tracking = 16, tone = 'mid' }: StateDotProps) {
  return (
    <div className={styles.state} data-lit={lit} style={{ '--state': STATE_COLOR[state] } as CSSProperties}>
      <div className={styles.dot} />
      <Label tracking={tracking} tone={lit ? tone : 'dim'}>
        {state}
      </Label>
    </div>
  );
}
