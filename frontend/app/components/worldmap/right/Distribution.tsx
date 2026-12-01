'use client';

import { useMemo, type CSSProperties } from 'react';
import { formatScore } from '@/app/lib/worldmap/format';
import { BAND_COLOR } from '@/app/lib/worldmap/tokens';
import type { CountrySummary, RiskBand } from '@/app/lib/worldmap/types';
import { useLoad, useLoadDelay } from '../LoadContext';
import { Code } from '../ui/Code';
import { CountUp } from '../ui/CountUp';
import styles from './Distribution.module.css';

const AXIS = ['0', '0.25', '0.50', '0.75', '1.0'];
const BANDS: { band: RiskBand; label: string }[] = [
  { band: 'low', label: 'LOW' },
  { band: 'elev', label: 'ELEVATED' },
  { band: 'high', label: 'HIGH' },
];
const wholeNumber = (value: number): string => String(Math.round(value));

type DistributionProps = {
  /** Every rated country, by ISO2: one tick each. */
  countries: Record<string, CountrySummary>;
  /** The world mean (the white marker); null hides the marker. */
  mean: number | null;
  /** How many countries are in each band. */
  bands: Record<RiskBand, number>;
  /** ISO2 of the selected country, marked on the strip and under the band bar; null when none. */
  selected: string | null;
  /** When the ticks start rising during the load sequence, in ms. */
  at: number;
};

/** Beyond these scores the selected country's code sits on the inner side of its marker. */
const LABEL_FLIP = { low: 0.1, high: 0.9 } as const;

/**
 * Where a score falls in the ranking of all scores, 0..1 from lowest to highest: the share of
 * countries below it, counting ties as half. The band bar is the same ranking split by band.
 */
function rankShare(score: number, countries: Record<string, CountrySummary>): number {
  const scores = Object.values(countries).map((country) => country.score);
  const below = scores.filter((s) => s < score).length;
  const ties = scores.filter((s) => s === score).length;
  return (below + ties / 2) / scores.length;
}

/**
 * The distribution of scores: one tick per country on a 0..1 strip with the mean marked, the
 * axis, and a bar split by band with its counts. The selected country is marked on the strip
 * (a line at its score, with its code) and under the band bar (a caret at its place in the
 * ranking), and its band's count is lit. Everything glides to its new place on updates.
 */
export function Distribution({ countries, mean, bands, selected, at }: DistributionProps) {
  const { started } = useLoad();
  const delay = useLoadDelay(at);
  const pick = selected === null ? undefined : countries[selected];
  /** The code sits on the side away from the mean (and away from the strip's ends). */
  const labelOnLeft = pick
    ? pick.score > LABEL_FLIP.high || (mean !== null && pick.score < mean && pick.score > LABEL_FLIP.low)
    : false;
  /** Left to right order of the ticks, which staggers their rise. Fixed after the first render. */
  const order = useMemo(() => {
    const sorted = Object.keys(countries).sort((a, b) => countries[a].score - countries[b].score);
    return new Map(sorted.map((iso2, index) => [iso2, index]));
    // The stagger belongs to the load; later updates must not reshuffle it.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div className={styles.block} data-started={started} style={{ '--at': `${delay}ms` } as CSSProperties}>
      <div className={styles.strip}>
        {Object.entries(countries).map(([iso2, country]) => (
          <div
            key={iso2}
            className={styles.tick}
            style={
              {
                left: `${country.score * 100}%`,
                background: BAND_COLOR[country.band],
                '--i': order.get(iso2) ?? 0,
              } as CSSProperties
            }
          />
        ))}
        {mean !== null && (
          <div className={styles.mean} style={{ left: `${mean * 100}%` }}>
            <div className={styles.meanLine}>
              <div className={styles.meanGlow} />
            </div>
            <Code size={8} className={styles.meanLabel}>
              Mean
            </Code>
          </div>
        )}
        {pick && (
          <div
            className={styles.selected}
            style={{ left: `${pick.score * 100}%` }}
            data-label={labelOnLeft ? 'left' : 'right'}
            aria-label={`${pick.name}, ${formatScore(pick.score)}`}
          >
            <div className={styles.selectedLine} />
            <Code size={8} tone="blue" plain className={styles.selectedLabel}>
              {selected}
            </Code>
          </div>
        )}
      </div>
      <div className={styles.spread}>
        {AXIS.map((mark) => (
          <Code key={mark}>{mark}</Code>
        ))}
      </div>
      <div className={styles.bandBar}>
        {BANDS.map(({ band }, index) => (
          <div
            key={band}
            className={styles.segment}
            style={{ flexGrow: bands[band], background: BAND_COLOR[band], '--i': index } as CSSProperties}
          />
        ))}
        {pick && <div className={styles.caret} style={{ left: `${rankShare(pick.score, countries) * 100}%` }} />}
      </div>
      <div className={styles.spread}>
        {BANDS.map(({ band, label }) => (
          <Code key={band} tone={pick?.band === band ? 'bright' : 'mid'} className={styles.count}>
            {`${label} `}
            <CountUp value={bands[band]} format={wholeNumber} delay={at} flash={false} />
          </Code>
        ))}
      </div>
    </div>
  );
}
