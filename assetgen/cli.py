"""Generate concept images and textured GLBs locally with ComfyUI.

Use concepts for Z-Image-Turbo, model for single-image TRELLIS.2, or pixal3d for
multiple views. The info, fit and preview commands work on existing GLBs.
Run assetgen COMMAND --help for options.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import time
from pathlib import Path
from uuid import uuid4

from assetgen import DATA, glb, graphs, pixal3d, settings
from assetgen.comfy_driver import ComfyServer
from assetgen.download import command_download


def load_subjects(path: Path | None) -> dict:
    return json.loads((path or DATA / "examples/subjects.json").read_text(encoding="utf-8"))


def command_concepts(args: argparse.Namespace) -> int:
    subjects = load_subjects(args.subjects_file)
    names = args.subjects or list(subjects["subjects"])
    unknown = [name for name in names if name not in subjects["subjects"]]
    if any(not re.fullmatch(r"[a-zA-Z0-9_-]+", name) for name in names):
        raise ValueError("Invalid subject name")
    if unknown:
        raise SystemExit(f"unknown subjects {unknown}; known: {sorted(subjects['subjects'])}")
    args.out.mkdir(parents=True, exist_ok=True)
    failures = 0
    with ComfyServer("zimage") as server:
        for name in names:
            size = tuple(subjects.get("sizes", {}).get(name, (1024, 1024)))
            prompt = f"{subjects['subjects'][name]}, {subjects['framing']}"
            for seed in args.seeds:
                entry = server.run(graphs.z_image(prompt, seed, f"concept_{name}_{seed}", size))
                problem = server.error_of(entry)
                if problem:
                    print(f"FAILED {name} {seed}: {problem}", flush=True)
                    failures += 1
                    continue
                for output in entry["outputs"].values():
                    for image in output.get("images", []):
                        target = args.out / f"{name}_{seed}.png"
                        target.write_bytes(server.view(image))
                        print(f"{target.name}: {entry['_seconds']} s", flush=True)
    return 1 if failures else 0


def verified_summary(out: Path, name: str, signature: str, *, fitted: bool) -> dict | None:
    """Only reuse a revision when every expected artifact matches its receipt."""
    try:
        saved = json.loads((out / f"{name}_summary.json").read_text(encoding="utf-8"))
        if not isinstance(saved, dict) or saved.get("signature") != signature or "error" in saved:
            return None
        if saved.get("sha256") != file_digest(out / f"{name}.glb"):
            return None
        if fitted:
            fit = saved.get("fit")
            if not isinstance(fit, dict) or fit.get("sha256") != file_digest(out / f"{name}_fit.glb"):
                return None
    except (OSError, ValueError):
        return None
    return saved


def file_digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def run_model(
    server: ComfyServer,
    name: str,
    image: Path,
    out: Path,
    faces: int,
    args: argparse.Namespace,
    real_sizes: dict,
    *,
    multiview=None,
    paths=None,
) -> dict:
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", name):
        raise ValueError(f"Invalid asset name {name!r}")
    cfg = settings.resolve({}, args) | {"faces": faces}
    image_hash = multiview["images"]["front"]["sha256"] if multiview else file_digest(image)
    source = ["pixal3d", graphs.PIXAL_UNET, graphs.PIXAL_DINO, multiview] if multiview else image_hash
    signature = hashlib.sha256(
        json.dumps([source, cfg, args.seed, real_sizes.get(name)], sort_keys=True).encode()
    ).hexdigest()
    # Keep the original file layout for the first generation, isolate subsequent revisions.
    base = out
    revision = 0
    while (out / f"{name}.glb").exists() or (out / f"{name}_fit.glb").exists():
        receipt = out / f"{name}_summary.json"
        if args.resume:
            saved = verified_summary(out, name, signature, fitted=bool(real_sizes.get(name)))
            if saved is not None:
                print(f"[{name}] verified {receipt}", flush=True)
                if multiview:
                    saved["output_path"] = str((out / f"{name}.glb").resolve())
                return saved
        revision += 1
        out = base / f"{signature[:12]}-{revision}"
    out.mkdir(parents=True, exist_ok=True)
    (server.work / "input").mkdir(parents=True, exist_ok=True)
    if multiview:
        pixal3d.stage(paths, multiview, server.work / "input")
        staged = multiview["images"]["front"]["staged"]
    else:
        staged = f"trellis_in_{image_hash}.png"
        staged_path = server.work / "input" / staged
        shutil.copyfile(image, staged_path)
        if file_digest(staged_path) != image_hash:
            raise ValueError(f"Image changed during staging: {image}")
    engine = "pixal3d" if multiview else "trellis"
    prefix = f"{engine}_{name}_{uuid4().hex}"
    graph = graphs.trellis2(staged, prefix, seed=args.seed, multiview=multiview, **cfg)
    summary: dict = {
        "name": name,
        "image": image.name,
        "faces": faces,
        "upsample": cfg["upsample"],
        "texture": cfg["texture"],
        "params": cfg,
        "signature": signature,
        "seed": args.seed,
        "image_sha256": image_hash,
        "graph": graph,
        "warnings": [],
    }
    if multiview:
        summary.update(engine=engine, multiview=multiview)
    began = time.monotonic()
    try:
        entry = server.run(graph, timeout=args.timeout)
    except Exception as error:  # report it and let the batch continue
        summary["error"] = str(error)
        entry = None
    summary["gpu_peak_mib"] = server.gpu.peak_mib or None
    summary["seconds"] = round(time.monotonic() - began, 1)
    if entry is not None:
        try:
            problem = server.error_of(entry)
            if problem:
                raise RuntimeError(problem)
            for output in entry["outputs"].values():
                for image_item in output.get("images", []):
                    filename = image_item["filename"]
                    if Path(filename).name != filename:
                        raise ValueError(f"Unexpected image filename: {filename!r}")
                    (out / filename).write_bytes(server.view(image_item))
            (raw,) = (server.work / "output" / "3d").glob(f"{prefix}*.glb")
            target = out / f"{name}.glb"
            glb.read_glb(raw)
            shutil.copyfile(raw, target)
            summary["glb"] = target.name
            summary["sha256"] = file_digest(target)
            if cfg["validate"]:
                from assetgen import diagnostics

                summary.update(diagnostics.report(target, diagnostics.from_history(entry), cfg))
            size = real_sizes.get(name)
            if size:
                fitted = out / f"{name}_fit.glb"
                summary["fit"] = glb.fit(
                    target,
                    fitted,
                    height_cm=size.get("height"),
                    largest_cm=size.get("largest"),
                    upright=size.get("upright", False),
                )
                summary["fit"]["file"] = fitted.name
                summary["fit"]["sha256"] = file_digest(fitted)
        except Exception as exc:
            summary["error"] = str(exc)
    receipt = out / f"{name}_summary.json"
    tmp = receipt.with_suffix(".tmp")
    tmp.write_text(json.dumps(summary, indent=2, allow_nan=False), encoding="utf-8")
    tmp.replace(receipt)
    print(f"[{name}] {summary.get('error', str(receipt))}", flush=True)
    if multiview and "error" not in summary:
        summary["output_path"] = str((out / summary["glb"]).resolve())
        print(summary["output_path"], flush=True)
    return summary


def command_model(args: argparse.Namespace) -> int:
    subjects = load_subjects(args.subjects_file)
    real_sizes = subjects.get("real_size_cm", {})
    jobs = []
    for entry in args.jobs:
        name, _, rest = entry.partition("=")
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", name) or not rest:
            raise ValueError(f"Expected NAME=IMAGE[@FACES], got {entry!r}")
        path, sep, faces = rest.rpartition("@")
        if not sep or not faces.isdecimal():
            path, faces = rest, ""
        if not Path(path).is_file():
            raise ValueError(f"Image file not found: {path}")
        base = subjects.get("trellis2", {}).get(name, {})
        cfg = settings.resolve(base, args)
        if faces:
            cfg["faces"] = int(faces)
        cfg = settings.resolve(cfg)
        jobs.append(
            (
                name,
                Path(path),
                argparse.Namespace(**cfg, timeout=args.timeout, seed=args.seed, resume=args.resume),
            )
        )
    failures = 0
    with ComfyServer("trellis") as server:
        for name, image, options in jobs:
            result = run_model(server, name, image, args.out / name, options.faces, options, real_sizes)
            failures += 1 if "error" in result else 0
    return 1 if failures else 0


def command_pixal3d(args):
    if args.gui and not pixal3d.pick(args):
        return 0
    if not (args.out and args.front and args.name):
        raise ValueError("Provide --name, --out and --front, or use --gui.")
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", args.name):
        raise ValueError("Use letters, numbers, underscores or hyphens for the model name.")
    paths = {side: getattr(args, side) for side in pixal3d.SIDES if getattr(args, side)}
    views = pixal3d.prepare(paths, args.fov, args.framed)
    cfg = settings.resolve(
        dict(upsample=1024, faces=28000, texture=2048, normal=1024, ao=512, padding=4, validate=True),
        args,
    )
    options = argparse.Namespace(**cfg, timeout=args.timeout, seed=args.seed, resume=args.resume)
    print(
        f"Pixal3D · {len(paths)} views · {cfg['mode'].upper()} {cfg['remesh']}\n"
        "Starting ComfyUI. Keep this window open until generation finishes.",
        flush=True,
    )
    with ComfyServer("pixal3d") as server:
        print("Verifying inputs and generating the model…", flush=True)
        result = run_model(
            server,
            args.name,
            args.front,
            args.out / args.name,
            cfg["faces"],
            options,
            {},
            multiview=views,
            paths=paths,
        )
    if args.gui and "error" not in result:
        from tkinter import messagebox

        messagebox.showinfo("Pixal3D", f"Model ready\n{result['output_path']}")
    return int("error" in result)


def command_fit(args: argparse.Namespace) -> int:
    result = glb.fit(
        args.src,
        args.dst,
        height_cm=args.height_cm,
        largest_cm=args.largest_cm,
        anchor=args.anchor,
        upright=args.upright,
    )
    print(json.dumps(result))
    return 0


def command_info(args: argparse.Namespace) -> int:
    print("\n".join(glb.summarise(args.glb)))
    return 0


def command_preview(args: argparse.Namespace) -> int:
    try:
        from assetgen import preview_glb
    except ImportError as error:
        raise SystemExit(
            f"preview needs numpy and Pillow ({error}). See assetgen/preview_glb.py."
        ) from error
    preview_glb.main(args.glb, args.out)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--subjects-file", type=Path, default=None, help="alternative subjects.json")
    sub = parser.add_subparsers(dest="command", required=True)

    download = sub.add_parser("download", help="Download and verify the five TRELLIS.2 weights")
    download.add_argument(
        "--check", action="store_true", help="Verify existing files without downloading"
    )
    download.set_defaults(handler=command_download)

    concepts = sub.add_parser("concepts")
    concepts.add_argument("--out", type=Path, required=True)
    concepts.add_argument("--subjects", nargs="*")
    concepts.add_argument("--seeds", nargs="+", type=int, default=[202])
    concepts.set_defaults(handler=command_concepts)

    model = sub.add_parser("model")
    model.add_argument("--out", type=Path, required=True, help="root folder, one sub folder per asset")
    model.add_argument("--jobs", nargs="+", required=True, metavar="NAME=IMAGE[@FACES]")
    settings.add_options(model)
    model.add_argument("--resume", action="store_true", help="Reuse matching verified outputs")
    model.add_argument("--seed", type=int, default=56)
    model.add_argument("--timeout", type=int, default=1800)
    model.set_defaults(handler=command_model)

    mv = sub.add_parser("pixal3d", help="Generate one textured GLB from 2–4 views, default Solid 512")
    mv.add_argument("--gui", action="store_true", help="Pick the views and output folder in a window")
    mv.add_argument("--out", type=Path, help="Output directory")
    mv.add_argument("--name", help="Name of the single output model")
    for side in pixal3d.SIDES:
        mv.add_argument(
            "--" + side,
            type=Path,
            help="Required front view" if side == "front" else f"{side.title()} view",
        )
    mv.add_argument(
        "--framed", action="store_true", help="Keep aligned square views with alpha or black background"
    )
    mv.add_argument(
        "--fov", type=float, default=20.0, help="Horizontal field of view in degrees (default 20)"
    )
    settings.add_options(mv)
    mv.add_argument("--seed", type=int, default=56)
    mv.add_argument("--timeout", type=int, default=1800)
    mv.add_argument("--resume", action="store_true", help="Reuse a matching verified model")
    mv.set_defaults(handler=command_pixal3d)

    fit = sub.add_parser("fit")
    fit.add_argument("src", type=Path)
    fit.add_argument("dst", type=Path)
    size = fit.add_mutually_exclusive_group(required=True)
    size.add_argument("--height-cm", type=float)
    size.add_argument("--largest-cm", type=float)
    fit.add_argument("--anchor", choices=("base", "center"), default="base")
    fit.add_argument(
        "--upright",
        action="store_true",
        help="roll the model so its longest axis is vertical with the heavy end down (blades, poles)",
    )
    fit.set_defaults(handler=command_fit)

    info = sub.add_parser("info")
    info.add_argument("glb", type=Path)
    info.set_defaults(handler=command_info)

    preview = sub.add_parser("preview")
    preview.add_argument("glb", type=Path)
    preview.add_argument("out", type=Path, help="PNG sheet with four views")
    preview.set_defaults(handler=command_preview)

    args = parser.parse_args()
    try:
        return args.handler(args)
    except (ValueError, OSError, RuntimeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
