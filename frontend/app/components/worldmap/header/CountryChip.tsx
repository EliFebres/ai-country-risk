import { Code } from '../ui/Code';
import { TypeIn } from '../ui/TypeIn';
import styles from './CountryChip.module.css';

type CountryChipProps = {
  iso2: string;
  name: string;
  /** When the name starts typing in, in ms from the start of the load sequence. */
  at: number;
};

/**
 * The country the Country Detail page shows: a blue square, the name (typing in on load) and
 * the ISO code. Not a control; the country changes from the World Map or the URL.
 */
export function CountryChip({ iso2, name, at }: CountryChipProps) {
  return (
    <div className={styles.chip}>
      <div className={styles.square} />
      <div className={styles.name}>
        <TypeIn text={name} delay={at} />
      </div>
      <Code size={10} tone="accent" plain>
        {iso2}
      </Code>
    </div>
  );
}
