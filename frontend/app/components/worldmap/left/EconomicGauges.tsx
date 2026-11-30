'use client';

import type { Gauge } from '@/app/lib/worldmap/types';
import { RingGauge } from '../ui/RingGauge';
import styles from './EconomicGauges.module.css';

/** Gap between the gauges' sweeps, in ms. */
const GAUGE_STAGGER = 60;

/** The row of economic indicator ring gauges. */
export function EconomicGauges({ gauges, at }: { gauges: Gauge[]; at: number }) {
  return (
    <div className={styles.row}>
      {gauges.map((gauge, index) => (
        <RingGauge
          key={gauge.title}
          title={gauge.title}
          value={gauge.value}
          progress={gauge.progress}
          asOf={gauge.as_of}
          at={at + index * GAUGE_STAGGER}
        />
      ))}
    </div>
  );
}
