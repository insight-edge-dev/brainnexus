#!/usr/bin/env node
/**
 * Batch layer renderer for Mission 41 Lane C creative production (operator-approved beyond RC4; sandbox, pre-T00).
 * Usage: node batch_render.js <job.json> <result.json>
 *
 * One headless Chromium session renders every page of a job. Each page is a self-contained HTML file written by
 * media/creative/html.py (inline CSS, fonts as data URIs, inline SVG, no external resource). Every request that is not
 * file: or data: is aborted and counted (network blocked). For each page the page API (window.__bn) fits the text,
 * then each "shot" shows a set of layers (or one element), optionally sets the chart build-up progress, and takes a
 * screenshot (transparent when asked, clipped to an element when asked). Metrics (element boxes, font sizes, line
 * counts, overflow, fit scale, glyphs that fell back to a non-embedded font) are returned in result.json.
 */
const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright');

async function main() {
  const [jobPath, resultPath] = process.argv.slice(2);
  if (!jobPath || !resultPath) {
    process.stderr.write('usage: node batch_render.js <job.json> <result.json>\n');
    process.exit(2);
  }
  const job = JSON.parse(fs.readFileSync(jobPath, 'utf8'));
  const result = { pages: [], blocked_requests: 0, blocked_urls: [] };
  let browser;
  try {
    browser = await chromium.launch({ headless: true, args: ['--font-render-hinting=none', '--disable-gpu',
      '--disable-lcd-text', '--no-first-run', '--disable-extensions'] });
    const context = await browser.newContext({ deviceScaleFactor: 1, javaScriptEnabled: true,
      serviceWorkers: 'block', offline: true });
    await context.route('**/*', (route) => {
      const u = route.request().url();
      if (u.startsWith('file:') || u.startsWith('data:')) return route.continue();
      result.blocked_requests += 1;
      if (result.blocked_urls.length < 10) result.blocked_urls.push(u.slice(0, 120));
      return route.abort();
    });
    const many = job.pages.reduce((n, p) => n + p.shots.length, 0) > 60 ? 3 : 1;  // an animated piece: three pages side by side
    let next = 0;
    const work = async () => { const page = await context.newPage();
    for (let i = next++; i < job.pages.length; i = next++) {
      const pj = job.pages[i];
      const out = { id: pj.id, shots: [], metrics: null, error: null };
      try {
        await page.setViewportSize({ width: pj.width, height: pj.height });
        const url = 'file:///' + path.resolve(pj.html).replace(/\\/g, '/');
        await page.goto(url, { waitUntil: 'load', timeout: 20000 });
        await page.evaluate(async () => { await document.fonts.ready; });
        await page.evaluate(async () => { await window.__bn.prepare(); });
        out.metrics = await page.evaluate(async () => await window.__bn.metrics());
        for (const s of pj.shots) {
          const info = await page.evaluate((shot) => window.__bn.show(shot), s);
          let clip = { x: 0, y: 0, width: pj.width, height: pj.height };
          if (s.clip_element) {
            if (!info || !info.box) { out.shots.push({ id: s.id, path: null, box: null, missing: true }); continue; }
            const b = info.box;
            const x = Math.max(0, Math.floor(b.x)), y = Math.max(0, Math.floor(b.y));
            const x2 = Math.min(pj.width, Math.ceil(b.x + b.w)), y2 = Math.min(pj.height, Math.ceil(b.y + b.h));
            if (x2 - x < 1 || y2 - y < 1) { out.shots.push({ id: s.id, path: null, box: null, missing: true }); continue; }
            clip = { x, y, width: x2 - x, height: y2 - y };
          }
          const p = path.join(job.out_dir, `${pj.id}__${s.id}.png`);
          await page.screenshot({ path: p, type: 'png', omitBackground: !!s.transparent, clip });
          out.shots.push({ id: s.id, path: p, box: { x: clip.x, y: clip.y, w: clip.width, h: clip.height } });
        }
      } catch (err) {
        out.error = String(err && err.message ? err.message : err).slice(0, 400);
      }
      result.pages[i] = out;
    }
    await page.close(); };
    await Promise.all(Array.from({ length: many }, work));
    await context.close();
  } catch (err) {
    result.fatal = String(err && err.message ? err.message : err).slice(0, 400);
  } finally {
    if (browser) await browser.close();
  }
  fs.writeFileSync(resultPath, JSON.stringify(result));
  process.exit(result.fatal ? 1 : 0);
}

main();
