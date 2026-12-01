'use client';

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type RefObject } from 'react';
import { MotionConfig } from 'motion/react';
import { D } from '@/app/lib/worldmap/animation';
import type { Category, WorldSnapshot } from '@/app/lib/worldmap/types';
import { CT, countryTimelineVars } from '@/app/lib/country/animation';
import { getCountrySnapshot, LATEST_WEEK_INDEX } from '@/app/lib/country/data';
import { textScales } from '@/app/lib/country/scale';
import type { CountrySnapshot } from '@/app/lib/country/types';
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
  /** The snapshot the page opens on (the newest week); null when the country is not rated. */
  initial: CountrySnapshot | null;
  /** Title, coverage, model and repository link for the header of a country that is not rated. */
  info: WorldSnapshot['header'];
};

/**
 * The week the picker shows and the week whose data is on screen. The data follows the picker
 * after the header's sweep has run (ANIMATION_SPEC section 2, week change).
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
 * The Country Detail page: the stage, the background, the shared header with the country chip,
 * and the 12-column grid of five cells (brief, chart, feed, Risk Pulse, key inputs). Holds the
 * week state and runs the load sequence.
 */
export function CountryDetailPage({ iso2, initial, info }: CountryDetailPageProps) {
  const { flags, load } = useLoadSequence(true, CT.done);
  useStageScale();
  const gridRef = useTextScales();
  const fullscreenChanges = useFullscreenChanges();
  const { pickedWeek, shownWeek, changes, changeWeek } = useWeek(load.reduced);

  /** ISO date of the week hovered on the chart; the feed lights the articles of that week. */
  const [hoverWeek, setHoverWeek] = useState<string | null>(null);

  /** The category whose markers pulse once (one of its key inputs is hovered), and a counter per pulse. */
  const [pulseMarker, setPulseMarker] = useState<{ category: Category; count: number } | null>(null);
  const hoverInputCategory = useCallback((category: Category | null) => {
    if (category) setPulseMarker((last) => ({ category, count: (last?.count ?? 0) + 1 }));
  }, []);

  const snapshot = useMemo(
    () => (shownWeek === LATEST_WEEK_INDEX ? initial : (getCountrySnapshot(iso2, shownWeek) ?? initial)),
    [initial, iso2, shownWeek],
  );
  /** The picker's weeks and where they start in the full history. */
  const pickerStart = initial ? Math.max(0, initial.weeks.length - PICKER_WEEKS) : 0;
  const pickerWeeks = useMemo(() => initial?.weeks.slice(pickerStart) ?? [], [initial, pickerStart]);
  const pickWeek = useCallback((index: number) => changeWeek(pickerStart + index), [changeWeek, pickerStart]);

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
                country={snapshot?.header.country}
                at={CT.header}
                weekPicker={
                  snapshot && <WeekPicker weeks={pickerWeeks} weekIndex={pickedWeek - pickerStart} onChange={pickWeek} />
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
                        forcedState={flags.state}
                        frozen={flags.still}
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
