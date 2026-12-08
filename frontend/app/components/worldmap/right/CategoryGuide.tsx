'use client';

import type { CSSProperties } from 'react';
import { CATEGORIES, CATEGORY_COLOR } from '@/app/lib/worldmap/tokens';
import type { Category } from '@/app/lib/worldmap/types';
import { CategoryMarker } from '../ui/CategoryMarker';
import { Code } from '../ui/Code';
import { Label } from '../ui/Label';
import { Modal } from '../ui/Modal';
import styles from './CategoryGuide.module.css';

/** What the guide says about one category. The questions, topics and weights are the backend's (docs/how-it-works.md). */
type CategoryNote = {
  /** The one question the category asks. */
  question: string;
  /** The question in plain words. */
  meaning: string;
  /** What the weekly checklist looks at for it. */
  watches: string[];
  /** Its share of the composite risk score, in percent. */
  weight: number;
};

const NOTES: Record<Category, CategoryNote> = {
  FRICTION: {
    question: 'What is taken, and how well does effort convert?',
    meaning: 'The cost of doing business and of keeping what you earn. High friction means money and effort are lost to the system before they become returns.',
    watches: ['Taxes', 'Inflation', 'Currency and capital', 'Regulation and courts', 'Corruption', 'Sovereign debt'],
    weight: 40,
  },
  ORDER: {
    question: 'Will the rules hold?',
    meaning: 'Whether the political and legal order stays intact. High order stress means the rules an investment relies on could change or stop being enforced.',
    watches: ['Government stability', 'Elections', 'Rule of law', 'Protest and unrest', 'Armed conflict', 'Political violence'],
    weight: 40,
  },
  INFORMATION: {
    question: 'Can what you know about the country be trusted?',
    meaning: 'Whether the facts you rely on are reliable. High information stress means the picture itself is in doubt, so every other reading is less certain.',
    watches: ['Press freedom', 'Official statistics and audit', 'Transparency and access'],
    weight: 20,
  },
  EDGE: {
    question: 'Is the system learning?',
    meaning: 'Whether the economy is still renewing itself: businesses forming and investment arriving, or firms and capital leaving. It is shown for context and does not move the risk score.',
    watches: ['Business formation', 'Investment'],
    weight: 0,
  },
};

/** What each level from 0 to 4 means, on every category. */
const LEVELS = [
  { level: 0, name: 'No stress', note: 'Normal functioning' },
  { level: 1, name: 'Minor', note: 'Ordinary politics and markets' },
  { level: 2, name: 'Meaningful', note: 'A problem an investor would price' },
  { level: 3, name: 'Serious', note: 'Threatens rules, currency or order' },
  { level: 4, name: 'Severe', note: 'Breakdown, or close to it' },
] as const;

/** The explainer behind the Global category trends info button: the four categories, how they combine into the
 *  risk score, what a conflict adds and what the investability badge says, and what the levels mean. */
export function CategoryGuide({ open, onClose }: { open: boolean; onClose: () => void }) {
  const weighed = CATEGORIES.filter((category) => NOTES[category].weight > 0);
  return (
    <Modal open={open} onClose={onClose} title="The four categories" meta="How a country's risk is read" wide>
      <div className={styles.guide}>
        <p className={styles.intro}>
          Every country is read through four categories. Each one asks a single question and is scored from 0 to 4,
          from published indicators and the last 30 days of news.
        </p>

        <div className={styles.cards}>
          {CATEGORIES.map((category, index) => {
            const note = NOTES[category];
            return (
              <section
                key={category}
                className={styles.card}
                style={{ '--category': CATEGORY_COLOR[category], '--i': index } as CSSProperties}
              >
                <header className={styles.cardHead}>
                  <CategoryMarker category={category} size={13} />
                  <div className={styles.name}>{category}</div>
                  <Code className={styles.weight}>{note.weight > 0 ? `${note.weight}% of score` : 'Context only'}</Code>
                </header>
                <div className={styles.question}>{note.question}</div>
                <p className={styles.meaning}>{note.meaning}</p>
                <div className={styles.watches}>
                  {note.watches.map((topic) => (
                    <span key={topic} className={styles.topic}>
                      {topic}
                    </span>
                  ))}
                </div>
              </section>
            );
          })}
        </div>

        <div className={styles.strip} style={{ '--i': 4 } as CSSProperties}>
          <div className={styles.stripHead}>
            <Label tone="mid">How they combine</Label>
            <Code>Share of the risk score</Code>
          </div>
          <div className={styles.mix}>
            {weighed.map((category) => (
              <div
                key={category}
                className={styles.share}
                style={{ flexGrow: NOTES[category].weight, '--category': CATEGORY_COLOR[category] } as CSSProperties}
              >
                <div className={styles.shareBar} />
                <Code tone="mid">{`${category} ${NOTES[category].weight}%`}</Code>
              </div>
            ))}
            <div className={`${styles.share} ${styles.unweighed}`} style={{ '--category': CATEGORY_COLOR.EDGE } as CSSProperties}>
              <div className={styles.shareBar} />
              <Code>Edge 0%</Code>
            </div>
          </div>
        </div>

        <div className={styles.strip} style={{ '--i': 5 } as CSSProperties}>
          <div className={styles.stripHead}>
            <Label tone="mid">Conflict and investability</Label>
            <Code>Read from the week&apos;s news</Code>
          </div>
          <p className={styles.legend}>
            A conflict adds to the risk score after the categories are combined, by its size and by where its damage lands. Armed conflict counts, and so does a hostile campaign by other means, such as cyberattacks or sabotage.
            Abroad: minor +0.05, medium +0.10, major +0.15. On home soil: minor +0.10, medium +0.20, major +0.30.
          </p>
          <p className={styles.legend}>
            The size is set by fixed cutoffs on what the news reported for the last 30 days. Minor: a death on the country&apos;s side, or something of its own out of action for 3 days.
            Medium: 25 deaths, 3 damaging attacks, or a regional service out for 7 days. Major: armies fighting each other, 83 deaths, or a national service out for 14 days.
            An incident that harmed nothing, or a conflict the country is only affected by, adds nothing.
          </p>
          <p className={styles.legend}>
            Uninvestable is a badge, shown when the week&apos;s news says foreign investors are barred from buying or
            selling the country&apos;s securities or from taking money out. It does not change the score.
          </p>
        </div>

        <div className={styles.strip} style={{ '--i': 6 } as CSSProperties}>
          <div className={styles.stripHead}>
            <Label tone="mid">Reading a level</Label>
            <Code>The same scale on every category</Code>
          </div>
          <div className={styles.levels}>
            {LEVELS.map(({ level, name, note }) => (
              <div key={level} className={styles.level} data-level={level}>
                <div className={styles.levelBar} />
                <div className={styles.levelHead}>
                  <span className={styles.levelNumber}>{level}</span>
                  <span className={styles.levelName}>{name}</span>
                </div>
                <div className={styles.levelNote}>{note}</div>
              </div>
            ))}
          </div>
          <p className={styles.legend}>
            In the panel, each bar is the mean level across all rated countries, the bright mark is the selected country,
            and the figure on the right is the change over four weeks.
          </p>
        </div>
      </div>
    </Modal>
  );
}
