'use client';

import { STAGGER } from '@/app/lib/worldmap/animation';
import type { Gauge } from '@/app/lib/worldmap/types';
import { RingGauge } from '../ui/RingGauge';
import styles from './EconomicGauges.module.css';

type EconomicGaugesProps = {
  gauges: Gauge[];
  at: number;
  /** Called with a gauge's place in the row when it is clicked. */
  onOpen?: (index: number) => void;
};

/** The row of economic indicator ring gauges. */
export function EconomicGauges({ gauges, at, onOpen }: EconomicGaugesProps) {
  return (
    <div className={styles.row}>
      {gauges.map((gauge, index) => (
        <RingGauge
          key={gauge.title}
          title={gauge.title}
          value={gauge.value}
          progress={gauge.progress}
          asOf={gauge.as_of}
          at={at + index * STAGGER.gauge}
          onOpen={onOpen && (() => onOpen(index))}
        />
      ))}
    </div>
  );
}
