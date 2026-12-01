import type { RiskState } from '@/app/lib/worldmap/types';
import { StateDot } from './StateDot';
import styles from './StateLegend.module.css';

/** The three risk states, calmest first. */
const STATES: RiskState[] = ['calm', 'active', 'chaotic'];

/** The state legend: CALM, ACTIVE, CHAOTIC, with the current state lit. Shared by both pages. */
export function StateLegend({ lit }: { lit: RiskState }) {
  return (
    <div className={styles.legend}>
      {STATES.map((state) => (
        <StateDot key={state} state={state} lit={state === lit} tracking={12} tone="bright" />
      ))}
    </div>
  );
}
