'use client';

import { useEffect, useState } from 'react';
import { Code } from './ui/Code';
import { CornerBrackets } from './ui/CornerBrackets';
import { GlobeIcon } from './ui/GlobeIcon';
import { Label } from './ui/Label';
import styles from './NarrowScreenGate.module.css';

/** The dashboard has no layout below this viewport width, in CSS pixels. */
export const MIN_DESKTOP_WIDTH = 1200;

/**
 * The narrow-screen gate (DESIGN_SPEC section 8): below `MIN_DESKTOP_WIDTH` a full-viewport
 * overlay says the dashboard is desktop only, with the live viewport width. No dismiss button;
 * the page behind keeps rendering.
 */
export function NarrowScreenGate() {
  /** The viewport width; null until the browser has told us (never on the server). */
  const [width, setWidth] = useState<number | null>(null);

  useEffect(() => {
    const read = () => setWidth(window.innerWidth);
    read();
    window.addEventListener('resize', read);
    return () => window.removeEventListener('resize', read);
  }, []);

  if (width === null || width >= MIN_DESKTOP_WIDTH) return null;
  return (
    <div className={styles.gate} role="alertdialog" aria-label="Desktop only for now">
      <div className={styles.panel} data-panel-in="true">
        <CornerBrackets />
        <div className={styles.brand}>
          <GlobeIcon />
          <div className={styles.title}>AI Country Risk</div>
        </div>
        <Label size={11} tone="bright">
          Desktop only for now
        </Label>
        <p className={styles.text}>
          This dashboard has no layout for phones, tablets or narrow windows yet. Open it on a desktop or laptop, or
          widen the window to at least {MIN_DESKTOP_WIDTH} px.
        </p>
        <Code size={10} className={styles.readout}>{`VIEWPORT ${width} PX // NEEDS ${MIN_DESKTOP_WIDTH}`}</Code>
      </div>
    </div>
  );
}
