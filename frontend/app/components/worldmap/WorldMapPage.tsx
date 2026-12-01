'use client';

import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties } from 'react';
import dynamic from 'next/dynamic';
import { MotionConfig } from 'motion/react';
import { D, timelineVars } from '@/app/lib/worldmap/animation';
import { getCountryDetail, getWorldSnapshot, LATEST_WEEK_INDEX } from '@/app/lib/worldmap/data';
import type { WorldSnapshot } from '@/app/lib/worldmap/types';
import { Atmosphere, Background } from './Background';
import { BottomBar } from './bottom/BottomBar';
import { Header } from './header/Header';
import { WeekPicker } from './header/WeekPicker';
import { CountryPanel } from './left/CountryPanel';
import { LoadProvider } from './LoadContext';
import { MapFrame } from './map/MapFrame';
import { MapOnlyProvider } from './MapOnlyContext';
import { NarrowScreenGate } from './NarrowScreenGate';
import { ModalRoot } from './ui/ModalRoot';
import { WorldPanel } from './right/WorldPanel';
import { Stage, useFullscreenChanges, useStageScale } from './Stage';
import { UiLayer } from './UiLayer';
import { useLoadSequence } from './useLoadSequence';
import styles from './WorldMapPage.module.css';

/** MapLibre needs the browser (WebGL, window), so the map layer never renders on the server. */
const MapLayer = dynamic(() => import('./map/MapLayer'), { ssr: false });

/** The load timeline as CSS custom properties, for the CSS-driven animations. */
const TIMELINE_STYLE = timelineVars() as CSSProperties;

/**
 * The week the picker shows and the week whose data is on screen. The data follows the picker
 * after the header's sweep has run (ANIMATION_SPEC section 3, week picker change).
 */
function useWeek(reduced: boolean) {
  const [pickedWeek, setPickedWeek] = useState(LATEST_WEEK_INDEX);
  const [shownWeek, setShownWeek] = useState(LATEST_WEEK_INDEX);
  const [changes, setChanges] = useState(0);
  const timer = useRef<number | undefined>(undefined);

  const changeWeek = useCallback(
    (weekIndex: number) => {
      setPickedWeek(weekIndex);
      setChanges((count) => count + 1);
      window.clearTimeout(timer.current);
      timer.current = window.setTimeout(() => setShownWeek(weekIndex), reduced ? 0 : D.weekSweep);
    },
    [reduced],
  );
  useEffect(() => () => window.clearTimeout(timer.current), []);

  return { pickedWeek, shownWeek, changes, changeWeek };
}

/**
 * The World Map page: its layers back to front (background, map, glows and grid, UI), the
 * week and selection state, and the load sequence.
 *
 * @param initial - The snapshot the page opens on (the newest week).
 */
export function WorldMapPage({ initial }: { initial: WorldSnapshot }) {
  /**
   * The live map has drawn its first frame. The map's sweep has been running since the first paint
   * (MapFrame); the rest of the load sequence starts here, so the map always leads.
   */
  const [mapReady, setMapReady] = useState(false);
  const onMapReady = useCallback(() => setMapReady(true), []);
  const { flags, load } = useLoadSequence(mapReady);
  useStageScale();
  const fullscreenChanges = useFullscreenChanges();
  /** Map-only mode: the sidebars and the bottom bar tucked away (the header's map-only button). */
  const [mapOnly, setMapOnly] = useState(false);
  const toggleMapOnly = useCallback(() => setMapOnly((on) => !on), []);

  const { pickedWeek, shownWeek, changes, changeWeek } = useWeek(load.reduced);
  const snapshot = useMemo(
    () => (shownWeek === LATEST_WEEK_INDEX ? initial : getWorldSnapshot(shownWeek)),
    [initial, shownWeek],
  );

  /** The country the visitor picked; null means the snapshot's own selected country. */
  const [picked, setPicked] = useState<string | null>(null);
  const deselect = useCallback(() => setPicked(null), []);
  const selected = picked ?? snapshot.selected;
  const detail = useMemo(
    () => (selected === snapshot.selected ? snapshot.selected_detail : getCountryDetail(selected, shownWeek)),
    [snapshot, selected, shownWeek],
  );

  return (
    <MotionConfig reducedMotion={load.reduced ? 'always' : 'never'}>
      <LoadProvider value={load}>
        <MapOnlyProvider value={mapOnly}>
        <div className={styles.page} style={TIMELINE_STYLE} data-idle={load.idle ? 'run' : 'off'} data-reduced={load.reduced} suppressHydrationWarning>
          <Stage>
            <Background />
          </Stage>
          <MapFrame liveReady={mapReady}>
            <MapLayer
              clock={flags.clock}
              countries={snapshot.countries}
              selected={selected}
              focus={picked}
              onSelect={setPicked}
              onDeselect={deselect}
              onReady={onMapReady}
            />
          </MapFrame>
          <Stage overlay breath={fullscreenChanges}>
            <Atmosphere />
            <UiLayer
              header={
                <Header
                  info={snapshot.header}
                  active="map"
                  detailIso2={selected}
                  weekPicker={<WeekPicker weeks={snapshot.weeks} weekIndex={pickedWeek} onChange={changeWeek} />}
                  sweepKey={changes ? String(changes) : undefined}
                  mapOnly={{ active: mapOnly, onToggle: toggleMapOnly }}
                />
              }
            >
              <CountryPanel detail={detail} runDate={snapshot.run_date} ratedCount={snapshot.header.coverage.rated} />
              <WorldPanel
                world={snapshot.world}
                countries={snapshot.countries}
                runDate={snapshot.run_date}
                selected={selected}
                selectedLevels={detail.categories}
                onSelect={setPicked}
              />
              <BottomBar data={snapshot.bottom} clock={flags.clock} />
            </UiLayer>
            <ModalRoot />
          </Stage>
          <NarrowScreenGate />
        </div>
        </MapOnlyProvider>
      </LoadProvider>
    </MotionConfig>
  );
}
