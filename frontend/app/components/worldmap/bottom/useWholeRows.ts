'use client';

import { useLayoutEffect, useRef, useState, type RefObject } from 'react';

/**
 * How many whole rows fit in a list, so a row that would be cut off is not rendered at all
 * (DESIGN_SPEC section 7). Measures the list's height and its first row, and follows resizes.
 *
 * @param total - How many rows there are.
 * @param gap - The gap between rows, in design pixels.
 * @returns A ref for the list element and the number of rows to render.
 */
export function useWholeRows<T extends HTMLElement>(total: number, gap: number = 0): { ref: RefObject<T | null>; fit: number } {
  const ref = useRef<T>(null);
  const [fit, setFit] = useState(total);

  useLayoutEffect(() => {
    const list = ref.current;
    if (!list) return;
    const measure = () => {
      const row = list.firstElementChild as HTMLElement | null;
      if (!row) return;
      // offsetHeight is in layout (design) pixels, so the stage scale does not matter.
      const rows = Math.floor((list.clientHeight + gap) / (row.offsetHeight + gap));
      setFit(Math.max(1, Math.min(total, rows)));
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(list);
    return () => observer.disconnect();
  }, [total, gap]);

  return { ref, fit };
}
