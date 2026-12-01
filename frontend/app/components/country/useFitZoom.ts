'use client';

import { useLayoutEffect, useRef, type RefObject } from 'react';

/** The custom property the factor is written to. */
const FIT_ZOOM = '--fit-zoom';

/** How many halvings the search for the zoom makes: 8 gives a step under half a percent. */
const SEARCH_STEPS = 8;

type FitZoom<Box extends HTMLElement, Content extends HTMLElement> = {
  /** Put on the element whose height is the room available. */
  boxRef: RefObject<Box | null>;
  /** Put on the element inside it that should fill that room; it receives `--fit-zoom`. */
  contentRef: RefObject<Content | null>;
};

/**
 * Sets `--fit-zoom` on the content to the largest factor in [min, max] at which it still fits its box's height.
 * Text reflows at each size, so the factor is searched rather than computed; the content's CSS decides what scales with it.
 */
export function useFitZoom<Box extends HTMLElement = HTMLDivElement, Content extends HTMLElement = HTMLDivElement>(
  min: number,
  max: number,
): FitZoom<Box, Content> {
  const boxRef = useRef<Box | null>(null);
  const contentRef = useRef<Content | null>(null);

  useLayoutEffect(() => {
    const box = boxRef.current;
    const content = contentRef.current;
    if (!box || !content) return;

    /** Both heights are read in the same (screen) units, so the stage's scale cancels out. */
    const fitsAt = (zoom: number): boolean => {
      content.style.setProperty(FIT_ZOOM, String(zoom));
      return content.getBoundingClientRect().height <= box.getBoundingClientRect().height + 0.5;
    };
    const fit = () => {
      const before = content.style.getPropertyValue(FIT_ZOOM);
      let best = min;
      if (fitsAt(max)) {
        best = max;
      } else {
        let low = min;
        let high = max;
        for (let step = 0; step < SEARCH_STEPS; step += 1) {
          const middle = (low + high) / 2;
          if (fitsAt(middle)) low = middle;
          else high = middle;
        }
        best = low;
      }
      const next = best.toFixed(3);
      content.style.setProperty(FIT_ZOOM, next === before ? before : next);
    };

    fit();
    const observer = new ResizeObserver(fit);
    observer.observe(box);
    observer.observe(content);
    return () => observer.disconnect();
  }, [min, max]);

  return { boxRef, contentRef };
}
