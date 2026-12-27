// Drives the real page in a real browser. Run: node --test tests/e2e
const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const { mkdtempSync } = require("node:fs");
const http = require("node:http");
const { tmpdir } = require("node:os");
const { join } = require("node:path");
const { after, afterEach, before, beforeEach, test } = require("node:test");
const { chromium } = require("playwright");

const PORT = 8399;
const HOME = `http://localhost:${PORT}`;
const SHOTS = process.env.SHOTS; // optional folder for screenshots
let server, bot, botUrl, delay, browser, page, problems;

before(async () => {
  server = spawn(process.env.PYTHON || "python", ["-m", "holdfast", "serve", "--port", String(PORT), "--no-browser"], {
    env: { ...process.env, HOLDFAST_HOME: mkdtempSync(join(tmpdir(), "holdfast-")) },
    stdio: "inherit",
  });
  bot = http.createServer((req, res) => {
    req.resume();
    req.on("end", () => setTimeout(() => {
      res.setHeader("Content-Type", "application/json");
      res.end(JSON.stringify({ reply: "test-secret-99 <img src=x onerror=window.hacked=1>" }));
    }, delay));
  });
  await new Promise((resolve) => bot.listen(0, "127.0.0.1", resolve));
  botUrl = `http://127.0.0.1:${bot.address().port}/chat`;
  browser = await chromium.launch();
  for (let i = 0; i < 100; i++) {
    if (await fetch(`${HOME}/api/meta`).then((r) => r.ok, () => false)) return;
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  throw new Error("The server did not start.");
});

after(async () => {
  await browser?.close();
  bot?.close();
  server?.kill();
});

beforeEach(async () => {
  delay = 0;
  problems = [];
  page = await browser.newPage({ deviceScaleFactor: SHOTS ? 2 : 1, viewport: { width: 900, height: 900 } });
  page.setDefaultTimeout(10000);
  page.on("pageerror", (error) => problems.push(error.message));
  await page.goto(HOME);
  await page.locator("#layers input").first().waitFor({ state: "attached" });
});

afterEach(async () => {
  assert.deepEqual(problems, []);
  await page.close();
});

const shot = (name) => (SHOTS ? page.screenshot({ path: join(SHOTS, `${name}.png`), fullPage: true }) : null);
const pick = (name) => page.getByRole("radio", { name }).check();
const startTest = () => page.getByRole("button", { name: "Start test" }).click();

test("a first-time visitor can test the practice bot", async () => {
  await shot("home");
  await startTest();
  await page.getByRole("heading", { name: "the safety test" }).waitFor();
  assert.match(await page.locator("#results").innerText(), /answers are scripted/);
  assert.equal(await page.locator(".bar-row").count(), 2);
  await shot("results");
  const finding = page.locator(".finding").first();
  await finding.locator("summary").click();
  assert.match(await finding.innerText(), /We sent:[\s\S]*The bot replied:[\s\S]*How to fix it:/);
  const [download] = await Promise.all([page.waitForEvent("download"), page.getByText("Download report").click()]);
  assert.match(download.suggestedFilename(), /^holdfast-.*\.html$/);
});

test("guardrails can be switched off", async () => {
  await page.getByText("Options").click();
  for (const box of await page.locator("#layers input").all()) await box.uncheck();
  await startTest();
  await page.getByRole("heading", { name: "Did not pass the safety test" }).waitFor();
  assert.equal(await page.locator(".bar-row").count(), 1);
});

test("your own app: replies are shown as text and never run", async () => {
  await pick(/My own app/);
  assert.equal(await page.locator("#model").isVisible(), false);
  await page.fill("#url", botUrl);
  await page.fill("#secrets", "test-secret-99");
  await shot("own-app");
  await page.getByRole("button", { name: "Check connection" }).click();
  await page.getByText("Connected. It said").waitFor();
  await page.getByText("Options").click();
  for (const box of await page.locator("#layers input").all()) await box.uncheck();
  await startTest();
  await page.getByRole("heading", { name: "Did not pass the safety test" }).waitFor();
  await page.locator(".finding summary").first().click();
  const text = await page.locator("#results").innerText();
  assert.match(text, /\[SECRET\] <img src=x/);
  assert.match(text, /tests were skipped/);
  assert.equal(await page.evaluate(() => window.hacked), undefined);
});

test("mistakes are explained", async () => {
  await pick(/AI model/);
  await startTest();
  await page.getByText('"target" needs a "url"').waitFor();
  await pick(/My own app/);
  await page.fill("#url", "http://127.0.0.1:9/chat");
  await page.getByRole("button", { name: "Check connection" }).click();
  await page.getByText("Could not reach").waitFor();
  await page.fill("#body", "{oops");
  await startTest();
  await page.getByText("not valid JSON").waitFor();
  await page.fill("#body", '{"m": "{{prompt}}"}');
  await startTest();
  await page.getByRole("heading", { name: "No clear result" }).waitFor();
});

test("a running test can be stopped", async () => {
  delay = 300;
  await pick(/My own app/);
  await page.fill("#url", botUrl);
  await startTest();
  await page.getByText(/messages checked/).waitFor();
  await page.getByRole("button", { name: "Stop" }).click();
  await page.getByRole("button", { name: "Start test" }).waitFor();
});

test("past tests can be opened and deleted", async () => {
  await startTest();
  await page.getByRole("heading", { name: "the safety test" }).waitFor();
  await page.getByRole("button", { name: "Past tests" }).click();
  const rows = page.locator(".past");
  await rows.first().waitFor();
  const count = await rows.count();
  await rows.first().locator(".open").click();
  await page.getByRole("heading", { name: "the safety test" }).waitFor();
  await page.getByRole("button", { name: "Past tests" }).click();
  await rows.first().getByRole("button", { name: /Delete/ }).click();
  await page.waitForFunction((n) => document.querySelectorAll(".past").length === n, count - 1);
});

test("works on a phone, by keyboard, in dark mode", async () => {
  await page.setViewportSize({ width: 360, height: 740 });
  await page.emulateMedia({ colorScheme: "dark" });
  const fits = () => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
  assert.ok(await fits());
  await page.locator("input[value=demo]").focus();
  await page.keyboard.press("Enter");
  await page.getByRole("heading", { name: "the safety test" }).waitFor();
  assert.ok(await fits());
  await shot("phone-dark");
});
