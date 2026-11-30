'use client';

import { useMemo, useState, type CSSProperties } from 'react';
import dynamic from 'next/dynamic';
import { MotionConfig } from 'motion/react';
import { timelineVars } from '@/app/lib/worldmap/animation';
import { getCountryDetail, getWorldSnapshot, LATEST_WEEK_INDEX } from '@/app/lib/worldmap/data';
import type { WorldSnapshot } from '@/app/lib/worldmap/types';
import { Atmosphere, Background } from './Background';
import { BottomBar } from './bottom/BottomBar';
import { Header } from './header/Header';
import { WeekPicker } from './header/WeekPicker';
import { CountryPanel } from './left/CountryPanel';
import { LoadProvider } from './LoadContext';
import { WorldPanel } from './right/WorldPanel';
import { Stage, useStageScale } from './Stage';
import { UiLayer } from './UiLayer';
import { useLoadSequence } from './useLoadSequence';
import styles from './WorldMapPage.module.css';

/** MapLibre needs the browser (WebGL, window), so the map layer never renders on the server. */
const MapLayer = dynamic(() => import('./map/MapLayer'), { ssr: false });

/** The load timeline as CSS custom properties, for the CSS-driven animations. */
const TIMELINE_STYLE = timelineVars() as CSSProperties;

/**
 * The World Map page: its layers back to front (background, map, glows and grid, UI), the
 * week and selection state, and the load sequence.
 *
 * @param initial - The snapshot the page opens on (the newest week).
 */
export function WorldMapPage({ initial }: { initial: WorldSnapshot }) {
  const { flags, load } = useLoadSequence();
  useStageScale();

  const [weekIndex, setWeekIndex] = useState(LATEST_WEEK_INDEX);
  const snapshot = useMemo(
    () => (weekIndex === LATEST_WEEK_INDEX ? initial : getWorldSnapshot(weekIndex)),
    [initial, weekIndex],
  );
  /** The country the visitor picked; null means the snapshot's own selected country. */
  const [picked, setPicked] = useState<string | null>(null);
  const selected = picked ?? snapshot.selected;
  const detail = useMemo(
    () => (selected === snapshot.selected ? snapshot.selected_detail : getCountryDetail(selected, weekIndex)),
    [snapshot, selected, weekIndex],
  );

  return (
    <MotionConfig reducedMotion={load.reduced ? 'always' : 'never'}>
      <LoadProvider value={load}>
        <div className={styles.page} style={TIMELINE_STYLE} data-idle={load.idle ? 'run' : 'off'}>
          <Stage>
            <Background />
          </Stage>
          <MapLayer clock={flags.clock} countries={snapshot.countries} selected={selected} onSelect={setPicked} />
          <Stage overlay>
            <Atmosphere />
            <UiLayer
              header={
                <Header
                  info={snapshot.header}
                  active="map"
                  detailIso2={selected}
                  weekPicker={<WeekPicker weeks={snapshot.weeks} weekIndex={weekIndex} onChange={setWeekIndex} />}
                  sweepKey={weekIndex === LATEST_WEEK_INDEX ? undefined : snapshot.run_date}
                />
              }
            >
              <CountryPanel detail={detail} runDate={snapshot.run_date} ratedCount={snapshot.header.coverage.rated} />
              <WorldPanel
                world={snapshot.world}
                countries={snapshot.countries}
                runDate={snapshot.run_date}
                selected={selected}
                onSelect={setPicked}
              />
              <BottomBar data={snapshot.bottom} />
            </UiLayer>
          </Stage>
        </div>
      </LoadProvider>
    </MotionConfig>
  );
}
