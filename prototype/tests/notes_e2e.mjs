// Browser end-to-end test for the /notes page: real Chromium, FAKE microphone playing a WAV.
//
// Needs:  npm i playwright-core   and a Playwright Chromium (npx playwright-core install chromium)
// Run:    node tests/notes_e2e.mjs <path-to-chrome>      (server/server.py must be running)
import { chromium } from "playwright-core";
import { readFileSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const chrome = process.argv[2];
const BASE = process.env.NOTES_URL || "http://127.0.0.1:8765";   // server to test
const wav = join(here, "gate_en.wav");
const wavSeconds = (readFileSync(wav).length - 44) / 32000;     // 16 kHz mono 16-bit
const results = [];
const check = (name, ok, info) => { results.push(ok); console.log(`${ok ? "PASS" : "FAIL"}  ${name}${info ? "  →  " + info : ""}`); };

const browser = await chromium.launch({
  executablePath: chrome,
  args: ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
         `--use-file-for-fake-audio-capture=${wav}`],
});
// Browser in India time; the server may run in UTC (WSL default). Times must show in IST.
const page = await browser.newPage({ timezoneId: "Asia/Kolkata" });
page.on("pageerror", (e) => console.log("page error:", e.message));
await page.goto(`${BASE}/notes`);
await page.waitForSelector('#types button[data-type="gate_entry"]');
await page.click('#types button[data-type="gate_entry"]');
await page.click('#langs button[data-lang="en"]');
const before = await page.locator("#list li audio").count();

const box = await page.locator("#rec").boundingBox();
await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
await page.mouse.down();
await page.waitForTimeout((wavSeconds + 1) * 1000);              // "speak" the whole clip
await page.mouse.up();

await page.waitForSelector("#result:not([hidden]) table, #result:not([hidden]) .notice", { timeout: 90000 });
const transcript = await page.textContent("#transcript");
check("transcript shown", /711/.test(transcript), transcript);
const flatRow = await page.locator("#record tr", { hasText: "flat" }).first().textContent().catch(() => "");
check("record table: flat = 711", /711/.test(flatRow), flatRow);
await page.waitForFunction((n) => document.querySelectorAll("#list li audio").length > n, before, { timeout: 10000 }).catch(() => {});
const after = await page.locator("#list li audio").count();
check("today's list has the new note", after === before + 1, `${before} → ${after}`);
const src = await page.locator("#list li audio").first().getAttribute("src");
check("note audio is playable from the server", !!src && (await page.request.get(new URL(src, page.url()).href)).ok(), src);

// Click mode: click once to start, click again to stop (what most people do first).
await page.click("#rec");
await page.waitForTimeout((wavSeconds + 1) * 1000);
const recordingAfterClick = await page.evaluate(() => document.querySelector("#rec").classList.contains("on"));
check("a single click starts recording (and keeps it going)", recordingAfterClick);
await page.click("#rec");
await page.waitForFunction((n) => document.querySelectorAll("#list li audio").length > n, after, { timeout: 90000 }).catch(() => {});
const afterClick = await page.locator("#list li audio").count();
check("click to start, click to stop saves a note", afterClick === after + 1,
      `${after} → ${afterClick}; status: ${await page.textContent("#status")}`);

const newest = (await (await page.request.get(`${BASE}/v1/notes`)).json())[0];
const ist = new Date(newest.captured_at).toLocaleTimeString("en-GB", { timeZone: "Asia/Kolkata", hour12: false });
const shown = await page.locator("#list li .meta").first().textContent();
check("list time shown in the browser's time zone", shown.includes(ist.slice(0, 5)), `${shown} (expected ${ist})`);

await browser.close();
console.log(`\n${results.filter(Boolean).length}/${results.length} checks passed`);
process.exit(results.every(Boolean) ? 0 : 1);
