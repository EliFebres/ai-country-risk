'use client';

import { D } from '@/app/lib/worldmap/animation';
import { deltaTone, formatDelta, formatScore, formatConflict, UNINVESTABLE_NOTE } from '@/app/lib/worldmap/format';
import type { CountryDetail } from '@/app/lib/worldmap/types';
import { Code } from '../ui/Code';
import { CountUp } from '../ui/CountUp';
import { Label } from '../ui/Label';
import { Sparkline } from '../ui/Sparkline';
import styles from '../ui/scoreRow.module.css';

type RiskRatingProps = {
  detail: CountryDetail;
  /** How many countries are rated. */
  ratedCount: number;
  /** When the block enters during the load sequence, in ms. */
  at: number;
};

/** The selected country's score, weekly change, the world average, its 16-week sparkline, and under them
 *  the investability badge and the conflict inside the score, when the week's news read either. */
export function RiskRating({ detail, ratedCount, at }: RiskRatingProps) {
  return (
    <div className={styles.row}>
      <div className={styles.figures}>
        <Label>Risk rating</Label>
        <div className={styles.scoreRow}>
          <div className={styles.score}>
            <CountUp value={detail.score} format={formatScore} delay={at} duration={D.countBig} />
          </div>
          <Code size={10} tone={deltaTone(detail.delta)} plain className={styles.delta}>
            {formatDelta(detail.delta)}
          </Code>
        </div>
        <Code>
          {`AVG OF ${ratedCount} // `}
          <CountUp value={detail.world_mean} format={formatScore} delay={at} />
        </Code>
        {(detail.uninvestable || detail.conflict !== null) && (
          <div className={styles.flags}>
            {detail.uninvestable && (
              <span className={styles.badge} title={UNINVESTABLE_NOTE}>
                Uninvestable
              </span>
            )}
            {detail.conflict !== null && (
              <Code tone="accent" className={styles.conflict}>
                {formatConflict(detail.conflict)}
              </Code>
            )}
          </div>
        )}
      </div>
      <Sparkline className={styles.spark} points={detail.history_16w} domain={[0, 1]} at={at} />
    </div>
  );
}
