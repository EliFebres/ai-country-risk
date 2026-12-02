import type { ReactNode } from 'react';
import { cx, type TextSize, type Tone } from './Label';
import styles from './text.module.css';

type CodeProps = {
  children: ReactNode;
  size?: TextSize;
  tone?: Tone;
  /** For scores, deltas and tickers: no letter-spacing, case change or ellipsis. */
  plain?: boolean;
  className?: string;
};

/** Monospaced text: Share Tech Mono, uppercase, `.04em`, one line with an ellipsis. Data and meta. */
export function Code({ children, size = 9, tone = 'dim', plain = false, className }: CodeProps) {
  return (
    <div className={cx(plain ? styles.plain : styles.code, styles[`s${size}`], styles[tone], className)}>
      {children}
    </div>
  );
}
