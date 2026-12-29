# AssetGen

Generate textured GLB assets on Windows with a local ComfyUI installation. Start with one image using **TRELLIS.2**, combine two to four views using **Pixal3D**, or generate concept images with **Z-Image-Turbo**. The project also includes a review queue, real-world scaling, mesh diagnostics and an offline comparison viewer.

## Quick start

Run PowerShell from the repository root. Generation requires a CUDA GPU and a ComfyUI installation with the native TRELLIS.2 and `RemeshMesh` nodes. The local test setup used ComfyUI 0.46.2, Python 3.13 and a 16 GB NVIDIA GPU. Model weights and benchmark images are separate from this repository.

```powershell
$env:COMFYUI_ROOT = "$env:LOCALAPPDATA\Comfy-Desktop\ComfyUI-Installs\ComfyUI\ComfyUI"
$python = "$env:COMFYUI_ROOT\.venv\Scripts\python.exe"
& $python -I -B -X utf8 assetgen.py model --help
```

If the five TRELLIS.2 dependencies are missing, run `.\DownloadTrellisModels.ps1`. It downloads about 8.4 GiB into a separate model store, resumes interrupted downloads and verifies SHA-256 checksums against the [manifest](config/trellis_manifest.json). It does not install ComfyUI. See [model setup](docs/setup.md) for custom paths, Pixal3D and Z-Image-Turbo.

Put a photo of a single object at `input.png`. Frame the whole object against a plain background. Run the following to generate, inspect and preview it.

```powershell
& $python -I -B -X utf8 assetgen.py model --jobs "chair=input.png" --out outputs --resume
& $python -I -B -X utf8 assetgen.py info outputs\chair\chair.glb
& $python -I -B -X utf8 assetgen.py preview outputs\chair\chair.glb outputs\chair\preview.png
```

The result includes `chair.glb`, texture maps and `chair_summary.json`. The [example subject catalog](examples/subjects.json) also defines an 88 cm chair, so this job writes `chair_fit.glb` with a floor pivot. Use a new name to skip automatic fitting.

**Solid 512** is the default. For a smaller workload, add `--preset game-ready`. For more control, use `--preset solid-384`, `--preset udf` or `--mode udf --remesh 384`. See the [settings guide](docs/settings.md) for presets, validation and material channels.

## Multiple views

Open `Pixal3D.cmd` or run `assetgen.py pixal3d --gui` with the ComfyUI interpreter. Select the front and at least one other view, then choose **Generate GLB**. Keep the console open while the model runs.

```powershell
& $python -I -B -X utf8 assetgen.py pixal3d --name vase --out outputs --front front.png --left left.png --back back.png --right right.png --resume
```

Use still PNG, JPEG or WebP images of the same pose, taken at the same height at 90° intervals. Left and right refer to the **subject's** sides. The horizontal field of view defaults to 20°. The pipeline uses alpha or BiRefNet to isolate each view and crops against black. Add `--framed` for aligned square views with a black or transparent background, consistent scale and about 5% margin on each side.

## Batches and revisions

- Pass several jobs after `--jobs`. An entry such as `"lamp=lamp.png@32000"` overrides the triangle budget for one model.
- `--resume` checks the inputs, settings and GLB hashes before reusing a result. Changed jobs create revision folders. Pixal3D also checks view assignments, framing and field of view.
- Run `.\ReviewLevelObjects.cmd status` to inspect the catalog or `.\ReviewLevelObjects.cmd` to generate and approve images before creating meshes. Use **3D settings** to override a batch. [Batch workflows](docs/setup.md#batch-workflows) explains the manifests and review state.

## Development

Python 3.11 or newer is required for the project tools. The offline tests use synthetic inputs and skip integrations that require external files or hardware.

```powershell
python -m venv .venv
$dev = ".\.venv\Scripts\python.exe"
& $dev -m pip install -r requirements-dev.txt
& $dev -m ruff check .
& $dev -m ruff format --check .
& $dev -X utf8 -m unittest discover -v
```

| Directory | Contents |
| --- | --- |
| [assetgen](assetgen/) | CLI, ComfyUI driver, graph builders and GLB processing |
| [comfy_nodes](comfy_nodes/) | Local helpers for geometry, caching and component handling |
| [config](config/) and [examples](examples/) | Model manifest, presets, sample prompts and catalogs |
| [benchmarks](benchmarks/) | Comparison runs, metrics and WebGL viewer |
| [integrations](integrations/) | Blender review and Unreal import scripts |
| [tests](tests/) | Python tests and Chrome viewer checks |

See the [benchmark guide](docs/benchmark.md) for measured results, GPU tests, Blender, Unreal and the offline viewer.
