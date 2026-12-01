'use client';

import type { CSSProperties } from 'react';
import { formatScore } from '@/app/lib/worldmap/format';
import { CATEGORIES, CATEGORY_COLOR } from '@/app/lib/worldmap/tokens';
import type { Category } from '@/app/lib/worldmap/types';
import { CD, CS, CT } from '@/app/lib/country/animation';
import { CategoryMarker } from '../../worldmap/ui/CategoryMarker';
import { CountUp } from '../../worldmap/ui/CountUp';
import { cx } from '../../worldmap/ui/Label';
import { Enter } from '../Enter';
import { isOnPlot } from './ChartFrame';
import { extent, lineReaches } from './ChartLayers';
import type { ChartView, Plotted } from './useChartScale';
import styles from './ChartOverlay.module.css';

/** Horizontal nudge of each category's marker, in px, so equal levels stay visible side by side. */
const NUDGE: Record<Category, number> = { FRICTION: -4, ORDER: -1.5, INFORMATION: 1.5, EDGE: 4 };
/** How far a spine cap sits beyond the week's highest and lowest value, in px. */
const CAP_OFFSET = 11;
/** The latest week's spine labels start this far right of the spine, in px. */
const SPINE_LABEL_OFFSET = 12;
/** A MAX / MIN stem starts this far from its point; the tag's center is this far away. */
const EXTREME_STEM_GAP = 8;
const EXTREME_TAG_GAP = 34;
/** Labels of levels the latest week lacks stack this far apart above its spine, in px. */
const MISSING_LABEL_STEP = 12;
/** How much of a spine has grown when its markers start to pop. */
const MARKERS_AFTER_SPINE = 0.6;

type ChartOverlayProps = {
  /** The weeks to draw, oldest first. */
  plotted: Plotted[];
  /** The settled window, for the MAX and MIN weeks. */
  view: ChartView;
  /** The latest week's score and levels, as the readout states them. */
  score: number;
  levels: Record<Category, number | null>;
  /** Weeks back of the hovered week, if any. */
  hoverBack: number | null;
};

/** The MAX or MIN tag of the view: a stem from the point and a boxed value. */
function ExtremeTag({ kind, point, value }: { kind: 'max' | 'min'; point: Plotted; value: number }) {
  const sign = kind === 'max' ? -1 : 1;
  // The tag leaves, moves and returns when the extreme changes: a new key re-mounts it after the old one has faded.
  const at = CT.latest + CD.crosshair;
  return (
    <div style={{ opacity: point.alpha }}>
      <div
        className={cx(styles.stemAt, kind === 'max' && styles.stemUp)}
        style={{ left: `${point.x}%`, top: `calc(${point.risk}% + ${sign * EXTREME_STEM_GAP}px)` }}
      >
        <Enter className={styles.stem} kind={kind === 'max' ? 'growUp' : 'growY'} at={at} duration={CD.tag} />
      </div>
      <div className={styles.at} style={{ left: `${point.x}%`, top: `calc(${point.risk}% + ${sign * EXTREME_TAG_GAP}px)` }}>
        <Enter className={styles.extremeTag} at={at} duration={CD.tag}>
          {`${kind.toUpperCase()} ${formatScore(value)}`}
        </Enter>
      </div>
    </div>
  );
}

/**
 * The chart's HTML overlay, positioned in percent of the plot so it stretches with the cell:
 * spine caps, the hot glow, every week's four category markers and risk dot, the latest point's
 * rings, axis tag and spine labels, and the MAX and MIN tags.
 */
