import type { ReactNode } from 'react';
import { cx } from '../worldmap/ui/Label';
import styles from './Cell.module.css';

/** The five cells of the page grid. */
type CellArea = 'brief' | 'chart' | 'feed' | 'pulse' | 'inputs';

/** A transparent grid cell: no background or border, it only places and clips its content. */
export function Cell({ area, children }: { area: CellArea; children?: ReactNode }) {
  return <section className={cx(styles.cell, styles[area])} data-cell={area}>{children}</section>;
}
