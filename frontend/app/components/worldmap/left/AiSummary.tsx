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

/**
 * The AI-written summary for the selected country, shown in a box exactly three lines tall.
 * When the text runs longer, a "Read more" button over the end of the third line opens the
 * full summary in a modal.
 */
export function AiSummary({ text, country, week }: AiSummaryProps) {
  const ref = useRef<HTMLParagraphElement>(null);
  const [cut, setCut] = useState(false);
  const [open, setOpen] = useState(false);
  const close = useCallback(() => setOpen(false), []);

  // Is the text longer than the three lines it is shown in? Checked again once the fonts have
  // loaded and whenever the box changes size.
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
