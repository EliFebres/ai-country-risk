'use client';

import { useId, type CSSProperties } from 'react';
import { CATEGORIES } from '@/app/lib/worldmap/tokens';
import { CD, CT } from '@/app/lib/country/animation';
import { useLoad } from '../../worldmap/LoadContext';
import { cx } from '../../worldmap/ui/Label';
import { isOnPlot } from './ChartFrame';
import { SPINE_OVERSHOOT, type Plotted } from './useChartScale';
import styles from './ChartLayers.module.css';

/** Half the width of the latest-week band, in plot percent. */
const BAND_HALF_WIDTH = 2.4;
/** The line and area are clipped this far left of the plot, so weeks sliding in do not cross the axis. */
const CLIP_LEFT = -0.6;

type ChartLayersProps = {
  /** The weeks to draw, oldest first. */
  plotted: Plotted[];
  /** Weeks back of the hovered week, if any; its spine turns white. */
  hoverBack: number | null;
};

/** When the risk line reaches a horizontal position during the load sequence, in ms. */
export const lineReaches = (x: number): number => CT.line + (CD.line * Math.max(0, x)) / 100;

/** The highest and lowest of a week's drawn positions (smaller is higher on screen). */
export function extent(point: Plotted): { top: number; bottom: number } {
  const ys = [point.risk, ...CATEGORIES.flatMap((category) => point.levels[category] ?? [])];
  return { top: Math.min(...ys), bottom: Math.max(...ys) };
}

/**
 * The chart's stretched SVG layer, back to front: the latest-week band, the area under the risk
 * line, one spine per week, the crosshair from the latest point, the glow pass and the risk
 * line. Strokes do not scale, so the layer fills any cell without distorting line widths.
 */
export function ChartLayers({ plotted, hoverBack }: ChartLayersProps) {
  const id = useId().replace(/:/g, '');
  const { landed } = useLoad();
  const latest = plotted[plotted.length - 1];
  /** After the load sequence everything new appears at once. */
  const at = (ms: number): string => `${landed ? 0 : ms}ms`;
  if (!latest) return null;
  // A single week is a point: no line and no area under it.
  const hasLine = plotted.length > 1;
  const line = plotted.map((point) => `${point.x.toFixed(2)},${point.risk.toFixed(2)}`).join(' ');
  const area = `${plotted[0].x.toFixed(2)},100 ${line} ${latest.x.toFixed(2)},100`;

  return (
    <svg
      className={styles.layers}
      aria-hidden="true"
      viewBox="0 0 100 100"
      preserveAspectRatio="none"
      style={{ '--line-at': at(CT.line), '--latest-at': at(CT.latest) } as CSSProperties}
    >
      <defs>
        <linearGradient id={`${id}-fill`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#9fc4ff" stopOpacity=".32" />
          <stop offset=".6" stopColor="#4f8fe6" stopOpacity=".08" />
          <stop offset="1" stopColor="#4f8fe6" stopOpacity="0" />
        </linearGradient>
        <linearGradient id={`${id}-band`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#9fc4ff" stopOpacity=".14" />
          <stop offset="1" stopColor="#9fc4ff" stopOpacity="0" />
        </linearGradient>
        <filter id={`${id}-glow`} x="-10%" y="-10%" width="120%" height="120%">
          <feGaussianBlur stdDeviation=".7" />
        </filter>
        <clipPath id={`${id}-reveal`}>
          <rect className={styles.reveal} x={CLIP_LEFT} y={-50} width={100 - CLIP_LEFT + 4} height={200} />
        </clipPath>
        <clipPath id={`${id}-reveal-glow`}>
          <rect className={cx(styles.reveal, styles.revealGlow)} x={CLIP_LEFT} y={-50} width={100 - CLIP_LEFT + 4} height={200} />
        </clipPath>
        {plotted.map((point) => {
          const { top, bottom } = extent(point);
          const white = point.back === 0 || point.back === hoverBack;
          const color = white ? '#ffffff' : '#9fc4ff';
          const opacity = white ? 0.95 : 0.75;
          return (
            <linearGradient
              key={point.back}
              id={`${id}-spine-${point.back}`}
              gradientUnits="userSpaceOnUse"
              x1="0"
              x2="0"
              y1={top - SPINE_OVERSHOOT}
              y2={bottom + SPINE_OVERSHOOT}
            >
              <stop offset="0" stopColor={color} stopOpacity="0" />
              <stop offset=".2" stopColor={color} stopOpacity={opacity} />
              <stop offset=".8" stopColor={color} stopOpacity={opacity} />
              <stop offset="1" stopColor={color} stopOpacity="0" />
            </linearGradient>
          );
        })}
      </defs>

      <rect className={styles.band} x={latest.x - BAND_HALF_WIDTH} y={0} width={BAND_HALF_WIDTH * 2} height={100} fill={`url(#${id}-band)`} />

      {hasLine && (
        <g clipPath={`url(#${id}-reveal)`}>
          <polygon points={area} fill={`url(#${id}-fill)`} />
        </g>
      )}

      {plotted.filter(isOnPlot).map((point) => {
        const { top, bottom } = extent(point);
        const y1 = top - SPINE_OVERSHOOT;
        const y2 = bottom + SPINE_OVERSHOOT;
        return (
          <g key={point.back} opacity={point.alpha}>
            <line
              className={cx(styles.spine, point.back === 0 && styles.spineLatest)}
              x1={point.x}
              x2={point.x}
              y1={y1}
              y2={y2}
              stroke={`url(#${id}-spine-${point.back})`}
              strokeWidth={point.back === 0 ? 1.4 : 1}
              vectorEffect="non-scaling-stroke"
              style={
                {
                  '--at': at(lineReaches(point.x) + CD.spineLag),
                  '--origin': `${(((point.risk - y1) / (y2 - y1)) * 100).toFixed(1)}%`,
                } as CSSProperties
              }
            />
          </g>
        );
      })}

      {/* The crosshair runs toward the latest point, so its dashes march that way when idle. */}
      <line className={cx(styles.cross, styles.crossH)} x1={0} x2={latest.x} y1={latest.risk} y2={latest.risk} vectorEffect="non-scaling-stroke" />
      <line className={cx(styles.cross, styles.crossV)} x1={latest.x} x2={latest.x} y1={100} y2={latest.risk} vectorEffect="non-scaling-stroke" />

      {hasLine && (
        <>
          <g clipPath={`url(#${id}-reveal-glow)`}>
            <polyline className={styles.glow} points={line} filter={`url(#${id}-glow)`} vectorEffect="non-scaling-stroke" />
          </g>
          <g clipPath={`url(#${id}-reveal)`}>
            <polyline className={styles.line} points={line} vectorEffect="non-scaling-stroke" />
          </g>
        </>
      )}
    </svg>
  );
}
