// app/lib/worldmap/tokens.ts
// Risk thresholds and the design tokens SVG attributes and inline styles need as literals (mirrors globals.css).

import type { PulseState } from '../country/types';
import type { AlertSeverity, Category, Importance, RiskBand, RiskState } from './types';

/** Risk color scale, mirroring the `--risk-*` tokens in globals.css. */
export const RISK_COLORS = {
  high: '#ff2d55', // > 0.70
  elev: '#ffd60a', // 0.50–0.70
  low: '#39ff14', // < 0.50
} as const;

/**
 * Map a 0..1 risk score to its terminal color.
 *
 * @param r - Risk score (0..1); higher is worse.
 * @returns The hex color matching the `--risk-*` token for that band.
 */
export function colorForRisk(r: number): string {
  if (r > 0.7) return RISK_COLORS.high;
  if (r >= 0.5) return RISK_COLORS.elev;
  return RISK_COLORS.low;
}

/** Color of each risk band. */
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

/** Color of an upcoming event's node on the timeline, by importance. */
export const IMPORTANCE_COLOR: Record<Importance, string> = {
  high: RISK_COLORS.high,
  medium: RISK_COLORS.elev,
  low: '#9fc4ff',
};

/** Band of a score. Same thresholds as `colorForRisk`. */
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

/** The Risk Pulse's name for a score's state: same thresholds as `stateOf`. */
export function pulseStateOf(score: number): PulseState {
  if (score > 0.7) return 'high';
  if (score >= 0.4) return 'medium';
  return 'low';
}

/** The score range of each Risk Pulse state, as the pulse legend writes it. */
export const STATE_BANDS: Record<PulseState, string> = {
  low: '< 0.40',
  medium: '0.40 - 0.70',
  high: '> 0.70',
};
