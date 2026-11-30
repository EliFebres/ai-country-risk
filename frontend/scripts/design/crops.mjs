// Close-up crops of the five regions at 3x, for checking small text and alignment.
//
//   node verify/crops.mjs --url http://localhost:3000/?design=1&still=1 --name phase-6 [--out design-check/crops] [--settle 4500]
//
// The crop boxes are in design pixels on the 1440 x 810 stage, so a build crop lines up with the matching
// reference crop in reference/crops/ (same box, same scale).
import { chromium } from 'playwright';
import { mkdirSync } from 'node:fs';
import { resolve } from 'node:path';

const args = Object.fromEntries(process.argv.slice(2).map((a, i, all) => a.startsWith('--') ? [a.slice(2), all[i + 1]] : []).filter(Boolean));
if (!args.url || !args.name) { console.error('need --url and --name'); process.exit(2); }
const out = resolve(args.out ?? 'design-check/crops');
mkdirSync(out, { recursive: true });
const settle = +(args.settle ?? 4500);

export const REGIONS = {
  header:        { x: 0,    y: 0,   width: 1440, height: 72 },
  'left-sidebar':  { x: 12,   y: 64,  width: 434,  height: 548 },
  'right-sidebar': { x: 1006, y: 64,  width: 424,  height: 548 },
  'bottom-bar':    { x: 12,   y: 600, width: 1416, height: 200 },
  'map-center':    { x: 440,  y: 62,  width: 580,  height: 540 },
};

async function launch() { try { return await chromium.launch(); } catch { return await chromium.launch({ channel: 'chrome' }); } }
const browser = await launch();
const ctx = await browser.newContext({ viewport: { width: 1440, height: 810 }, deviceScaleFactor: 3, colorScheme: 'dark' });
const page = await ctx.newPage();
await page.goto(args.url, { waitUntil: 'load' });
await page.evaluate(() => document.fonts.ready);
await page.waitForTimeout(settle);
for (const [region, clip] of Object.entries(REGIONS)) {
  const file = `${out}/${args.name}-${region}.png`;
  await page.screenshot({ path: file, clip });
  console.log('wrote', file);
}
await browser.close();
