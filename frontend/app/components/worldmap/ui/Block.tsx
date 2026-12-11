'use client';

import type { ReactNode } from 'react';
import { AnimatePresence, motion } from 'motion/react';
import { D, EASE, STAGGER, sec } from '@/app/lib/worldmap/animation';
import { useDuration, useLoad } from '../LoadContext';

/** How far a block slides when its content is swapped, in design pixels. */
const SWAP_SHIFT = 10;
/** How many times slower a swap runs than its base durations, so a panel's change of country lasts about as long
 *  as the map's pan to that country (some 2.5 s from the first block leaving to the last one landing). */
const SWAP_PACE = 3;

type BlockProps = {
  children: ReactNode;
  /** When the block enters during the load sequence, in ms. */
  at: number;
  /** Where it enters from on load, in design pixels (default: a 6 px rise). */
  from?: { x?: number; y?: number };
  /** Length of the load entrance, in ms. */
  duration?: number;
  /** Identity of the content; a change slides the old content out left and the new in from the right. */
  swapKey?: string;
  /** Position among the blocks that swap together; staggers the swap top to bottom. */
  index?: number;
  className?: string;
};

/** One block of a panel: it rises in at its load moment and, given a `swapKey`, slides its content on change. */
export function Block({ children, at, from = { y: 6 }, duration = D.block, swapKey, index = 0, className }: BlockProps) {
  const { started, landed } = useLoad();
  const enterMs = useDuration(duration);
  const swapMs = useDuration(D.swapIn * SWAP_PACE);
  const swapOutMs = useDuration(D.swapOut * SWAP_PACE);
  const swapDelay = sec(index * STAGGER.swapBlock * SWAP_PACE);
  const hidden = landed ? { opacity: 0, x: SWAP_SHIFT, y: 0 } : { opacity: 0, x: from.x ?? 0, y: from.y ?? 0 };
  const shown = {
    opacity: 1,
    x: 0,
    y: 0,
    transition: landed
      ? { duration: sec(swapMs), delay: swapDelay, ease: EASE.enter }
      : { duration: sec(enterMs), delay: sec(at), ease: EASE.enter },
  };
  return (
    <AnimatePresence mode="wait" initial>
      <motion.div
        key={swapKey ?? 'block'}
        className={className}
        initial={hidden}
        animate={started ? shown : hidden}
        exit={{ opacity: 0, x: -SWAP_SHIFT, transition: { duration: sec(swapOutMs), delay: swapDelay } }}
      >
        {children}
      </motion.div>
    </AnimatePresence>
  );
}
