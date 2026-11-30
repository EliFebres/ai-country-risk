// Print the bounding boxes of elements, in design px at 1440 x 810, to check layout against the spec.
//
//   node scripts/design/measure.mjs --url <url> --sel "section" [--settle 4500] [--w 1440 --h 810]
import { chromium } from 'playwright';

const args = Object.fromEntries(process.argv.slice(2).map((a, i, all) => (a.startsWith('--') ? [a.slice(2), all[i + 1]] : [])).filter(Boolean));
async function launch() {
  try { return await chromium.launch(); } catch { return await chromium.launch({ channel: 'chrome' }); }
}
const browser = await launch();
const page = await browser.newPage({ viewport: { width: Number(args.w ?? 1440), height: Number(args.h ?? 810) } });
page.on('pageerror', (e) => console.log('pageerror', String(e)));
page.on('console', (m) => { if (m.type() === 'error' || m.type() === 'warning') console.log(m.type(), m.text()); });
await page.goto(args.url, { waitUntil: 'load' });
await page.evaluate(() => document.fonts.ready);
await page.waitForTimeout(Number(args.settle ?? 4500));
const boxes = await page.$$eval(args.sel, (nodes) =>
  nodes.map((n) => {
    const r = n.getBoundingClientRect();
    const f = (x) => Math.round(x * 100) / 100;
    return `${n.tagName.toLowerCase()}.${String(n.className?.baseVal ?? n.className).slice(0, 60)}  x ${f(r.left)}..${f(r.right)}  y ${f(r.top)}..${f(r.bottom)}  (${f(r.width)} x ${f(r.height)})`;
  }),
);
console.log(boxes.join('\n'));
await browser.close();
