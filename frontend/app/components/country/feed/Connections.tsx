'use client';

import { useId, type CSSProperties } from 'react';
import { CD } from '@/app/lib/country/animation';
import { useLoad } from '../../worldmap/LoadContext';
import { Enter } from '../Enter';
import type { LinkEmphasis } from './ArticleRow';
import styles from './Connections.module.css';

/** One article-to-category link. */
export type Link = {
  /** The article's slot, from the top. */
  article: number;
  /** The category's slot, from the top. */
  category: number;
  color: string;
};

type ConnectionsProps = {
  links: Link[];
  /** Number of article slots and of category slots; the slot centers are fixed fractions of the height. */
  articleSlots: number;
  categorySlots: number;
  /** How each link stands while something in the feed is hovered. */
  emphasisOf: (link: Link) => LinkEmphasis;
  /** When a link's curve starts drawing, in ms from the start of the load sequence. */
  drawAt: (link: Link, order: number) => number;
  /** Colors of the category end dots, top to bottom. */
  categoryColors: string[];
  /** The link a spark is running along right now, with a key that changes per run. */
  spark: { link: number; run: number } | null;
};

/** The center of slot `index` of `count`, in percent of the height. */
export const slotCenter = (index: number, count: number): number => ((index + 0.5) / count) * 100;

/** The curve of a link in the stretched 100 x 100 box: flat out of the article, flat into the category. */
const curve = (y1: number, y2: number): string => `M0 ${y1.toFixed(2)} C 52 ${y1.toFixed(2)}, 48 ${y2.toFixed(2)}, 100 ${y2.toFixed(2)}`;

/**
 * The curves that map each article to the categories it touched, with a white dot at each
 * article and a ringed dot at each category. A stretched SVG, so the curves land on the rows at
 * any height.
 */
export function Connections({ links, articleSlots, categorySlots, emphasisOf, drawAt, categoryColors, spark }: ConnectionsProps) {
  const id = useId().replace(/:/g, '');
  const { landed } = useLoad();
  /** When the first curve ending at a slot draws; null when none ends there, and the slot gets no dot. */
  const firstDrawOf = (side: 'article' | 'category', slot: number): number | null => {
    const draws = links.flatMap((link, order) => (link[side] === slot ? [drawAt(link, order)] : []));
    return draws.length ? Math.min(...draws) : null;
  };
  const sparkLink = spark ? links[spark.link] : undefined;

  return (
    <div className={styles.connections}>
      <svg className={styles.svg} aria-hidden="true" viewBox="0 0 100 100" preserveAspectRatio="none">
        <defs>
          {links.map((link, order) => (
            <clipPath key={order} id={`${id}-draw-${order}`}>
              <rect
                className={styles.draw}
                x={-2}
                y={-10}
                width={104}
                height={120}
                style={{ '--at': `${landed ? 0 : drawAt(link, order)}ms` } as CSSProperties}
              />
            </clipPath>
          ))}
          <clipPath id={`${id}-spark`}>
            <rect key={spark?.run} className={styles.sparkWindow} x={-6} y={-10} width={6} height={120} />
          </clipPath>
        </defs>
        {links.map((link, order) => (
          <g key={order} clipPath={`url(#${id}-draw-${order})`}>
            <path
              className={styles.curve}
              d={curve(slotCenter(link.article, articleSlots), slotCenter(link.category, categorySlots))}
              stroke={link.color}
              data-emphasis={emphasisOf(link)}
              vectorEffect="non-scaling-stroke"
            />
          </g>
        ))}
        {sparkLink && (
          <g clipPath={`url(#${id}-spark)`}>
            <path
              className={styles.spark}
              d={curve(slotCenter(sparkLink.article, articleSlots), slotCenter(sparkLink.category, categorySlots))}
              vectorEffect="non-scaling-stroke"
            />
          </g>
        )}
      </svg>

      {Array.from({ length: articleSlots }, (_, slot) => {
        const at = firstDrawOf('article', slot);
        return (
          at !== null && (
            <div key={slot} className={styles.articleDotAt} style={{ top: `${slotCenter(slot, articleSlots)}%` }}>
              <Enter className={styles.articleDot} kind="pop" at={at} duration={CD.dotPop} />
            </div>
          )
        );
      })}
      {categoryColors.map((color, slot) => {
        const at = firstDrawOf('category', slot);
        return (
          at !== null && (
            <div key={slot} className={styles.categoryDotAt} style={{ top: `${slotCenter(slot, categorySlots)}%` }}>
              <Enter className={styles.categoryDot} kind="pop" at={at + CD.curve} duration={CD.dotPop} style={{ borderColor: color }} />
            </div>
          )
        );
      })}
    </div>
  );
}
