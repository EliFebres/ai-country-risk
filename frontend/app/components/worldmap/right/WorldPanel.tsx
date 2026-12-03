'use client';

import { useCallback, useState } from 'react';
import { STAGGER, T } from '@/app/lib/worldmap/animation';
import { formatWeekShort } from '@/app/lib/worldmap/format';
import { stateOf } from '@/app/lib/worldmap/tokens';
import type { Category, CountrySummary, WorldOverview } from '@/app/lib/worldmap/types';
import { Block } from '../ui/Block';
import { Code } from '../ui/Code';
import { GlassPanel } from '../ui/GlassPanel';
import { SectionLabel } from '../ui/SectionLabel';
import { StateLegend } from '../ui/StateLegend';
import { CategoryGuide } from './CategoryGuide';
import { CategoryTrends } from './CategoryTrends';
import { CountryLists } from './CountryLists';
import { Distribution } from './Distribution';
import { GlobalScore } from './GlobalScore';
import styles from './WorldPanel.module.css';

/** When each block of the panel enters: 60 ms apart, top to bottom, after the panel lands. */
const blockAt = (index: number): number => T.right + STAGGER.panelToBlock + index * STAGGER.block;

type WorldPanelProps = {
  world: WorldOverview;
  /** Every rated country, by ISO2 (the distribution's ticks). */
  countries: Record<string, CountrySummary>;
  /** ISO date of the week shown. */
  runDate: string;
  /** Every available week, oldest first (the sparkline's first date). */
  weeks: string[];
  /** ISO2 of the selected country (marked on the distribution, highlighted in the lists); null when none. */
  selected: string | null;
  /** The selected country's level in each category (marked on the category trends); null when none. */
  selectedLevels: Record<Category, number | null> | null;
  onSelect: (iso2: string) => void;
};

/** The right sidebar: world risk state, global score, distribution, category trends and highest / lowest countries. */
export function WorldPanel({ world, countries, runDate, weeks, selected, selectedLevels, onSelect }: WorldPanelProps) {
  const worldState = world.mean === null ? null : stateOf(world.mean);
  const rated = Object.keys(countries).length;
  /** The category explainer, opened from the info button beside "Global category trends". */
  const [guideOpen, setGuideOpen] = useState(false);
  const openGuide = useCallback(() => setGuideOpen(true), []);
  const closeGuide = useCallback(() => setGuideOpen(false), []);
  return (
    <GlassPanel
      as="aside"
      className={styles.panel}
      aria-label="World overview"
      at={T.right}
      from={{ x: 24 }}
      tuckTo="right"
    >
      <Block at={blockAt(0)} className={styles.head}>
        <div className={styles.titles}>
          <div className={styles.title}>World</div>
          <Code>{`${rated} RATED // WK OF ${formatWeekShort(runDate)}`}</Code>
        </div>
        <StateLegend lit={worldState} />
      </Block>

      <Block at={blockAt(1)}>
        <GlobalScore world={world} runDate={runDate} weeks={weeks} at={blockAt(1)} />
      </Block>

      <SectionLabel title="Distribution" meta="By risk band" at={blockAt(2)} />
      <Distribution countries={countries} mean={world.mean} bands={world.bands} selected={selected} at={blockAt(3)} />

      <SectionLabel
        title="Global category trends"
        meta="Mean level // 4 wk"
        at={blockAt(4)}
        onInfo={openGuide}
        infoLabel="What the four categories mean"
      />
      <CategoryGuide open={guideOpen} onClose={closeGuide} />
      <CategoryTrends
        trends={world.category_trends}
        selected={selected !== null && selectedLevels !== null ? { iso2: selected, levels: selectedLevels } : null}
        at={blockAt(5)}
      />

      <SectionLabel title="Countries" meta={`Top ${world.highest.length} each`} at={blockAt(6)} />
      <CountryLists highest={world.highest} lowest={world.lowest} selected={selected} onSelect={onSelect} at={blockAt(7)} />
    </GlassPanel>
  );
}
