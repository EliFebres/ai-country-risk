import { Code } from './ui/Code';
import { CornerBrackets } from './ui/CornerBrackets';
import { GlobeIcon } from './ui/GlobeIcon';
import { Label } from './ui/Label';
import styles from './NarrowScreenGate.module.css';

/** What the World Map shows when the database holds no rated week: the narrow-screen gate's notice panel. */
export function NoData() {
  return (
    <main className={styles.gate}>
      <div className={styles.panel}>
        <CornerBrackets />
        <div className={styles.brand}>
          <GlobeIcon />
          <div className={styles.title}>AI Country Risk</div>
        </div>
        <Label size={11} tone="bright">
          No data
        </Label>
        <Code size={10} className={styles.readout}>
          No week has been rated yet
        </Code>
      </div>
    </main>
  );
}
