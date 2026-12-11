'use client';

import { motion } from 'motion/react';
import { D, EASE, sec } from '@/app/lib/worldmap/animation';
import { MISSING } from '@/app/lib/worldmap/format';
import { colorForRisk } from '@/app/lib/worldmap/tokens';
import { useDuration, useLoad, useLoadDelay } from '../LoadContext';
import { Code } from './Code';
import { CountUp } from './CountUp';
import { Label } from './Label';
import styles from './RingGauge.module.css';

/** Gauge geometry in design pixels. */
const SIZE = 56;
const CENTER = SIZE / 2;
const RADIUS = 23;
const CIRCUMFERENCE = 2 * Math.PI * RADIUS;
/** The least share of the ring a scored value draws, so a risk of 0 does not look like a missing one. */
const MIN_ARC = 0.04;

/** Split a display value like `+1.9%` into sign, number and suffix, so the number can count. */
function parseValue(value: string): { prefix: string; amount: number; digits: number; suffix: string } | null {
  const match = /^([+-]?)(\d+(?:\.(\d+))?)(.*)$/.exec(value);
  if (!match) return null;
  return { prefix: match[1], amount: Number(match[2]), digits: match[3]?.length ?? 0, suffix: match[4] };
}

type RingGaugeProps = {
  title: string;
  /** Preformatted value shown in the ring, for example `7.8%`; null shows the dash. */
  value: string | null;
  /** 0..1 share of the ring that is filled, never drawn shorter than `MIN_ARC`; also picks the band color. Null leaves the ring empty. */
  progress: number | null;
  asOf: string | null;
  /** When the arc sweeps during the load sequence, in ms. */
  at: number;
  /** Makes the gauge a button that opens something about its indicator. */
  onOpen?: () => void;
};

/** A ring gauge: a track, an arc that sweeps to `progress` in its band color, the value, a title and a date. */
export function RingGauge({ title, value, progress, asOf, at, onOpen }: RingGaugeProps) {
  const { started } = useLoad();
  const delay = useLoadDelay(at);
  const sweepMs = useDuration(D.gauge);
  const parsed = value === null ? null : parseValue(value);
  const content = (
    <>
      <div className={styles.dial} style={{ width: SIZE, height: SIZE }}>
        <svg className={styles.ring} aria-hidden="true" viewBox={`0 0 ${SIZE} ${SIZE}`} width={SIZE} height={SIZE}>
          <circle className={styles.track} cx={CENTER} cy={CENTER} r={RADIUS} />
          <motion.circle
            className={styles.arc}
            cx={CENTER}
            cy={CENTER}
            r={RADIUS}
            stroke={progress === null ? undefined : colorForRisk(progress)}
            strokeDasharray={`${CIRCUMFERENCE} ${CIRCUMFERENCE}`}
            transform={`rotate(-90 ${CENTER} ${CENTER})`}
            initial={{ strokeDashoffset: CIRCUMFERENCE }}
            animate={{ strokeDashoffset: started && progress !== null ? CIRCUMFERENCE * (1 - Math.max(progress, MIN_ARC)) : CIRCUMFERENCE }}
            transition={{ duration: sec(sweepMs), delay: sec(delay), ease: EASE.count }}
          />
        </svg>
        {/* HTML text, not SVG text, so the number is drawn like the page's other monospaced text. */}
        <div className={styles.value}>
          {parsed || value === null ? (
            <CountUp
              value={parsed ? parsed.amount : null}
              format={(v) => (parsed ? `${parsed.prefix}${v.toFixed(parsed.digits)}${parsed.suffix}` : String(v))}
              delay={delay}
              duration={D.gauge}
              flash={false}
            />
          ) : (
            value
          )}
        </div>
      </div>
      <Label tracking={6} tone="inherit" className={styles.title}>
        {title}
      </Label>
      <Code>{asOf ?? MISSING}</Code>
    </>
  );
  if (!onOpen) return <div className={styles.gauge}>{content}</div>;
  return (
    <button type="button" className={`${styles.gauge} ${styles.button}`} onClick={onOpen} aria-label={`${title}: rank all countries`}>
      {content}
    </button>
  );
}
