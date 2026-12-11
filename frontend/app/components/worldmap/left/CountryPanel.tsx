'use client';

import { useCallback, useMemo, useState } from 'react';
import Link from 'next/link';
import { STAGGER, T } from '@/app/lib/worldmap/animation';
import { formatWeekShort } from '@/app/lib/worldmap/format';
import { periodSpan, rankGauge } from '@/app/lib/worldmap/rank';
import type { CountryDetail } from '@/app/lib/worldmap/types';
import { Block } from '../ui/Block';
import { Code } from '../ui/Code';
import { GlassPanel } from '../ui/GlassPanel';
import { RankingModal } from '../ui/RankingModal';
import { SectionLabel } from '../ui/SectionLabel';
import { StateDot } from '../ui/StateDot';
import { TypeIn } from '../ui/TypeIn';
import { AiSummary } from './AiSummary';
import { EconomicGauges } from './EconomicGauges';
import { NewsCards } from './NewsCards';
import { RiskRating } from './RiskRating';
import styles from './CountryPanel.module.css';

/** When each block of the panel enters: 60 ms apart, top to bottom, after the panel lands. */
const blockAt = (index: number): number => T.left + STAGGER.panelToBlock + index * STAGGER.block;

type CountryPanelProps = {
  /** The selected country; null when the week has no rated country to show. */
  detail: CountryDetail | null;
  /** ISO date of the week shown. */
  runDate: string;
  /** How many countries are rated (the "AVG OF 57" caption). */
  ratedCount: number;
  /** Every rated country's details, for ranking an indicator across them. */
  details: Record<string, CountryDetail>;
  onSelect: (iso2: string) => void;
  /** The blocks swap unhurried (the slideshow, keeping pace with its slow pan). */
  slowSwap?: boolean;
};

/** The left sidebar: the selected country's head row, risk rating, indicators, AI summary and news.
 *  Each block swaps on its own when another country is selected. */
export function CountryPanel({ detail, runDate, ratedCount, details, onSelect, slowSwap = false }: CountryPanelProps) {
  // The gauge whose ranking is shown; kept while the modal closes so its content does not change as it leaves.
  const [ranking, setRanking] = useState({ index: 0, open: false });
  const openRanking = useCallback((index: number) => setRanking({ index, open: true }), []);
  const closeRanking = useCallback(() => setRanking((was) => ({ ...was, open: false })), []);
  const ranked = useMemo(() => rankGauge(details, ranking.index), [details, ranking.index]);
  const span = useMemo(() => periodSpan(ranked), [ranked]);
  const week = `WK OF ${formatWeekShort(runDate)}`;
  if (detail === null) {
    return (
      <GlassPanel as="aside" className={styles.panel} aria-label="Country risk details" at={T.left} from={{ x: -24 }} tuckTo="left">
        <Block at={blockAt(0)}>
          <Code size={10} tone="mid">{`NO DATA // ${week}`}</Code>
        </Block>
      </GlassPanel>
    );
  }
  const swapKey = detail.iso2;
  return (
    <GlassPanel
      as="aside"
      className={styles.panel}
      aria-label="Country risk details"
      at={T.left}
      from={{ x: -24 }}
      tuckTo="left"
    >
      <div className={styles.head}>
        <Block at={blockAt(0)} swapKey={swapKey} slow={slowSwap} index={0} className={styles.identity}>
          <div className={styles.nameRow}>
            <img
              key={detail.iso2}
              className={styles.flag}
              src={`/flags/${detail.iso2}.svg`}
              alt=""
              width={28}
              height={20}
              onError={(event) => {
                event.currentTarget.style.visibility = 'hidden';
              }}
            />
            <div className={styles.name}>
              <TypeIn text={detail.name} />
            </div>
            <Code size={10} tone="accent" plain>
              {detail.iso2}
            </Code>
            <StateDot state={detail.state} />
          </div>
          <Code>{`${detail.updated} // ${week}`}</Code>
        </Block>
        <Block at={blockAt(0)} from={{ x: 6 }}>
          <Link className={styles.detail} href={`/country/${detail.iso2}`} aria-label="Open country detail">
            Detail
            <span className={styles.arrow}>&rarr;</span>
          </Link>
        </Block>
      </div>

      <Block at={blockAt(1)} swapKey={swapKey} slow={slowSwap} index={1}>
        <RiskRating detail={detail} ratedCount={ratedCount} at={blockAt(1)} />
      </Block>

      <SectionLabel title="Economic indicators" meta="Data half" at={blockAt(2)} />
      <Block at={blockAt(3)} swapKey={swapKey} slow={slowSwap} index={2}>
        <EconomicGauges gauges={detail.gauges} at={blockAt(3)} onOpen={openRanking} />
      </Block>
      <RankingModal
        open={ranking.open}
        onClose={closeRanking}
        title={detail.gauges[ranking.index]?.title ?? ''}
        meta={`BEST TO WORST // ${ranked.filter((row) => row.rank !== null).length} COUNTRIES${span === null ? '' : ` // DATA AS OF ${span}`}`}
        rows={ranked}
        columns="indicator"
        selected={detail.iso2}
        onSelect={onSelect}
      />

      <SectionLabel title="AI summary" meta={week} at={blockAt(4)} />
      <Block at={blockAt(5)} swapKey={swapKey} slow={slowSwap} index={3}>
        <AiSummary text={detail.ai_summary} country={detail.name} week={week} />
      </Block>

      <SectionLabel title="News" meta={`${detail.news.length} latest`} at={blockAt(6)} />
      {/* The cards swap themselves, one after another, so this block only makes the load entrance. */}
      <Block at={blockAt(7)} from={{ y: 0 }}>
        <NewsCards news={detail.news} at={blockAt(7)} swapKey={swapKey} index={4} slow={slowSwap} />
      </Block>
    </GlassPanel>
  );
}
