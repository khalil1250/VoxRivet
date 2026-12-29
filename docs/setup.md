# Model setup and batch workflows

Run commands from the repository root using the `$python` variable in the [quick start](../README.md#quick-start). Use the existing ComfyUI environment for GPU work. The development requirements only cover local tools and tests.

## Paths

| Environment variable | Default or purpose |
| --- | --- |
| `COMFYUI_ROOT` | `%LOCALAPPDATA%\Comfy-Desktop\ComfyUI-Installs\ComfyUI\ComfyUI`, containing `main.py` and `.venv\Scripts\python.exe` |
| `COMFYUI_MODELS` | `%LOCALAPPDATA%\Comfy-Desktop\ComfyUI-Shared\models` |
| `ASSETGEN_TOOLS` | `%LOCALAPPDATA%\AssetGen` for CLI logs, input, output and temporary data |
| `ASSETGEN_MODELS` | `comfy-models` under the tools directory. Set this before downloading to choose a different store. |
| `COMFYUI_PORT` | Optional port override. Defaults are 8199 for the CLI, 18419 for review, 18417 for inventory and 18391 for benchmarks. |

Existing installations can keep using the legacy tools and model environment variables. The driver also detects the legacy model directory when no new store exists. The server listens on loopback, uses separate working directories and whitelists the bundled [AssetGen nodes](../comfy_nodes/assetgen_nodes/). Run one generation at a time on a 16 GB card. Check the stage's `.err.log` if startup fails.

## Weights

The [TRELLIS.2 downloader](../DownloadTrellisModels.ps1) provides the diffusion model, DINOv3 encoder, shape and texture VAEs, and BiRefNet. If the files already exist in the shared model store you can skip the download. When using `-Tools`, also set `ASSETGEN_TOOLS` to that directory for subsequent commands.

Pixal3D requires the native [multiview conditioning node](https://github.com/Comfy-Org/embedded-docs/blob/main/comfyui_embedded_docs/docs/Pixal3DMultiViewConditioning/en.md), both TRELLIS.2 VAEs, BiRefNet and two additional files.

- [diffusion_models/pixal3d_multiview_int8_convrot.safetensors](https://huggingface.co/Comfy-Org/Pixal3D/tree/main/diffusion_models)
- [clip_vision/dino_v3_L_naf_fp32.safetensors](https://huggingface.co/Comfy-Org/Pixal3D/tree/main/clip_vision)

Z-Image-Turbo uses the following files in the shared ComfyUI model store.

- `diffusion_models/z_image_turbo_bf16.safetensors`
- `text_encoders/qwen_3_4b.safetensors`
- `vae/ae.safetensors`

## Batch workflows

Generate a concept from the [sample prompts](../examples/subjects.json), then reconstruct it. Use `--subjects-file path.json` **before** the subcommand for a custom catalog.

```powershell
& $python -I -B -X utf8 assetgen.py concepts --out outputs\concepts --subjects chair table --seeds 202
& $python -I -B -X utf8 assetgen.py model --out outputs --jobs "chair=outputs\concepts\chair_202.png" "table=outputs\concepts\table_202.png" --resume
```

The review launcher uses [three sample objects](../examples/level_objects.json) by default. A local `level_objects.json` in the repository root takes priority and is ignored by Git. Use a different output directory for each independent catalog. To continue a previous review, point `--out` at the folder containing its `review.json`.

```powershell
.\ReviewLevelObjects.cmd status --manifest examples\level_objects.json --out outputs\review
.\ReviewLevelObjects.cmd run --manifest examples\level_objects.json --out outputs\review
.\ReviewLevelObjects.cmd models --manifest examples\level_objects.json --out outputs\review --preset game-ready --mode solid --validate
```

`images` generates missing references. `run` opens the review queue, records decisions, regenerates rejected images with your feedback and starts modeling once all images are approved. `models` requires all current images to be approved. **Apply for this run** changes 3D settings for the current batch. Leave a field blank to inherit its value. Default review data goes to `Saved/AssetInbox/LevelObjects` in this checkout.

For a separate 2D inventory, use [the Markdown example](../examples/production.md). Omit `--list` to generate images. Use `--item chair` or `--pass slice` to limit the run.

```powershell
& $python -I -B -X utf8 generate_production.py --manifest examples\production.md --list
```
