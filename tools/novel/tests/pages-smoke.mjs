import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { createRequire } from "node:module";

const require = createRequire(new URL("../../studio/web/tests/package.json", import.meta.url));
const { chromium } = require("playwright");

export async function novelSmoke(base) {
  const app = new URL("novel/", base);
  const js = /^(?:text|application)\/javascript(?:;|$)/i;
  const wasm = /^application\/wasm(?:;|$)/i;
  const content = {
    "index.html": /^text\/html(?:;|$)/i,
    "novel.css": /^text\/css(?:;|$)/i,
    "novel.js": js,
    "graph.js": js,
    "pkg/novel_web.js": js,
    "pkg/novel_web_bg.wasm": wasm,
    "emulator.js": js,
    "snes-rust.wasm": wasm,
    "yonaki/rom-preview.js": js,
    "yonaki/compile-worker.js": js,
    "yonaki/ca65.wasm": wasm,
    "yonaki/ld65.wasm": wasm,
  };
  const hashes = new Map((process.env.STUDIO_SITE_CHECKSUMS ?? "").trim().split("\n").filter(Boolean).map(line => {
    const [, hash, path] = /^([a-f\d]{64})  (.+)$/.exec(line) ?? [];
    assert(hash, "Invalid Pages checksum");
    return [path, hash];
  }));
  for (const [path, type] of Object.entries(content)) {
    const url = new URL(path === "index.html" ? "./" : path, app);
    const response = await fetch(url, {cache: "no-store", redirect: "error", signal: AbortSignal.timeout(10_000)});
    assert.equal(response.status, 200, url.href);
    assert.match(response.headers.get("content-type") ?? "", type, url.href);
    const bytes = Buffer.from(await response.arrayBuffer());
    if (hashes.size) assert.equal(createHash("sha256").update(bytes).digest("hex"), hashes.get(`novel/${path}`));
    if (path.endsWith(".wasm")) assert.equal(bytes.subarray(0, 8).toString("hex"), "0061736d01000000");
  }

  const browser = await chromium.launch();
  try {
    const page = await browser.newPage();
    page.setDefaultTimeout(10_000);
    const failures = [];
    page.on("pageerror", error => failures.push(error.message));
    await page.goto(app.href);
    await page.getByRole("button", {name: "New project", exact: true}).click();
    const source = page.getByRole("textbox", {name: "Scenario source"});
    await source.fill("*start\nしずかな夜。\n@title\n");
    await page.getByText("Structural preview", {exact: true}).click();
    await page.getByRole("button", {name: "Start preview", exact: true}).click();
    await page.locator("#screen text").filter({hasText: "しずかな夜。"}).waitFor();
    await page.getByRole("button", {name: "Continue", exact: true}).click();
    await page.getByText("Return to title", {exact: true}).first().waitFor();
    assert.deepEqual(failures, []);
    console.log(`Novel Editor loaded, edited Japanese text and previewed a project at ${app.href}`);
  } finally {
    await browser.close();
  }
}

if (process.argv[2]) {
  const url = new URL(process.argv[2]);
  const local = ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname);
  assert(url.protocol === "https:" || (local && url.protocol === "http:"));
  if (!url.pathname.endsWith("/")) url.pathname += "/";
  await novelSmoke(url);
}
