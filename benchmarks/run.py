"""Run with the ComfyUI interpreter. All writes stay in the dedicated benchmark directory."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import traceback
from pathlib import Path
from uuid import uuid4

from assetgen import graphs, settings
from assetgen.comfy_driver import ComfyServer, node

HERE = Path(__file__).resolve().parent
ROOT = Path(os.getenv("ASSETGEN_BENCHMARK", HERE.parents[1] / "benchmark")).resolve()
REFERENCE_DIR = Path(os.getenv("ASSETGEN_REFERENCES", ROOT / "references"))
WORK = ROOT / "runtime/comfy"


def benchmark_server(tag, extra_args=()):
    """Isolate benchmark writes even if the CLI has already loaded the driver."""
    return ComfyServer(
        tag,
        extra_args,
        tools=ROOT / "runtime",
        port=int(os.getenv("COMFYUI_PORT", "18391")),
        offline=True,
    )


CASES = json.loads((HERE / "benchmark.json").read_text())
VARIANTS = {
    "A": dict(mode="udf", remesh=512),
    "B": dict(mode="udf", remesh=384),
    "C": dict(mode="solid", remesh=384),
    "D": dict(mode="solid", remesh=512),
}
# Matched comparisons with C. These do not enter the main summary.
PROBES = {
    "P4": dict(padding=4),
    "P8": dict(padding=8),
    "T1": dict(texture=1024, padding=4),
    "F80": dict(fill=80.0),
    "S4": dict(smooth_iters=4),
    "Q": dict(qef=True),
    "PB": dict(project_back=0.35),
    "W": dict(mode="udf", remesh=512, weld_distance=1.0e-9),
}


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def write(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    tmp.replace(path)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def signature(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def run(server, graph):
    start = time.perf_counter()
    entry = server.run(graph, poll=0.25)
    error = server.error_of(entry)
    if error:
        raise RuntimeError(error)
    stats = dict(seconds=round(time.perf_counter() - start, 3), gpu_peak_mib=server.gpu.peak_mib or None)
    if "before" in graph:
        from assetgen import diagnostics

        stats.update(diagnostics.from_history(entry))
    return stats


def source(server, case):
    name, category, seed, rel = case
    folder = ROOT / name
    folder.mkdir(exist_ok=True, parents=True)
    ref = folder / "reference.png"
    if not ref.exists():
        original = REFERENCE_DIR / rel
        if not original.is_file():
            raise FileNotFoundError(f"Provide a PNG at {original} or {ref}")
        shutil.copyfile(original, ref)
    sha = digest(ref)
    staged = WORK / "input" / (sha + ".png")
    shutil.copyfile(ref, staged)
    graph = graphs.inference(staged.name, seed=seed, upsample=1024)
    key = signature(graph)
    graph["store"] = node("AssetGenStoreSource", mesh=["mesh", 0], colors=["colors", 0], key=key)
    receipt = folder / "source.json"
    target = WORK / "output/sources" / (key + ".safetensors")
    if receipt.exists():
        old = read(receipt)
        if old["key"] != key:
            raise ValueError(f"{name}: reference or inference changed. Use a new benchmark directory.")
        if target.is_file() and old["sha256"] == digest(target):
            return old
        if any(folder.glob("*/model.glb")):
            raise RuntimeError(
                f"{name}: restore the recorded source cache or use a new benchmark folder. "
                "A new inference could invalidate existing comparisons."
            )
    print(time.strftime("%H:%M:%S"), name, "TRELLIS.2", flush=True)
    result = run(server, graph)
    result.update(
        name=name,
        category=category,
        seed=seed,
        reference=rel,
        image_sha256=sha,
        key=key,
        sha256=digest(target),
        graph=graph,
    )
    write(receipt, result)
    print(name, result["seconds"], result["gpu_peak_mib"], target.stat().st_size, flush=True)
    return result


def variant(server, meta, label, params):
    from assetgen import diagnostics

    name = meta["name"]
    folder = ROOT / name / label
    folder.mkdir(exist_ok=True, parents=True)
    out, receipt, raw_stats = folder / "model.glb", folder / "report.json", folder / "generation.json"
    cfg = settings.resolve(dict(preset="game-ready", category=meta["category"], padding=1) | params)
    graph = graphs.trellis2("", "model", seed=meta["seed"], source_key=meta["key"], **cfg)
    graph = {k: v for k, v in graph.items() if not k.startswith("img_")}
    token = signature([graph, meta["sha256"]])
    if out.exists() and raw_stats.exists():
        stats = read(raw_stats)
        if stats["signature"] != token or stats["sha256"] != digest(out):
            raise RuntimeError(f"Existing output differs: {out}. Preserve it and choose a new ID.")
        if receipt.exists():
            saved = read(receipt)
            if saved.get("signature") == token and saved.get("sha256") == stats["sha256"]:
                return
            raise ValueError(f"Report no longer matches {out}")
    else:
        if out.exists():
            raise ValueError(f"Unverified GLB already exists: {out}")
        print(time.strftime("%H:%M:%S"), name, label, flush=True)
        prefix = uuid4().hex
        graph["save"]["inputs"]["filename_prefix"] = "3d/" + prefix
        stats = run(server, graph)
        (raw,) = (WORK / "output/3d").glob(prefix + "*.glb")
        glb_sha = digest(raw)
        stats.update(
            signature=token,
            sha256=glb_sha,
            params=cfg,
            name=name,
            category=meta["category"],
            seed=meta["seed"],
            label=label,
            graph=graph,
            source_sha256=meta["sha256"],
            source_seconds=meta["seconds"],
            source_peak_mib=meta["gpu_peak_mib"],
            image_sha256=meta["image_sha256"],
        )
        write(raw_stats, stats)
        raw.rename(out)
    stages = {k: stats[k] for k in ("before", "after")}
    data = stats | diagnostics.report(out, stages, cfg)
    write(receipt, data)
    print(
        name,
        label,
        stats["seconds"],
        stats["gpu_peak_mib"],
        data["exported"]["non_manifold_edges"],
        flush=True,
    )


def wait_for_gpu(required_mib):
    if not shutil.which("nvidia-smi"):
        print("nvidia-smi unavailable, skipping the free VRAM check.", flush=True)
        return
    while True:
        free = int(
            subprocess.check_output(
                ["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"], text=True
            ).splitlines()[0]
        )
        if free >= required_mib:
            return
        print(time.strftime("%H:%M:%S"), "GPU busy, free MiB:", free, flush=True)
        time.sleep(20)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["sources", "variants", "probes", "all"])
    parser.add_argument("--only", nargs="+", choices=[c[0] for c in CASES])
    args = parser.parse_args()
    failures = []
    light = args.stage in ("variants", "probes")
    wait_for_gpu(7500 if light else 10000)
    with benchmark_server(args.stage, ("--cache-classic",)) as server:
        wait_for_gpu(6500 if light else 9000)
        schema = server.get("/object_info/RemeshMesh")
        write(ROOT / "RemeshMesh.json", schema)
        choices = schema["RemeshMesh"]["input"]["required"]["sign_mode"][1]["options"]
        supported = {option["key"] for option in choices}
        if not {"solid", "udf"} <= supported:
            raise RuntimeError(f"The installed RemeshMesh supports only {sorted(supported)}")
        for case in CASES:
            if args.only and case[0] not in args.only:
                continue
            variants = {} if args.stage in ("sources", "probes") else VARIANTS.copy()
            if args.stage in ("all", "probes") and case[0] in ("bunny", "cup", "factory_arm"):
                variants.update({k: VARIANTS["C"] | v for k, v in PROBES.items()})
            if not variants and light:
                continue
            for label in ["source", *variants]:
                try:
                    if label == "source":
                        meta = source(server, case)
                    else:
                        variant(server, meta, label, variants[label])
                except Exception:
                    detail = traceback.format_exc()
                    print(detail, flush=True)
                    failures.append((case[0], label))
                    with (ROOT / "errors.log").open("a", encoding="utf-8") as log:
                        print(time.ctime(), case, label, detail, file=log)
                    if len(failures) >= 3 or server.proc.poll() is not None:
                        raise
                    if label == "source":
                        break
    if failures:
        sys.exit(f"Failed: {failures}")


if __name__ == "__main__":
    main()
