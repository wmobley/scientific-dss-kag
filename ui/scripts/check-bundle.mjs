// Fails when the gzipped size of the JavaScript a first page load needs (the entry and vendor chunks) exceeds the
// budget in KB. Usage: node scripts/check-bundle.mjs <assets dir> <budget KB>
import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { gzipSync } from 'node:zlib';

const [dir, budget] = process.argv.slice(2);
if (!dir || !budget) {
  console.error('usage: check-bundle.mjs <assets dir> <budget KB>');
  process.exit(2);
}
const files = readdirSync(dir).filter((f) => f.endsWith('.js') && (f.startsWith('index-') || f.startsWith('vendor-')));
let total = 0;
for (const f of files) {
  const size = gzipSync(readFileSync(join(dir, f))).length;
  total += size;
  console.log(`${f}: ${(size / 1024).toFixed(1)} KB gzipped`);
}
const kb = total / 1024;
console.log(`first-load JavaScript: ${kb.toFixed(1)} KB gzipped (budget ${budget} KB)`);
if (kb > Number(budget)) {
  console.error('over budget');
  process.exit(1);
}
