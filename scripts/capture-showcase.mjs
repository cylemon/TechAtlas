/**
 * Capture showcase screenshots from the interactive prototype.
 *
 * Prerequisites: `npm install` (Playwright) and a local Chrome install.
 * Usage: node scripts/capture-showcase.mjs
 */
import { chromium } from "playwright";
import { mkdir } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const outDir = path.join(root, "showcase", "assets");
const prototypeUrl = pathToFileURL(path.join(root, "prototype", "index.html")).href;

await mkdir(outDir, { recursive: true });

const browser = await chromium.launch({ channel: "chrome", headless: true });
const page = await browser.newPage({
  viewport: { width: 1440, height: 960 },
  deviceScaleFactor: 1.5,
});

const errors = [];
page.on("pageerror", (error) => errors.push(error.message));
page.on("console", (message) => {
  if (message.type() === "error") errors.push(message.text());
});

await page.goto(prototypeUrl, { waitUntil: "load" });
await page.waitForFunction(() => typeof window.switchView === "function");
await page.waitForTimeout(2000);

await page.addStyleTag({
  content:
    "*,*::before,*::after{animation:none !important;transition:none !important;caret-color:transparent !important}html{scroll-behavior:auto !important}",
});

async function resetScroll() {
  await page.evaluate(() => {
    document
      .querySelectorAll("#view-domain .overflow-y-auto, #view-ops .overflow-y-auto, #view-settings .overflow-y-auto, #briefingReportWrap")
      .forEach((element) => {
        element.scrollTop = 0;
      });
  });
}

async function capture(name, wait = 500) {
  await page.waitForTimeout(wait);
  await page.screenshot({
    path: path.join(outDir, `${name}.jpg`),
    type: "jpeg",
    quality: 86,
  });
}

// 1. Knowledge graph (default view).
await page.evaluate(() => window.switchView("graph"));
await resetScroll();
await capture("graph", 1200);

// 2. Daily briefing.
await page.evaluate(() => window.switchView("briefing"));
await resetScroll();
await capture("briefing", 700);

// 3. Domain evolution: candidate domain pool.
await page.evaluate(() => {
  window.switchView("domain");
  window.switchDomainTab("pool");
});
await resetScroll();
await capture("candidates", 700);

// 4. Domain evolution: candidate knowledge list, then an opened integration preview.
await page.evaluate(() => window.switchDomainTab("knowledge"));
await resetScroll();
await capture("domain-knowledge", 700);
const previewOpened = await page.evaluate(() => {
  const items = window.knowledgeItemsFor(null);
  const ready = items.find((item) => item.integration && item.integration.status === "READY");
  if (!ready) return false;
  window.toggleKnowledgePreview(`${ready.kind}:${ready.id}`);
  const svg = document.querySelector('#view-domain [aria-label="整合方案预览"]');
  const card = svg && (svg.closest(".atlas-card") || svg.parentElement);
  if (card) {
    card.scrollIntoView({ block: "start" });
    let scroller = card.parentElement;
    while (scroller && scroller !== document.body) {
      const style = getComputedStyle(scroller);
      if (/(auto|scroll)/.test(style.overflowY) && scroller.scrollHeight > scroller.clientHeight) break;
      scroller = scroller.parentElement;
    }
    if (scroller && scroller !== document.body) {
      scroller.scrollTop = Math.max(0, scroller.scrollTop - 150);
    }
  }
  return true;
});
if (previewOpened) {
  await capture("integration-preview", 900);
}

// 5. Atlas conversation, maximized for readability.
await page.evaluate(() => {
  window.switchView("graph");
  window.openAtlasDialog();
  if (!window.state?.atlas?.maximized) window.toggleAtlasMaximize();
});
await capture("atlas", 1200);
await page.evaluate(() => {
  window.closeAtlasDialog();
});

// 6. Operations: content changes (default tab).
await page.evaluate(() => window.switchView("ops"));
await resetScroll();
await capture("ops", 800);

// 7. Settings: data sources and coverage.
await page.evaluate(() => {
  window.switchView("settings");
  window.switchSettingsTab("sources");
});
await resetScroll();
await capture("settings-sources", 800);

// 8. Settings: models and keys.
await page.evaluate(() => window.switchSettingsTab("models"));
await resetScroll();
await capture("settings-models", 700);

await browser.close();

if (errors.length) {
  console.error("Page errors:", errors);
  process.exitCode = 1;
} else {
  console.log(`Captured showcase screenshots to ${outDir}`);
}
