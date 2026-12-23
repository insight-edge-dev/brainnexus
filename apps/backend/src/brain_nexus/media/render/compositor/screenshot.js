#!/usr/bin/env node
/**
 * Playwright screenshot renderer for the Brain Nexus compositor.
 * Usage: node screenshot.js <html_path> <output_path> <width> <height> [format]
 * format: png (default) or jpeg
 *
 * Renders the HTML file at the exact viewport dimensions and saves the screenshot.
 * Exit code 0 on success, 1 on error (message on stderr).
 */

const { chromium } = require('playwright');
const path = require('path');

async function main() {
  const args = process.argv.slice(2);
  if (args.length < 4) {
    process.stderr.write('Usage: node screenshot.js <html_path> <output_path> <width> <height> [format]\n');
    process.exit(1);
  }

  const [htmlPath, outputPath, widthStr, heightStr, format = 'png'] = args;
  const width = parseInt(widthStr, 10);
  const height = parseInt(heightStr, 10);

  if (isNaN(width) || isNaN(height) || width < 1 || height < 1) {
    process.stderr.write(`Invalid dimensions: ${widthStr}x${heightStr}\n`);
    process.exit(1);
  }

  const htmlUrl = 'file:///' + path.resolve(htmlPath).replace(/\\/g, '/');

  let browser;
  try {
    browser = await chromium.launch({ headless: true });
    const page = await browser.newPage({
      viewport: { width, height },
      deviceScaleFactor: 1,
    });

    await page.goto(htmlUrl, { waitUntil: 'networkidle', timeout: 15000 });
    await page.waitForTimeout(100);

    const screenshotOptions = {
      path: outputPath,
      type: format === 'jpeg' ? 'jpeg' : 'png',
      fullPage: false,
      clip: { x: 0, y: 0, width, height },
    };
    if (format === 'jpeg') {
      screenshotOptions.quality = 92;
    }

    await page.screenshot(screenshotOptions);
    process.stdout.write(JSON.stringify({ ok: true, width, height, format, path: outputPath }));
  } catch (err) {
    process.stderr.write(`Screenshot failed: ${err.message}\n`);
    process.exit(1);
  } finally {
    if (browser) await browser.close();
  }
}

main();
