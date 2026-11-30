// Screenshots of the page's interactive states, for the review pack (VERIFY.md section 6).
//
//   node scripts/design/states.mjs [--base http://localhost:3000] [--out design-check/final]
//
// Writes hover-marker, hover-tab, hover-news-card, hover-alert-row, selected-ES, after-escape,
// week-sep-21, gate-1000x800, gate-1199x800, nogate-1200x800 and reduced-motion-t900.
import { chromium } from 'playwright';
import { mkdirSync } from 'node:fs';
import { resolve } from 'node:path';

const args = Object.fromEntries(process.argv.slice(2).map((a, i, all) => (a.startsWith('--') ? [a.slice(2), all[i + 1]] : [])).filter(Boolean));
const base = args.base ?? 'http://localhost:3000';
const out = resolve(args.out ?? 'design-check/final');
mkdirSync(out, { recursive: true });

const QUERY = '?still=1&t=2026-10-19T18:00:00Z';
const SETTLE_MS = 4500;
const ARTBOARD = { width: 1440, height: 810 };

async function launch() {
  try { return await chromium.launch(); } catch { return await chromium.launch({ channel: 'chrome' }); }
}
const browser = await launch();

/** Open the page in a fresh context, wait until it has settled, run `act`, then screenshot. */
async function shoot(name, { viewport = ARTBOARD, query = QUERY, settle = SETTLE_MS, context = {}, act } = {}) {
  const ctx = await browser.newContext({ viewport, deviceScaleFactor: 2, colorScheme: 'dark', ...context });
  const page = await ctx.newPage();
  const errors = [];
  page.on('pageerror', (e) => errors.push(String(e)));
  page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
  await page.goto(base + '/' + query, { waitUntil: 'load' });
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(settle);
  if (act) await act(page);
  await page.screenshot({ path: `${out}/${name}.png` });
  console.log('wrote', `${out}/${name}.png`);
  if (errors.length) console.log(`  errors in ${name}:\n  ` + errors.join('\n  '));
  await ctx.close();
}

const marker = (name) => `a[aria-label^="${name}, risk"]`;

await shoot('hover-marker', { act: async (p) => { await p.hover(marker('Spain'), { force: true }); await p.waitForTimeout(400); } });
await shoot('hover-tab', { act: async (p) => { await p.hover('nav[aria-label="Pages"] a'); await p.waitForTimeout(400); } });
await shoot('hover-news-card', { act: async (p) => { await p.hover('a[aria-label^="Open article"]'); await p.waitForTimeout(400); } });
await shoot('hover-alert-row', { act: async (p) => { await p.hover('a[aria-label^="Open alert"]'); await p.waitForTimeout(400); } });
await shoot('selected-ES', { act: async (p) => { await p.click(marker('Spain'), { force: true }); await p.waitForTimeout(2500); } });
await shoot('after-escape', {
  act: async (p) => {
    await p.click(marker('Spain'), { force: true });
    await p.waitForTimeout(1500);
    await p.keyboard.press('Escape');
    await p.waitForTimeout(2500);
  },
});
await shoot('week-sep-21', {
  act: async (p) => { await p.selectOption('select[aria-label="Week to display"]', { label: 'SEP 21, 2026' }); await p.waitForTimeout(2500); },
});
await shoot('gate-1000x800', { viewport: { width: 1000, height: 800 } });
await shoot('gate-1199x800', { viewport: { width: 1199, height: 800 } });
await shoot('nogate-1200x800', { viewport: { width: 1200, height: 800 } });
await shoot('reduced-motion-t900', { settle: 900, context: { reducedMotion: 'reduce' } });

await browser.close();
