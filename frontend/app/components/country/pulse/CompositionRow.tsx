'use client';

import type { CSSProperties } from 'react';
import { MISSING } from '@/app/lib/worldmap/format';
import { CATEGORY_COLOR } from '@/app/lib/worldmap/tokens';
import type { Category } from '@/app/lib/worldmap/types';
import { CD } from '@/app/lib/country/animation';
import type { Composition } from '@/app/lib/country/types';
import { CategoryMarker } from '../../worldmap/ui/CategoryMarker';
import { Code } from '../../worldmap/ui/Code';
import { CountUp } from '../../worldmap/ui/CountUp';
import { Label } from '../../worldmap/ui/Label';
import { Enter } from '../Enter';
import styles from './CompositionRow.module.css';

/** Category levels run 0 to 4. */
const MAX_LEVEL = 4;
/** News deltas this close to zero draw no news segment and read `0.0`. */
const NEWS_ZERO = 0.05;
/** The bar's quarter ticks, in percent. */
const TICKS = [25, 50, 75];

const level1 = (v: number): string => v.toFixed(1);
/** A level, or the dash when there is none. */
const levelText = (v: number | null): string => (v === null ? MISSING : level1(v));
/** A news delta: `+0.2`, `-0.1`, `0.0`, or the dash when there is none. */
const formatNews = (delta: number | null): string =>
  delta === null ? MISSING : Math.abs(delta) < NEWS_ZERO ? '0.0' : `${delta > 0 ? '+' : '-'}${Math.abs(delta).toFixed(1)}`;
/** A count of the checklist, or the dash when there is none. */
const countText = (v: number | null): string => (v === null ? MISSING : String(v));

type CompositionRowProps = {
  category: Category;
  composition: Composition;
  /** Position among the rows, for the idle loop's offset. */
  index: number;
  /** When the row enters, in ms from the start of the load sequence. */
  at: number;
  /** Changes each time the marker should pulse once (a key input of the category is hovered). */
  pulse: number;
};

/**
 * How one category's level is made: a bar of the data half, the news delta on top and a marker at the final level.
 * The news segment is solid when it raised the level and hatched when it lowered it; hovering explains the row in words.
 */
export function CompositionRow({ category, composition, index, at, pulse }: CompositionRowProps) {
  const { level, news_delta: news, data_level: data } = composition;
  const pct = (v: number): string => `${((v / MAX_LEVEL) * 100).toFixed(1)}%`;
  // The news segment needs both ends; without them the bar shows only what is known.
  const direction = news === null || data === null || level === null || Math.abs(news) < NEWS_ZERO ? 'none' : news > 0 ? 'up' : 'down';
  const barsAt = at + CD.fade / 2;
  return (
    <Enter
      className={styles.row}
      at={at}
      duration={CD.fade}
      style={{ '--category': CATEGORY_COLOR[category], '--row': index } as CSSProperties}
    >
      <div className={styles.name} data-composition={category}>
        <div key={pulse} className={pulse ? styles.pulse : undefined}>
          <CategoryMarker category={category} size={11} />
        </div>
        <Label size={10} tracking={10} tone="mid">
          {category}
        </Label>
      </div>

      <div className={styles.bar}>
        <div className={styles.dataAt} style={{ width: pct(data ?? 0) }}>
          <Enter className={styles.data} kind="growX" at={barsAt} duration={CD.bar} />
        </div>
        {direction !== 'none' && data !== null && level !== null && (
          <div className={styles.newsAt} style={{ left: pct(Math.min(data, level)), width: pct(Math.abs(level - data)) }}>
            <Enter className={styles.news} kind="growX" at={barsAt + CD.bar} duration={CD.fade} style={{ transformOrigin: direction === 'up' ? '0 50%' : '100% 50%' }}>
              <div className={styles.newsFill} data-direction={direction} />
            </Enter>
          </div>
        )}
        {level !== null && (
          <div className={styles.markerAt} style={{ left: pct(level) }}>
            <Enter className={styles.marker} kind="fromLeft" at={barsAt + CD.bar} duration={CD.fade} />
          </div>
        )}
        {TICKS.map((tick) => (
          <Enter key={tick} className={styles.tick} at={barsAt} duration={CD.fade} style={{ left: `${tick}%` }} />
        ))}
      </div>

      <Code size={12} tone="mid" className={styles.value}>
        <CountUp value={data} format={level1} delay={barsAt} flash={false} />
      </Code>
      <Code size={12} tone="mid" className={styles.value}>
        {formatNews(news)}
      </Code>
      <Code size={12} tone="bright" className={styles.value}>
        <CountUp value={level} format={level1} delay={barsAt} />
      </Code>
      <Code size={12} tone="mid" className={styles.value}>
        {`${countText(composition.checklist_answered)}/${countText(composition.checklist_total)}`}
      </Code>

      {/* Two lines: one would be wider than the cell. */}
      <div className={styles.explain} role="tooltip">
        <div>{`DATA ${levelText(data)} ${news !== null && news < 0 ? '-' : '+'} NEWS ${levelText(news === null ? null : Math.abs(news))} = ${levelText(level)}`}</div>
        <div>{`${countText(composition.checklist_answered)} OF ${countText(composition.checklist_total)} QUESTIONS ANSWERED`}</div>
      </div>
    </Enter>
  );
}
