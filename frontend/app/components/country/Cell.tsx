import type { ReactNode } from 'react';
import { cx } from '../worldmap/ui/Label';
import styles from './Cell.module.css';

/** The five cells of the page grid (DESIGN_SPEC section 1). */
export type CellArea = 'brief' | 'chart' | 'feed' | 'pulse' | 'inputs';

/**
 * A transparent grid cell: no background, no border, no brackets. The material floats on the
 * page background; the cell only places and clips it.
 */
export function Cell({ area, children }: { area: CellArea; children?: ReactNode }) {
  return <section className={cx(styles.cell, styles[area])} data-cell={area}>{children}</section>;
}
