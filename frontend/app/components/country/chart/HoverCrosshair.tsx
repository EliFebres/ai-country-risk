'use client';

import { useRef, type CSSProperties } from 'react';
import { formatScore, formatWeekShort, MISSING } from '@/app/lib/worldmap/format';
import { CATEGORIES, CATEGORY_COLOR } from '@/app/lib/worldmap/tokens';
import { Code } from '../../worldmap/ui/Code';
import type { Plotted, WeekPoint } from './useChartScale';
import styles from './HoverCrosshair.module.css';

/** Right of this position the readout chip opens to the left of the spine, to stay inside the plot. */
const FLIP_AT = 72;

/** The hovered week: where it is drawn and what it holds. */
export type HoveredWeek = { plotted: Plotted; point: WeekPoint };

/**
 * The chart's hover crosshair (ANIMATION_SPEC section 2): a vertical line on the hovered week
 * and a readout chip beside it with the week's date, score and four levels. It keeps its last
 * week while it fades out.
 */
export function HoverCrosshair({ hovered }: { hovered: HoveredWeek | null }) {
  const last = useRef<HoveredWeek | null>(null);
  if (hovered) last.current = hovered;
  const shown = hovered ?? last.current;
  if (!shown) return null;
  const { plotted, point } = shown;
  return (
    <div className={styles.crosshair} data-on={hovered !== null} style={{ left: `${plotted.x}%` }} aria-hidden="true">
      <div className={styles.line} />
      <div className={styles.chip} data-side={plotted.x > FLIP_AT ? 'left' : 'right'} style={{ top: `${plotted.risk}%` }}>
        <Code size={10} plain tone="bright">
          {formatWeekShort(point.week)}
        </Code>
        <Code size={10} plain tone="bright">
          {`RISK ${formatScore(point.risk)}`}
        </Code>
        <div className={styles.levels}>
          {CATEGORIES.map((category) => (
            <div key={category} className={styles.level} style={{ '--category': CATEGORY_COLOR[category] } as CSSProperties}>
              {`${category.charAt(0)} ${point.levels[category]?.toFixed(1) ?? MISSING}`}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
