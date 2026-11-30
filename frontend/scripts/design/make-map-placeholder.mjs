// Render the picture of the map that is shown from the first paint, while the live map loads.
//
//   node scripts/design/make-map-placeholder.mjs
//
// It draws the whole Web Mercator world (a square, about 85 degrees north to south) with MapLibre,
// in the page's own style from app/lib/worldmap/map-style.ts minus the country names, and writes
// public/map/placeholder.webp. MapFrame places it exactly where the live map draws the world.
// Run it again whenever map-style.ts changes. Needs the network (the OpenFreeMap tiles).
import { mkdirSync, mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { chromium } from 'playwright';
import sharp from 'sharp';
import { mapStyle } from '../../app/lib/worldmap/map-style.ts';
import { ARTBOARD } from '../../app/lib/worldmap/scale.ts';

/** Side of the square picture in pixels: about 2x the world's width on the 1440 x 810 artboard. */
const SIZE = 2880;
/**
 * Lines and sizes in the style are in design pixels. On the artboard the world is drawn as wide
 * as the screen (1440 px), so scale them to the picture's width.
 */
const SCALE = SIZE / ARTBOARD.width;
/** MapLibre draws the whole world 512 px wide at zoom 0. */
const ZOOM = Math.log2(SIZE / 512);
/** The names fade in with the live map, whose labels are placed for the actual screen. */
const LABEL_LAYER = 'country-names';
const OUT = resolve('public/map/placeholder.webp');
const WEBP_QUALITY = 82;

const style = mapStyle(SCALE);
style.layers = style.layers.filter((layer) => layer.id !== LABEL_LAYER);

const maplibre = pathToFileURL(resolve('node_modules/maplibre-gl/dist/maplibre-gl.js')).href;
const page = `<!doctype html><html><head><meta charset="utf-8">
<style>html,body{margin:0}#map{width:${SIZE}px;height:${SIZE}px}</style>
<script src="${maplibre}"></script></head><body><div id="map"></div><script>
const map = new maplibregl.Map({
  container: 'map', style: ${JSON.stringify(style)}, center: [0, 0], zoom: ${ZOOM},
  interactive: false, renderWorldCopies: false, attributionControl: false, fadeDuration: 0,
});
map.once('idle', () => { window.done = true; });
</script></body></html>`;

const dir = mkdtempSync(join(tmpdir(), 'map-placeholder-'));
const html = join(dir, 'map.html');
writeFileSync(html, page);

const browser = await chromium.launch();
const tab = await browser.newPage({ viewport: { width: SIZE, height: SIZE }, deviceScaleFactor: 1 });
tab.on('pageerror', (error) => console.error('page error:', String(error)));
await tab.goto(pathToFileURL(html).href);
await tab.waitForFunction(() => window.done === true, null, { timeout: 90000 });
const png = await tab.screenshot({ clip: { x: 0, y: 0, width: SIZE, height: SIZE } });
await browser.close();

mkdirSync(resolve('public/map'), { recursive: true });
await sharp(png).webp({ quality: WEBP_QUALITY }).toFile(OUT);
console.log(`wrote ${OUT} (${SIZE} x ${SIZE})`);
