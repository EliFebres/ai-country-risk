'use client';

import { MISSING } from '@/app/lib/worldmap/format';
import { formatImpact } from '@/app/lib/country/format';
import type { Article } from '@/app/lib/country/types';
import { Code } from '../../worldmap/ui/Code';
import styles from './ArticleRow.module.css';

/** How a row stands while something in the feed is hovered: lit (linked), dimmed, or neither. */
export type LinkEmphasis = 'lit' | 'dim' | 'none';

type ArticleRowProps = {
  article: Article;
  /** Position in the feed, newest first. */
  index: number;
  emphasis: LinkEmphasis;
  /** The article falls in the week hovered on the chart. */
  inHoveredWeek: boolean;
  onHover: (index: number | null) => void;
};

/** One article of the feed: date, headline, source and impact on the score. Opens the article. */
export function ArticleRow({ article, index, emphasis, inHoveredWeek, onHover }: ArticleRowProps) {
  return (
    <a
      className={styles.row}
      href={article.url}
      target="_blank"
      rel="noopener"
      aria-label={`Open article: ${article.title}`}
      data-article={index}
      data-emphasis={emphasis}
      data-week={inHoveredWeek}
      onPointerEnter={() => onHover(index)}
      onPointerLeave={() => onHover(null)}
      onFocus={() => onHover(index)}
      onBlur={() => onHover(null)}
    >
      <Code className={styles.date}>{article.date ?? MISSING}</Code>
      <div className={styles.title}>{article.title}</div>
      <Code tone="bright" className={styles.source}>
        {article.source ?? MISSING}
      </Code>
      <Code plain tone={article.impact >= 0 ? 'accent' : 'teal'} className={styles.impact}>
        {formatImpact(article.impact)}
      </Code>
    </a>
  );
}
