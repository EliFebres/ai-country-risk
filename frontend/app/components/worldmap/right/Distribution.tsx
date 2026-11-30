'use client';

import { useMemo, type CSSProperties } from 'react';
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
  /** The world mean (the white marker). */
  mean: number;
  /** How many countries are in each band. */
  bands: Record<RiskBand, number>;
  /** When the ticks start rising during the load sequence, in ms. */
  at: number;
};

/**
 * The distribution of scores: one tick per country on a 0..1 strip with the mean marked, the
 * axis, and a bar split by band with its counts. Ticks glide to their new place on updates.
 */
export function Distribution({ countries, mean, bands, at }: DistributionProps) {
  const { started } = useLoad();
  const delay = useLoadDelay(at);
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
        <div className={styles.mean} style={{ left: `${mean * 100}%` }}>
          <div className={styles.meanLine}>
            <div className={styles.meanGlow} />
          </div>
          <Code size={8} className={styles.meanLabel}>
            Mean
          </Code>
        </div>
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
      </div>
      <div className={styles.spread}>
        {BANDS.map(({ band, label }) => (
          <Code key={band} tone="mid">
            {`${label} `}
            <CountUp value={bands[band]} format={wholeNumber} delay={at} flash={false} />
          </Code>
        ))}
      </div>
    </div>
  );
}
