'use client';

import { useCallback, useLayoutEffect, useRef, useState } from 'react';
import { MISSING } from '@/app/lib/worldmap/format';
import { Modal } from '../ui/Modal';
import styles from './AiSummary.module.css';

type AiSummaryProps = {
  /** The AI-written summary; null shows the dash. */
  text: string | null;
  /** The country it is about, for the full summary's heading. */
  country: string;
  /** The week, for example "WK OF OCT 19". */
  week: string;
};

/** The selected country's AI summary in a three-line box; longer text gets a "Read more" under it that opens a modal. */
export function AiSummary({ text, country, week }: AiSummaryProps) {
  const ref = useRef<HTMLParagraphElement>(null);
  const [cut, setCut] = useState(false);
  const [open, setOpen] = useState(false);
  const close = useCallback(() => setOpen(false), []);

  // Re-checked after the fonts load and on resize, since both change where the text wraps.
  useLayoutEffect(() => {
    const paragraph = ref.current;
    if (!paragraph) return;
    const check = () => setCut(paragraph.scrollHeight > paragraph.clientHeight + 1);
    check();
    document.fonts.ready.then(check);
    const observer = new ResizeObserver(check);
    observer.observe(paragraph);
    return () => observer.disconnect();
  }, [text]);

  return (
    <div className={styles.box}>
      <p ref={ref} className={styles.summary}>
        {text ?? MISSING}
      </p>
      {cut && text !== null && (
        <button type="button" className={styles.more} onClick={() => setOpen(true)}>
          Read more <span className={styles.arrow}>&rarr;</span>
        </button>
      )}
      <Modal open={open} onClose={close} title="AI summary" meta={`${country} // ${week}`}>
        <p className={styles.full}>{text}</p>
      </Modal>
    </div>
  );
}
