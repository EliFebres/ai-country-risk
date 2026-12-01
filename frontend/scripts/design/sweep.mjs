// Screenshot one page at many desktop sizes, to check how the layout holds across monitors.
//
//   node scripts/design/sweep.mjs --url "http://localhost:3000/country/PT?still=1" --name sweep
//
// Options
//   --name   <label>      file name prefix (required)
//   --url    <url>        page to open (required)
//   --out    <dir>        output folder (default design-check/sweep)
//   --sizes  <WxH,...>    viewports (default: the common desktop sizes below)
//   --scale  <n>          deviceScaleFactor (default 1)
//   --settle <ms>         wait after load before the shot (default 5500)
//
// Output: <out>/<name>-<w>x<h>.png, plus one line per size with the page's scale and any element
// that overflows its cell (marked with data-cell) or the viewport.
import { chromium } from 'playwright';
import { mkdirSync } from 'node:fs';
import { resolve } from 'node:path';

const DEFAULT_SIZES =
  '1024x768,1280x720,1280x800,1280x1024,1366x768,1440x810,1440x900,1536x864,1600x900,1680x1050,' +
  '1920x1080,1920x1200,2560x1080,2560x1440,3440x1440,3840x2160';

const args = Object.fromEntries(
  process.argv.slice(2).map((a, i, all) => (a.startsWith('--') ? [a.slice(2), all[i + 1]] : [])).filter(Boolean),
);
if (!args.url || !args.name) {
  console.error('need --url and --name');
  process.exit(2);
}
const out = resolve(args.out ?? 'design-check/sweep');
const sizes = (args.sizes ?? DEFAULT_SIZES).split(',').map((size) => size.split('x').map(Number));
const settle = +(args.settle ?? 5500);
mkdirSync(out, { recursive: true });

const browser = await chromium.launch().catch(() => chromium.launch({ channel: 'chrome' }));
for (const [width, height] of sizes) {
  const context = await browser.newContext({
    viewport: { width, height },
    deviceScaleFactor: +(args.scale ?? 1),
    colorScheme: 'dark',
  });
  const page = await context.newPage();
  const errors = [];
  page.on('pageerror', (error) => errors.push(String(error)));
  await page.goto(args.url, { waitUntil: 'load' });
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(settle);
  const report = await page.evaluate(() => {
    const scale = getComputedStyle(document.documentElement).getPropertyValue('--s').trim();
    const overflow = [];
    for (const cell of document.querySelectorAll('[data-cell]')) {
      const box = cell.getBoundingClientRect();
      if (box.right > innerWidth + 1 || box.bottom > innerHeight + 1) overflow.push(`${cell.dataset.cell} leaves the viewport`);
      if (cell.scrollHeight > cell.clientHeight + 1) overflow.push(`${cell.dataset.cell} content taller by ${cell.scrollHeight - cell.clientHeight}`);
      if (cell.scrollWidth > cell.clientWidth + 1) overflow.push(`${cell.dataset.cell} content wider by ${cell.scrollWidth - cell.clientWidth}`);
      overflow.push(`${cell.dataset.cell} ${Math.round(box.width)}x${Math.round(box.height)}`);
    }
    return { scale, overflow };
  });
  const file = `${out}/${args.name}-${width}x${height}.png`;
  await page.screenshot({ path: file });
  console.log(`${width}x${height} s=${(+report.scale).toFixed(3)} ${report.overflow.join(' | ')}`);
  if (errors.length) console.log('  errors: ' + errors.join('; '));
  await context.close();
}
await browser.close();
