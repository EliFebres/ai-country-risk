// app/lib/worldmap/tokens.ts
//
// The few design tokens that SVG attributes and inline computed styles need as literals.
// They mirror globals.css; change both together.

import { RISK_COLORS } from '../risk';
import type { AlertSeverity, Category, Importance, RiskBand, RiskState } from './types';

/** Color of each risk band (from lib/risk.ts, which mirrors the `--risk-*` tokens). */
export const BAND_COLOR: Record<RiskBand, string> = RISK_COLORS;

/** Color of each risk state (`--state-*`). */
export const STATE_COLOR: Record<RiskState, string> = {
  calm: '#4ade80',
  active: '#9fc4ff',
  chaotic: '#ff4d4d',
};

/** Color of each category (`--cat-*`). */
export const CATEGORY_COLOR: Record<Category, string> = {
  FRICTION: '#ff8a3d',
  ORDER: '#3ed3c6',
  INFORMATION: '#b39dff',
  EDGE: '#4f8fe6',
};

/** The categories in display order. */
export const CATEGORIES: Category[] = ['FRICTION', 'ORDER', 'INFORMATION', 'EDGE'];

/** Color of each alert severity. */
export const SEVERITY_COLOR: Record<AlertSeverity, string> = {
  Critical: RISK_COLORS.high,
  Caution: RISK_COLORS.elev,
  Watch: '#9fc4ff',
};

/** Color of the lit dots for each event importance. */
export const IMPORTANCE_COLOR: Record<Importance, string> = {
  high: RISK_COLORS.high,
  medium: RISK_COLORS.elev,
  low: '#9fc4ff',
};

/** How many of the three importance dots are lit. */
export const IMPORTANCE_DOTS: Record<Importance, number> = { high: 3, medium: 2, low: 1 };

/** Band of a score. Same thresholds as `colorForRisk` in lib/risk.ts. */
export function bandOf(score: number): RiskBand {
  if (score > 0.7) return 'high';
  if (score >= 0.5) return 'elev';
  return 'low';
}

/** Risk state of a score: calm `< 0.40`, active `0.40 to 0.70`, chaotic `> 0.70`. */
export function stateOf(score: number): RiskState {
  if (score > 0.7) return 'chaotic';
  if (score >= 0.4) return 'active';
  return 'calm';
}
