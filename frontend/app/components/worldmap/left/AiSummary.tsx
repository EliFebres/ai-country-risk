import styles from './AiSummary.module.css';

/** The AI-written summary paragraph for the selected country. */
export function AiSummary({ text }: { text: string }) {
  return <p className={styles.summary}>{text}</p>;
}
