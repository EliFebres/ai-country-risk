'use client';

import { useEffect, useState, type CSSProperties } from 'react';
import type { Category, RiskState } from '@/app/lib/worldmap/types';
import { CD, CT } from '@/app/lib/country/animation';
import type { CountrySnapshot, PulseState } from '@/app/lib/country/types';
import { useLoad, useLoadDelay } from '../../worldmap/LoadContext';
import { Label } from '../../worldmap/ui/Label';
import { StateLegend } from '../../worldmap/ui/StateLegend';
import { Enter } from '../Enter';
import { Composition } from './Composition';
import { Membrane } from './Membrane';
import styles from './RiskPulse.module.css';

/** The legend's name for each pulse state. */
const LEGEND_STATE: Record<PulseState, RiskState> = { low: 'calm', medium: 'active', high: 'chaotic' };

type RiskPulseProps = {
  /** The categories, in row order. */
  categories: Category[];
  pulse: CountrySnapshot['pulse'];
  /** A state forced from the URL (`?state=`); null follows the data. */
  forcedState: PulseState | null;
  /** Freeze the sphere once the load sequence has landed (`?still=1`). */
  frozen: boolean;
  /** A category whose composition marker pulses once, with a counter that changes per pulse. */
  pulseMarker: { category: Category; count: number } | null;
};

/**
 * The sphere being shown and, while the state changes, the one fading out under it
 * (ANIMATION_SPEC section 2, risk state change).
 */
function useCrossfade(state: PulseState, reduced: boolean): { current: PulseState; leaving: PulseState | null } {
  const [shown, setShown] = useState<{ current: PulseState; leaving: PulseState | null }>({ current: state, leaving: null });
  useEffect(() => {
    if (state === shown.current) return;
    setShown({ current: state, leaving: reduced ? null : shown.current });
    if (reduced) return;
    const timer = window.setTimeout(() => setShown({ current: state, leaving: null }), CD.stateFade);
    return () => window.clearTimeout(timer);
    // Only a new state starts a crossfade.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state, reduced]);
  return shown;
}

/**
 * The Risk Pulse: a wireframe sphere whose color and motion follow the risk state (calm, active
 * or chaotic), with the state legend above it and the score composition under it.
 */
export function RiskPulse({ categories, pulse, forcedState, frozen, pulseMarker }: RiskPulseProps) {
  const { reduced } = useLoad();
  const state = forcedState ?? pulse.state;
  const { current, leaving } = useCrossfade(state, reduced);
  const pulseAt = useLoadDelay(CT.pulse);
  return (
    <div className={styles.pulse}>
      <Enter className={styles.head} at={CT.pulse} duration={CD.fade}>
        <Label>Risk pulse // live state</Label>
        <StateLegend lit={LEGEND_STATE[state]} />
      </Enter>

      <div className={styles.sphereBox} style={{ '--pulse-at': `${pulseAt}ms` } as CSSProperties}>
        {leaving && (
          <div key={leaving} className={`${styles.sphere} ${styles.leaving}`}>
            <Membrane state={leaving} frozen={frozen} />
          </div>
        )}
        <div key={current} className={`${styles.sphere} ${leaving ? styles.arriving : ''}`}>
          <Membrane state={current} frozen={frozen} />
        </div>
      </div>

      <Composition categories={categories} pulse={pulse} at={CT.pulse + CD.halo} pulseMarker={pulseMarker} />
    </div>
  );
}
