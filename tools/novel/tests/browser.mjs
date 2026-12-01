import assert from "node:assert/strict";
import { execFileSync, spawn, spawnSync } from "node:child_process";
import { once } from "node:events";
import { mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { extname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { romBrowser } from "./rom-browser.mjs";

const require = createRequire(new URL("../../studio/web/tests/package.json", import.meta.url));
const { chromium } = require("playwright");
const [siteRoot, cliPath, romFixture] = process.argv.slice(2).map(path => resolve(path));
assert(siteRoot && cliPath, "Usage: node browser.mjs SITE_ROOT CLI [ROM_FIXTURE]");
const fixture = fileURLToPath(new URL("./fixture", import.meta.url));
const temp = await mkdtemp(join(tmpdir(), "novel-browser-"));
const basePath = "/snes-roms/";
const types = {".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".mjs": "text/javascript", ".zip": "application/zip", ".wasm": "application/wasm", ".json": "application/json"};
const server = createServer(async (req, res) => {
  const path = new URL(req.url, "http://localhost").pathname;
  if (!path.startsWith(basePath)) {
    res.writeHead(404).end();
    return;
  }
  const name = path.slice(basePath.length) + (path.endsWith("/") ? "index.html" : "");
  try {
    const bytes = await readFile(join(siteRoot, name));
    res.writeHead(200, {"Content-Type": types[extname(name)]}).end(bytes);
  } catch {
    res.writeHead(404).end();
  }
});
const cli = (...args) => execFileSync(cliPath, args, {encoding: "utf8"});

async function run(module, url) {
  const process = spawn(globalThis.process.execPath, [fileURLToPath(new URL(module, import.meta.url)), url], {stdio: "inherit"});
  const [status] = await once(process, "exit");
  assert.equal(status, 0, module);
}

async function harness(base) {
  const handoff = join(temp, "handoff.zip");
  const edits = join(temp, "edits.json");
  const tracePath = join(fixture, "trace.json");
  const first = await readFile(join(fixture, "scenario/01.txt"), "utf8");
  await writeFile(edits, JSON.stringify([{
    op: "replace_line", at: {file: "scenario/01.txt", line: 1}, expect: first.split("\n")[0], text: "# Codex handoff"
  }]));
  const plan = JSON.parse(cli("edit", fixture, edits, "--dry-run"));
  assert.match(plan.changes[0].patch, /\+# Codex handoff/);
  assert.equal(JSON.parse(cli("edit", fixture, edits, "--output", handoff)).after, plan.after);

  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({acceptDownloads: true});
    page.setDefaultTimeout(10_000);
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    await page.goto(new URL("novel/", base).href);

    // Run the same production exports in the browser and CLI before exercising the DOM.
    const bytes = Array.from(await readFile(handoff));
    const trace = JSON.parse(await readFile(tracePath, "utf8"));
    const parity = await page.evaluate(async ({bytes, trace}) => {
      const wasm = await import("./pkg/novel_web.js");
      await wasm.default();
      const model = new wasm.Editor();
      model.load_zip(new Uint8Array(bytes));
      const {actions, ...config} = trace;
      const graph = JSON.parse(model.analyze()).graph;
      const validation = JSON.parse(model.validate());
      const frames = [JSON.parse(model.preview_start(JSON.stringify(config)))];
      for (const action of actions) frames.push(JSON.parse(model.preview_step(JSON.stringify(action))));
      const svg = model.preview_svg();
      const zip = Array.from(model.export_zip());

      for (const path of ["bg/room.png", "sil/guest.png"]) {
        model.add_file(path, new TextEncoder().encode("plain text"));
      }
      const unreadableArt = JSON.parse(model.validate()).diagnostics
        .filter(d => d.code === "unreadable_image").map(d => d.at.file);
      model.preview_start(JSON.stringify(config));
      return {graph, validation, frames, svg, zip, unreadableArt, badSvg: model.preview_svg()};
    }, {bytes, trace});
    assert.deepEqual(parity.graph, JSON.parse(cli("graph", handoff)));
    assert.deepEqual(parity.validation, JSON.parse(cli("validate", handoff)));
    assert.deepEqual(parity.frames, JSON.parse(cli("preview", handoff, "--trace", tracePath)));
    assert.deepEqual(parity.zip, bytes);
    assert.deepEqual(parity.unreadableArt, ["bg/room.png", "sil/guest.png"]);
    assert.doesNotMatch(parity.badSvg, /<image /);
    const svg = join(temp, "parity.svg");
    cli("render", handoff, svg, "--trace", tracePath);
    assert.equal(parity.svg, await readFile(svg, "utf8"));

    await page.locator("#open-files").setInputFiles(handoff);
    const source = page.getByRole("textbox", {name: "Scenario source"});
    await source.waitFor();
    assert.match(await source.inputValue(), /# Codex handoff/);
    await page.getByRole("searchbox").fill("静かな部屋");
    await page.getByRole("searchbox").press("Enter");
    assert.equal(await page.locator("#active-path").textContent(), "scenario/02.txt");
    assert.equal(await source.evaluate(input => input.value.slice(input.selectionStart, input.selectionEnd)), "静かな部屋");

    // CDP starts a real Chromium IME composition on the active textarea.
    const cdp = await page.context().newCDPSession(page);
    await cdp.send("Input.imeSetComposition", {text: "しずかなへや", selectionStart: 6, selectionEnd: 6});
    await cdp.send("Input.insertText", {text: "明るい部屋"});
    assert.match(await source.inputValue(), /明るい部屋。/);
    await page.getByRole("button", {name: "Undo", exact: true}).click();
    assert.match(await source.inputValue(), /静かな部屋。/);
    await page.getByRole("button", {name: "Redo", exact: true}).click();
    assert.match(await source.inputValue(), /明るい部屋。/);

    page.once("dialog", dialog => dialog.dismiss());
    await page.locator("#workspace [data-new]").click();
    assert.match(await source.inputValue(), /明るい部屋。/);

    await page.getByRole("button", {name: "01.txt", exact: true}).click();
    await page.getByRole("button", {name: "Branches", exact: true}).click();
    await page.locator(".graph-node").filter({hasText: "*start"}).click();
    await page.locator(".edge-list li").filter({hasText: "近づく"}).getByRole("button", {name: "Edit option"}).click();
    await page.getByLabel("Option text or answer spellings").fill("扉へ進む");
    await page.getByRole("button", {name: "Apply edit"}).click();
    assert.match(await source.inputValue(), /> \{seen\} 扉へ進む -> question/);

    // Folder input takes the original image layout and adds it without replacing scripts.
    const art = join(temp, "art");
    await mkdir(join(art, "bg"), {recursive: true});
    await mkdir(join(art, "sil"), {recursive: true});
    const png = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNgYGD4DwABBAEAX+XDSwAAAABJRU5ErkJggg==", "base64");
    await writeFile(join(art, "bg", "room.png"), png);
    await writeFile(join(art, "sil", "guest.png"), png);
    await page.locator("#open-assets").setInputFiles(art);
    await page.getByText("Files added.", {exact: true}).waitFor();
    await page.getByLabel("Command", {exact: true}).selectOption("bg");
    assert(await page.locator("#asset option[value=room]").count());
    await page.getByRole("searchbox").fill("@bg room cut");
    await page.getByRole("searchbox").press("Enter");
    await page.getByLabel("Script syntax").fill("@bg room fade 3");
    await page.getByRole("button", {name: "Replace line", exact: true}).click();
    assert.match(await source.inputValue(), /@bg room fade 3/);
    await page.getByText("Structural preview", {exact: true}).click();
    await page.getByLabel("Start from").selectOption("start");
    await page.getByRole("button", {name: "Start preview", exact: true}).click();
    await page.locator("#screen image").first().waitFor({state: "attached"});
    assert.equal(await page.locator("#screen image").count(), 2);
    await page.getByText("Background · room · fade · 3 frames/step", {exact: true}).waitFor();
    const next = () => page.getByRole("button", {name: "Continue", exact: true}).click();
    await next();
    await page.locator("#screen text").filter({hasText: "航と千尋は窓を見た。"}).waitFor();
    await next();
    await page.getByRole("button", {name: "扉へ進む", exact: true}).click();
    await page.locator("#screen text").filter({hasText: "扉へ進む"}).waitFor();
    await next();
    const prompt = page.locator("#screen text");
    assert.deepEqual(await prompt.allTextContents(), ["その名は？"]);
    assert.equal(await prompt.getAttribute("x"), "12");
    assert.equal(await prompt.getAttribute("y"), "32");
    await page.getByRole("textbox", {name: "Typed answer"}).fill("わたる");
    await page.getByRole("button", {name: "Submit answer"}).click();
    await page.locator("#screen text").filter({hasText: "明るい部屋。"}).waitFor();
    await next();
    await page.locator("#playback").getByText("Ending E01 · おわり", {exact: true}).waitFor();

    const [download] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", {name: "Export ZIP", exact: true}).click()]);
    const exported = join(temp, "human.zip");
    await download.saveAs(exported);
    const changes = JSON.parse(cli("diff", handoff, exported));
    assert.match(changes.find(change => change.file === "scenario/01.txt").patch, /扉へ進む/);
    assert.match(changes.find(change => change.file === "scenario/02.txt").patch, /明るい部屋/);
    assert.deepEqual(JSON.parse(cli("validate", exported)).diagnostics, []);
    const updatedSvg = join(temp, "human.svg");
    cli("render", exported, updatedSvg, "--trace", tracePath);
    assert.match(await readFile(updatedSvg, "utf8"), /Ending E01/);
    assert.deepEqual(errors, []);

    // Open the loose layout as a folder and download its source independently.
    await page.locator("#open-folder").setInputFiles(fixture);
    await page.getByText("Opened 2 scenario file(s).", {exact: true}).waitFor();
    assert.match(await source.inputValue(), /# Keep this comment/);
    const [plain] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", {name: "Download script", exact: true}).click()]);
    const plainPath = join(temp, "script.txt");
    await plain.saveAs(plainPath);
    assert.equal(await readFile(plainPath, "utf8"), first);
    await page.locator("#open-files").setInputFiles(plainPath);
    await page.getByText("Opened 1 scenario file(s).", {exact: true}).waitFor();
    assert.equal(await source.inputValue(), first);

    const revisedLoose = "*start\n@bg room cut\nこの部屋。\n@title\n";
    await source.fill(revisedLoose);
    await mkdir(join(art, "scenario"));
    await writeFile(join(art, "scenario", "other.txt"), "*other\n@title\n");
    await page.locator("#open-assets").setInputFiles(art);
    await page.getByText("Files added.", {exact: true}).waitFor();
    assert.equal(await source.inputValue(), revisedLoose);
    assert.equal(await page.locator("#active-path").textContent(), "script.txt");
    assert.deepEqual(await page.locator("#files button").allTextContents(), ["script.txt"]);
    assert.deepEqual(await page.locator("#entry option").allTextContents(), ["*start"]);
    await page.getByRole("button", {name: "Start preview", exact: true}).click();
    await page.locator("#screen image").waitFor({state: "attached"});
    await next();
    await page.locator("#screen text").filter({hasText: "この部屋。"}).waitFor();

    page.once("dialog", dialog => dialog.accept());
    await page.locator("#workspace [data-new]").click();
    await source.fill("*start\n@goto follow_up\n");
    const attachments = page.locator("#open-attach");
    const chapter = (name, text) => ({name, mimeType: "text/plain", buffer: Buffer.from(text)});
    const followUp = "*follow_up\n@chapter 次の話\n@bg black cut\n@fx play 2\n@title\n";
    await attachments.setInputFiles(chapter("02.txt", followUp));
    await page.getByText("Files added.", {exact: true}).waitFor();
    await page.getByRole("button", {name: "02.txt", exact: true}).click();
    assert.equal(await page.locator("#active-path").textContent(), "scenario/02.txt");
    assert.equal(await source.inputValue(), followUp);
    const diagnostics = page.locator('[data-view="diagnostics"]');
    await diagnostics.click();
    await page.locator("#diagnostic-list").getByRole("button", {name: /scenario\/02\.txt:4.*black.*no animation/}).click();
    assert.equal(await source.evaluate(input => input.value.slice(input.selectionStart, input.selectionEnd)), "@fx play 2");
    await source.fill(followUp.replace("@bg black cut", "@bg title_ink cut"));
    await diagnostics.click();
    await page.getByText("No diagnostics.", {exact: true}).waitFor();

    await page.getByRole("button", {name: "01.txt", exact: true}).click();
    await page.getByRole("button", {name: "Branches", exact: true}).click();
    await page.getByRole("button", {name: "→ *follow_up", exact: true}).click();
    assert.match(await page.locator("#graph-chapter option:checked").textContent(), /次の話 · 02.txt/);
    await page.getByRole("button", {name: "Open scene in source"}).click();
    assert.equal(await page.locator("#active-path").textContent(), "scenario/02.txt");

    await attachments.setInputFiles([
      chapter("03.txt", "*third\n@title\n"),
      chapter("02.txt", "*overwrite\n@title\n"),
    ]);
    await page.getByText("Duplicate project path scenario/02.txt", {exact: true}).waitFor();
    assert.equal(await page.getByRole("button", {name: "03.txt", exact: true}).count(), 0);
    const revisedFollowUp = followUp.replace("@bg black cut", "@bg title_ink cut");
    assert.equal(await source.inputValue(), revisedFollowUp);

    await attachments.setInputFiles([
      chapter("03.txt", "*third\n@title\n"),
      chapter("04.txt", [0xff, 0xfe]),
    ]);
    await page.getByText("scenario/04.txt is not UTF-8", {exact: true}).waitFor();
    assert.equal(await page.getByRole("button", {name: /^(03|04)\.txt$/}).count(), 0);
    assert.equal(await source.inputValue(), revisedFollowUp);
    await attachments.setInputFiles(chapter("novel-assets.json", [0xff, 0xfe]));
    await page.getByText("novel-assets.json is not UTF-8", {exact: true}).waitFor();

    await page.getByRole("button", {name: "01.txt", exact: true}).click();
    await page.getByRole("searchbox").fill("@bg title_ink cut");
    await page.getByRole("searchbox").press("Enter");
    assert.equal(await page.locator("#active-path").textContent(), "scenario/02.txt");
    assert.equal(await source.evaluate(input => input.value.slice(input.selectionStart, input.selectionEnd)), "@bg title_ink cut");

    const [rejectedImportExport] = await Promise.all([
      page.waitForEvent("download"),
      page.getByRole("button", {name: "Export ZIP", exact: true}).click(),
    ]);
    const cleanArchive = join(temp, "after-rejected-import.zip");
    await rejectedImportExport.saveAs(cleanArchive);
    await page.locator("#open-files").setInputFiles(cleanArchive);
    await page.getByText("Opened 2 scenario file(s).", {exact: true}).waitFor();
    await page.getByRole("button", {name: "02.txt", exact: true}).click();
    assert.equal(await source.inputValue(), revisedFollowUp);
    await diagnostics.click();
    await page.getByText("No diagnostics.", {exact: true}).waitFor();

    const branchSource = "*start\n@set seen\n@choice\n> {seen} 進む -> finish\n*finish\n@title\n*empty\n";
    await page.locator("#open-files").setInputFiles(chapter("branch.txt", branchSource));
    await page.getByText("Opened 1 scenario file(s).", {exact: true}).waitFor();
    await page.getByRole("button", {name: "Branches", exact: true}).click();
    await page.locator(".graph-node").filter({hasText: "*start"}).click();
    await page.locator(".edge-list li").filter({hasText: "進む"}).getByRole("button", {name: "Edit option"}).click();
    await page.getByLabel("Target label").selectOption("empty");
    await page.getByRole("button", {name: "Apply edit"}).click();
    await page.locator("#status.error").filter({hasText: "Reachable path runs off the end of the scenario"}).waitFor();
    await page.locator('[data-view="source"]').click();
    assert.equal(await source.inputValue(), branchSource);
    const [rejectedEditExport] = await Promise.all([
      page.waitForEvent("download"),
      page.getByRole("button", {name: "Download script", exact: true}).click(),
    ]);
    const rejectedPath = join(temp, "after-rejected-edit.txt");
    await rejectedEditExport.saveAs(rejectedPath);
    assert.equal(await readFile(rejectedPath, "utf8"), branchSource);

    const choiceSource = [
      "*start", "@goto choose", "*demo", "*opening", "*choose", "@choice",
      "> {E01} はい -> first", "> いいえ -> second", "> 戻る -> third",
      "*first", "はい。", "@title",
      "*second", "@choice", "> {E01} 進む -> first", "静かな部屋。", "@title",
      "*third", "戻る。", "@title", "",
    ].join("\n");
    const choicePath = join(temp, "choices.txt");
    await writeFile(choicePath, choiceSource);
    await page.locator("#open-files").setInputFiles(choicePath);
    await page.getByText("Opened 1 scenario file(s).", {exact: true}).waitFor();
    const playback = page.locator("#playback");
    const choiceTrace = join(temp, "choices.json");
    for (const [entry, globals, options, destination] of [
      ["demo", ["E01"], ["はい"], "はい。"],
      ["opening", [], ["いいえ"], "静かな部屋。"],
      ["start", ["E01"], ["はい", "いいえ", "戻る"], "戻る。"],
    ]) {
      const rows = globals.length ? ["Ａ", "はい", "Ｂ", "いいえ", "Ｃ", "戻る"] : ["Ａ", "いいえ", "Ｂ", "戻る"];
      const config = {entry, globals};
      const action = {action: "select", index: options.length - 1};
      await writeFile(choiceTrace, JSON.stringify({...config, actions: [action]}));
      const wasmFrames = await page.evaluate(async ({choiceSource, config, action}) => {
        const wasm = await import("./pkg/novel_web.js");
        const model = new wasm.Editor();
        model.add_file("choices.txt", new TextEncoder().encode(choiceSource));
        return [
          JSON.parse(model.preview_start(JSON.stringify(config))),
          JSON.parse(model.preview_step(JSON.stringify(action))),
        ];
      }, {choiceSource, config, action});
      assert.deepEqual(wasmFrames, JSON.parse(cli("preview", choicePath, "--trace", choiceTrace)));

      await page.getByLabel("Start from").selectOption(entry);
      await page.getByLabel("Initial global flags").fill(globals.join(" "));
      await page.getByRole("button", {name: "Start preview", exact: true}).click();
      assert.deepEqual(await page.locator("#screen text").allTextContents(), rows);
      assert.deepEqual(await playback.getByRole("button").allTextContents(), options);
      await playback.getByRole("button", {name: options.at(-1), exact: true}).click();
      await page.locator("#screen").getByText(destination, {exact: true}).waitFor();
      assert.deepEqual(await playback.getByRole("button").allTextContents(), ["Continue"]);

      if (entry !== "start") {
        await writeFile(choiceTrace, JSON.stringify({entry, globals, actions: [{action: "select", index: 1}]}));
        const rejected = spawnSync(cliPath, ["preview", choicePath, "--trace", choiceTrace], {encoding: "utf8"});
        assert.equal(rejected.status, 2, rejected.stderr);
        assert.match(rejected.stderr, /Choice index is out of range/);
      }
    }
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
}

try {
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  const url = `http://127.0.0.1:${server.address().port}${basePath}`;
  await run("../../studio/web/tests/pages-smoke.mjs", url);
  await run("./pages-smoke.mjs", url);
  await harness(url);
  if (romFixture) await romBrowser(new URL(url), romFixture);
  console.log("Native/WASM parity, browser controls, and CLI/browser handoff passed.");
} finally {
  server.close();
  server.closeAllConnections();
  await rm(temp, {recursive: true, force: true});
}
