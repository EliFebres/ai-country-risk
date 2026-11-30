// app/lib/worldmap/flags.ts
//
// URL flags that make the page deterministic for screenshots and reviews.
//   ?still=1         the load sequence plays, then no idle loop runs
//   ?t=<ISO UTC>     fixes the clock (terminator, "live" tickers)
//   ?nomotion=1      behaves like prefers-reduced-motion
//   ?state=low|medium|high   forces the Risk Pulse state on the Country Detail page

/**
 * The clock used when `?t=` is absent. Frozen for the whole design phase so the terminator
 * always matches the reference. WIRE-UP: replace the fallback in `readFlags` with `new Date()`.
 */
export const FROZEN_CLOCK_ISO = '2026-10-19T18:00:00Z';

/** A Risk Pulse state that can be forced from the URL. */
export type ForcedState = 'low' | 'medium' | 'high';

const FORCED_STATES: ForcedState[] = ['low', 'medium', 'high'];

/** The page's URL flags, parsed. */
export type Flags = {
  /** No idle loops after the load sequence. */
  still: boolean;
  /** Treat the visitor as preferring reduced motion. */
  nomotion: boolean;
  /** The moment the page considers "now". */
  clock: Date;
  /** The Risk Pulse state to show whatever the score says; null follows the score. */
  state: ForcedState | null;
};

/** Flags used on the server and before the URL has been read. */
export const DEFAULT_FLAGS: Flags = {
  still: false,
  nomotion: false,
  clock: new Date(FROZEN_CLOCK_ISO),
  state: null,
};

/**
 * Parse the flags from a query string.
 *
 * @param search - `window.location.search` (or any query string).
 */
export function readFlags(search: string): Flags {
  const params = new URLSearchParams(search);
  const requested = params.get('t');
  const parsed = requested ? new Date(requested) : null;
  const clock = parsed && !Number.isNaN(parsed.getTime()) ? parsed : new Date(FROZEN_CLOCK_ISO);
  return {
    still: params.get('still') === '1',
    nomotion: params.get('nomotion') === '1',
    clock,
    state: FORCED_STATES.find((state) => state === params.get('state')) ?? null,
  };
}
