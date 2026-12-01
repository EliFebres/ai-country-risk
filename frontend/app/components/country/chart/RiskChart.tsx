'use client';

import { useCallback, useEffect, useState, type PointerEvent } from 'react';
import { CD, CT } from '@/app/lib/country/animation';
import type { CountrySnapshot, RangeKey } from '@/app/lib/country/types';
import { Code } from '../../worldmap/ui/Code';
import { Label } from '../../worldmap/ui/Label';
import { Enter } from '../Enter';
import { ChartFrame, ChartGrid, XStrip } from './ChartFrame';
import { ChartLayers } from './ChartLayers';
import { ChartLegend } from './ChartLegend';
import { ChartOverlay } from './ChartOverlay';
import { HoverCrosshair, type HoveredWeek } from './HoverCrosshair';
import { RangeToggles } from './RangeToggles';
import { Readout } from './Readout';
import { useChartGeometry, useChartScale } from './useChartScale';
import styles from './RiskChart.module.css';

type RiskChartProps = {
  snapshot: CountrySnapshot;
  /** ISO date of the hovered week, or null. Owned by the page, which also lights that week's articles. */
  hoverWeek: string | null;
  onHoverWeek: (week: string | null) => void;
};

/**
 * The centerpiece: the risk score over time with the four category levels hung on a spine at
 * every week. A top row (title, range buttons, readout), the plot with its x strip, and the
 * legend. The plot is a stretched SVG plus an HTML overlay in percent, so it fills any cell.
 */
export function RiskChart({ snapshot, hoverWeek, onHoverWeek }: RiskChartProps) {
  const [picked, setPicked] = useState<RangeKey>(snapshot.range_default);
  // A week whose history is too short for the picked range falls back to the default.
  const pickedEnabled = snapshot.ranges.some((option) => option.key === picked && option.enabled);
  if (!pickedEnabled && picked !== snapshot.range_default) setPicked(snapshot.range_default);
  const range = pickedEnabled ? picked : snapshot.range_default;
  const view = useChartScale(snapshot, range);
  const { plotted, morphing } = useChartGeometry(view);

  /** Snap to the week nearest the pointer. */
  const onPointerMove = useCallback(
    (event: PointerEvent<HTMLDivElement>) => {
      const box = event.currentTarget.getBoundingClientRect();
      const count = view.points.length;
      if (count === 0) return;
      const position = ((event.clientX - box.left) / box.width) * (count - 1);
      const index = Math.max(0, Math.min(count - 1, Math.round(position)));
      onHoverWeek(view.points[index].week);
    },
    [view, onHoverWeek],
  );
  const clearHover = useCallback(() => onHoverWeek(null), [onHoverWeek]);

  // Escape clears the hover; a new range or week does too.
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') clearHover();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [clearHover]);
  useEffect(clearHover, [view, clearHover]);

  const hoverIndex = hoverWeek && !morphing ? view.points.findIndex((point) => point.week === hoverWeek) : -1;
  const hoverBack = hoverIndex >= 0 ? view.points.length - 1 - hoverIndex : null;
  const hoveredPlot = hoverBack === null ? undefined : plotted.find((point) => point.back === hoverBack);
  const hovered: HoveredWeek | null = hoveredPlot ? { plotted: hoveredPlot, point: view.points[hoverIndex] } : null;

  return (
    <>
      <div className={styles.top}>
        <div className={styles.titles}>
          <Enter at={CT.chartFrame} duration={CD.fade}>
            <Label>Risk score // time series</Label>
          </Enter>
          <Enter at={CT.chartFrame} duration={CD.fade}>
            <Code tone="mid">Risk score 0 - 1 // category levels 0 - 4</Code>
          </Enter>
          <RangeToggles ranges={snapshot.ranges} active={range} onChange={setPicked} />
        </div>
        <Readout readout={snapshot.readout} />
      </div>

      <div className={styles.plotBlock}>
        <div className={styles.plot} data-plot onPointerMove={onPointerMove} onPointerLeave={clearHover}>
          <ChartGrid plotted={plotted} />
          <ChartLayers plotted={plotted} hoverBack={hoverBack} />
          <ChartFrame plotted={plotted} />
          <div className={styles.scan} />
          <ChartOverlay
            plotted={plotted}
            view={view}
            score={snapshot.readout.score}
            levels={snapshot.readout.category_level}
            hoverBack={hoverBack}
          />
          <HoverCrosshair hovered={hovered} />
        </div>
        <XStrip view={view} hoverWeek={hovered ? hoverWeek : null} />
      </div>

      <ChartLegend score={snapshot.readout.score} levels={snapshot.readout.category_level} />
    </>
  );
}
