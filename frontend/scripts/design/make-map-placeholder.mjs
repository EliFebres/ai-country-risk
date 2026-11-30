// Render the picture of the map that is shown from the first paint, while the live map loads.
//
//   node scripts/design/make-map-placeholder.mjs
//
// It draws the whole world (the map box of DESIGN_SPEC section 2) with MapLibre, in the page's own
// style from app/lib/worldmap/map-style.ts minus the country names, and writes
// public/map/placeholder.webp. Run it again whenever map-style.ts or the framing changes.
// Needs the network (the OpenFreeMap tiles), like the page itself.
import { mkdirSync, mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { chromium } from 'playwright';
import sharp from 'sharp';
import { mapStyle } from '../../app/lib/worldmap/map-style.ts';
import { CENTER_LAT, MAP_H, MAP_W } from '../../app/lib/worldmap/projection.ts';

/** Width of the picture in pixels: the map box at 1440 x 810, at about 2x for sharp screens. */
const WIDTH = 2880;
const HEIGHT = Math.round((WIDTH * MAP_H) / MAP_W);
/** Width of the map box on the 1440 x 810 artboard (it fills the 810 px height). */
const ARTBOARD_BOX_WIDTH = (810 * MAP_W) / MAP_H;
/** Lines and sizes in the style are in design pixels; scale them to the picture. */
const SCALE = WIDTH / ARTBOARD_BOX_WIDTH;
/** MapLibre draws the whole world 512 px wide at zoom 0. */
const ZOOM = Math.log2(WIDTH / 512);
/** The names fade in with the live map, whose labels are placed for the actual screen. */
const LABEL_LAYER = 'country-names';
const OUT = resolve('public/map/placeholder.webp');
const WEBP_QUALITY = 82;

const style = mapStyle(SCALE);
style.layers = style.layers.filter((layer) => layer.id !== LABEL_LAYER);

const maplibre = pathToFileURL(resolve('node_modules/maplibre-gl/dist/maplibre-gl.js')).href;
const page = `<!doctype html><html><head><meta charset="utf-8">
<style>html,body{margin:0}#map{width:${WIDTH}px;height:${HEIGHT}px}</style>
<script src="${maplibre}"></script></head><body><div id="map"></div><script>
const map = new maplibregl.Map({
  container: 'map', style: ${JSON.stringify(style)}, center: [0, ${CENTER_LAT}], zoom: ${ZOOM},
  interactive: false, renderWorldCopies: false, attributionControl: false, fadeDuration: 0,
});
map.once('idle', () => { window.done = true; });
</script></body></html>`;

const dir = mkdtempSync(join(tmpdir(), 'map-placeholder-'));
const html = join(dir, 'map.html');
writeFileSync(html, page);

const browser = await chromium.launch();
const tab = await browser.newPage({ viewport: { width: WIDTH, height: HEIGHT }, deviceScaleFactor: 1 });
tab.on('pageerror', (error) => console.error('page error:', String(error)));
await tab.goto(pathToFileURL(html).href);
await tab.waitForFunction(() => window.done === true, null, { timeout: 60000 });
const png = await tab.screenshot({ clip: { x: 0, y: 0, width: WIDTH, height: HEIGHT } });
await browser.close();

mkdirSync(resolve('public/map'), { recursive: true });
await sharp(png).webp({ quality: WEBP_QUALITY }).toFile(OUT);
console.log(`wrote ${OUT} (${WIDTH} x ${HEIGHT})`);
