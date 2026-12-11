'use client';

import type { CSSProperties } from 'react';
import { deltaTone, formatDelta, MISSING } from '@/app/lib/worldmap/format';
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
  /** The selected country and its level in each category, marked on every bar; null when none. */
  selected: { iso2: string; levels: Record<Category, number | null> } | null;
  /** When the first row enters during the load sequence, in ms. */
  at: number;
  /** Makes each row a button, called with its category. */
  onOpen?: (category: Category) => void;
};

/** One row per category: a bar for the world's mean level, the level and the 4-week move.
 *  The selected country's own level is marked on each bar. */
export function CategoryTrends({ trends, selected, at, onOpen }: CategoryTrendsProps) {
  // A row that opens something is a button; the same row otherwise.
  const Row = onOpen ? 'button' : 'div';
  const { started } = useLoad();
  const delay = useLoadDelay(at);
  return (
    <div className={styles.rows} data-started={started} style={{ '--at': `${delay}ms` } as CSSProperties}>
      {CATEGORIES.map((category, index) => {
        const { mean_level, move_4w } = trends[category];
        const level = selected?.levels[category] ?? null;
        return (
          <Row
            key={category}
            className={onOpen ? `${styles.row} ${styles.button}` : styles.row}
            style={{ '--i': index } as CSSProperties}
            {...(onOpen && {
              type: 'button' as const,
              onClick: () => onOpen(category),
              'aria-label': `${category.toLowerCase()}: rank all countries`,
            })}
          >
            <div className={styles.name}>
              <CategoryMarker category={category} />
              <Label tracking={8} tone="mid">
                {category}
              </Label>
            </div>
            <div className={styles.track}>
              <div
                className={styles.fill}
                style={{ background: CATEGORY_COLOR[category], '--level': (mean_level ?? 0) / MAX_LEVEL } as CSSProperties}
              />
              {selected !== null && (
                // A missing level has no place on the bar, so its mark is hidden.
                <div
                  className={styles.pick}
                  style={{ left: `${((level ?? 0) / MAX_LEVEL) * 100}%`, visibility: level === null ? 'hidden' : undefined }}
                  aria-label={`${selected.iso2} ${category.toLowerCase()} ${level === null ? MISSING : oneDecimal(level)}`}
                >
                  {index === 0 && (
                    <Code size={8} tone="blue" plain className={styles.pickLabel}>
                      {selected.iso2}
                    </Code>
                  )}
                </div>
              )}
            </div>
            <Code size={10} tone="bright" className={styles.level}>
              <CountUp value={mean_level} format={oneDecimal} delay={at} />
            </Code>
            <Code tone={deltaTone(move_4w)} plain className={styles.move}>
              <CountUp value={move_4w} format={formatDelta} delay={at} flash={false} />
            </Code>
          </Row>
        );
      })}
    </div>
  );
}
