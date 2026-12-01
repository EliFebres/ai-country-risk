'use client';

import { useEffect, useId, useMemo, useRef, useState, type CSSProperties } from 'react';
import { animate } from 'motion/react';
import { D, EASE, sec } from '@/app/lib/worldmap/animation';
import { useLoad, useLoadDelay } from '../LoadContext';
import { cx } from './Label';
import styles from './Sparkline.module.css';

/** The three horizontal gridlines, in viewBox units (0..100). */
const GRIDLINES = [25, 50, 75];

/**
 * A series that glides to its new values: when `target` changes, every point is interpolated
 * from where it is now over the update duration.
 */
function useTweenedSeries(target: number[], reduced: boolean): number[] {
  const [series, setSeries] = useState(target);
  const current = useRef(target);
  useEffect(() => {
    const from = current.current;
    if (reduced || from.length !== target.length || from.every((v, i) => v === target[i])) {
      current.current = target;
      setSeries(target);
      return;
    }
    const controls = animate(0, 1, {
      duration: sec(D.update),
      ease: EASE.count,
      onUpdate: (t) => {
        current.current = target.map((v, i) => from[i] + (v - from[i]) * t);
        setSeries(current.current);
      },
    });
    return () => controls.stop();
  }, [target, reduced]);
  return series;
}

type SparklineProps = {
  /** The values, oldest first; missing ones are skipped. */
  points: (number | null)[];
  /** The values at the bottom and the top of the chart. */
  domain: [number, number];
  /** When the line draws during the load sequence, in ms. */
  at: number;
  className?: string;
};

/**
 * A sparkline: three gridlines, a soft area, a white line and a glowing end dot. The line draws
 * left to right when it appears, and morphs to the new values when the points change.
 */
export function Sparkline({ points, domain, at, className }: SparklineProps) {
  const { started, reduced } = useLoad();
  const delay = useLoadDelay(at);
  const gradientId = useId();
  const values = useMemo(() => points.filter((value): value is number => value !== null && Number.isFinite(value)), [points]);
  const series = useTweenedSeries(values, reduced);
  const [low, high] = domain;
  const span = high > low ? high - low : 1;
  const y = (value: number): number => 100 - ((value - low) / span) * 100;
  const coords = series.map((value, index) => `${((index / (series.length - 1)) * 100).toFixed(2)},${y(value).toFixed(2)}`);
  const line = coords.join(' ');
  const last = series[series.length - 1];

  return (
    <div className={cx(styles.spark, className)} data-started={started} style={{ '--at': `${delay}ms` } as CSSProperties}>
      <svg className={styles.svg} aria-hidden="true" viewBox="0 0 100 100" preserveAspectRatio="none">
        <defs>
          <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="#9fc4ff" stopOpacity=".35" />
            <stop offset="1" stopColor="#9fc4ff" stopOpacity="0" />
          </linearGradient>
        </defs>
        {GRIDLINES.map((grid) => (
          <line key={grid} className={styles.grid} x1="0" y1={grid} x2="100" y2={grid} />
        ))}
        {series.length > 1 && (
          <g className={styles.draw}>
            <polygon className={styles.area} points={`0,100 ${line} 100,100`} fill={`url(#${gradientId})`} />
            <polyline className={styles.line} points={line} />
          </g>
        )}
      </svg>
      {last !== undefined && (
        // A single week has no line, so its dot stands alone in the middle.
        <div className={styles.dot} style={{ top: `${y(last)}%`, left: series.length === 1 ? '50%' : undefined }}>
          <div className={styles.dotGlow} />
        </div>
      )}
    </div>
  );
}
