'use client';

import { useEffect, useRef, type CSSProperties, type MouseEvent } from 'react';
import { motion } from 'motion/react';
import { D, EASE, sec } from '@/app/lib/worldmap/animation';
import { colorForRisk } from '@/app/lib/worldmap/tokens';
import { deltaTone, formatDelta, formatScore } from '@/app/lib/worldmap/format';
import type { CountrySummary } from '@/app/lib/worldmap/types';
import { Code } from '../ui/Code';
import { useDuration } from '../LoadContext';
import { CountUp } from '../ui/CountUp';
import { Label } from '../ui/Label';
import styles from './Marker.module.css';

/** Marker geometry in design pixels. */
const SIZE = 26;
const CENTER = SIZE / 2;
const RING_RADIUS = 11;
const RING_WIDTH = 4;
const DISC_RADIUS = 9;
const CIRCUMFERENCE = 2 * Math.PI * RING_RADIUS;

type MarkerProps = {
  iso2: string;
  country: CountrySummary;
  selected: boolean;
  /** The map has been revealed; the marker may pop in. */
  revealed: boolean;
  /** When this marker pops, in ms after the reveal (west to east). */
  delay: number;
  /** Position in the west to east order; offsets the idle pulse so markers never pulse together. */
  index: number;
  onSelect: (iso2: string) => void;
};

/** One country's risk ring: an arc filled clockwise to the score in the band color, around the score.
 *  It links to the detail page, but a plain click selects the country instead. */
export function Marker({ iso2, country, selected, revealed, delay, index, onSelect }: MarkerProps) {
  const color = colorForRisk(country.score);
  /** After the first pop, later animations (updates) start at once. */
  const landed = useRef(false);
  const wait = landed.current ? 0 : delay;
  useEffect(() => {
    if (revealed) landed.current = true;
  }, [revealed]);

  const arcMs = useDuration(D.markerArc);

  const onClick = (event: MouseEvent) => {
    // Modified clicks keep the browser's link behaviour (new tab and so on).
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.button !== 0) return;
    event.preventDefault();
    event.stopPropagation();
    onSelect(iso2);
  };

  return (
    <a
      className={styles.marker}
      href={`/country/${iso2}`}
      aria-label={`${country.name}, risk ${formatScore(country.score)}${country.uninvestable ? ', uninvestable' : ''}`}
      data-band={country.band}
      data-selected={selected}
      data-revealed={revealed}
      style={{ '--color': color, '--wait': `${wait}ms`, '--i': index } as CSSProperties}
      onClick={onClick}
    >
      <span className={styles.body}>
        <motion.span
          className={styles.pop}
          initial={{ scale: 0 }}
          animate={revealed ? { scale: [0, 1.15, 1] } : { scale: 0 }}
          transition={{ duration: sec(D.markerPop), delay: sec(wait), times: [0, 0.6, 1], ease: 'easeOut' }}
        >
          {/* One ripple on load and one each time the band changes (the key remounts it). */}
          <span key={country.band} className={styles.ripple} />
          <span className={styles.pulse} />
          {selected && (
            <>
              <span className={styles.selectedRing} />
              <span className={styles.selectedDash} />
              <span className={styles.selectedRipple} />
            </>
          )}
          <svg className={styles.ring} aria-hidden="true" viewBox={`0 0 ${SIZE} ${SIZE}`} width={SIZE} height={SIZE}>
            <circle className={styles.track} cx={CENTER} cy={CENTER} r={RING_RADIUS} strokeWidth={RING_WIDTH} />
            <motion.circle
              className={styles.arc}
              cx={CENTER}
              cy={CENTER}
              r={RING_RADIUS}
              strokeWidth={RING_WIDTH}
              strokeDasharray={`${CIRCUMFERENCE} ${CIRCUMFERENCE}`}
              transform={`rotate(-90 ${CENTER} ${CENTER})`}
              initial={{ strokeDashoffset: CIRCUMFERENCE }}
              animate={{ strokeDashoffset: revealed ? CIRCUMFERENCE * (1 - country.score) : CIRCUMFERENCE }}
              transition={{ duration: sec(arcMs), delay: sec(wait), ease: EASE.count }}
            />
            <circle className={styles.disc} cx={CENTER} cy={CENTER} r={DISC_RADIUS} />
            <text className={styles.score} x={CENTER} y={CENTER}>
              <CountUp
                value={country.score}
                format={formatScore}
                start={revealed}
                delay={wait}
                duration={D.markerArc}
                flash={false}
                svg
              />
            </text>
          </svg>
        </motion.span>
        <span className={styles.tooltip} role="tooltip">
          <Label size={10} tracking={12} tone="bright">
            {country.name}
          </Label>
          <Code size={10} tone="mid" plain>
            {formatScore(country.score)}
          </Code>
          <Code size={10} tone={deltaTone(country.delta)} plain>
            {formatDelta(country.delta)}
          </Code>
          {country.uninvestable && (
            <Code size={9} tone="high">
              Uninvestable
            </Code>
          )}
        </span>
      </span>
    </a>
  );
}
