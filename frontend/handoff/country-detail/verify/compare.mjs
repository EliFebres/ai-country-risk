// Compare a build screenshot against the reference render.
//
//   node verify/compare.mjs --ref handoff/reference/world-map-1440x810.png --got design-check/phase-3-1440x810-t4500.png --name phase-3
//
// Writes three files next to --got (or in --out):
//   <name>-diff.png        pixelmatch output: differing pixels in red over a faded reference
//   <name>-side.png        reference (left) and build (right) at the same scale, for a glance
//   <name>-blend.png       the two blended 50/50: misaligned edges show up as ghosting
// and prints the mismatch percentage. Expect < 1% once a phase is done. Text antialiasing alone sits around 0.1 to 0.3%.
// Both images must have the same pixel size (same viewport and deviceScaleFactor in shot.mjs).
//
// --ignore "x,y,w,h;x,y,w,h"  rectangles in design pixels (1440 x 810 stage) that are blacked out in both images before
//                             diffing, for regions that animate continuously (the Risk Pulse sphere on Country Detail).
//                             They are drawn as grey boxes in the diff so you can see what was skipped.
import { chromium } from 'playwright';
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
import { resolve, dirname, basename } from 'node:path';
import { PNG } from 'pngjs';
import pixelmatch from 'pixelmatch';

const args = Object.fromEntries(process.argv.slice(2).map((a, i, all) => a.startsWith('--') ? [a.slice(2), all[i + 1]] : []).filter(Boolean));
if (!args.ref || !args.got) { console.error('need --ref and --got'); process.exit(2); }
const ref = PNG.sync.read(readFileSync(args.ref));
const got = PNG.sync.read(readFileSync(args.got));
if (ref.width !== got.width || ref.height !== got.height) {
  console.error(`size mismatch: reference ${ref.width}x${ref.height}, build ${got.width}x${got.height}`); process.exit(1);
}
const out = resolve(args.out ?? dirname(args.got));
mkdirSync(out, { recursive: true });
const name = args.name ?? basename(args.got, '.png');

const scale = ref.width / 1440;   // design px -> image px
const ignored = (args.ignore ?? '').split(';').filter(Boolean).map(s => s.split(',').map(Number));
function blackout(png, [x, y, w, h], value) {
  for (let yy = Math.floor(y * scale); yy < Math.min(png.height, Math.ceil((y + h) * scale)); yy++)
    for (let xx = Math.floor(x * scale); xx < Math.min(png.width, Math.ceil((x + w) * scale)); xx++) {
      const i = (yy * png.width + xx) * 4; png.data[i] = png.data[i + 1] = png.data[i + 2] = value; png.data[i + 3] = 255;
    }
}
for (const r of ignored) { blackout(ref, r, 0); blackout(got, r, 0); }

const diff = new PNG({ width: ref.width, height: ref.height });
const bad = pixelmatch(ref.data, got.data, diff.data, ref.width, ref.height, { threshold: 0.12, alpha: 0.35, diffColor: [255, 45, 85] });
for (const r of ignored) blackout(diff, r, 70);
writeFileSync(`${out}/${name}-diff.png`, PNG.sync.write(diff));
const pct = (100 * bad / (ref.width * ref.height));
console.log(`mismatch ${pct.toFixed(3)}% (${bad} px) -> ${out}/${name}-diff.png`);

const dataUrl = p => 'data:image/png;base64,' + readFileSync(p).toString('base64');
const html = (body) => `<!doctype html><html><body style="margin:0;background:#000">${body}</body></html>`;
const w = ref.width / 2, h = ref.height / 2;   // show at 1x when captured at scale 2
async function launch() { try { return await chromium.launch(); } catch { return await chromium.launch({ channel: 'chrome' }); } }
const browser = await launch();
const page = await browser.newPage({ deviceScaleFactor: 1 });

await page.setViewportSize({ width: w * 2 + 12, height: h + 28 });
await page.setContent(html(
  `<div style="display:flex;gap:12px;font:600 12px system-ui;color:#9fc4ff">
     <div><div style="padding:6px 0">REFERENCE</div><img src="${dataUrl(args.ref)}" style="width:${w}px;height:${h}px;display:block"></div>
     <div><div style="padding:6px 0">BUILD (${name})</div><img src="${dataUrl(args.got)}" style="width:${w}px;height:${h}px;display:block"></div>
   </div>`));
await page.screenshot({ path: `${out}/${name}-side.png` });

await page.setViewportSize({ width: w, height: h });
await page.setContent(html(
  `<div style="position:relative;width:${w}px;height:${h}px">
     <img src="${dataUrl(args.ref)}" style="position:absolute;inset:0;width:100%;height:100%">
     <img src="${dataUrl(args.got)}" style="position:absolute;inset:0;width:100%;height:100%;opacity:.5">
   </div>`));
await page.screenshot({ path: `${out}/${name}-blend.png` });
await browser.close();
console.log(`wrote ${out}/${name}-side.png and ${out}/${name}-blend.png`);
