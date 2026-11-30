'use client';

import { STAGGER, T } from '@/app/lib/worldmap/animation';
import { formatWeekShort } from '@/app/lib/worldmap/format';
import { stateOf } from '@/app/lib/worldmap/tokens';
import type { Category, CountrySummary, RiskState, WorldOverview } from '@/app/lib/worldmap/types';
import { Block } from '../ui/Block';
import { Code } from '../ui/Code';
import { GlassPanel } from '../ui/GlassPanel';
import { SectionLabel } from '../ui/SectionLabel';
import { StateDot } from '../ui/StateDot';
import { CategoryTrends } from './CategoryTrends';
import { CountryLists } from './CountryLists';
import { Distribution } from './Distribution';
import { GlobalScore } from './GlobalScore';
import styles from './WorldPanel.module.css';

const STATES: RiskState[] = ['calm', 'active', 'chaotic'];

/** When each block of the panel enters: 60 ms apart, top to bottom, after the panel lands. */
const blockAt = (index: number): number => T.right + STAGGER.panelToBlock + index * STAGGER.block;

type WorldPanelProps = {
  world: WorldOverview;
  /** Every rated country, by ISO2 (the distribution's ticks). */
  countries: Record<string, CountrySummary>;
  /** ISO date of the week shown. */
  runDate: string;
  /** ISO2 of the selected country (marked on the distribution, highlighted in the lists). */
  selected: string;
  /** The selected country's level in each category (marked on the category trends). */
  selectedLevels: Record<Category, number>;
  onSelect: (iso2: string) => void;
};

/**
 * The right sidebar: the world's risk state, global score, distribution by band, category
 * trends and the highest / lowest countries.
 */
export function WorldPanel({ world, countries, runDate, selected, selectedLevels, onSelect }: WorldPanelProps) {
  const worldState = stateOf(world.mean);
  const rated = Object.keys(countries).length;
  return (
    <GlassPanel
      as="aside"
      className={styles.panel}
      aria-label="World overview"
      at={T.right}
      from={{ x: 24 }}
      scanSeconds={11}
    >
      <Block at={blockAt(0)} className={styles.head}>
        <div className={styles.titles}>
          <div className={styles.title}>World</div>
          <Code>{`${rated} RATED // WK OF ${formatWeekShort(runDate)}`}</Code>
        </div>
        <div className={styles.legend}>
          {STATES.map((state) => (
            <StateDot key={state} state={state} lit={state === worldState} tracking={12} tone="bright" />
          ))}
        </div>
      </Block>

      <Block at={blockAt(1)}>
        <GlobalScore world={world} runDate={runDate} at={blockAt(1)} />
      </Block>

      <SectionLabel title="Distribution" meta="By risk band" at={blockAt(2)} />
      <Distribution countries={countries} mean={world.mean} bands={world.bands} selected={selected} at={blockAt(3)} />

      <SectionLabel title="Global category trends" meta="Mean level // 4 wk" at={blockAt(4)} />
      <CategoryTrends
        trends={world.category_trends}
        selected={{ iso2: selected, levels: selectedLevels }}
        at={blockAt(5)}
      />

      <SectionLabel title="Countries" meta={`Top ${world.highest.length} each`} at={blockAt(6)} />
      <CountryLists highest={world.highest} lowest={world.lowest} selected={selected} onSelect={onSelect} at={blockAt(7)} />
    </GlassPanel>
  );
}
