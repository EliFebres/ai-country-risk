import styles from './Modal.module.css';

/** The id of the element modals are drawn into (see Modal.tsx). */
export const MODAL_ROOT_ID = 'worldmap-modal-root';

/** The layer modals are drawn into, over the whole UI stage so a panel never clips them. */
export function ModalRoot() {
  return <div id={MODAL_ROOT_ID} className={styles.root} />;
}
