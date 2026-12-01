'use client';

import { formatWeekShort } from '@/app/lib/worldmap/format';
import { CD, CS, CT } from '@/app/lib/country/animation';
import { Code } from '../../worldmap/ui/Code';
import { cx } from '../../worldmap/ui/Label';
import { Enter } from '../Enter';
import { PX, PY, type ChartView, type Plotted } from './useChartScale';
import styles from './ChartFrame.module.css';

/** Values of the horizontal gridlines on the shared 0 to 100 axis; multiples of 25 are major. */
const GRID_VALUES = [0, 12.5, 25, 37.5, 50, 62.5, 75, 87.5, 100];
/** Values that carry an axis label on both axes. */
const AXIS_VALUES = [0, 25, 50, 75, 100];
const CORNERS = ['topLeft', 'topRight', 'bottomLeft', 'bottomRight'] as const;

/** A week left of the plot (entering or leaving during a range change) is not drawn. */
export const isOnPlot = (point: Plotted): boolean => point.x > -0.05;

/**
 * The chart's gridlines: nine horizontal lines (major every 25) and one dashed vertical line per
 * week. A stretched SVG under everything else in the plot.
 */
export function ChartGrid({ plotted }: { plotted: Plotted[] }) {
  return (
    <svg className={styles.grid} aria-hidden="true" viewBox="0 0 100 100" preserveAspectRatio="none">
      {GRID_VALUES.map((value) => (
        <line
          key={value}
          className={value % 25 === 0 ? styles.gridMajor : styles.gridMinor}
          x1={0}
          x2={100}
          y1={PY(value)}
          y2={PY(value)}
          vectorEffect="non-scaling-stroke"
        />
      ))}
      {plotted.filter(isOnPlot).map((point) => (
        <line
          key={point.back}
          className={styles.gridWeek}
          x1={point.x}
          x2={point.x}
          y1={0}
          y2={100}
          opacity={point.alpha}
          vectorEffect="non-scaling-stroke"
        />
      ))}
    </svg>
  );
}

/**
 * The chart's frame over the plot: corner brackets, the top ruler ticks and x-axis diamonds of
 * every week, the risk axis on the left and the category axis on the right, with their titles.
 */
export function ChartFrame({ plotted }: { plotted: Plotted[] }) {
  const visible = plotted.filter(isOnPlot);
  return (
    <>
      {CORNERS.map((corner, index) => (
        <div key={corner} className={cx(styles.bracket, styles[corner])} style={{ animationDelay: `${index * -2}s` }}>
          <Enter className={styles.armX} kind="growX" at={CT.chartFrame} duration={CD.bracket} />
          <Enter className={styles.armY} kind="growY" at={CT.chartFrame} duration={CD.bracket} />
        </div>
      ))}

      {visible.map((point, index) => (
        <div key={point.back} style={{ opacity: point.alpha }}>
          <div className={styles.tickAt} style={{ left: `${point.x}%` }}>
            <Enter className={styles.tick} kind="growY" at={CT.chartFrame + index * CS.tick} duration={CD.bracket} />
          </div>
          <div className={styles.diamondAt} style={{ left: `${point.x}%` }}>
            <Enter className={styles.diamond} kind="pop" at={CT.chartFrame + index * CS.tick} duration={CD.bracket} />
          </div>
        </div>
      ))}

      {AXIS_VALUES.map((value, index) => (
        <div key={value}>
          <div className={styles.riskLabel} style={{ top: `${PY(value)}%` }}>
            <Enter at={CT.chartFrame + index * CS.axisLabel} duration={CD.fade}>
              <Code size={10} plain>
                {(value / 100).toFixed(2)}
              </Code>
            </Enter>
          </div>
          <div className={styles.categoryLabel} style={{ top: `${PY(value)}%` }}>
            <Enter at={CT.chartFrame + index * CS.axisLabel} duration={CD.fade}>
              <Code size={10} plain>
                {value / 25}
              </Code>
            </Enter>
          </div>
          <div className={styles.categoryTick} style={{ top: `${PY(value)}%` }}>
            <Enter className={styles.categoryTickBar} at={CT.chartFrame + index * CS.axisLabel} duration={CD.fade} />
          </div>
        </div>
      ))}
      <div className={styles.categoryAxis}>
        <Enter className={styles.categoryAxisLine} kind="growUp" at={CT.chartFrame} duration={CD.gridMajor} />
      </div>
      <div className={styles.riskTitle}>
        <Enter at={CT.chartFrame + AXIS_VALUES.length * CS.axisLabel} duration={CD.fade}>
          <Code plain>RISK 0-1</Code>
        </Enter>
      </div>
      <div className={styles.categoryTitle}>
        <Enter at={CT.chartFrame + AXIS_VALUES.length * CS.axisLabel} duration={CD.fade}>
          <Code plain>CAT 0-4</Code>
        </Enter>
      </div>
    </>
  );
}

type XStripProps = {
  view: ChartView;
  /** ISO date of the hovered week, if any; its label turns bright. */
  hoverWeek: string | null;
};

/**
 * The strip of week labels under the plot: a label on the weeks of the view's cadence, and the
 * bright tag of the latest week.
 */
export function XStrip({ view, hoverWeek }: XStripProps) {
  const count = view.points.length;
  const latest = view.points[count - 1];
  const hoverIndex = hoverWeek ? view.points.findIndex((point) => point.week === hoverWeek) : -1;
  const hoverIsExtra = hoverIndex >= 0 && hoverIndex < count - 1 && !view.labelled.includes(hoverIndex);
  return (
    // A new range or week re-flows the labels: the strip is keyed so they fade in afresh.
    <div className={styles.strip} key={`${latest.week}:${count}`}>
      {view.labelled.map((index, order) => (
        <div key={index} className={styles.weekLabel} style={{ left: `${PX(index, count)}%` }}>
          <Enter kind="fadeUpSmall" at={CT.chartFrame + order * CS.axisLabel} duration={CD.fade}>
            <Code size={10} plain tone={index === hoverIndex ? 'bright' : 'dim'} className={styles.weekText}>
              {formatWeekShort(view.points[index].week)}
            </Code>
          </Enter>
        </div>
      ))}
      {hoverIsExtra && (
        <div className={styles.weekLabel} style={{ left: `${PX(hoverIndex, count)}%` }}>
          <Code size={10} plain tone="bright" className={cx(styles.weekText, styles.weekExtra)}>
            {formatWeekShort(view.points[hoverIndex].week)}
          </Code>
        </div>
      )}
      <div className={styles.weekLabel} style={{ left: '100%' }}>
        <Enter kind="fadeUpSmall" at={CT.chartFrame + view.labelled.length * CS.axisLabel} duration={CD.fade}>
          <div className={styles.latestTag}>{formatWeekShort(latest.week)}</div>
        </Enter>
      </div>
    </div>
  );
}
