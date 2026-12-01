'use client';

import type { CSSProperties } from 'react';
import { CATEGORY_COLOR } from '@/app/lib/worldmap/tokens';
import type { Category } from '@/app/lib/worldmap/types';
import { CategoryMarker } from '../../worldmap/ui/CategoryMarker';
import { Code } from '../../worldmap/ui/Code';
import { CountUp } from '../../worldmap/ui/CountUp';
import { Label } from '../../worldmap/ui/Label';
import type { LinkEmphasis } from './ArticleRow';
import styles from './CategoryChip.module.css';

type CategoryChipProps = {
  category: Category;
  /** Articles linked to the category. */
  count: number;
  /** When the count starts counting up, in ms from the start of the load sequence. */
  countAt: number;
  emphasis: LinkEmphasis;
  /** Changes each time the marker should pulse once (a spark arrived, or a key input of the category is hovered). */
  pulse: number;
  onHover: (category: Category | null) => void;
};

/** A category of the map: its marker, its name and how many of the feed's articles touch it. */
export function CategoryChip({ category, count, countAt, emphasis, pulse, onHover }: CategoryChipProps) {
  return (
    <div
      className={styles.chip}
      style={{ '--category': CATEGORY_COLOR[category] } as CSSProperties}
      data-chip={category}
      data-emphasis={emphasis}
      onPointerEnter={() => onHover(category)}
      onPointerLeave={() => onHover(null)}
    >
      {/* A new key restarts the pulse. */}
      <div key={pulse} className={pulse ? styles.pulse : undefined}>
        <CategoryMarker category={category} size={11} />
      </div>
      <Label tracking={12} tone="inherit" className={styles.name}>
        {category}
      </Label>
      <Code className={styles.count}>
        <CountUp value={count} format={(v) => String(Math.round(v))} delay={countAt} flash={false} />
        {' ART'}
      </Code>
    </div>
  );
}
