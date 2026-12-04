/** Render the brand's social artwork and browser icons. Requires Playwright Chromium.
 * Run: node scripts/generate-sharing-assets.mjs
 * PLAYWRIGHT_MODULE may point to an existing Playwright installation.
 * Change VERSION and the HTML metadata URLs when the artwork changes.
 */
import { createRequire } from 'node:module';
import { readFile, writeFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const VERSION = '20261204';
const assets = new URL('../src/ontoreview_web/landing/assets/', import.meta.url);
const browser = await chromium.launch({ headless: true });
try {
  const page = await browser.newPage({ viewport: { width: 1200, height: 630 }, deviceScaleFactor: 1 });
  await page.goto(new URL('../docs/brand/link-preview.html', import.meta.url).href);
  await page.evaluate(() => document.fonts.ready);
  await page.locator('img').evaluateAll(images => Promise.all(images.map(image => image.decode())));
  await page.screenshot({ path: fileURLToPath(new URL(`social-preview-${VERSION}.png`, assets)) });

  const svg = await readFile(new URL('icon.svg', assets), 'utf8');
  await writeFile(new URL(`favicon-${VERSION}.svg`, assets), svg);
  // Keep the historical URL consistent for older bookmarks and cached documents.
  await writeFile(new URL('favicon.svg', assets), svg);
  const renderIcon = async (size, touch = false) => {
    await page.setViewportSize({ width: size, height: size });
    await page.setContent(`<style>html,body{margin:0;width:100%;height:100%;background:${touch ? '#f7f9ff' : 'transparent'}}body{display:grid;place-items:center}svg{width:${touch ? '82%' : '100%'};height:auto;display:block}</style>${svg}`);
    return page.screenshot({ omitBackground: !touch });
  };
  await writeFile(new URL(`favicon-96-${VERSION}.png`, assets), await renderIcon(96));
  await writeFile(new URL(`apple-touch-icon-${VERSION}.png`, assets), await renderIcon(180, true));
  // ICO directory with embedded PNGs, preserving transparency at each native size.
  const sizes = [16, 32, 48, 64];
  const icons = [];
  for (const size of sizes) icons.push(await renderIcon(size));
  const header = Buffer.alloc(6 + 16 * sizes.length);
  header.writeUInt16LE(1, 2);
  header.writeUInt16LE(sizes.length, 4);
  let offset = header.length;
  for (const [index, size] of sizes.entries()) {
    const entry = 6 + index * 16;
    header[entry] = size;
    header[entry + 1] = size;
    header.writeUInt16LE(1, entry + 4);
    header.writeUInt16LE(32, entry + 6);
    header.writeUInt32LE(icons[index].length, entry + 8);
    header.writeUInt32LE(offset, entry + 12);
    offset += icons[index].length;
  }
  await writeFile(new URL(`favicon-${VERSION}.ico`, assets), Buffer.concat([header, ...icons]));
  console.log(`Generated social preview (1200 × 630), SVG, ICO, 96px PNG and 180px touch icon, version ${VERSION}.`);
} finally {
  await browser.close();
}
