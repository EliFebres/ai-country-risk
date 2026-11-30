'use client';

import { formatWeekLong } from '@/app/lib/worldmap/format';
import { Label } from '../ui/Label';
import styles from './controls.module.css';

type WeekPickerProps = {
  /** Every available week as ISO dates, oldest first. */
  weeks: string[];
  /** Index of the week shown. */
  weekIndex: number;
  onChange: (weekIndex: number) => void;
};

/** The week picker: a native select over the available weeks, newest first. */
export function WeekPicker({ weeks, weekIndex, onChange }: WeekPickerProps) {
  return (
    <label className={styles.weekPicker}>
      <Label>Wk of</Label>
      {/* The key restarts the flash each time the week changes. */}
      <select
        key={weekIndex}
        className={styles.select}
        aria-label="Week to display"
        value={weekIndex}
        onChange={(event) => onChange(Number(event.target.value))}
      >
        {weeks
          .map((week, index) => ({ week, index }))
          .reverse()
          .map(({ week, index }) => (
            <option key={week} value={index}>
              {formatWeekLong(week)}
            </option>
          ))}
      </select>
    </label>
  );
}
