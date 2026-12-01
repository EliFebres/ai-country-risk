'use client';

import { CD, CS, CT } from '@/app/lib/country/animation';
import type { CountrySnapshot } from '@/app/lib/country/types';
import { Code } from '../../worldmap/ui/Code';
import { Label } from '../../worldmap/ui/Label';
import { Enter } from '../Enter';
import { useFitZoom } from '../useFitZoom';
import { BriefParagraph, BriefSection } from './BriefSection';
import { WatchList } from './WatchList';
import styles from './BriefPanel.module.css';

type BriefPanelProps = {
  /** The country's name, for the head row. */
  country: string;
  brief: CountrySnapshot['brief'];
};

/** When the first section enters: after the hairline, the title and the head row. */
const SECTIONS_AT = CT.brief + CD.hairline;

/** The sections' body text is never drawn smaller than this fraction of its designed size... */
const SECTIONS_ZOOM_MIN = 0.8;
/** ...or larger than this one. A column taller than that keeps empty space at its bottom. */
const SECTIONS_ZOOM_MAX = 1.35;

/**
 * The model's written brief, the full height of the left column: where the country stands,
 * where the model expects it to go, and what to watch. The title and the head row stay at the top;
 * the body text of the three sections under them grows with the column's height until it is large, and any
 * height left after that stays empty at the bottom.
 */
export function BriefPanel({ country, brief }: BriefPanelProps) {
  const sectionAt = (index: number): number => SECTIONS_AT + index * CS.section;
  const bodyAt = (index: number): number => sectionAt(index) + CD.sectionWipe / 2;
  const { boxRef, contentRef } = useFitZoom(SECTIONS_ZOOM_MIN, SECTIONS_ZOOM_MAX);
  return (
    <div className={styles.card}>
      <div className={styles.hairline}>
        <Enter className={styles.hairlineRule} kind="growX" at={CT.brief} duration={CD.hairline} />
        <Enter className={styles.hairlineTickLeft} kind="pop" at={CT.brief} duration={CD.dotPop} />
        <Enter className={styles.hairlineTickRight} kind="pop" at={CT.brief + CD.hairline} duration={CD.dotPop} />
      </div>
      <div className={styles.bracketAt}>
        <Enter className={styles.bracket} kind="growY" at={CT.brief} duration={CD.briefBracket} />
      </div>
      <Enter className={styles.bracketTick} at={CT.brief} duration={CD.fade} />

      <Enter as="h2" className={styles.title} at={CT.brief} duration={CD.fade}>
        Country Information
      </Enter>

      <div className={styles.head}>
        <Enter at={CT.brief + CD.fade / 2} duration={CD.fade}>
          <Label size={10}>{`${country} // model brief`}</Label>
        </Enter>
        <Enter at={CT.brief + CD.fade / 2} duration={CD.fade}>
          <Code>{brief.generated}</Code>
        </Enter>
        <Enter className={styles.headRule} kind="growX" at={CT.brief + CD.fade / 2} duration={CD.hairline} />
      </div>

      <div ref={boxRef} className={styles.sections}>
        <div ref={contentRef} className={styles.sectionsFit}>
          <BriefSection title="Current state" meta={brief.current_state.meta} barPct={brief.current_state.bar_pct} at={sectionAt(0)}>
            <BriefParagraph text={brief.current_state.text} at={bodyAt(0)} />
          </BriefSection>
          <BriefSection title="Where it is headed" meta={brief.headed.meta} barPct={brief.headed.bar_pct} at={sectionAt(1)}>
            <BriefParagraph text={brief.headed.text} at={bodyAt(1)} />
          </BriefSection>
          <BriefSection title="Watch list" meta={brief.watch_list.meta} barPct={brief.watch_list.bar_pct} at={sectionAt(2)}>
            <WatchList items={brief.watch_list.items} at={bodyAt(2)} />
          </BriefSection>
        </div>
      </div>
    </div>
  );
}
