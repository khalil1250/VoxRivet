# Contributing to VoxRivet

You can work on the CLI, GLB tools, tests and documentation on a CPU. The sample model and offline tests run without ComfyUI, model weights or a GPU.

## Report a bug or suggest a change

Search [GitHub Issues](https://github.com/khalil1250/VoxRivet/issues) first. If you find a match, add any new details there. Otherwise, [open an issue](https://github.com/khalil1250/VoxRivet/issues/new).

- **Bug reports** should include the command or steps to reproduce, what you expected, what happened, and the relevant error message. Include your OS, Python version and VoxRivet commit (`git rev-parse --short HEAD`). For generation issues, add your GPU, VRAM, ComfyUI version and preset.
- **Feature requests** should describe what you're trying to do, where the current workflow falls short and what a useful result would look like.

Remove tokens, personal paths and private inputs from logs and screenshots. Report suspected vulnerabilities privately through [SECURITY.md](SECURITY.md).

## Set up your checkout

Install Git and [uv](https://docs.astral.sh/uv/getting-started/installation/). [Fork VoxRivet](https://github.com/khalil1250/VoxRivet/fork), then replace `YOUR-USERNAME` with your GitHub username. These commands work in PowerShell, Bash and Zsh.

```sh
git clone https://github.com/YOUR-USERNAME/VoxRivet.git
cd VoxRivet
git switch -c improve-glb-preview
uv sync --locked --python 3.12
uv run --locked assetgen info examples/bunny.glb
```

Choose a branch name that describes your change. The last command should report **28,000 triangles**. Run the remaining commands from the repository root.

## Run tests and lint

```sh
uv run --locked python -X utf8 -m unittest discover -v
uvx ruff@0.17.8 check .
uvx ruff@0.17.8 format --check .
```

Run `uvx ruff@0.17.8 format .` to apply formatting, then review the diff. The [CI workflow](.github/workflows/checks.yml) runs checks on Windows, Linux and macOS.

For viewer changes, install Node.js and run the JavaScript syntax checks too.

```sh
node --check benchmarks/viewer/viewer.js
node --check benchmarks/viewer/contact_sheets.cjs
node --check tests/test_viewer.cjs
```

Some tests skip when hardware, local benchmark files or optional tools are unavailable. For generation or integration changes, see [ComfyUI setup](docs/setup.md#connect-comfyui) and the [benchmark guide](docs/benchmark.md#full-study-and-integrations). Keep ComfyUI in its own Python environment.

## Open a pull request

Push your branch to your fork and open a pull request against `khalil1250/VoxRivet` on `main`. Small fixes can go straight to a PR. For larger changes, consider discussing the approach in an issue first.

- Keep the change focused. Explain the problem, describe the fix and link any related issue.
- Add a regression test for bug fixes when practical. Update examples or documentation when commands or defaults change.
- List the checks you ran and anything you couldn't verify. For visual or mesh changes, include a before-and-after comparison using the same input and settings where possible.
- Leave model weights, generated batches, local configuration and private data out of the commit.
