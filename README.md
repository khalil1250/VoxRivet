# VoxRivet

**Turn reference images into textured GLBs and check the mesh before you import it.** VoxRivet runs TRELLIS.2 and Pixal3D through a local ComfyUI installation. Its `assetgen` CLI processes whole catalogs, sets a triangle budget per object and resumes interrupted batches.

Remark : All assets presented were evaluated on the first generation/try. Do not hesitate to generate assets multiple times from the same image.

[Quick start](#quick-start) · [Generate a model](#generate-a-model) · [Visual benchmark](#visual-benchmark) · [Settings](docs/settings.md) · [MIT license](LICENSE)

![Bunny comparison from left to right. Input image, raw TRELLIS.2 mesh with 10,069,130 triangles, fragmented UDF 512 export with 26,354 triangles, and continuous Solid 512 export with 28,000 triangles.](docs/media/bunny.png)

The [raw bunny](docs/media/bunny-raw.png) shows the original TRELLIS.2 mesh before remeshing or simplification. UDF 512 and Solid 512 each start from that same mesh and target 28,000 triangles. All three Blender renders use the same camera and lighting. The raw render uses the decoded voxel colors and material values directly, while the exports use baked textures.

<p align="center">
  <a href="docs/media/dragon-reference.png"><img src="docs/media/dragon-reference.png" width="36%" alt="Single reference image of a scaled dragon with spread wings and a curled tail"></a><a href="docs/media/dragon-turntable.gif"><img src="docs/media/dragon-turntable.gif" width="63%" alt="Rotating views of the Solid 512 dragon with textures and with bare geometry"></a>
</p>

![Dragon reference and two exports from the same TRELLIS.2 mesh. UDF 512 has 27,648 triangles and 272 non-manifold edges. Solid 512 has 27,998 triangles and no non-manifold edges.](docs/media/dragon-comparison.png)

The dragon is a separate test, outside the 20-object benchmark. The rotation shows how the wings, horns and tail spines hold their shape without textures. The finer scales rely more on shading. Blender found two intersecting triangle pairs in the Solid 512 export.

## Quick start

Try the [sample GLB](examples/bunny.glb) on **Windows, Linux or macOS**. This demo runs on the CPU and needs neither ComfyUI nor model weights.

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then run these commands in PowerShell, Bash or Zsh.

```sh
git clone https://github.com/khalil1250/VoxRivet.git
cd VoxRivet
uv sync --locked --python 3.12
uv run assetgen info examples/bunny.glb
uv run assetgen preview examples/bunny.glb bunny-preview.png
uv run assetgen fit examples/bunny.glb bunny-15cm.glb --height-cm 15
```

You should see **28,000 triangles** in the terminal. Open `bunny-preview.png` for four views, or import `bunny-15cm.glb` into Blender to check the scale and floor pivot. The preview uses baked color and simple lighting. The GLB also contains normal, occlusion, roughness and metallic data.

[Prefer pip?](docs/setup.md#install-with-pip) · [Configure ComfyUI](docs/setup.md#connect-comfyui) · [Run the tests](#development)

## Generate a model

Use an existing [ComfyUI installation](docs/setup.md#connect-comfyui) with the native TRELLIS.2 and `RemeshMesh` nodes. AssetGen starts its own local server and uses ComfyUI's Python environment for inference.

| Platform | GLB tools | Local generation |
| --- | --- | --- |
| Windows | CPU | Tested with an RTX 5080, 16 GB VRAM and ComfyUI 0.46.2 |
| Linux | CPU | NVIDIA CUDA is the recommended setup. GPU run pending verification |
| macOS | CPU | Experimental on Apple Silicon. [MPS limitations](docs/setup.md#macos-and-apple-silicon) can prevent export |

The first command verifies existing weights and downloads missing files from Hugging Face with `curl` (up to 8.4 GiB). The second uses the [included reference](examples/bunny.png) and the main settings from the Solid 512 benchmark.

```sh
uv run assetgen download
uv run assetgen model --jobs bunny=examples/bunny.png --out outputs --preset game-ready --remesh 512 --uv-padding 1 --seed 643911 --resume
```

Open `outputs/bunny/bunny.glb` in Blender. The same folder holds the texture maps and `bunny_summary.json` with generation settings, checksums and diagnostics. Independent GPU runs can differ.

The benchmark uses a one-pixel UV margin, which triggers a warning about texture bleeding at a distance. **For everyday use, omit `--uv-padding 1`** to keep the preset's four-pixel margin. Start with a well-lit image of the whole object against a plain background.

### Work with a batch

```sh
uv run assetgen model --jobs bunny=examples/bunny.png "cup=examples/cup.png@18000" --out batch --preset game-ready --resume
```

- `@18000` sets a target for the cup only. The `game-ready` preset targets 28,000 triangles and enables mesh checks. Inspect thin parts and cavities before use.
- `--resume` verifies inputs, settings and GLB hashes. Changed jobs go into revision folders.
- The [example catalog](examples/subjects.json) adds real-world dimensions by name. A job named `chair` also produces an 88 cm `chair_fit.glb`.
- For concept art, use [Z-Image-Turbo and the review queue](docs/setup.md#batch-workflows) to approve or regenerate references before spending GPU time on meshes.

### Use two to four views

After [installing the Pixal3D weights](docs/setup.md#weights), run `uv run assetgen pixal3d --gui` or supply your own images.

```sh
uv run assetgen pixal3d --name vase --out outputs --front front.png --left left.png --back back.png --right right.png --resume
```

Keep the pose, camera height and scale fixed. Use 90° steps, with left and right from the subject's perspective. The front and at least one other view are required. See [framing and field of view](docs/setup.md#multiview-inputs).

## Visual benchmark

We compared four remeshing settings on **20 objects**. For each object, all four variants shared the same decoded geometry and material data. Only the remesh mode and grid changed.

| Setting | Watertight meshes | Non-manifold edges | Intersecting triangle pairs | Median silhouette IoU |
| --- | ---: | ---: | ---: | ---: |
| UDF 512 | 2/20 | 14,233 | 31,694 | 96.34% |
| UDF 384 | 2/20 | 8,287 | 12,465 | 95.36% |
| Solid 384 | 16/20 | 6 | **3** | 97.97% |
| **Solid 512** | **17/20** | **6** | 21 | **98.47%** |

Edges and intersections are totals. Silhouette IoU measures overlap with the original high-resolution mesh across six views. Solid 512 preserved the outline best on this set. Solid 384 had fewer intersections after Blender import. The fern still had defects in both modes.

**Explore all 80 renders** · [Method and caveats](docs/benchmark.md) · [Per-object CSV](docs/metrics.csv) · [Offline 3D viewer](docs/benchmark.md#offline-viewer)

| [Animals and creatures](docs/media/sheet-1.png) | [People and furniture](docs/media/sheet-2.png) |
| :---: | :---: |
| [![Bunny, tiger, zebra, cyclops and troll](docs/media/sheet-1.png)](docs/media/sheet-1.png) | [![Three characters, chair and table](docs/media/sheet-2.png)](docs/media/sheet-2.png) |
| **[Vehicles, machinery and sword](docs/media/sheet-3.png)** | **[Plants, lighting and hollow objects](docs/media/sheet-4.png)** |
| [![Bus, truck, robot arm, fan and sword](docs/media/sheet-3.png)](docs/media/sheet-3.png) | [![Fern, sunflower, lamp, cup and basin](docs/media/sheet-4.png)](docs/media/sheet-4.png) |

Click a sheet for the full-size comparison. Each row starts with the reference image, followed by the four Blender renders. **NM** counts non-manifold edges. Green percentages show silhouette IoU.

## Development

See [CONTRIBUTING.md](CONTRIBUTING.md) for setup, tests and pull requests. Use [GitHub Issues](https://github.com/khalil1250/VoxRivet/issues) to report bugs or suggest changes. Follow [SECURITY.md](SECURITY.md) to report vulnerabilities privately.

```sh
uv run --locked python -X utf8 -m unittest discover -v
uvx ruff@0.17.8 check .
uvx ruff@0.17.8 format --check .
```

The offline suite uses synthetic inputs and skips integrations when their data or hardware is unavailable. See the [benchmark guide](docs/benchmark.md) for GPU, Blender and Unreal checks.

| Directory | Contents |
| --- | --- |
| [assetgen](assetgen/) | CLI, ComfyUI server, graphs and GLB processing |
| [comfy_nodes](comfy_nodes/) | Source caching, mesh inspection and component handling |
| [config](config/) and [examples](examples/) | Presets, model manifest, sample data and catalogs |
| [benchmarks](benchmarks/) | Experiments, metrics and WebGL viewer |
| [integrations](integrations/) | Blender review and Unreal import scripts |

## License and credits

The AssetGen code is available under the [MIT License](LICENSE). Model weights and third-party software have their own licenses. AssetGen uses [ComfyUI](https://github.com/Comfy-Org/ComfyUI), [TRELLIS.2](https://github.com/microsoft/TRELLIS.2), [Pixal3D](https://huggingface.co/Comfy-Org/Pixal3D) and [Z-Image](https://github.com/Tongyi-MAI/Z-Image).
