'use client';

import { useMemo } from 'react';
import { D } from '@/app/lib/worldmap/animation';
import { deltaTone, formatDelta, formatScore, formatWeekShort } from '@/app/lib/worldmap/format';
import type { WorldOverview } from '@/app/lib/worldmap/types';
import { Code } from '../ui/Code';
import { CountUp } from '../ui/CountUp';
import { Label } from '../ui/Label';
import { Sparkline } from '../ui/Sparkline';
import scoreRow from '../ui/scoreRow.module.css';
import styles from './GlobalScore.module.css';

/** Height of the world sparkline's y window (DESIGN_SPEC section 6 drew it as 0.38 to 0.60). */
const WORLD_WINDOW = 0.22;

/**
 * The sparkline's y domain: a window of WORLD_WINDOW centred on the middle of the series' range,
 * kept inside 0..1, and widened only when the series spans more than the window.
 */
function worldDomain(series: number[]): [number, number] {
  if (series.length === 0) return [0, WORLD_WINDOW];
  const min = Math.min(...series);
  const max = Math.max(...series);
  const height = Math.min(1, Math.max(WORLD_WINDOW, max - min));
  const low = Math.min(1 - height, Math.max(0, (min + max) / 2 - height / 2));
  return [low, low + height];
}

type GlobalScoreProps = {
  world: WorldOverview;
  /** ISO date of the week shown (the sparkline's right end). */
  runDate: string;
  /** Every available week, oldest first; the series is the last of them up to `runDate`. */
  weeks: string[];
  /** When the block enters during the load sequence, in ms. */
  at: number;
};

/** The global risk score with its weekly and 4-week changes, and the 16-week world sparkline. */
export function GlobalScore({ world, runDate, weeks, at }: GlobalScoreProps) {
  const length = world.series_16w.length;
  const firstWeek = length > 1 ? (weeks[weeks.indexOf(runDate) - (length - 1)] ?? null) : null;
  const domain = useMemo(() => worldDomain(world.series_16w), [world.series_16w]);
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
        <Sparkline className={styles.spark} points={world.series_16w} domain={domain} at={at} />
        {firstWeek !== null && <Code className={styles.from}>{formatWeekShort(firstWeek)}</Code>}
        <Code className={styles.to}>{formatWeekShort(runDate)}</Code>
      </div>
    </div>
  );
}
