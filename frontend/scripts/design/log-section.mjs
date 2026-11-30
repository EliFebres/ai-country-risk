// Replace part of BUILD_LOG.md with the contents of a text file (keeps backticks out of the shell).
//
//   node scripts/design/log-section.mjs <fragment.md> "<first heading replaced>" "<heading where it stops>"
//
// Everything from the first heading up to (not including) the stop heading is replaced by the fragment.
import { readFileSync, writeFileSync } from 'node:fs';

const LOG = 'handoff/worldmap/BUILD_LOG.md';
const [fragmentPath, from, to] = process.argv.slice(2);
const log = readFileSync(LOG, 'utf8');
const start = log.indexOf(from);
const end = to ? log.indexOf(to) : log.length;
if (start < 0 || end < 0 || end < start) {
  console.error('headings not found');
  process.exit(1);
}
writeFileSync(LOG, log.slice(0, start) + readFileSync(fragmentPath, 'utf8') + log.slice(end));
console.log('updated', LOG);
