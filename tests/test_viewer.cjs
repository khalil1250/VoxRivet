// Smoke test for the offline viewer. Run with NODE_PATH pointing to playwright-core.
const { chromium } = require("playwright-core");
const { pathToFileURL } = require("node:url");
const path = require("node:path"),
  assert = require("node:assert/strict");
const root = path.resolve(process.env.ASSETGEN_BENCHMARK || path.join(__dirname, "../../benchmark"));
(async () => {
  const browser = await chromium.launch({
    headless: true,
    channel: "chrome",
    args: ["--disable-background-networking", "--enable-unsafe-swiftshader", "--use-angle=swiftshader"],
  });
  try {
    const p = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
    const errors = [];
    p.on("pageerror", (e) => errors.push(String(e)));
    p.on("requestfailed", (req) => errors.push(req.url()));
    await p.goto(pathToFileURL(path.join(root, "index.html")).href);
    const ready = async () =>
      p.waitForFunction(
        () =>
          panels.every((p) => p.renderer && p.ready === p.key && p.key) &&
          loads.size === 0 &&
          document.querySelectorAll(".fail:not([hidden])").length === 0,
        null,
        { timeout: 15000 },
      );
    await ready();
    assert.deepEqual(await p.evaluate(() => panels.map((p) => p.sel.value)), ["D", "C"]);
    assert.ok(await p.evaluate(() => catalog.every((o) => o.results.every((r) => r.label !== "E"))));
    await p.screenshot({ path: path.join(root, "viewer.png") });
    const before = await p.evaluate(() => {
      paint();
      return panels.map((p) => p.canvas.toDataURL());
    });
    assert.notEqual(before[0], before[1]);
    const box = await p.locator("canvas").first().boundingBox();
    await p.mouse.move(box.x + 80, box.y + 110);
    await p.mouse.down();
    await p.mouse.move(box.x + 160, box.y + 150);
    await p.mouse.up();
    await p.mouse.wheel(0, -100);
    await p.waitForFunction(() => yaw !== 0 && Number(zoom.value) > 1);
    const after = await p.evaluate(() => {
      paint();
      return panels.map((p) => p.canvas.toDataURL());
    });
    assert.ok(after.every((s, i) => s !== before[i]));
    for (const mode of ["Wireframe", "Clay", "Normals", "Defects", "Blender"]) {
      await p.getByText(mode, { exact: true }).click();
      if (mode !== "Blender")
        assert.ok(
          await p.evaluate(() => panels.every((p) => p.canvas.getContext("webgl2").getError() === 0)),
        );
    }
    await p.selectOption("#view", "three_quarter");
    await p.waitForFunction(() =>
      [...document.querySelectorAll(".still")].every((i) => i.naturalWidth === 448),
    );
    await p.click("#next");
    await p.getByText("Textured", { exact: true }).click();
    await ready();
    await p.locator("article select").first().selectOption({ index: 1 });
    await ready();
    assert.equal(await p.locator("article .dl[download]").count(), 2);
    assert.deepEqual(errors, []);
    console.log("Viewer OK", await p.evaluate(() => catalog.length), "objects");
  } finally {
    await browser.close();
  }
})().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
