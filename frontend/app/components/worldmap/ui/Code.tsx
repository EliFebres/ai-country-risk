import type { ReactNode } from 'react';
import { cx, type TextSize, type Tone } from './Label';
import styles from './text.module.css';

type CodeProps = {
  children: ReactNode;
  size?: TextSize;
  tone?: Tone;
  /**
   * Plain values (scores, deltas, tickers): Share Tech Mono with no letter-spacing, no case
   * change and no ellipsis, as the reference writes them.
   */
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
