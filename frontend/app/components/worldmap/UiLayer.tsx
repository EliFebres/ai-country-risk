import type { ReactNode } from 'react';
import styles from './UiLayer.module.css';

type UiLayerProps = {
  /** The page header. */
  header: ReactNode;
  /** The panels laid out under the header (the overlay grid's children). */
  children: ReactNode;
};

/**
 * The UI layer's frame (DESIGN_SPEC section 2, layer 3): the header on its fade, and under it
 * the overlay grid of 420 px, free space and 400 px that the panels sit in.
 */
export function UiLayer({ header, children }: UiLayerProps) {
  return (
    <div className={styles.ui}>
      <div className={styles.headerWrap}>{header}</div>
      <div className={styles.body}>
        <div className={styles.grid}>{children}</div>
      </div>
    </div>
  );
}
