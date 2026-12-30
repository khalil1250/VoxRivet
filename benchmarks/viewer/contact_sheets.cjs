// Contact sheets of the original Blender renders, using a local print layout.
const path = require("node:path"),
  fs = require("node:fs");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright-core");
const root = path.resolve(process.env.ASSETGEN_BENCHMARK || path.join(__dirname, "../../../benchmark"));
const docs = process.argv.includes("--docs");
const output = docs ? path.join(__dirname, "../../docs/media") : root;
const groups = [
  [
    ["bunny", "front"],
    ["bengal", "left"],
    ["zebra", "left"],
    ["cave_cyclops", "front"],
    ["marsh_troll", "front"],
  ],
  [
    ["sana", "front"],
    ["leo", "front"],
    ["mei", "front"],
    ["chair", "three_quarter"],
    ["table", "front"],
  ],
  [
    ["city_bus", "three_quarter"],
    ["cement_truck", "three_quarter"],
    ["factory_arm", "left"],
    ["desk_fan", "front"],
    ["sword", "front"],
  ],
  [
    ["fern", "front"],
    ["sunflower", "front"],
    ["lamp", "front"],
    ["cup", "top"],
    ["washbasin", "three_quarter"],
  ],
];
const header = `<!doctype html><meta charset="utf-8"><title>TRELLIS.2 · Blender renders</title>
<style>
*{box-sizing:border-box}body{margin:0;color:#122827;background:#f9faf8;font:15px "Segoe UI",sans-serif}main{padding:24px;width:1440px}
header,footer{display:flex;align-items:center;justify-content:space-between}footer{margin-top:16px}strong{color:#057662;font-weight:600}
h1{font-size:27px;letter-spacing:-.7px;margin:0}section{display:grid;grid-template-columns:repeat(5,1fr);gap:7px;margin-top:12px}
img{width:100%;display:block;height:208px;object-fit:contain;background:radial-gradient(white,#e4e9e9)}
div,span{display:flex;align-items:center;justify-content:space-between}div{font-weight:600;color:white;background:#2c4140;padding:9px 12px}
span{padding:7px 10px;font-size:14px;font-variant-numeric:tabular-nums;background:white}article:first-child span{font-weight:700}
small{font-size:13px;font-weight:400;color:#445856}header small{letter-spacing:1.6px}
</style><main><header><h1>TRELLIS.2 &nbsp; / &nbsp; Surface comparison</h1><small>BLENDER &nbsp; · &nbsp; CYCLES &nbsp; / &nbsp; 28,000 TARGET TRIANGLES</small></header>
<section><div>Reference</div><div>A &nbsp; UDF 512</div><div>B &nbsp; UDF 384</div><div>C &nbsp; Solid 384</div><div>D &nbsp; Solid 512</div></section>`;
function imageData(relative, base = root) {
  return "data:image/png;base64," + fs.readFileSync(path.join(base, relative)).toString("base64");
}

// Keep the README comparison tied to the same renders and reports as the full sheets.
async function overview(page) {
  const report = (key) => JSON.parse(fs.readFileSync(path.join(root, "bunny", key, "report.json"), "utf8"));
  const udf = report("A"), solid = report("D");
  if (udf.source_sha256 !== solid.source_sha256) throw Error("Bunny exports use different sources");
  // The archived raw render belongs only to the original decoder cache.
  const rawSource = "831067d2d4d86456b53eea30646f539acb06ec6e8a4f5b57035adde0c9553370";
  const panels = [["Input image", imageData("bunny/reference.png")]];
  if (udf.source_sha256 === rawSource)
    panels.push(["Raw TRELLIS.2", imageData("bunny-raw.png", output), udf.before]);
  panels.push(["UDF 512", imageData("bunny/A/front.png"), udf.exported]);
  panels.push(["Solid 512", imageData("bunny/D/front.png"), solid.exported]);
  const cards = panels.map(([title, src, mesh]) => {
    const caption = mesh
      ? `${mesh.triangles.toLocaleString("en-US")} triangles<br>${mesh.non_manifold_edges.toLocaleString("en-US")} non-manifold edges`
      : "Single view";
    return `<article><img src="${src}"><div><b>${title}</b><span>${caption}</span></div></article>`;
  });
  await page.setContent(`<!doctype html><meta charset="utf-8"><style>
    *{box-sizing:border-box}body{margin:0;font:24px "Segoe UI",sans-serif;background:#101b24}
    main{display:grid;grid-template-columns:repeat(${cards.length},448px);gap:3px;width:max-content}
    img{display:block;width:448px;height:448px;object-fit:contain;background:radial-gradient(#fff,#e9e9e9)}
    div{padding:21px 30px 26px;color:white}b{font-size:35px;letter-spacing:-.7px}
    span{display:block;color:#cad6df;margin-top:5px;line-height:1.35}article:last-child b{color:#71edcc}
  </style><main>${cards.join("")}</main>`);
  await page.evaluate(() => Promise.all(Array.from(document.images, (img) => img.decode())));
  await page.locator("main").screenshot({ path: path.join(output, "bunny.png") });
}

(async () => {
  const browser = await chromium.launch({
    channel: "chrome",
    headless: true,
    args: ["--disable-gpu", "--disable-background-networking"],
  });
  try {
    const page = await browser.newPage({ viewport: { width: 1440, height: 1460 } });
    fs.mkdirSync(output, { recursive: true });
    for (const [index, group] of groups.entries()) {
      if (
        !group.every(([name]) =>
          [..."ABCD"].every((k) => fs.existsSync(path.join(root, name, k, "blender.json"))),
        )
      ) {
        if (docs) throw Error("Incomplete Blender study for sheet " + (index + 1));
        continue;
      }
      let html = header;
      for (const [name, view] of group) {
        const label = { front: "front", top: "top", three_quarter: "¾", left: "profile" }[view];
        html +=
          '<section><article><img src="' +
          name +
          '/reference.png"><span>' +
          name +
          "<small>" +
          label +
          "</small></span></article>";
        for (const letter of "ABCD") {
          const dir = name + "/" + letter;
          const report = JSON.parse(fs.readFileSync(path.join(root, dir, "report.json"), "utf8"));
          const edges = report.exported.non_manifold_edges;
          const iou = (100 * report.silhouette.mean_iou).toFixed(2);
          html +=
            '<article><img src="' +
            dir +
            "/" +
            view +
            '.png"><span>' +
            edges +
            " NM<strong>" +
            iou +
            " %</strong></span></article>";
        }
        html += "</section>";
      }
      html +=
        "<footer><small>NM = non-manifold GLB edges · Green values show mean silhouette IoU across six views against the high-resolution mesh.</small><strong>0" +
        (index + 1) +
        " / 04</strong></footer></main>";
      const file = path.join(output, "sheet-" + (index + 1));
      if (docs) {
        await page.setContent(html.replace(/src="([^"]+)"/g, (_, src) => `src="${imageData(src)}"`));
      } else {
        fs.writeFileSync(file + ".html", html);
        await page.goto(pathToFileURL(file + ".html").href);
      }
      if (!(await page.evaluate(() => [...document.images].every((i) => i.naturalWidth))))
        throw Error("Missing render");
      await page.locator("main").screenshot({ path: file + ".png" });
      console.log("Sheet", index + 1);
    }
    if (docs) await overview(page);
  } finally {
    await browser.close();
  }
})().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
