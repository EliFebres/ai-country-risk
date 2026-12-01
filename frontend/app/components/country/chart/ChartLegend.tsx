'use client';

import { formatScore } from '@/app/lib/worldmap/format';
import { CATEGORIES } from '@/app/lib/worldmap/tokens';
import type { Category } from '@/app/lib/worldmap/types';
import { CD, CS, CT } from '@/app/lib/country/animation';
import { CategoryMarker } from '../../worldmap/ui/CategoryMarker';
import { Code } from '../../worldmap/ui/Code';
import { CountUp } from '../../worldmap/ui/CountUp';
import { Label } from '../../worldmap/ui/Label';
import { Enter } from '../Enter';
import styles from './ChartLegend.module.css';

type ChartLegendProps = {
  score: number;
  levels: Record<Category, number | null>;
};

/** The chart's legend row: the risk score swatch and the four category markers, with the latest values. */
export function ChartLegend({ score, levels }: ChartLegendProps) {
  return (
    <div className={styles.legend}>
      <Enter className={styles.item} kind="fadeUp" at={CT.legend} duration={CD.fade}>
        <div className={styles.swatch} />
        <Label tracking={12} tone="bright">
          Risk score
        </Label>
        <Code size={10} plain tone="bright">
          <CountUp value={score} format={formatScore} delay={CT.legend} flash={false} />
        </Code>
      </Enter>
      {CATEGORIES.map((category, order) => {
        const at = CT.legend + (order + 1) * CS.legend;
        return (
          <Enter key={category} className={styles.item} kind="fadeUp" at={at} duration={CD.fade}>
            <CategoryMarker category={category} size={11} />
            <Label tracking={12} tone="mid">
              {category}
            </Label>
            <Code size={10} plain tone="bright">
              <CountUp value={levels[category]} format={(v) => v.toFixed(1)} delay={at} flash={false} />
            </Code>
          </Enter>
        );
      })}
    </div>
  );
}
