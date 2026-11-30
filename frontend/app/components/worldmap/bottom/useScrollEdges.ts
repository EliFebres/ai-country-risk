'use client';

import { useEffect, useState, type RefObject } from 'react';

/**
 * Whether a scroll area has more content above and below what is shown, kept current as it
 * scrolls or resizes. Drives the soft fades at the edges of the bottom bar's scrolling lists.
 */
export function useScrollEdges(ref: RefObject<HTMLElement | null>): { above: boolean; below: boolean } {
  const [edges, setEdges] = useState({ above: false, below: false });
  useEffect(() => {
    const area = ref.current;
    if (!area) return;
    const update = () => {
      const above = area.scrollTop > 1;
      const below = area.scrollTop + area.clientHeight < area.scrollHeight - 1;
      setEdges((current) => (current.above === above && current.below === below ? current : { above, below }));
    };
    update();
    area.addEventListener('scroll', update, { passive: true });
    const observer = new ResizeObserver(update);
    observer.observe(area);
    for (const child of area.children) observer.observe(child);
    return () => {
      area.removeEventListener('scroll', update);
      observer.disconnect();
    };
  }, [ref]);
  return edges;
}
