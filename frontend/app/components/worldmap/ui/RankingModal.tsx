'use client';

import { useEffect, useRef, type CSSProperties } from 'react';
import { MISSING } from '@/app/lib/worldmap/format';
import type { RankRow } from '@/app/lib/worldmap/rank';
import { colorForRisk } from '@/app/lib/worldmap/tokens';
import { Modal } from './Modal';
import styles from './RankingModal.module.css';

type RankingModalProps = {
  open: boolean;
  onClose: () => void;
  /** What is ranked, the modal's heading. */
  title: string;
  /** A note under the heading. */
  meta: string;
  /** Every country, already in order. */
  rows: RankRow[];
  /** `indicator`: the reading, its risk score and its period. `level`: the reading alone, beside its band color. */
  columns: 'indicator' | 'level';
  /** The selected country; its row is marked. Null when none. */
  selected: string | null;
  onSelect: (iso2: string) => void;
};

/** A modal table of every country's reading of one thing, lowest risk first.
 *  A row selects its country and closes the modal. */
export function RankingModal({ open, onClose, title, meta, rows, columns, selected, onSelect }: RankingModalProps) {
  const current = useRef<HTMLTableRowElement | null>(null);

  // Bring the selected country's row to the middle of the modal's own scroll area.
  useEffect(() => {
    if (!open) return;
    const row = current.current;
    const scroller = row?.closest('table')?.parentElement;
    if (!row || !scroller || scroller.clientHeight === 0) return;
    const box = scroller.getBoundingClientRect();
    // The stage is scaled, so screen distances are turned back into the scroller's own pixels.
    const scale = box.height / scroller.offsetHeight || 1;
    const offset = (row.getBoundingClientRect().top - box.top) / scale + scroller.scrollTop;
    scroller.scrollTop = offset - scroller.clientHeight / 2 + row.offsetHeight / 2;
  }, [open, rows]);

  const pick = (iso2: string) => {
    onSelect(iso2);
    onClose();
  };
  const banded = (progress: number | null, text: string | number | null) =>
    progress === null || text === null ? (
      MISSING
    ) : (
      <span className={styles.risk} style={{ '--band': colorForRisk(progress) } as CSSProperties}>
        <span className={styles.dot} />
        {text}
      </span>
    );

  return (
    <Modal open={open} onClose={onClose} title={title} meta={meta}>
      <table className={styles.table}>
        <thead>
          <tr>
            <th scope="col" className={styles.num}>#</th>
            <th scope="col">Country</th>
            {columns === 'indicator' ? (
              <>
                <th scope="col" className={styles.num}>Value</th>
                <th scope="col" className={styles.num}>Risk</th>
                <th scope="col" className={styles.num}>As of</th>
              </>
            ) : (
              <th scope="col" className={styles.num}>Level</th>
            )}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            const isCurrent = row.iso2 === selected;
            return (
              <tr
                key={row.iso2}
                ref={isCurrent ? current : undefined}
                className={styles.row}
                data-selected={isCurrent}
                aria-current={isCurrent ? 'true' : undefined}
                onClick={() => pick(row.iso2)}
              >
                <td className={styles.num}>{row.rank ?? MISSING}</td>
                <td>
                  {/* The click is handled on the row; the button makes it reachable by keyboard. */}
                  <button type="button" className={styles.country} aria-label={`Select ${row.name}`}>
                    <img
                      className={styles.flag}
                      src={`/flags/${row.iso2}.svg`}
                      alt=""
                      width={18}
                      height={13}
                      onError={(event) => {
                        event.currentTarget.style.visibility = 'hidden';
                      }}
                    />
                    <span className={styles.name}>{row.name}</span>
                  </button>
                </td>
                {columns === 'indicator' ? (
                  <>
                    <td className={`${styles.num} ${styles.value}`}>{row.value ?? MISSING}</td>
                    <td className={styles.num}>{banded(row.progress, row.progress === null ? null : Math.round(row.progress * 100))}</td>
                    <td className={styles.num}>{row.as_of ?? MISSING}</td>
                  </>
                ) : (
                  <td className={`${styles.num} ${styles.value}`}>{banded(row.progress, row.value)}</td>
                )}
              </tr>
            );
          })}
        </tbody>
      </table>
    </Modal>
  );
}
