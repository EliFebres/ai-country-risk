'use client';

import type { CSSProperties } from 'react';
import { deltaTone, formatDelta } from '@/app/lib/worldmap/format';
import { CATEGORIES, CATEGORY_COLOR } from '@/app/lib/worldmap/tokens';
import type { Category, CategoryTrend } from '@/app/lib/worldmap/types';
import { useLoad, useLoadDelay } from '../LoadContext';
import { CategoryMarker } from '../ui/CategoryMarker';
import { Code } from '../ui/Code';
import { CountUp } from '../ui/CountUp';
import { Label } from '../ui/Label';
import styles from './CategoryTrends.module.css';

/** Category levels run from 0 to this. */
const MAX_LEVEL = 4;
const oneDecimal = (value: number): string => value.toFixed(1);

type CategoryTrendsProps = {
  trends: Record<Category, CategoryTrend>;
  /** When the first row enters during the load sequence, in ms. */
  at: number;
};

/** One row per category: its marker and name, a bar for the mean level, the level, and the 4-week move. */
export function CategoryTrends({ trends, at }: CategoryTrendsProps) {
  const { started } = useLoad();
  const delay = useLoadDelay(at);
  return (
    <div className={styles.rows} data-started={started} style={{ '--at': `${delay}ms` } as CSSProperties}>
      {CATEGORIES.map((category, index) => {
        const { mean_level, move_4w } = trends[category];
        return (
          <div key={category} className={styles.row} style={{ '--i': index } as CSSProperties}>
            <div className={styles.name}>
              <CategoryMarker category={category} />
              <Label tracking={8} tone="mid">
                {category}
              </Label>
            </div>
            <div className={styles.track}>
              <div
                className={styles.fill}
                style={{ background: CATEGORY_COLOR[category], '--level': mean_level / MAX_LEVEL } as CSSProperties}
              />
            </div>
            <Code size={10} tone="bright" className={styles.level}>
              <CountUp value={mean_level} format={oneDecimal} delay={at} />
            </Code>
            <Code tone={deltaTone(move_4w)} plain className={styles.move}>
              <CountUp value={move_4w} format={formatDelta} delay={at} flash={false} />
            </Code>
          </div>
        );
      })}
    </div>
  );
}
