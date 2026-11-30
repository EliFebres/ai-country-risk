import type { ReactNode } from 'react';
import styles from './text.module.css';

/** Text colors shared by `Label` and `Code`. `inherit` takes the parent's color. */
export type Tone = 'dim' | 'mid' | 'bright' | 'blue' | 'accent' | 'teal' | 'warm' | 'cool' | 'high' | 'inherit';

/** Font sizes the design uses, in design pixels. */
export type TextSize = 8 | 9 | 10 | 11 | 12 | 13 | 15;

/** Join class names, skipping empty ones. */
export function cx(...names: (string | false | null | undefined)[]): string {
  return names.filter(Boolean).join(' ');
}

type LabelProps = {
  children: ReactNode;
  size?: TextSize;
  /** Letter-spacing in hundredths of an em (16 is `.16em`). */
  tracking?: 16 | 14 | 12 | 10 | 8 | 6;
  tone?: Tone;
  className?: string;
};

/** A label: Rajdhani 600, uppercase, letter-spaced, one line. Most headings and captions. */
export function Label({ children, size = 9, tracking = 16, tone = 'dim', className }: LabelProps) {
  return (
    <div className={cx(styles.label, styles[`s${size}`], styles[`t${tracking}`], styles[tone], className)}>
      {children}
    </div>
  );
}
