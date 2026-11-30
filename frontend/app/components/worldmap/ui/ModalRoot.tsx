import styles from './Modal.module.css';

/** The id of the element modals are drawn into (see Modal.tsx). */
export const MODAL_ROOT_ID = 'worldmap-modal-root';

/**
 * Where modals are drawn: a layer over the whole UI stage, so a modal opened from inside a panel
 * is not clipped by it, and is sized in design pixels like the rest of the UI.
 */
export function ModalRoot() {
  return <div id={MODAL_ROOT_ID} className={styles.root} />;
}
