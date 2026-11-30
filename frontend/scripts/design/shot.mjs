// Screenshot a page at fixed viewports and fixed moments after load.
//
//   node verify/shot.mjs --url http://localhost:3000/?design=1 --name phase-3
//   node verify/shot.mjs --url file:///abs/path/world-map-reference.html --name reference --times 0
//
// Options
//   --name   <label>        file name prefix (required)
//   --url    <url>          page to open (required)
//   --out    <dir>          output folder (default design-check)
//   --w/--h  <px>           viewport (default 1440 x 810; the artboard size)
//   --scale  <n>            deviceScaleFactor (default 2 for crisp inspection)
//   --times  <ms,ms,...>    when to capture after the page's "load" event (default 250,900,1800,4500)
//                           several moments catch the load-in animation; the last one is the settled frame
//   --also   <WxH,...>      extra viewports captured at the last time only (default 1920x1080,1280x720)
//
// Output: <out>/<name>-<w>x<h>-t<ms>.png. Look at every file with an image viewer (Read tool), not just the exit code.
import { chromium } from 'playwright';
import { mkdirSync } from 'node:fs';
import { resolve } from 'node:path';

const args = Object.fromEntries(process.argv.slice(2).map((a, i, all) => a.startsWith('--') ? [a.slice(2), all[i + 1]] : []).filter(Boolean));
const url = args.url, name = args.name;
if (!url || !name) { console.error('need --url and --name'); process.exit(2); }
const out = resolve(args.out ?? 'design-check');
const W = +(args.w ?? 1440), H = +(args.h ?? 810), scale = +(args.scale ?? 2);
const times = (args.times ?? '250,900,1800,4500').split(',').map(Number);
const also = (args.also ?? '1920x1080,1280x720').split(',').filter(Boolean).map(s => s.split('x').map(Number));
mkdirSync(out, { recursive: true });

async function launch() {
  try { return await chromium.launch(); }                   // bundled chromium (npx playwright install chromium)
  catch { return await chromium.launch({ channel: 'chrome' }); } // or the installed Chrome
}

const browser = await launch();
async function capture(w, h, moments) {
  const ctx = await browser.newContext({ viewport: { width: w, height: h }, deviceScaleFactor: scale, colorScheme: 'dark' });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', e => errors.push(String(e)));
  page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
  const t0 = Date.now();
  await page.goto(url, { waitUntil: 'load' });
  await page.evaluate(() => document.fonts.ready);
  for (const t of moments) {
    const wait = t - (Date.now() - t0);
    if (wait > 0) await page.waitForTimeout(wait);
    const file = `${out}/${name}-${w}x${h}-t${t}.png`;
    await page.screenshot({ path: file, fullPage: false });
    console.log('wrote', file);
  }
  if (errors.length) console.log(`console/page errors at ${w}x${h}:\n  ` + errors.join('\n  '));
  await ctx.close();
}
await capture(W, H, times);
for (const [w, h] of also) await capture(w, h, [times.at(-1)]);
await browser.close();
