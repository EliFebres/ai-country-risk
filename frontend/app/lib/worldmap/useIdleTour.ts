import { useEffect, useRef } from 'react';

type IdleTourOptions = {
  /** ISO2 of every country the tour may show; an empty list disables it. */
  countries: string[];
  /** ISO2 of the country shown now, so a pick never repeats it; null when none. */
  current: string | null;
  /** Called with the next country when the tour advances. */
  onPick: (iso2: string) => void;
  /** The least idle time before the tour moves on, in ms; also how soon it starts after being switched on. */
  startDelayMs?: number;
  /** How long each country is shown, in ms. */
  intervalMs?: number;
  /** The tour's switch (the header's play button). */
  enabled: boolean;
};

/**
 * What counts as the visitor using the page: any of these holds the tour until the page has been left alone again.
 * The tour's own map pans do not fire them on `window`, so it never mistakes its own motion for activity.
 */
const INTERACTION_EVENTS = ['pointerdown', 'mousemove', 'keydown', 'wheel', 'touchstart'] as const;

/**
 * The slideshow: every `intervalMs` it shows a random country (never the current one). Every country gets that
 * long, the one the page opened on included. It never moves on under the visitor's hands: a pick that falls due
 * within `startDelayMs` of an interaction waits until the page has been idle that long, and the tour waits while
 * the tab is hidden. Switched on by hand, it makes its first pick after `startDelayMs` instead, so pressing play
 * is seen to do something.
 */
export function useIdleTour({ countries, current, onPick, startDelayMs = 5000, intervalMs = 40000, enabled }: IdleTourOptions): void {
  // The inputs are read through refs so the listeners attach once, not again after every pick.
  const countriesRef = useRef(countries);
  const currentRef = useRef(current);
  const onPickRef = useRef(onPick);
  countriesRef.current = countries;
  currentRef.current = current;
  onPickRef.current = onPick;
  /** The tour has been off at some point, so it is now on because the visitor switched it on. */
  const wasOff = useRef(false);

  useEffect(() => {
    if (!enabled) {
      wasOff.current = true;
      return;
    }

    let timer: number | undefined;
    /** When the next pick is due, as a `Date.now()` time. */
    let dueAt = Date.now() + (wasOff.current ? startDelayMs : intervalMs);

    const pickNext = () => {
      const list = countriesRef.current;
      if (list.length === 0) return;
      const pool = list.length > 1 ? list.filter((iso2) => iso2 !== currentRef.current) : list;
      const next = pool[Math.floor(Math.random() * pool.length)];
      if (next) onPickRef.current(next);
    };

    const schedule = () => {
      window.clearTimeout(timer);
      timer = window.setTimeout(() => {
        pickNext();
        dueAt = Date.now() + intervalMs;
        schedule();
      }, Math.max(0, dueAt - Date.now()));
    };

    /** The visitor is using the page: the next pick is at least `startDelayMs` away. */
    const hold = () => {
      const earliest = Date.now() + startDelayMs;
      if (dueAt >= earliest) return;
      dueAt = earliest;
      schedule();
    };

    const onVisibility = () => {
      if (document.hidden) {
        // Nothing moves while the tab is hidden, so countries do not change unseen.
        window.clearTimeout(timer);
        timer = undefined;
      } else {
        // The country is seen afresh, so it gets its full time.
        dueAt = Date.now() + intervalMs;
        schedule();
      }
    };

    for (const event of INTERACTION_EVENTS) window.addEventListener(event, hold, { passive: true });
    document.addEventListener('visibilitychange', onVisibility);
    if (!document.hidden) schedule();

    return () => {
      for (const event of INTERACTION_EVENTS) window.removeEventListener(event, hold);
      document.removeEventListener('visibilitychange', onVisibility);
      window.clearTimeout(timer);
    };
  }, [enabled, startDelayMs, intervalMs]);
}
