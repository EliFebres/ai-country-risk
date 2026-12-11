'use client';

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties } from 'react';
import dynamic from 'next/dynamic';
import { MotionConfig } from 'motion/react';
import { D, timelineVars } from '@/app/lib/worldmap/animation';
import type { WorldSnapshot } from '@/app/lib/worldmap/types';
import { useIdleTour } from '@/app/lib/worldmap/useIdleTour';
import { Atmosphere, Background } from './Background';
import { BottomBar } from './bottom/BottomBar';
import { Header } from './header/Header';
import { takeHandedCountry } from './header/NavTabs';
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

/** The slideshow pans slower than a click does, for a calmer move from country to country. */
const SLIDESHOW_PAN_MS = 5000;
/** The slideshow zooms closer than a click does, in zoom levels past the whole world (a click is 1, the map's limit 2). */
const SLIDESHOW_ZOOM_IN = 1.6;
/** How long after the slideshow's camera sets off the selection follows it, in ms. The pan eases in, so the map
 *  has barely moved before this. */
const SLIDESHOW_SELECT_AFTER_MS = 1800;

/** A parsed /api/world body is a snapshot only when it has a week and the week list. */
function isSnapshot(body: unknown): body is WorldSnapshot {
  return typeof body === 'object' && body !== null && 'run_date' in body && 'weeks' in body;
}

/** One week's snapshot from the server. */
async function fetchWeek(week: string): Promise<WorldSnapshot> {
  const response = await fetch(`/api/world?week=${encodeURIComponent(week)}`);
  if (!response.ok) throw new Error(`GET /api/world answered ${response.status}`);
  const body: unknown = await response.json();
  if (!isSnapshot(body)) throw new Error('GET /api/world answered something other than a snapshot');
  return body;
}

/** Point the address bar at a week without a navigation; the latest week has no `?week=`. */
function writeWeekToUrl(weeks: string[], weekIndex: number) {
  const url = new URL(window.location.href);
  if (weekIndex === weeks.length - 1) url.searchParams.delete('week');
  else url.searchParams.set('week', weeks[weekIndex]);
  window.history.replaceState(window.history.state, '', url);
}

/**
 * The week the picker shows and the snapshot on screen. The picker moves at once; the snapshot
 * follows once the header's sweep has run and the week's data has arrived.
 * A week that fails to load puts the picker back on the week shown.
 */
function useWeek(initial: WorldSnapshot, reduced: boolean) {
  const [snapshot, setSnapshot] = useState(initial);
  const [pickedWeek, setPickedWeek] = useState(() => initial.weeks.indexOf(initial.run_date));
  const [changes, setChanges] = useState(0);
  const cache = useRef(new Map<string, WorldSnapshot>([[initial.run_date, initial]]));
  const shown = useRef(initial);
  shown.current = snapshot;
  const timer = useRef<number | undefined>(undefined);
  /** Only the latest change may land; an earlier one finishing late is ignored. */
  const request = useRef(0);

  const changeWeek = useCallback(
    (weekIndex: number) => {
      const { weeks } = shown.current;
      const week = weeks[weekIndex];
      if (week === undefined) return;
      setPickedWeek(weekIndex);
      setChanges((count) => count + 1);
      writeWeekToUrl(weeks, weekIndex);
      request.current += 1;
      const id = request.current;
      window.clearTimeout(timer.current);
      const sweep = new Promise<void>((resolve) => {
        timer.current = window.setTimeout(resolve, reduced ? 0 : D.weekSweep);
      });
      const cached = cache.current.get(week);
      const data = cached ? Promise.resolve(cached) : fetchWeek(week);
      Promise.all([data, sweep]).then(
        ([next]) => {
          cache.current.set(week, next);
          if (id === request.current) setSnapshot(next);
        },
        (error: unknown) => {
          console.error('Week change failed:', error instanceof Error ? error.message : error);
          if (id !== request.current) return;
          const current = shown.current;
          const index = current.weeks.indexOf(current.run_date);
          setPickedWeek(index);
          writeWeekToUrl(current.weeks, index);
        },
      );
    },
    [reduced],
  );
  useEffect(() => () => window.clearTimeout(timer.current), []);

  return { snapshot, pickedWeek, changes, changeWeek };
}

/** The World Map page: its layers back to front, the week and selection state, and the load sequence.
 *  `initial` is the snapshot for the week in the URL, or the newest. */
