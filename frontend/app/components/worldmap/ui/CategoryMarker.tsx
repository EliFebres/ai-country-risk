import { CATEGORY_COLOR } from '@/app/lib/worldmap/tokens';
import type { Category } from '@/app/lib/worldmap/types';

/** Marker geometry (DESIGN_SPEC section 6): size, stroke width, and the inset they leave. */
const SIZE = 10;
const STROKE = 1.3;
const RADIUS = SIZE / 2 - STROKE;
const CENTER = SIZE / 2;
const NEAR = STROKE;
const FAR = SIZE - STROKE;

/** The shape each category is drawn with. */
const SHAPE: Record<Category, 'circle' | 'square' | 'diamond' | 'triangle'> = {
  FRICTION: 'circle',
  ORDER: 'square',
  INFORMATION: 'diamond',
  EDGE: 'triangle',
};

/** A category's 10 px marker: a circle, square, diamond or triangle outlined in its color. */
export function CategoryMarker({ category }: { category: Category }) {
  const paint = { fill: '#060b17', stroke: CATEGORY_COLOR[category], strokeWidth: STROKE };
  const shape = SHAPE[category];
  return (
    <svg aria-hidden="true" viewBox={`0 0 ${SIZE} ${SIZE}`} width={SIZE} height={SIZE} style={{ display: 'block' }}>
      {shape === 'circle' && <circle cx={CENTER} cy={CENTER} r={RADIUS} {...paint} />}
      {shape === 'square' && <rect x={CENTER - RADIUS} y={CENTER - RADIUS} width={RADIUS * 2} height={RADIUS * 2} {...paint} />}
      {shape === 'diamond' && (
        <polygon points={`${CENTER},${NEAR} ${FAR},${CENTER} ${CENTER},${FAR} ${NEAR},${CENTER}`} {...paint} />
      )}
      {shape === 'triangle' && <polygon points={`${CENTER},${NEAR} ${FAR},${FAR} ${NEAR},${FAR}`} {...paint} />}
    </svg>
  );
}
