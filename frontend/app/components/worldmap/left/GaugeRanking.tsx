'use client';

import { useEffect, useMemo, useRef, type CSSProperties } from 'react';
import { MISSING } from '@/app/lib/worldmap/format';
import { periodSpan, rankGauge } from '@/app/lib/worldmap/rank';
import { colorForRisk } from '@/app/lib/worldmap/tokens';
import type { CountryDetail } from '@/app/lib/worldmap/types';
import { Modal } from '../ui/Modal';
import styles from './GaugeRanking.module.css';

type GaugeRankingProps = {
  open: boolean;
  onClose: () => void;
  /** The gauge's place in the gauge row. */
  index: number;
  /** The indicator's name, the modal's heading. */
  title: string;
  /** Every rated country's details. */
  details: Record<string, CountryDetail>;
  /** The country the sidebar shows; its row is marked. */
  selected: string;
  onSelect: (iso2: string) => void;
};

/** A modal table of every country's reading of one indicator, lowest risk first.
 *  A row selects its country and closes the modal. */
export function GaugeRanking({ open, onClose, index, title, details, selected, onSelect }: GaugeRankingProps) {
  const rows = useMemo(() => rankGauge(details, index), [details, index]);
  const ranked = rows.filter((row) => row.rank !== null).length;
  const span = useMemo(() => periodSpan(rows), [rows]);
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
  }, [open, index]);

  const pick = (iso2: string) => {
    onSelect(iso2);
    onClose();
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={title}
      meta={`BEST TO WORST // ${ranked} COUNTRIES${span === null ? '' : ` // DATA AS OF ${span}`}`}
    >
      <table className={styles.table}>
        <thead>
          <tr>
            <th scope="col" className={styles.num}>#</th>
            <th scope="col">Country</th>
            <th scope="col" className={styles.num}>Value</th>
            <th scope="col" className={styles.num}>Risk</th>
            <th scope="col" className={styles.num}>As of</th>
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
                <td className={`${styles.num} ${styles.value}`}>{row.value ?? MISSING}</td>
                <td className={styles.num}>
                  {row.progress === null ? (
                    MISSING
                  ) : (
                    <span className={styles.risk} style={{ '--band': colorForRisk(row.progress) } as CSSProperties}>
                      <span className={styles.dot} />
                      {Math.round(row.progress * 100)}
                    </span>
                  )}
                </td>
                <td className={styles.num}>{row.as_of ?? MISSING}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </Modal>
  );
}
