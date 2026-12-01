'use client';

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type RefObject } from 'react';
import { seededRandom } from '@/app/lib/seeded-random';
import { CATEGORY_COLOR } from '@/app/lib/worldmap/tokens';
import type { Category } from '@/app/lib/worldmap/types';
import { CD, CS, CT, LOOP } from '@/app/lib/country/animation';
import { articleWeek } from '@/app/lib/country/format';
import type { Article } from '@/app/lib/country/types';
import { useLoad } from '../../worldmap/LoadContext';
import { Code } from '../../worldmap/ui/Code';
import { Label } from '../../worldmap/ui/Label';
import { Enter } from '../Enter';
import { ArticleRow, type LinkEmphasis } from './ArticleRow';
import { CategoryChip } from './CategoryChip';
import { Connections, type Link } from './Connections';
import styles from './ArticleFeed.module.css';

type ArticleFeedProps = {
  /** The country's name, for the head row. */
  country: string;
  /** ISO date of the week on screen; gives the articles' dates their year. */
  runDate: string;
  articles: Article[];
  /** The categories, in chip order. */
  categories: Category[];
  /** ISO date of the week hovered on the chart; its articles are marked. */
  hoverWeek: string | null;
  /** A category to pulse once (a key input of it is hovered), with a counter that changes per pulse. */
  pulse: { category: Category; count: number } | null;
};

/** The smallest article slot, in px (`.slot` in ArticleFeed.module.css). */
const SLOT_MIN_HEIGHT = 30;

/**
 * How many article slots fit the column at their smallest, so a row that would be cut off is not
 * rendered and the slots keep the fixed fractions the curves land on.
 */
function useSlotsThatFit(total: number): { ref: RefObject<HTMLDivElement | null>; fit: number } {
  const ref = useRef<HTMLDivElement | null>(null);
  const [fit, setFit] = useState(total);
  useLayoutEffect(() => {
    const column = ref.current;
    if (!column) return;
    // clientHeight is in layout (design) pixels, so the stage scale does not matter.
    const measure = () => setFit(Math.max(0, Math.min(total, Math.floor(column.clientHeight / SLOT_MIN_HEIGHT))));
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(column);
    return () => observer.disconnect();
  }, [total]);
  return { ref, fit };
}

/** What the pointer is on inside the feed. */
type FeedHover = { kind: 'article'; index: number } | { kind: 'category'; category: Category } | null;

/**
 * The spark of the idle loop: every 4 to 7 s one link is picked (seeded, so runs repeat) and a
 * bright dash travels it; when it lands, the link's category is reported so its chip can flash.
 */
function useSpark(linkCount: number, idle: boolean, onArrive: (link: number) => void) {
  const [spark, setSpark] = useState<{ link: number; run: number } | null>(null);
  useEffect(() => {
    if (!idle || linkCount === 0) {
      setSpark(null);
      return;
    }
    const random = seededRandom('feed-spark');
    let run = 0;
    let wait: number | undefined;
    let land: number | undefined;
    const schedule = () => {
      wait = window.setTimeout(() => {
        const link = Math.floor(random() * linkCount);
        run += 1;
        setSpark({ link, run });
        land = window.setTimeout(() => onArrive(link), LOOP.sparkTravel);
        schedule();
      }, LOOP.sparkMinGap + random() * (LOOP.sparkMaxGap - LOOP.sparkMinGap));
    };
    schedule();
    return () => {
      window.clearTimeout(wait);
      window.clearTimeout(land);
    };
  }, [idle, linkCount, onArrive]);
  return spark;
}

/**
 * The article feed mapped to the categories each article touched: the article rows on the left,
 * the category chips on the right, and a curve for every link between them. Hovering a row or a
 * chip lights its links and dims the rest.
 */
