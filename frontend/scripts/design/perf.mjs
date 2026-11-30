// Measure the idle frame rate of the page (ANIMATION_SPEC section 1: hold 60 fps, no long tasks).
//
//   node scripts/design/perf.mjs [--url http://localhost:3000/] [--seconds 10]
//
// Opens the page at 1920 x 1080 without ?still, waits for the load sequence, then counts
// animation frames and long tasks while the idle loops run. Run it against `npm run start`
// (a production build) for numbers that mean something; the dev server is slower.
import { chromium } from 'playwright';

const args = Object.fromEntries(process.argv.slice(2).map((a, i, all) => (a.startsWith('--') ? [a.slice(2), all[i + 1]] : [])).filter(Boolean));
const url = args.url ?? 'http://localhost:3000/';
const seconds = Number(args.seconds ?? 10);

const browser = await chromium.launch({ headless: false }).catch(() => chromium.launch());
const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
await page.goto(url, { waitUntil: 'load' });
await page.waitForTimeout(5000);

const result = await page.evaluate(
  (ms) =>
    new Promise((done) => {
      const gaps = [];
      let longTasks = 0;
      new PerformanceObserver((list) => { longTasks += list.getEntries().length; }).observe({ type: 'longtask' });
      let last = performance.now();
      const start = last;
      const tick = (now) => {
        gaps.push(now - last);
        last = now;
        if (now - start < ms) requestAnimationFrame(tick);
        else {
          gaps.sort((a, b) => a - b);
          done({
            fps: Math.round((gaps.length / (now - start)) * 1000 * 10) / 10,
            medianFrameMs: Math.round(gaps[Math.floor(gaps.length / 2)] * 10) / 10,
            p99FrameMs: Math.round(gaps[Math.floor(gaps.length * 0.99)] * 10) / 10,
            longTasks,
          });
        }
      };
      requestAnimationFrame(tick);
    }),
  seconds * 1000,
);
console.log(JSON.stringify(result));
await browser.close();
