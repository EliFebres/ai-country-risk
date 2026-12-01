'use client';

import type { Category } from '@/app/lib/worldmap/types';
import { CD } from '@/app/lib/country/animation';
import type { KeyInput } from '@/app/lib/country/types';
import { CategoryMarker } from '../../worldmap/ui/CategoryMarker';
import { Code } from '../../worldmap/ui/Code';
import { CountUp } from '../../worldmap/ui/CountUp';
import { TypeIn } from '../../worldmap/ui/TypeIn';
import { Enter } from '../Enter';
import { TrendGlyph } from './TrendGlyph';
import styles from './KeyInputRow.module.css';

/** A formatted value split into the number that counts up and the text around it (`-0.4`, `7.8%`). */
function parseValue(value: string): { number: number; decimals: number; prefix: string; suffix: string } | null {
  const match = value.match(/^([^\d-]*)(-?\d+(?:\.(\d+))?)(.*)$/);
  if (!match) return null;
  return { prefix: match[1], number: Number(match[2]), decimals: match[3]?.length ?? 0, suffix: match[4] };
}

type KeyInputRowProps = {
  input: KeyInput;
  /** Position in the list. */
  index: number;
  /** When the row enters, in ms from the start of the load sequence. */
  at: number;
  /** Tells the page which category's markers to pulse while this row is hovered. */
  onHover: (category: Category | null) => void;
};

/**
 * One data input: its category's marker, its name, its value (counting up in its own format),
 * its trend and the vintage of the figure.
 */
export function KeyInputRow({ input, index, at, onHover }: KeyInputRowProps) {
  const parsed = parseValue(input.value);
  return (
    <Enter className={styles.row} kind="fadeUpSmall" at={at} duration={CD.row}>
      <div
        className={styles.hit}
        data-key-input={index}
        onPointerEnter={() => onHover(input.category)}
        onPointerLeave={() => onHover(null)}
      >
        <div className={styles.marker}>
          <CategoryMarker category={input.category} />
        </div>
        <div className={styles.name}>{input.name}</div>
        <Code size={10} plain tone="bright" className={styles.value}>
          {parsed ? (
            <CountUp
              value={parsed.number}
              format={(v) => `${parsed.prefix}${v.toFixed(parsed.decimals)}${parsed.suffix}`}
              delay={at}
              flash={false}
            />
          ) : (
            input.value
          )}
        </Code>
        {/* A changed trend fades in in place of the old glyph. */}
        <Enter key={input.trend} kind="pop" at={at + CD.row} duration={CD.dotPop}>
          <TrendGlyph trend={input.trend} index={index} />
        </Enter>
        <Code className={styles.vintage}>
          <TypeIn text={input.vintage} delay={at + CD.row} />
        </Code>
      </div>
    </Enter>
  );
}
