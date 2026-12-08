'use client';

import type { CSSProperties } from 'react';
import { AnimatePresence, motion } from 'motion/react';
import { D, EASE, STAGGER, sec } from '@/app/lib/worldmap/animation';
import { colorForRisk } from '@/app/lib/worldmap/tokens';
import { formatScore, UNINVESTABLE_NOTE } from '@/app/lib/worldmap/format';
import type { RankedCountry } from '@/app/lib/worldmap/types';
import { useLoad, useLoadDelay } from '../LoadContext';
import { Code } from '../ui/Code';
import { CountUp } from '../ui/CountUp';
import { Label, type Tone } from '../ui/Label';
import styles from './CountryLists.module.css';

type ListProps = {
  title: string;
  tone: Tone;
  rows: RankedCountry[];
  selected: string | null;
  onSelect: (iso2: string) => void;
  at: number;
};

/** One ranked list: a title and its rows, each a button that selects the country. */
function List({ title, tone, rows, selected, onSelect, at }: ListProps) {
  const { started } = useLoad();
  const delay = useLoadDelay(at);
  return (
    <div className={styles.list}>
      <Label tone={tone}>{title}</Label>
      <AnimatePresence initial mode="popLayout">
        {rows.map((row, index) => (
          <motion.button
            key={row.iso2}
            type="button"
            layout="position"
            className={styles.row}
            data-selected={row.iso2 === selected}
            style={{ '--band': colorForRisk(row.score) } as CSSProperties}
            aria-label={`Select ${row.name}, risk ${formatScore(row.score)}${row.uninvestable ? ', uninvestable' : ''}`}
            onClick={() => onSelect(row.iso2)}
            initial={{ opacity: 0, x: delay ? 0 : 12 }}
            animate={started ? { opacity: 1, x: 0 } : undefined}
            exit={{ opacity: 0, x: -12, transition: { duration: sec(D.listSwap) } }}
            transition={{
              duration: sec(D.listSwap),
              delay: sec(delay ? delay + index * STAGGER.row : 0),
              ease: EASE.enter,
              layout: { duration: sec(D.listLayout), ease: EASE.enter },
            }}
          >
            <span className={styles.dot} />
            <span className={styles.name}>{row.name}</span>
            {row.uninvestable && (
              <span className={styles.barred} title={UNINVESTABLE_NOTE}>
                Uninv
              </span>
            )}
            <Code size={10} tone="bright" plain className={styles.score}>
              <CountUp value={row.score} format={formatScore} delay={at + index * STAGGER.row} />
            </Code>
            <span className={styles.chevron} aria-hidden="true">
              &rsaquo;
            </span>
          </motion.button>
        ))}
      </AnimatePresence>
    </div>
  );
}

type CountryListsProps = {
  highest: RankedCountry[];
  lowest: RankedCountry[];
  /** ISO2 of the selected country; its row is highlighted. */
  selected: string | null;
  onSelect: (iso2: string) => void;
  /** When the first rows enter during the load sequence, in ms. */
  at: number;
};

/** The five highest and five lowest risk countries, side by side. Rows re-order with a glide. */
export function CountryLists({ highest, lowest, selected, onSelect, at }: CountryListsProps) {
  return (
    <div className={styles.lists}>
      <List title="Highest risk" tone="warm" rows={highest} selected={selected} onSelect={onSelect} at={at} />
      <List title="Lowest risk" tone="cool" rows={lowest} selected={selected} onSelect={onSelect} at={at} />
    </div>
  );
}
