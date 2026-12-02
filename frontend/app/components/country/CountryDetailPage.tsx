'use client';

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type RefObject } from 'react';
import { useRouter } from 'next/navigation';
import { MotionConfig } from 'motion/react';
import { D } from '@/app/lib/worldmap/animation';
import type { Category, WorldSnapshot } from '@/app/lib/worldmap/types';
import { CT, countryTimelineVars } from '@/app/lib/country/animation';
import { textScales } from '@/app/lib/country/scale';
import type { CountryNeighbours, CountrySnapshot } from '@/app/lib/country/types';
import { Atmosphere, Background } from '../worldmap/Background';
import { Header } from '../worldmap/header/Header';
import { WeekPicker } from '../worldmap/header/WeekPicker';
import { LoadProvider } from '../worldmap/LoadContext';
import { NarrowScreenGate } from '../worldmap/NarrowScreenGate';
import { Stage, useFullscreenChanges, useStageScale } from '../worldmap/Stage';
import { Code } from '../worldmap/ui/Code';
import { useLoadSequence } from '../worldmap/useLoadSequence';
import pageStyles from '../worldmap/WorldMapPage.module.css';
import { BriefPanel } from './brief/BriefPanel';
import { Cell } from './Cell';
import { RiskChart } from './chart/RiskChart';
import { Enter } from './Enter';
import { ArticleFeed } from './feed/ArticleFeed';
import { KeyInputs } from './inputs/KeyInputs';
import { RiskPulse } from './pulse/RiskPulse';
import styles from './CountryDetailPage.module.css';

/** The load timeline as CSS custom properties, for the CSS-driven animations. */
const TIMELINE_STYLE = countryTimelineVars() as CSSProperties;

/** Weeks the header's picker offers: the same sixteen as the World Map's. */
const PICKER_WEEKS = 16;

type CountryDetailPageProps = {
  /** ISO2 from the route, upper case. */
  iso2: string;
  /** The snapshot the page opens on; null when the country is not rated. */
  initial: CountrySnapshot | null;
  /** Every week of the country up to the latest, oldest first, whichever week the page opens on. */
  weeks: string[];
  /** Title, coverage, model and repository link for the header of a country that is not rated. */
  info: WorldSnapshot['header'];
  /** The countries the header's arrows lead to; null when there is no other rated country. */
  neighbours: CountryNeighbours | null;
};

/** The page's URL for a week: no `?week=` for the latest. */
function weekUrl(week: string, latest: string | undefined): string {
  const url = new URL(window.location.href);
  if (week === latest) url.searchParams.delete('week');
  else url.searchParams.set('week', week);
  return url.toString();
}

/** One week of a country from the route handler; null when it is not rated that week or the read fails. */
async function fetchWeek(iso2: string, week: string, signal: AbortSignal): Promise<CountrySnapshot | null> {
  const response = await fetch(`/api/country/${iso2}?week=${week}`, { signal });
  if (!response.ok) return null;
  const snapshot = (await response.json()) as CountrySnapshot;
  // A country not rated that week comes back on its last earlier week, which is not the one picked.
  return snapshot.run_date === week ? snapshot : null;
}

/**
 * The week the picker shows and the snapshot on screen; the data follows once the header's sweep has run and the week has arrived.
 * A week that cannot be read leaves the data as it is and puts the picker back.
 */
function useWeek(iso2: string, initial: CountrySnapshot | null, latest: string | undefined, reduced: boolean) {
  const [pickedWeek, setPickedWeek] = useState(initial?.run_date ?? null);
  const [snapshot, setSnapshot] = useState(initial);
  const [changes, setChanges] = useState(0);
  const cache = useRef(new Map<string, CountrySnapshot>(initial ? [[initial.run_date, initial]] : []));
  const shownWeek = useRef(initial?.run_date ?? null);
  const pending = useRef<{ timer: number | undefined; abort: AbortController } | null>(null);

  const cancel = useCallback(() => {
    window.clearTimeout(pending.current?.timer);
    pending.current?.abort.abort();
    pending.current = null;
  }, []);

  const changeWeek = useCallback(
    (week: string) => {
      cancel();
      setPickedWeek(week);
      setChanges((count) => count + 1);
      const abort = new AbortController();
      const request = { timer: undefined as number | undefined, abort };
      pending.current = request;
      const swept = new Promise<void>((resolve) => {
        request.timer = window.setTimeout(resolve, reduced ? 0 : D.weekSweep);
      });
      const cached = cache.current.get(week);
      const arrived = cached ? Promise.resolve(cached) : fetchWeek(iso2, week, abort.signal).catch(() => null);
      void Promise.all([arrived, swept]).then(([next]) => {
        if (pending.current !== request) return;
        pending.current = null;
        if (next === null) {
          setPickedWeek(shownWeek.current);
          return;
        }
        cache.current.set(week, next);
        shownWeek.current = week;
        setSnapshot(next);
        window.history.replaceState(window.history.state, '', weekUrl(week, latest));
      });
    },
    [cancel, iso2, latest, reduced],
  );
  useEffect(() => cancel, [cancel]);

  return { pickedWeek, snapshot, changes, changeWeek };
}

