# Installation and model setup

From the repository root, run `uv sync --locked --python 3.12`. This installs AssetGen in its own `.venv`. Try the [CPU demo](../README.md#quick-start) first. Keep ComfyUI in its own directory so that syncing AssetGen never replaces its PyTorch installation.

## Install with pip

If you prefer pip, use Python 3.11 or newer. Activate the environment and run `python -m pip install .`. Replace `uv run assetgen` with `assetgen` and `uv run python` with `python` throughout the guides.

**Linux and macOS**

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
assetgen info examples/bunny.glb
```

**Windows PowerShell**

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install .
assetgen info examples/bunny.glb
```

For the optional review window and Pixal3D picker, check Tk with `uv run python -m tkinter`. If a window fails to open, use a Python build with Tk support and a graphical desktop. The command-line model and GLB tools work without Tk.

## Connect ComfyUI

Install [ComfyUI](https://github.com/Comfy-Org/ComfyUI/blob/master/docs/installation.md) separately, with PyTorch for your hardware. Check that the [native TRELLIS.2 workflow](https://docs.comfy.org/tutorials/3d/trellis2) is available and that `RemeshMesh` offers both `solid` and `udf`. AssetGen launches `main.py` directly. You can close the ComfyUI app before starting a job to free VRAM.

**Linux and macOS** default to a source checkout at `~/ComfyUI`. If you use another location, export these variables in the terminal where you run AssetGen. Point `COMFYUI_PYTHON` to the executable inside the environment that already runs ComfyUI.

```sh
export COMFYUI_ROOT="$HOME/ComfyUI"
export COMFYUI_PYTHON="$COMFYUI_ROOT/.venv/bin/python"
export COMFYUI_MODELS="$COMFYUI_ROOT/models"
"$COMFYUI_PYTHON" -c "import torch, scipy, safetensors; print(torch.__version__)"
```

**Windows PowerShell** uses the ComfyUI Desktop layout below by default. Change the paths for a manual installation or a different model store.

```powershell
$env:COMFYUI_ROOT = "$env:LOCALAPPDATA\Comfy-Desktop\ComfyUI-Installs\ComfyUI\ComfyUI"
$env:COMFYUI_PYTHON = "$env:COMFYUI_ROOT\.venv\Scripts\python.exe"
$env:COMFYUI_MODELS = "$env:LOCALAPPDATA\Comfy-Desktop\ComfyUI-Shared\models"
& $env:COMFYUI_PYTHON -c "import torch, scipy, safetensors; print(torch.__version__)"
```

The server runs on loopback with separate input, output, temp and user directories. It loads the bundled [helper nodes](../comfy_nodes/assetgen_nodes/) alongside ComfyUI's built-in nodes. Use one job at a time on a 16 GB GPU. Look in the stage's `.err.log` if startup fails.

### macOS and Apple Silicon

On Intel Macs or machines without compatible Numba and LLVM wheels, you can still use the GLB tools from the checkout. The first two commands use only the Python standard library. The preview needs NumPy and Pillow.

```sh
uv run --no-project --python 3.12 python assetgen.py info examples/bunny.glb
uv run --no-project --python 3.12 python assetgen.py fit examples/bunny.glb bunny-15cm.glb --height-cm 15
uv run --no-project --python 3.12 --with numpy --with pillow python assetgen.py preview examples/bunny.glb bunny-preview.png
```

Use the CPU demo for inspecting, scaling or previewing existing GLBs. For experimental inference, install a native Apple Silicon build of ComfyUI and test the upstream workflow first. AssetGen enables `PYTORCH_ENABLE_MPS_FALLBACK=1` for its Mac server unless already set. Unsupported operations may still fail during [INT8 sampling](https://github.com/Comfy-Org/comfy-kitchen/issues/92) or [remeshing](https://github.com/Comfy-Org/ComfyUI/issues/16786). For those cases, generate the GLB on a CUDA machine and transfer it to the Mac for inspection.

### Runtime paths

| Variable | Purpose |
| --- | --- |
| `ASSETGEN_TOOLS` | Logs and private data. Defaults to `%LOCALAPPDATA%\AssetGen` on Windows, `$XDG_DATA_HOME/AssetGen` or `~/.local/share/AssetGen` on Linux, and `~/Library/Application Support/AssetGen` on macOS |
| `ASSETGEN_MODELS` | Defaults to `comfy-models` under the tools directory. Set before downloading to choose a different private store |
| `COMFYUI_PORT` | Optional override. Defaults to 8199 for CLI jobs, 18419 for review, 18417 for inventory and 18391 for benchmarks |

Existing Windows installations can retain the legacy tools and model variables. The driver also detects the legacy model directory when no new store exists.

## Weights

```sh
uv run assetgen download
uv run assetgen download --check
```

The first command checks the private and shared model stores, downloads missing files with `curl`, resumes partial downloads and verifies SHA-256 against the [manifest](../config/trellis_manifest.json). The second only verifies local files. The five files cover TRELLIS.2 diffusion, DINOv3, the shape and texture VAEs, and BiRefNet. The existing [PowerShell downloader](../DownloadTrellisModels.ps1) remains available on Windows.

Pixal3D requires the native [multiview conditioning node](https://github.com/Comfy-Org/embedded-docs/blob/main/comfyui_embedded_docs/docs/Pixal3DMultiViewConditioning/en.md), both TRELLIS.2 VAEs, BiRefNet and two additional files in the shared store.

- [diffusion_models/pixal3d_multiview_int8_convrot.safetensors](https://huggingface.co/Comfy-Org/Pixal3D/tree/main/diffusion_models)
- [clip_vision/dino_v3_L_naf_fp32.safetensors](https://huggingface.co/Comfy-Org/Pixal3D/tree/main/clip_vision)

Z-Image-Turbo uses the following files in the shared ComfyUI model store.

- `diffusion_models/z_image_turbo_bf16.safetensors`
- `text_encoders/qwen_3_4b.safetensors`
- `vae/ae.safetensors`

## Multiview inputs

Use still PNG, JPEG or WebP images of the same pose, taken at the same height at 90° intervals. Left and right refer to the **subject's** sides. Horizontal field of view defaults to 20°. The pipeline uses alpha or BiRefNet to isolate each view and crops against black. Add `--framed` for aligned square views with a black or transparent background, consistent scale and about 5% margin on each side.

## Batch workflows

Generate a concept from the [sample prompts](../examples/subjects.json), then reconstruct it. Use `--subjects-file path.json` **before** the subcommand for a custom catalog.

```sh
uv run assetgen concepts --out outputs/concepts --subjects chair table --seeds 202
uv run assetgen model --out outputs --jobs chair=outputs/concepts/chair_202.png table=outputs/concepts/table_202.png --resume
```

The review launcher uses [three sample objects](../examples/level_objects.json) by default. A local `level_objects.json` in the repository root takes priority and is ignored by Git. Use a different output directory for each independent catalog. To continue a previous review, point `--out` at the folder containing its `review.json`.

```sh
uv run python level_objects.py status --manifest examples/level_objects.json --out outputs/review
uv run python level_objects.py run --manifest examples/level_objects.json --out outputs/review
uv run python level_objects.py models --manifest examples/level_objects.json --out outputs/review --preset game-ready --mode solid --validate
```

`images` generates missing references. `run` opens the review queue, records decisions, regenerates rejected images with your feedback and starts modeling once all images are approved. `models` requires all current images to be approved. **Apply for this run** changes 3D settings for the current batch. Leave a field blank to inherit its value. Default review data goes to `Saved/AssetInbox/LevelObjects` in this checkout.

For a separate 2D inventory, use the [Markdown example](../examples/production.md). Omit `--list` to generate images. Use `--item chair` or `--pass slice` to limit the run.

```sh
uv run python generate_production.py --manifest examples/production.md --list
```
