'use client';

import type { CSSProperties } from 'react';
import { MISSING } from '@/app/lib/worldmap/format';
import { CD, CS } from '@/app/lib/country/animation';
import type { WatchItem } from '@/app/lib/country/types';
import { Code } from '../../worldmap/ui/Code';
import { Enter } from '../Enter';
import styles from './WatchList.module.css';

type WatchListProps = {
  items: WatchItem[];
  /** When the first row enters, in ms from the start of the load sequence. */
  at: number;
};

/** The watch list: one row per open item, with a blue square, the item and when it is due. No items, no rows. */
export function WatchList({ items, at }: WatchListProps) {
  return (
    <div style={{ '--rows': items.length } as CSSProperties}>
      {items.map((item, index) => (
        <Enter key={`${index}:${item.text}`} className={styles.row} kind="fromLeft" at={at + index * CS.watchRow} duration={CD.row}>
          <div className={styles.item}>
            <div className={styles.square} style={{ '--row': index } as CSSProperties} />
            <div className={styles.text}>{item.text}</div>
          </div>
          <Code className={styles.when}>{item.when ?? MISSING}</Code>
        </Enter>
      ))}
    </div>
  );
}