export function ArticleFeed({ country, runDate, articles: all, categories, hoverWeek, pulse }: ArticleFeedProps) {
  const { idle } = useLoad();
  // The heaviest articles come first, so the rows that fit are the ones that weigh most.
  const { ref: articlesRef, fit } = useSlotsThatFit(all.length);
  const articles = useMemo(() => all.slice(0, fit), [all, fit]);
  const [hover, setHover] = useState<FeedHover>(null);
  const hoverArticle = useCallback((index: number | null) => setHover(index === null ? null : { kind: 'article', index }), []);
  const hoverCategory = useCallback((category: Category | null) => setHover(category === null ? null : { kind: 'category', category }), []);

  const links = useMemo<Link[]>(
    () =>
      articles.flatMap((article, index) =>
        article.categories.map((category) => ({ article: index, category: categories.indexOf(category), color: CATEGORY_COLOR[category] })),
      ),
    [articles, categories],
  );

  /** Per category: how many times a spark has landed on it. */
  const [arrivals, setArrivals] = useState<Record<string, number>>({});
  const onArrive = useCallback(
    (link: number) => {
      const category = categories[links[link]?.category];
      if (category) setArrivals((seen) => ({ ...seen, [category]: (seen[category] ?? 0) + 1 }));
    },
    [categories, links],
  );
  const spark = useSpark(links.length, idle, onArrive);

  const linked = (index: number, category: Category): boolean => articles[index].categories.includes(category);
  const articleEmphasis = (index: number): LinkEmphasis => {
    if (!hover) return 'none';
    if (hover.kind === 'article') return hover.index === index ? 'lit' : 'none';
    return linked(index, hover.category) ? 'lit' : 'dim';
  };
  const categoryEmphasis = (category: Category): LinkEmphasis => {
    if (!hover) return 'none';
    if (hover.kind === 'category') return hover.category === category ? 'lit' : 'none';
    return linked(hover.index, category) ? 'lit' : 'dim';
  };
  const linkEmphasis = (link: Link): LinkEmphasis => {
    if (!hover) return 'none';
    const lit = hover.kind === 'article' ? hover.index === link.article : categories[link.category] === hover.category;
    return lit ? 'lit' : 'dim';
  };

  const rowAt = (index: number): number => CT.feed + index * CS.articleRow;
  const chipAt = (slot: number): number => CT.feed + slot * CS.chip;
  /** A curve draws once both of its ends are in, in article order. */
  const drawAt = (link: Link, order: number): number =>
    Math.max(rowAt(link.article), chipAt(link.category)) + CD.row + order * CS.curve;

  return (
    <>
      <Enter className={styles.head} at={CT.feed} duration={CD.fade}>
        <div className={styles.headLeft}>
          <Label>Article feed // category map</Label>
          <Code tone="mid">{`${country} // last ${articles.length} articles`}</Code>
        </div>
        <Code>Impact on score</Code>
      </Enter>

      <div className={styles.body}>
        <div ref={articlesRef} className={styles.articles}>
          {articles.map((article, index) => (
            <div key={article.url} className={styles.slot}>
              <Enter className={styles.fill} kind="fromLeft" at={rowAt(index)} duration={CD.row}>
                <ArticleRow
                  article={article}
                  index={index}
                  emphasis={articleEmphasis(index)}
                  inHoveredWeek={hoverWeek !== null && article.date !== null && articleWeek(article.date, runDate) === hoverWeek}
                  onHover={hoverArticle}
                />
              </Enter>
            </div>
          ))}
        </div>

        <Connections
          // New articles redraw their curves.
          key={articles.map((article) => article.url).join('|')}
          links={links}
          articleSlots={articles.length}
          categorySlots={categories.length}
          emphasisOf={linkEmphasis}
          drawAt={drawAt}
          categoryColors={categories.map((category) => CATEGORY_COLOR[category])}
          spark={spark}
        />

        <div className={styles.chips}>
          {categories.map((category, slot) => (
            <div key={category} className={styles.slot}>
              <Enter className={styles.fill} kind="fromRight" at={chipAt(slot)} duration={CD.row}>
                <CategoryChip
                  category={category}
                  count={articles.filter((article) => article.categories.includes(category)).length}
                  countAt={chipAt(slot) + CD.row + CD.curve}
                  emphasis={categoryEmphasis(category)}
                  pulse={(arrivals[category] ?? 0) + (pulse?.category === category ? pulse.count : 0)}
                  onHover={hoverCategory}
                />
              </Enter>
            </div>
          ))}
        </div>
      </div>
    </>
  );
}
