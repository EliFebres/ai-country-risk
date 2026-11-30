'use client';

import { D } from '@/app/lib/worldmap/animation';
import { deltaTone, formatDelta, formatScore, formatWeekShort, weeksBefore } from '@/app/lib/worldmap/format';
import type { WorldOverview } from '@/app/lib/worldmap/types';
import { Code } from '../ui/Code';
import { CountUp } from '../ui/CountUp';
import { Label } from '../ui/Label';
import { Sparkline } from '../ui/Sparkline';
import scoreRow from '../ui/scoreRow.module.css';
import styles from './GlobalScore.module.css';

/** The world sparkline's y domain (DESIGN_SPEC section 6). */
const WORLD_DOMAIN: [number, number] = [0.38, 0.6];

type GlobalScoreProps = {
  world: WorldOverview;
  /** ISO date of the week shown (the sparkline's right end). */
  runDate: string;
  /** When the block enters during the load sequence, in ms. */
  at: number;
};

/** The global risk score with its weekly and 4-week changes, and the 16-week world sparkline. */
export function GlobalScore({ world, runDate, at }: GlobalScoreProps) {
  const firstWeek = weeksBefore(runDate, world.series_16w.length - 1);
  return (
    <div className={scoreRow.row}>
      <div className={scoreRow.figures}>
        <Label>Global risk score</Label>
        <div className={scoreRow.scoreRow}>
          <div className={scoreRow.score}>
            <CountUp value={world.mean} format={formatScore} delay={at} duration={D.countBig} />
          </div>
          <Code size={10} tone={deltaTone(world.delta)} plain className={scoreRow.delta}>
            {formatDelta(world.delta)}
          </Code>
        </div>
        <div className={styles.captions}>
          <Code tone={deltaTone(world.delta_4w)}>{`4 WK ${formatDelta(world.delta_4w)}`}</Code>
          <Code>Mean of rated</Code>
        </div>
      </div>
      <div className={styles.chart}>
        <Sparkline className={styles.spark} points={world.series_16w} domain={WORLD_DOMAIN} at={at} />
        <Code className={styles.from}>{formatWeekShort(firstWeek)}</Code>
        <Code className={styles.to}>{formatWeekShort(runDate)}</Code>
      </div>
    </div>
  );
}
