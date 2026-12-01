import type { CSSProperties } from 'react';
import type { Trend } from '@/app/lib/country/types';
import styles from './TrendGlyph.module.css';

/**
 * A key input's direction: an up triangle in the accent color, a down triangle in teal, or a
 * flat bar. The up triangle pulses faintly while idle, offset by `index`.
 */
export function TrendGlyph({ trend, index }: { trend: Trend; index: number }) {
  return (
    <div className={styles.box}>
      <div className={styles[trend]} style={{ '--row': index } as CSSProperties} />
    </div>
  );
}