/**
 * Keeps the page's text scales on an element as `--country-text` and `--country-text-tight`
 * (see lib/country/scale.ts), before paint and on every resize.
 */
function useTextScales(): RefObject<HTMLDivElement | null> {
  const ref = useRef<HTMLDivElement | null>(null);
  useLayoutEffect(() => {
    const apply = () => {
      const scales = textScales(window.innerWidth, window.innerHeight);
      ref.current?.style.setProperty('--country-text', scales.text.toFixed(3));
      ref.current?.style.setProperty('--country-text-tight', scales.tight.toFixed(3));
    };
    apply();
    window.addEventListener('resize', apply);
    return () => window.removeEventListener('resize', apply);
  }, []);
  return ref;
}

/**
 * The Country Detail page: the shared header and a 12-column grid of five cells (brief, chart, feed, Risk Pulse, key inputs).
 * Holds the week state and runs the load sequence.
 */
export function CountryDetailPage({ iso2, initial, weeks, info, neighbours }: CountryDetailPageProps) {
  const { load } = useLoadSequence(true, CT.done);
  useStageScale();
  const gridRef = useTextScales();
  const fullscreenChanges = useFullscreenChanges();
  const { pickedWeek, snapshot, changes, changeWeek } = useWeek(iso2, initial, weeks[weeks.length - 1], load.reduced);

  /** The header's arrows: the neighbouring country's page, in the week this one shows. */
  const router = useRouter();
  const stepCountry = useMemo(
    () =>
      neighbours
        ? (direction: -1 | 1) =>
            router.push(`/country/${direction === -1 ? neighbours.prev : neighbours.next}${window.location.search}`)
        : undefined,
    [neighbours, router],
  );

  /** ISO date of the week hovered on the chart; the feed lights the articles of that week. */
  const [hoverWeek, setHoverWeek] = useState<string | null>(null);

  /** The category whose markers pulse once (one of its key inputs is hovered), and a counter per pulse. */
  const [pulseMarker, setPulseMarker] = useState<{ category: Category; count: number } | null>(null);
  const hoverInputCategory = useCallback((category: Category | null) => {
    if (category) setPulseMarker((last) => ({ category, count: (last?.count ?? 0) + 1 }));
  }, []);

  /** The picker offers the last sixteen weeks, reaching further back only when the page opened on an older one. */
  const pickerStart = Math.max(0, Math.min(weeks.length - PICKER_WEEKS, pickedWeek ? weeks.indexOf(pickedWeek) : 0));
  const pickerWeeks = useMemo(() => weeks.slice(pickerStart), [weeks, pickerStart]);
  const pickWeek = useCallback(
    (index: number) => {
      const week = pickerWeeks[index];
      if (week !== undefined) changeWeek(week);
    },
    [changeWeek, pickerWeeks],
  );

  return (
    <MotionConfig reducedMotion={load.reduced ? 'always' : 'never'}>
      <LoadProvider value={load}>
        <div
          className={pageStyles.page}
          style={TIMELINE_STYLE}
          data-started={load.started}
          data-idle={load.idle ? 'run' : 'off'}
          data-reduced={load.reduced}
          suppressHydrationWarning
        >
          <Stage breath={fullscreenChanges}>
            <Background />
            <Atmosphere />
            <div className={styles.ui}>
              <Header
                info={snapshot?.header ?? info}
                active="detail"
                detailIso2={iso2}
                onStepCountry={stepCountry}
                country={snapshot?.header.country}
                at={CT.header}
                weekPicker={
                  snapshot && pickedWeek && (
                    <WeekPicker weeks={pickerWeeks} weekIndex={pickerWeeks.indexOf(pickedWeek)} onChange={pickWeek} />
                  )
                }
                sweepKey={changes ? String(changes) : undefined}
              />
              <div ref={gridRef} className={styles.grid}>
                {snapshot ? (
                  <>
                    <Cell area="brief">
                      <BriefPanel country={snapshot.header.country.name} brief={snapshot.brief} />
                    </Cell>
                    <Cell area="chart">
                      <RiskChart snapshot={snapshot} hoverWeek={hoverWeek} onHoverWeek={setHoverWeek} />
                    </Cell>
                    <Cell area="feed">
                      <ArticleFeed
                        country={snapshot.header.country.name}
                        runDate={snapshot.run_date}
                        articles={snapshot.articles}
                        categories={snapshot.category_order}
                        hoverWeek={hoverWeek}
                        pulse={pulseMarker}
                      />
                    </Cell>
                    <Cell area="pulse">
                      <RiskPulse
                        categories={snapshot.category_order}
                        pulse={snapshot.pulse}
                        pulseMarker={pulseMarker}
                      />
                    </Cell>
                    <Cell area="inputs">
                      <KeyInputs inputs={snapshot.key_inputs} runDate={snapshot.run_date} onHoverCategory={hoverInputCategory} />
                    </Cell>
                  </>
                ) : (
                  <Enter className={styles.notRated} at={CT.chartFrame} duration={D.fadeIn}>
                    <Code size={10} tone="mid">{`NOT RATED // ${iso2}`}</Code>
                  </Enter>
                )}
              </div>
            </div>
          </Stage>
          <NarrowScreenGate />
        </div>
      </LoadProvider>
    </MotionConfig>
  );
}
