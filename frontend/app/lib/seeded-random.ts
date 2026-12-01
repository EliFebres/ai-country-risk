// app/lib/seeded-random.ts
// A seeded pseudo-random generator for decorative animation geometry that must be the same on every render.

/** Hash a string to a 32-bit seed (FNV-1a). */
function hash(text: string): number {
  let h = 2166136261;
  for (let i = 0; i < text.length; i++) {
    h ^= text.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

/**
 * A seeded random number generator (mulberry32).
 *
 * @param seed - Any string; the same string always yields the same sequence.
 * @returns A function returning the next number in `[0, 1)`.
 */
export function seededRandom(seed: string): () => number {
  let a = hash(seed);
  return () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