export function WorldMapPage({ initial }: { initial: WorldSnapshot }) {
  // The rest of the load sequence waits for the live map's first frame, so the map always leads.
  const [mapReady, setMapReady] = useState(false);
  const onMapReady = useCallback(() => setMapReady(true), []);
  const { clock, load } = useLoadSequence(mapReady);
  useStageScale();
  const fullscreenChanges = useFullscreenChanges();
  /** Map-only mode: the sidebars and the bottom bar tucked away (the header's map-only button). */
  const [mapOnly, setMapOnly] = useState(false);
  const toggleMapOnly = useCallback(() => setMapOnly((on) => !on), []);

  const { snapshot, pickedWeek, changes, changeWeek } = useWeek(initial, load.reduced);

  /** The country the visitor picked; null means the snapshot's own selected country. */
  const [picked, setPicked] = useState<string | null>(null);
  /** The slideshow (the header's play button): while on and the page is left alone, the map tours the countries.
   *  On from the start; choosing a country turns it off, so the page stays there until play is pressed again. */
  const [slideshow, setSlideshow] = useState(true);
  const toggleSlideshow = useCallback(() => setSlideshow((on) => !on), []);
  // Arriving from Country Detail by its tab keeps that page's country; a first load or a reload starts from the default.
  useLayoutEffect(() => {
    const handed = takeHandedCountry();
    if (handed === null) return;
    setPicked(handed);
    setSlideshow(false);
  }, []);
  /** How long the camera takes to reach the picked country; undefined is the usual pan. */
  const [panMs, setPanMs] = useState<number | undefined>(undefined);
  /** The country the slideshow's camera has set off for, until the page's selection follows it; null otherwise. */
  const [heading, setHeading] = useState<string | null>(null);
  const tourTimer = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(tourTimer.current), []);
  /** The visitor picks a country (the map, the lists, the rankings, the header's arrows), which stops the slideshow. */
  const pickCountry = useCallback((iso2: string) => {
    window.clearTimeout(tourTimer.current);
    setHeading(null);
    setPanMs(undefined);
    setPicked(iso2);
    setSlideshow(false);
  }, []);
  const deselect = useCallback(() => {
    window.clearTimeout(tourTimer.current);
    setHeading(null);
    setPicked(null);
  }, []);
  // A picked country the shown week did not rate falls back to the week's own selection.
  const selected = picked !== null && snapshot.details[picked] ? picked : snapshot.selected;
  const detail = selected === null ? null : (snapshot.details[selected] ?? null);

  /** The header's arrows: the country before or after the selected one, by name, wrapping at the ends. */
  const stepCountry = useMemo(() => {
    const order = Object.keys(snapshot.countries).sort((a, b) =>
      snapshot.countries[a].name.localeCompare(snapshot.countries[b].name),
    );
    if (order.length < 2) return undefined;
    return (direction: -1 | 1) => {
      const index = selected === null ? -1 : order.indexOf(selected);
      const start = index === -1 && direction === -1 ? 0 : index;
      pickCountry(order[(start + direction + order.length) % order.length]);
    };
  }, [snapshot.countries, selected, pickCountry]);

  const tourCountries = useMemo(() => Object.keys(snapshot.details), [snapshot.details]);
  /** The slideshow picks a country: the camera sets off at once, and the selection (the sidebar, the marker)
   *  follows once the map is visibly on its way, so the sidebar does not finish before the map has moved. */
  const tourPick = useCallback((iso2: string) => {
    window.clearTimeout(tourTimer.current);
    setPanMs(SLIDESHOW_PAN_MS);
    setHeading(iso2);
    tourTimer.current = window.setTimeout(() => {
      setPicked(iso2);
      setHeading(null);
    }, SLIDESHOW_SELECT_AFTER_MS);
  }, []);
  useIdleTour({ countries: tourCountries, current: selected, onPick: tourPick, enabled: slideshow });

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
              clock={clock}
              countries={snapshot.countries}
              selected={selected}
              focus={heading ?? picked}
              focusPanMs={panMs}
              focusZoomIn={panMs === undefined ? undefined : SLIDESHOW_ZOOM_IN}
              onSelect={pickCountry}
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
                  onStepCountry={stepCountry}
                  weekPicker={<WeekPicker weeks={snapshot.weeks} weekIndex={pickedWeek} onChange={changeWeek} />}
                  sweepKey={changes ? String(changes) : undefined}
                  mapOnly={{ active: mapOnly, onToggle: toggleMapOnly }}
                  slideshow={{ active: slideshow, onToggle: toggleSlideshow }}
                />
              }
            >
              <CountryPanel
                detail={detail}
                runDate={snapshot.run_date}
                ratedCount={snapshot.header.coverage.rated}
                details={snapshot.details}
                onSelect={pickCountry}
                slowSwap={panMs !== undefined}
              />
              <WorldPanel
                world={snapshot.world}
                countries={snapshot.countries}
                details={snapshot.details}
                runDate={snapshot.run_date}
                weeks={snapshot.weeks}
                selected={selected}
                selectedLevels={detail?.categories ?? null}
                onSelect={pickCountry}
              />
              <BottomBar data={snapshot.bottom} clock={clock} />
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
