'use client';

import { useEffect, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { AnimatePresence, motion } from 'motion/react';
import { D, EASE, sec } from '@/app/lib/worldmap/animation';
import { Code } from './Code';
import { CornerBrackets } from './CornerBrackets';
import { Label } from './Label';
import { MODAL_ROOT_ID } from './ModalRoot';
import styles from './Modal.module.css';

type ModalProps = {
  open: boolean;
  onClose: () => void;
  /** The heading, for example "AI summary". */
  title: string;
  /** A note under the heading, for example "PORTUGAL // WK OF OCT 19". */
  meta?: string;
  /** A wider panel, for content laid out in columns. */
  wide?: boolean;
  children: ReactNode;
};

/** A glass modal over a dimmed page, drawn into the ModalRoot layer; closes on its button, an outside click or Escape.
 *  It swallows that Escape so the map does not also deselect its country. */
export function Modal({ open, onClose, title, meta, wide = false, children }: ModalProps) {
  const [root, setRoot] = useState<HTMLElement | null>(null);
  useEffect(() => setRoot(document.getElementById(MODAL_ROOT_ID)), []);

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      // Captured on the way down, so the page's own Escape handling never sees it.
      event.stopPropagation();
      onClose();
    };
    window.addEventListener('keydown', onKey, true);
    return () => window.removeEventListener('keydown', onKey, true);
  }, [open, onClose]);

  if (!root) return null;
  return createPortal(
    <AnimatePresence>
      {open && (
        <motion.div
          className={styles.backdrop}
          onClick={onClose}
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: sec(D.modalFade) }}
        >
          <motion.div
            className={wide ? `${styles.panel} ${styles.wide}` : styles.panel}
            role="dialog"
            aria-modal="true"
            aria-label={title}
            data-panel-in="true"
            onClick={(event) => event.stopPropagation()}
            initial={{ opacity: 0, y: 14, scale: 0.97 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 8, scale: 0.98 }}
            transition={{ duration: sec(D.modal), ease: EASE.enter }}
          >
            <CornerBrackets />
            <div className={styles.head}>
              <div className={styles.titles}>
                <Label size={11} tracking={14} tone="bright">
                  {title}
                </Label>
                {meta && <Code>{meta}</Code>}
              </div>
              <button type="button" className={styles.close} onClick={onClose} autoFocus>
                Close
              </button>
            </div>
            <div className={styles.body}>{children}</div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>,
    root,
  );
}
