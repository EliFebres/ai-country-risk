import { CATEGORY_COLOR } from '@/app/lib/worldmap/tokens';
import type { Category } from '@/app/lib/worldmap/types';

/** The sizes a marker is drawn at, in design px. */
export type MarkerSize = 9 | 10 | 11 | 13;

/** Stroke width at each size (World Map DESIGN_SPEC section 6, Country Detail section 4). */
const STROKE: Record<MarkerSize, number> = { 9: 1.3, 10: 1.3, 11: 1.4, 13: 1.6 };

/** The marker's fill: the page color, so lines behind it do not show through. */
const FILL = '#060b17';
/** Opacity of the category color over the fill when the marker is filled (the chart's hover). */
const FILLED_OPACITY = 0.25;

/** The shape each category is drawn with. */
const SHAPE: Record<Category, 'circle' | 'square' | 'diamond' | 'triangle'> = {
  FRICTION: 'circle',
  ORDER: 'square',
  INFORMATION: 'diamond',
  EDGE: 'triangle',
};

type CategoryMarkerProps = {
  category: Category;
  /** Width and height in design px. */
  size?: MarkerSize;
  /** Tint the inside with the category color (the chart's hovered week). */
  filled?: boolean;
};

/** A category's marker: a circle, square, diamond or triangle outlined in its color. */
export function CategoryMarker({ category, size = 10, filled = false }: CategoryMarkerProps) {
  const stroke = STROKE[size];
  const radius = size / 2 - stroke;
  const center = size / 2;
  const near = stroke;
  const far = size - stroke;
  const color = CATEGORY_COLOR[category];
  const shape = SHAPE[category];
  const draw = (paint: { fill: string; stroke?: string; strokeWidth?: number; fillOpacity?: number }) => (
    <>
      {shape === 'circle' && <circle cx={center} cy={center} r={radius} {...paint} />}
      {shape === 'square' && <rect x={center - radius} y={center - radius} width={radius * 2} height={radius * 2} {...paint} />}
      {shape === 'diamond' && <polygon points={`${center},${near} ${far},${center} ${center},${far} ${near},${center}`} {...paint} />}
      {shape === 'triangle' && <polygon points={`${center},${near} ${far},${far} ${near},${far}`} {...paint} />}
    </>
  );
  return (
    <svg aria-hidden="true" viewBox={`0 0 ${size} ${size}`} width={size} height={size} style={{ display: 'block' }}>
      {draw({ fill: FILL, stroke: color, strokeWidth: stroke })}
      {filled && draw({ fill: color, fillOpacity: FILLED_OPACITY })}
    </svg>
  );
}
