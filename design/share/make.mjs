// Draws site/static/share.png and site/static/touch-icon.png from share.html. Needs playwright and Chrome:
//   node design/share/make.mjs            (PLAYWRIGHT=/path/to/playwright/index.mjs, CHROME=/path/to/chrome if they are elsewhere)
import { fileURLToPath, pathToFileURL } from 'node:url';
import path from 'node:path';
const here = path.dirname(fileURLToPath(import.meta.url)), out = path.join(here, '..', '..', 'site', 'static');
const { chromium } = await import(process.env.PLAYWRIGHT ? pathToFileURL(process.env.PLAYWRIGHT) : 'playwright');
const browser = await chromium.launch({ executablePath: process.env.CHROME || undefined, args: ['--no-sandbox'] });
for (const [file, query, width, height] of [['share.png', '', 1200, 630], ['touch-icon.png', '?icon', 180, 180]]) {
  const page = await browser.newPage({ viewport: { width, height } });
  await page.goto(pathToFileURL(path.join(here, 'share.html')).href + query);
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({ path: path.join(out, file) });
  console.log(file, width, height);
}
await browser.close();
