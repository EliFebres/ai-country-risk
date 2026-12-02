'use client';

import { useLayoutEffect, useRef, useState, type RefObject } from 'react';

/** A ref for a list and how many of its `total` rows fit whole, so a row that would be cut off is not rendered.
 *  `gap` is the gap between rows, in design pixels. */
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
