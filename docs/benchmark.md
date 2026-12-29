# Remeshing benchmark

The original study compared 20 references across four variants. Each variant reused the same decoded mesh and PBR voxels for its subject. The target was 28,000 triangles, 2,048 color, 1,024 normals, 512 AO and one pixel of UV padding. These results describe that set of images. The repository includes [all 80 measurements](metrics.csv), two input images and the [Solid 512 bunny GLB](../examples/bunny.glb). The other full-resolution inputs, model caches and GLBs stay outside Git.

| Variant | Non-manifold edges | Open edges | Duplicate faces | Watertight | Intersecting pairs | Silhouette IoU | Seam RGB difference / 255 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A · UDF 512 | 14,233 | 4,397 | 172 | 2/20 | 31,694 | 96.34% | 7.03 |
| B · UDF 384 | 8,287 | 760 | 52 | 2/20 | 12,465 | 95.36% | 6.04 |
| C · Solid 384 | 6 | 0 | 0 | 16/20 | 3 | 97.97% | 2.28 |
| D · Solid 512 | 6 | 0 | 1 | 17/20 | 21 | 98.47% | 2.57 |

Counts are totals. The last two columns are medians across subjects. Solid 512 retained the most silhouette area by median IoU. Solid 384 had fewer intersecting pairs after Blender import and smaller median color differences at seams.

IoU divides the intersection area by the union area for each projected silhouette, then averages six views per object. Geometric counts merge vertices with identical positions. Open edges have one adjacent face and non-manifold edges in this table have more than two. Open surfaces and separate parts can be intentional. Nested shell detection is approximate. Missing measures are null. GPU peaks include desktop memory.

## Blender renders

Each sheet compares five input images with all four outputs. The camera and lighting stay fixed across each row. Click a link to inspect the full-size PNG.

1. [Animals and creatures](media/sheet-1.png)
2. [People and furniture](media/sheet-2.png)
3. [Vehicles, machinery and sword](media/sheet-3.png)
4. [Plants, lighting and hollow objects](media/sheet-4.png)

The GLB edge check and the Blender intersection check measure different defects. For example, Solid 512 closed all open edges on the fern but left one non-manifold edge and 13 intersecting pairs. The silhouette score also misses cavity depth and fused moving parts. Inspect those features separately.

## Run a comparison

Run from the repository root after [setting up ComfyUI](setup.md#connect-comfyui) and installing the TRELLIS.2 weights. By default the study lives in `../benchmark`. Use a fresh directory to keep studies separate. The [case list](../benchmarks/benchmark.json) sets the IDs, categories, seeds and filenames.

For a small study with the two included references, set these variables in your shell.

**Windows PowerShell**

```powershell
$env:ASSETGEN_BENCHMARK = "$PWD/outputs/study"
$env:ASSETGEN_REFERENCES = "$PWD/examples"
```

**Linux and macOS**

```sh
export ASSETGEN_BENCHMARK="$PWD/outputs/study"
export ASSETGEN_REFERENCES="$PWD/examples"
```

Then run the comparison and open `outputs/study/index.html`. This step requires working 3D inference. The free VRAM check runs only when `nvidia-smi` is available.

```sh
uv run python -m benchmarks.run variants --only bunny cup
uv run python -m benchmarks.silhouettes bunny cup
uv run python -m benchmarks.projection bunny cup
uv run python -m benchmarks.publish
```

Use `sources` to cache inference only, `variants` for A–D or `probes` for additional parameter trials on bunny, cup and factory_arm. `all` runs every stage of generation. Preserve `runtime/comfy/output/sources` and the per-object receipts. Reruns verify hashes. Use a fresh study directory after changing inputs or graphs. An independent inference with the same seed can still vary. Inspect `errors.log` and `runtime/*.err.log` for failures.

## Full study and integrations

The PowerShell example below assumes all 20 reference files are available in `ASSETGEN_REFERENCES` and `ASSETGEN_BENCHMARK` points to a new study directory. Adjust the executable paths. The optional GPU test creates separate-component trials for three subjects. The Blender weight tests use landmark coordinates from the original three human meshes. Adapt [the landmarks](../integrations/blender_weights.py) before evaluating different characters. The Unreal check imports three outputs into a disposable project and requires the component trial for factory_arm.

```powershell
uv run python -B -X utf8 -m benchmarks.run all
$env:ASSETGEN_TEST_GPU = "1"
uv run python -B -X utf8 -m unittest -v tests.test_runtime
Remove-Item Env:ASSETGEN_TEST_GPU
uv run python -B -X utf8 -m benchmarks.silhouettes
uv run python -B -X utf8 -m benchmarks.projection
$blender = "C:\Program Files\Blender Foundation\Blender 5.3\blender.exe"
& $blender -b --factory-startup -t 6 --python-exit-code 1 -P integrations/blender_review.py -- $env:ASSETGEN_BENCHMARK
& $blender -b --factory-startup -t 6 --python-exit-code 1 -P integrations/blender_weights.py -- $env:ASSETGEN_BENCHMARK
uv run python -B -X utf8 -m benchmarks.check_unreal --editor "C:\Program Files\UE_5.8\Engine\Binaries\Win64\UnrealEditor-Cmd.exe"
```

To add the historical R1/R2 controls, run `uv run python -m benchmarks.rig6_audit path\to\rig6` before the Blender review. This requires compatible original images, meshes and receipts. To check a four-view Pixal3D export, set `ASSETGEN_PIXAL_SAMPLE` to the folder containing `<folder-name>.glb` and `<folder-name>_summary.json`.

## Offline viewer

The sheet generator and browser smoke test require Node.js, Chrome and `playwright-core`. Generate sheets before publishing to include links. Run the viewer test after generating the full set of Blender renders.

```powershell
npm install --no-save --package-lock=false playwright-core@1.62.1
node benchmarks/viewer/contact_sheets.cjs
uv run python -B -X utf8 -m benchmarks.publish
node tests/test_viewer.cjs
uv run python -B -X utf8 -m unittest discover -v
```

To refresh the README images from the complete study, run `node benchmarks/viewer/contact_sheets.cjs --docs`. This writes the comparison sheets and bunny overview to `docs/media/`.

Publishing writes a local HTML viewer and `metrics.csv`. Open `index.html` in a WebGL 2 browser. Keep `catalog.js`, `viewer.js` and the subject folders with their `payload.js` files, renders and GLBs together. No web server is required.
