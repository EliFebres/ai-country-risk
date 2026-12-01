// Screenshots of the Country Detail page's interactive states, for the review pack
// (handoff/country-detail/VERIFY.md section 6).
//
//   node scripts/design/states-country.mjs [--base http://localhost:3000] [--out design-check/final/country] [--only name,name]
//
// Writes range-6M, range-ALL, hover-chart-week10, hover-article-row1, hover-chip-order,
// hover-keyinput-row3, hover-composition-friction, week-sep-21, state-low, state-high,
// country-ES, country-ZZ, reduced-motion-t900 and gate-1000x800.
import { chromium } from 'playwright';
import { mkdirSync } from 'node:fs';
import { resolve } from 'node:path';

const args = Object.fromEntries(process.argv.slice(2).map((a, i, all) => (a.startsWith('--') ? [a.slice(2), all[i + 1]] : [])).filter(Boolean));
const base = args.base ?? 'http://localhost:3000';
const out = resolve(args.out ?? 'design-check/final/country');
const only = args.only ? args.only.split(',') : null;
mkdirSync(out, { recursive: true });

const QUERY = '?still=1&t=2026-10-19T18:00:00Z';
const SETTLE_MS = 4500;
const ARTBOARD = { width: 1440, height: 810 };

async function launch() {
  try { return await chromium.launch(); } catch { return await chromium.launch({ channel: 'chrome' }); }
}
const browser = await launch();

/** Open the page in a fresh context, wait until it has settled, run `act`, then screenshot. */
async function shoot(name, { path = '/country/PT', viewport = ARTBOARD, query = QUERY, settle = SETTLE_MS, context = {}, act } = {}) {
  if (only && !only.includes(name)) return;
  const ctx = await browser.newContext({ viewport, deviceScaleFactor: 2, colorScheme: 'dark', ...context });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', (e) => errors.push(String(e)));
  page.on('console', (m) => { if (m.type() === 'error' || m.type() === 'warning') errors.push(m.text()); });
  await page.goto(base + path + query, { waitUntil: 'load' });
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(settle);
  if (act) await act(page);
  await page.screenshot({ path: `${out}/${name}.png` });
  console.log('wrote', `${out}/${name}.png`);
  if (errors.length) console.log(`  console in ${name}:\n  ` + errors.join('\n  '));
  await ctx.close();
}

/** Hover a point of an element given as fractions of its box. */
async function hoverAt(page, selector, fx, fy) {
  const box = await page.locator(selector).first().boundingBox();
  await page.mouse.move(box.x + box.width * fx, box.y + box.height * fy);
  await page.waitForTimeout(500);
}

const click = (text) => async (p) => { await p.click(`button:text-is("${text}")`); await p.waitForTimeout(1800); };

await shoot('range-6M', { act: click('6M') });
await shoot('range-ALL', { act: click('ALL') });
// Week 10 of the 16 shown (SEP 14) sits at 10 / 15 of the plot's width.
await shoot('hover-chart-week10', { act: (p) => hoverAt(p, '[data-plot]', 10 / 15, 0.2) });
await shoot('hover-article-row1', { act: (p) => hoverAt(p, '[data-article="0"]', 0.3, 0.5) });
await shoot('hover-chip-order', { act: (p) => hoverAt(p, '[data-chip="ORDER"]', 0.5, 0.5) });
await shoot('hover-keyinput-row3', { act: (p) => hoverAt(p, '[data-key-input="2"]', 0.4, 0.5) });
await shoot('hover-composition-friction', { act: (p) => hoverAt(p, '[data-composition="FRICTION"]', 0.5, 0.5) });
await shoot('week-sep-21', {
  act: async (p) => { await p.selectOption('select[aria-label="Week to display"]', { label: 'SEP 21, 2026' }); await p.waitForTimeout(3000); },
});
await shoot('state-low', { query: QUERY + '&state=low' });
await shoot('state-high', { query: QUERY + '&state=high' });
await shoot('country-ES', { path: '/country/ES' });
await shoot('country-ZZ', { path: '/country/ZZ' });
await shoot('reduced-motion-t900', { settle: 900, context: { reducedMotion: 'reduce' } });
await shoot('gate-1000x800', { viewport: { width: 1000, height: 800 } });

await browser.close();