export function ChartOverlay({ plotted, view, score, levels, hoverBack }: ChartOverlayProps) {
  const visible = plotted.filter(isOnPlot);
  const latest = plotted[plotted.length - 1];
  if (!latest) return null;
  const latestExtent = extent(latest);
  /** Where the latest week's label of a category sits: at its level, or stacked above the spine when it has none. */
  const missing = CATEGORIES.filter((category) => latest.levels[category] === null);
  const spineLabelTop = (category: Category): string => {
    const level = latest.levels[category];
    if (level !== null) return `${level}%`;
    const offset = CAP_OFFSET + MISSING_LABEL_STEP * (missing.indexOf(category) + 1);
    return `calc(${latestExtent.top}% - ${offset}px)`;
  };
  const count = view.points.length;
  const byBack = new Map(plotted.map((point) => [point.back, point]));
  const extreme = (index: number) => (index < 0 ? undefined : byBack.get(count - 1 - index));
  const maxPoint = extreme(view.maxIndex);
  const minPoint = extreme(view.minIndex);
  const spineAt = (point: Plotted): number => lineReaches(point.x) + CD.spineLag;

  return (
    <>
      {visible.map((point) => {
        const { top, bottom } = extent(point);
        const capClass = cx(styles.cap, point.back === 0 && styles.capLatest);
        const at = spineAt(point) + CD.spine;
        return (
          <div key={point.back} style={{ opacity: point.alpha }}>
            <div className={styles.capAt} style={{ left: `${point.x}%`, top: `calc(${top}% - ${CAP_OFFSET}px)` }}>
              <Enter className={capClass} at={at} duration={CD.fade} />
            </div>
            <div className={styles.capAt} style={{ left: `${point.x}%`, top: `calc(${bottom}% + ${CAP_OFFSET}px)` }}>
              <Enter className={capClass} at={at} duration={CD.fade} />
            </div>
          </div>
        );
      })}

      <div className={styles.at} style={{ left: `${latest.x}%`, top: `${latest.risk}%` }}>
        <Enter at={CT.latest} duration={CD.latestGlow}>
          <div className={styles.hotGlow} />
        </Enter>
      </div>

      {CATEGORIES.map((category, order) =>
        visible.map((point) => {
          const level = point.levels[category];
          if (level === null) return null;
          const hovered = point.back === hoverBack;
          return (
            <div
              key={`${category}:${point.back}`}
              className={styles.at}
              style={{ left: `calc(${point.x}% + ${NUDGE[category]}px)`, top: `${level}%`, opacity: point.alpha }}
            >
              <Enter kind="pop" at={spineAt(point) + CD.spine * MARKERS_AFTER_SPINE + order * CS.marker} duration={CD.markerPop}>
                <CategoryMarker category={category} size={point.back === 0 || hovered ? 13 : 11} filled={hovered} />
              </Enter>
            </div>
          );
        }),
      )}

      {visible.map((point) => (
        <div key={point.back} className={styles.at} style={{ left: `${point.x}%`, top: `${point.risk}%`, opacity: point.alpha }}>
          <Enter kind="popOver" at={lineReaches(point.x)} duration={CD.dotPop}>
            <div className={styles.dot} data-hover={point.back === hoverBack} />
          </Enter>
        </div>
      ))}

      <div className={styles.at} style={{ left: `${latest.x}%`, top: `${latest.risk}%` }}>
        <Enter kind="ringIn" at={CT.latest} duration={CD.latestRing}>
          <div className={styles.ring} />
        </Enter>
      </div>
      <div className={styles.at} style={{ left: `${latest.x}%`, top: `${latest.risk}%` }}>
        <Enter at={CT.latest + CD.latestRing / 2} duration={CD.latestRing}>
          <div className={styles.dashedRing} />
        </Enter>
      </div>

      <div className={styles.axisTagAt} style={{ top: `${latest.risk}%` }}>
        <Enter kind="fromLeft" at={CT.latest + CD.latestRing / 2} duration={CD.tag}>
          <div className={styles.axisTag}>
            <CountUp value={score} format={formatScore} delay={CT.line} duration={CD.line} flash={false} />
          </div>
        </Enter>
      </div>

      {CATEGORIES.map((category, order) => (
        <div
          key={category}
          className={styles.spineLabelAt}
          style={{ left: `calc(${latest.x}% + ${SPINE_LABEL_OFFSET}px)`, top: spineLabelTop(category) }}
        >
          <Enter kind="fromRight" at={CT.latest + CD.latestRing / 2 + order * CS.spineLabel} duration={CD.tag}>
            <div className={styles.spineLabel} style={{ '--category': CATEGORY_COLOR[category] } as CSSProperties}>
              {`${category.charAt(0)} `}
              <CountUp value={levels[category]} format={(v) => v.toFixed(1)} delay={CT.latest} flash={false} />
            </div>
          </Enter>
        </div>
      ))}

      {maxPoint && <ExtremeTag key={`max:${maxPoint.week}`} kind="max" point={maxPoint} value={view.points[view.maxIndex].risk} />}
      {minPoint && <ExtremeTag key={`min:${minPoint.week}`} kind="min" point={minPoint} value={view.points[view.minIndex].risk} />}
    </>
  );
}
