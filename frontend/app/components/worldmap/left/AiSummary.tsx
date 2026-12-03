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

/** Punctuation and spaces dropped from the end of a cut summary, so the ellipsis follows a word. */
const TRAILING = /[\s.,;:!?\-–—]+$/;

/**
 * Fits `text` into `paragraph`. If all of it fits, `more` (the ellipsis and "Read more") is hidden; otherwise
 * `more` is shown and the text is cut to the most whole words that leave it room.
 * It writes straight into `words` (the paragraph's text node) and `more`'s display, which React never touches.
 */
function fitText(paragraph: HTMLElement, words: Text, more: HTMLElement, text: string): void {
  const fits = () => paragraph.scrollHeight <= paragraph.clientHeight + 1;
  more.style.display = 'none';
  words.data = text;
  if (fits()) return;
  more.style.display = '';

  const parts = text.split(/\s+/);
  const cutAt = (count: number) => parts.slice(0, count).join(' ').replace(TRAILING, '');
  // Binary search for the most words that still fit.
  let low = 0;
  let high = parts.length - 1;
  while (low < high) {
    const middle = Math.ceil((low + high) / 2);
    words.data = cutAt(middle);
    if (fits()) low = middle;
    else high = middle - 1;
  }
  words.data = cutAt(low);
}

/**
 * The selected country's AI summary in a four-line box. Longer text is cut after the last word that leaves room,
 * on the fourth line, for an ellipsis and a "Read more" that opens the full summary in a modal.
 */
export function AiSummary({ text, country, week }: AiSummaryProps) {
  const ref = useRef<HTMLParagraphElement>(null);
  const wordsRef = useRef<HTMLSpanElement>(null);
  const moreRef = useRef<HTMLSpanElement>(null);
  const [open, setOpen] = useState(false);
  const close = useCallback(() => setOpen(false), []);

  // Re-fitted after the fonts load and on resize, since both change where the text wraps.
  useLayoutEffect(() => {
    const paragraph = ref.current;
    const words = wordsRef.current?.firstChild;
    const more = moreRef.current;
    if (!paragraph || !(words instanceof Text) || !more) return;
    if (text === null) {
      more.style.display = 'none';
      return;
    }
    const fit = () => fitText(paragraph, words, more, text);
    fit();
    document.fonts.ready.then(fit);
    const observer = new ResizeObserver(fit);
    observer.observe(paragraph);
    return () => observer.disconnect();
  }, [text]);

  return (
    <div className={styles.box}>
      <p ref={ref} className={styles.summary}>
        {/* The fit above rewrites this text node in place when the summary is cut. */}
        <span ref={wordsRef}>{text ?? MISSING}</span>
        <span ref={moreRef}>
          <span aria-hidden="true">&hellip;</span>
          <button type="button" className={styles.button} onClick={() => setOpen(true)}>
            Read more <span className={styles.arrow}>&rarr;</span>
          </button>
        </span>
      </p>
      <Modal open={open} onClose={close} title="AI summary" meta={`${country} // ${week}`}>
        <p className={styles.full}>{text}</p>
      </Modal>
    </div>
  );
}
