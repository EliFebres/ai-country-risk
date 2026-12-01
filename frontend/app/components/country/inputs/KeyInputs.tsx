'use client';

import { useRef } from 'react';
import { formatWeekShort } from '@/app/lib/worldmap/format';
import type { Category } from '@/app/lib/worldmap/types';
import { CD, CS, CT } from '@/app/lib/country/animation';
import type { KeyInput } from '@/app/lib/country/types';
import { useScrollEdges } from '../../worldmap/bottom/useScrollEdges';
import { Code } from '../../worldmap/ui/Code';
import { Label } from '../../worldmap/ui/Label';
import { Enter } from '../Enter';
import { KeyInputRow } from './KeyInputRow';
import styles from './KeyInputs.module.css';

type KeyInputsProps = {
  inputs: KeyInput[];
  /** ISO date of the week on screen, for the AS-OF code. */
  runDate: string;
  /** Tells the page which category's markers to pulse while one of its inputs is hovered. */
  onHoverCategory: (category: Category | null) => void;
};

/** The key data inputs behind the category levels: the data half of the score. More rows than fit scroll under the head. */
export function KeyInputs({ inputs, runDate, onHoverCategory }: KeyInputsProps) {
  const scrollRef = useRef<HTMLDivElement>(null);
  const edges = useScrollEdges(scrollRef);
  return (
    <div className={styles.inputs}>
      <div className={styles.head}>
        <Enter at={CT.inputs} duration={CD.fade}>
          <Label size={10}>Key inputs // data half</Label>
        </Enter>
        <Enter at={CT.inputs} duration={CD.fade}>
          <Code>{`AS-OF ${formatWeekShort(runDate)}`}</Code>
        </Enter>
        <Enter className={styles.headRule} kind="growX" at={CT.inputs} duration={CD.hairline} />
      </div>
      <div ref={scrollRef} className={styles.scroll} data-more-above={edges.above} data-more-below={edges.below}>
        <div className={styles.rows}>
          {inputs.map((input, index) => (
            <KeyInputRow
              key={`${input.category}:${input.name}`}
              input={input}
              index={index}
              at={CT.inputs + (index + 1) * CS.inputRow}
              onHover={onHoverCategory}
            />
          ))}
        </div>
      </div>
    </div>
  );
}
