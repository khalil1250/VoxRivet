"""Generate images, review each revision, and build approved meshes for the playable maps."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
from contextlib import contextmanager, suppress
from pathlib import Path
from uuid import uuid4

HERE = Path(__file__).resolve().parent
ROOT = HERE
sys.path.insert(0, str(HERE))
from assetgen import settings as remeshing  # noqa: E402

DEFAULT_OUT = ROOT / "Saved/AssetInbox/LevelObjects"
EXAMPLE_MANIFEST = HERE / "examples/level_objects.json"
LOCAL_MANIFEST = HERE / "level_objects.json"
DEFAULT_MANIFEST = LOCAL_MANIFEST if LOCAL_MANIFEST.is_file() else EXAMPLE_MANIFEST


def configure():
    work = ROOT / "Saved/LevelObjectRuntime"
    os.environ.setdefault("COMFYUI_PORT", "18419")
    os.environ.setdefault("NUMBA_CACHE_DIR", str(work / "numba-cache"))
    os.environ.setdefault("MPLCONFIGDIR", str(work / "mpl"))
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")


def signature(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def checksum(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_catalog(path):
    catalog = json.loads(path.read_text(encoding="utf-8-sig"))
    rows = catalog["objects"]
    if catalog["version"] != 1 or not isinstance(rows, list) or not rows:
        raise ValueError("Expected a version 1 manifest with at least one object.")
    seen = set()
    for obj in rows:
        key = obj["id"]
        if not re.fullmatch("[a-z][a-z0-9_]*", key) or key in seen:
            raise ValueError(f"Invalid or duplicate ID {key!r}")
        seen.add(key)
        model = obj["trellis2"]
        settings = obj["image"]
        if not all(
            isinstance(s, str) and s.strip()
            for s in (obj["name"], obj["description"], obj["image_prompt"], model["prompt"])
        ):
            raise ValueError(f"{key}: incomplete description or prompts")
        if not obj["locations"] or set(obj["locations"]) - catalog["locations"].keys():
            raise ValueError(f"{key}: unknown or missing placement")
        for name in ("width", "height"):
            n = settings[name]
            if type(n) is not int or n < 64 or n % 16:
                raise ValueError(f"{key}: invalid image {name}")
        if type(settings["steps"]) is not int or settings["steps"] < 1:
            raise ValueError(f"{key}: invalid step count")
        for name in ("upsample", "remesh", "faces", "texture", "normal", "ao"):
            if name not in model and (name == "remesh" or model.get("preset")):
                continue
            if type(model[name]) is not int or model[name] <= 0:
                raise ValueError(f"{key}: invalid TRELLIS.2 {name}")
        if type(model["seed"]) is not int or not 0 <= model["seed"] < 2**64:
            raise ValueError(f"{key}: invalid TRELLIS.2 seed")
        if not 0 < model["largest_cm"] < 100000:
            raise ValueError(f"{key}: invalid mesh fit size")
    assigned = set()
    by_id = {obj["id"]: obj for obj in rows}
    for category, ids in catalog.get("remesh_categories", {}).items():
        for key in ids:
            if key not in by_id or key in assigned:
                raise ValueError(f"Unknown or repeated remesh category assignment for {key}")
            by_id[key]["trellis2"].setdefault("category", category)
            assigned.add(key)
    return catalog


@contextmanager
def single_writer(folder):
    """OS releases the lock even when the process stops during a render."""
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "pipeline.lock").open("a+b") as lock:
        if not lock.tell():
            lock.write(b"0")
            lock.flush()
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise RuntimeError(f"Another level-object pipeline is using {folder}") from None
        # Closing the descriptor releases the lock on both platforms.
        yield


def save(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def image_job(obj, state):
    from assetgen import graphs

    key = obj["id"]
    revision = state["revision"]
    seed = int(signature([key, revision])[:8], 16)
    prompt = obj["image_prompt"] + " " + obj["trellis2"]["prompt"]
    if state["feedback"]:
        prompt += " Reviewer direction: " + state["feedback"]
    cfg = obj["image"]
    size = (cfg["width"], cfg["height"])
    graph = graphs.z_image(prompt, seed, key, size, steps=cfg["steps"])
    token = signature(graph)
    path = Path("images") / key / f"v{revision:03d}-{token[:12]}.png"
    return (
        path,
        size,
        dict(id=key, revision=revision, prompt=prompt, seed=seed, settings_sha256=token, graph=graph),
    )


class Batch:
    def __init__(self, catalog, out, options=None):
        self.catalog = catalog
        self.rows = catalog["objects"]
        self.out = out
        self.options = options
        self.path = out / "review.json"
        self.state = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}
        self.sync()

    def sync(self):
        from generate_production import valid_output

        for obj in self.rows:
            key = obj["id"]
            s = self.state.setdefault(key, dict(revision=1, feedback="", status="missing", history=[]))
            rel, size, job = image_job(obj, s)
            path = self.out / rel
            if s.get("image") != rel.as_posix():
                s.update(status="missing", image=rel.as_posix(), approved_sha=None)
            if not valid_output(path, path.with_suffix(".json"), job["settings_sha256"], size):
                s.update(status="missing", approved_sha=None)
            elif s["status"] == "missing" or (
                s["status"] == "approved" and s.get("approved_sha") != checksum(path)
            ):
                s.update(status="review", approved_sha=None)
        self.persist()

    def persist(self):
        save(self.path, self.state)

    def select(self, status):
        return [obj for obj in self.rows if self.state[obj["id"]]["status"] == status]

    def images(self):
        from generate_production import render_reference

        pending = self.select("missing")
        if not pending:
            return
        with running_server("objects_images") as server:
            for n, obj in enumerate(pending, 1):
                print(f"Image {n}/{len(pending)}   {obj['name']}", flush=True)
                s = self.state[obj["id"]]
                rel, size, record = image_job(obj, s)
                render_reference(server, self.out / rel, size, record)
                s.update(status="review", image=rel.as_posix())
                self.persist()

    def decide(self, obj, approved, feedback, displayed_sha):
        s = self.state[obj["id"]]
        path = self.out / s["image"]
        if s["status"] != "review" or checksum(path) != displayed_sha:
            raise RuntimeError("The displayed image changed. Reopen the review before deciding.")
        s["history"].append(
            dict(
                image=s["image"],
                sha256=displayed_sha,
                decision="approved" if approved else "rejected",
                feedback=feedback,
            )
        )
        if approved:
            s.update(status="approved", approved_sha=displayed_sha)
        else:
            s.update(status="missing", approved_sha=None, revision=s["revision"] + 1)
            if feedback.strip():
                s["feedback"] = feedback.strip()
            s["image"] = image_job(obj, s)[0].as_posix()
        self.persist()

    def models(self):
        self.sync()
        if len(self.select("approved")) != len(self.rows):
            raise RuntimeError("3D generation is waiting for approval of every current image.")
        pending = []
        for obj in self.rows:
            s = self.state[obj["id"]]
            graph, token = model_job(obj, s["approved_sha"], self.options)
            rel = Path("models") / obj["id"] / f"{obj['id']}-{token[:12]}.glb"
            result = self.out / rel
            receipt = result.with_suffix(".json")
            if result.exists() and receipt.exists():
                try:
                    data = json.loads(receipt.read_text(encoding="utf-8"))
                    if data["settings_sha256"] == token and checksum(result) == data["glb_sha256"]:
                        continue
                except (ValueError, KeyError, TypeError):
                    pass
            if result.exists():
                raise RuntimeError(
                    f"Existing GLB cannot be verified. Preserve it and choose a new output: {result}"
                )
            pending.append((obj, graph, token, result))
        if pending:
            with running_server("objects_meshes") as server:
                for n, (obj, graph, token, result) in enumerate(pending, 1):
                    print(f"3D model {n}/{len(pending)}   {obj['name']}", flush=True)
                    s = self.state[obj["id"]]
                    cfg = model_settings(obj, self.options)
                    build_model(
                        server, obj, self.out / s["image"], s["approved_sha"], graph, token, result, cfg
                    )
        print(f"Verified completion of {len(self.rows)} textured GLBs in {self.out / 'models'}.")


@contextmanager
def running_server(tag):
    from assetgen.comfy_driver import ComfyServer

    server = ComfyServer(tag, tools=ROOT / "Saved/LevelObjectRuntime")
    if os.name != "nt":
        with server:
            yield server
        return

    import psutil

    try:
        server.start()
        yield server
    finally:
        # A Windows venv can launch a second Python process. Release both before
        # the next stage opens the private port and loads the other model family.
        try:
            if server.proc is not None and server.proc.poll() is None:
                with_children = psutil.Process(server.proc.pid).children(recursive=True)
                for child in reversed(with_children):
                    with suppress(psutil.NoSuchProcess):
                        child.kill()
                if server.proc.poll() is None:
                    server.proc.kill()
                server.proc.wait(timeout=10)
                psutil.wait_procs(with_children, timeout=5)
        except (psutil.Error, OSError):
            pass
        finally:
            server.stop()


def model_settings(obj, options=None):
    return remeshing.resolve({"category": obj.get("kind", "unknown")} | obj["trellis2"], options)


def model_job(obj, image_sha, options=None):
    from assetgen import graphs

    m = obj["trellis2"]
    graph = graphs.trellis2(
        f"approved_{image_sha}.png", obj["id"], seed=m["seed"], **model_settings(obj, options)
    )
    return graph, signature([graph, image_sha, m["largest_cm"]])


def build_model(server, obj, path, approved_sha, graph, token, result, cfg):
    from assetgen import glb

    staged = server.work / "input" / graph["load"]["inputs"]["image"]
    shutil.copyfile(path, staged)
    if checksum(staged) != approved_sha:
        raise RuntimeError(f"{obj['id']}: image changed since approval")
    # Each invocation has a unique output prefix, including retries following an interruption.
    prefix = f"obj_{obj['id']}_{uuid4().hex}"
    graph["save"]["inputs"]["filename_prefix"] = f"3d/{prefix}"
    entry = server.run(graph)
    problem = server.error_of(entry)
    if problem:
        raise RuntimeError(f"{obj['id']}: {problem}")
    (raw,) = (server.work / "output" / "3d").glob(prefix + "*.glb")
    result.parent.mkdir(parents=True, exist_ok=True)
    tmp = result.with_suffix(".part")
    fit = glb.fit(raw, tmp, largest_cm=obj["trellis2"]["largest_cm"])
    audit = {}
    if cfg["validate"]:
        from assetgen import diagnostics

        audit = diagnostics.report(tmp, diagnostics.from_history(entry), cfg)
    tmp.replace(result)
    save(
        result.with_suffix(".json"),
        dict(
            id=obj["id"],
            source_image=str(path),
            approved_sha256=approved_sha,
            settings_sha256=token,
            glb_sha256=checksum(result),
            reconstruction_brief=obj["trellis2"]["prompt"],
            graph=graph,
            fit=fit,
            params=cfg,
            seconds=entry["_seconds"],
            gpu_peak_mib=server.gpu.peak_mib or None,
            **audit,
        ),
    )
    print(result, flush=True)


def review(batch):
    """Collect explicit decisions on the current round. Closing pauses the workflow."""
    import io
    import tkinter as tk
    from tkinter import ttk

    from PIL import Image, ImageOps, ImageTk

    queue = batch.select("review")
    if not queue:
        return True
    root = tk.Tk()
    root.title("AssetGen · Object review")
    root.configure(bg="#eee9df")
    frame = ttk.Frame(root, padding=14)
    frame.pack(fill="both", expand=True)
    title = ttk.Label(frame, font=("Segoe UI", 15, "bold"))
    title.pack(anchor="w")
    progress = ttk.Label(frame)
    progress.pack(anchor="w", pady=(0, 5))
    photo = ttk.Label(frame, anchor="center")
    photo.pack(fill="both", expand=True)
    width = max(320, min(920, root.winfo_screenwidth() - 90))
    height = max(180, min(680, root.winfo_screenheight() - 330))
    description = ttk.Label(frame, wraplength=width)
    description.pack(anchor="w", pady=6)
    ttk.Label(frame, text="Optional direction for a rejected image").pack(anchor="w")
    note = ttk.Entry(frame, width=65)
    note.pack(fill="x", pady=(2, 8))
    actions = ttk.Frame(frame)
    actions.pack(fill="x")
    position = 0
    shown_sha = ""
    fault = []

    def display():
        nonlocal shown_sha
        obj = queue[position]
        s = batch.state[obj["id"]]
        data = (batch.out / s["image"]).read_bytes()
        shown_sha = hashlib.sha256(data).hexdigest()
        with Image.open(io.BytesIO(data)) as im:
            preview = ImageTk.PhotoImage(ImageOps.contain(im.convert("RGB"), (width, height)))
        photo.configure(image=preview)
        photo.image = preview
        title.configure(text=obj["name"])
        areas = [batch.catalog["locations"][key]["area"] for key in obj["locations"]]
        progress.configure(
            text=f"{position + 1} / {len(queue)} this round   ·   Revision {s['revision']}   ·   "
            + ", ".join(areas)
        )
        description.configure(text=obj["description"] + "\n" + obj["trellis2"]["prompt"])
        note.delete(0, tk.END)
        if s["feedback"]:
            note.insert(0, s["feedback"])
        root.focus_set()

    def decide(approved):
        nonlocal position
        try:
            batch.decide(queue[position], approved, note.get() if not approved else "", shown_sha)
            position += 1
            if position == len(queue):
                root.quit()
            else:
                display()
        except Exception as error:
            fault.append(error)
            root.quit()

    ttk.Button(actions, text="Approve", command=lambda: decide(True)).pack(side="left")
    ttk.Button(actions, text="Reject and regenerate", command=lambda: decide(False)).pack(
        side="left", padx=8
    )
    ttk.Button(actions, text="3D settings", command=lambda: edit_settings(root, batch.options)).pack(
        side="left"
    )
    ttk.Button(actions, text="Save and pause", command=root.quit).pack(side="right")
    root.protocol("WM_DELETE_WINDOW", root.quit)
    try:
        display()
        root.mainloop()
    finally:
        root.destroy()
    if fault:
        raise fault[0]
    return position == len(queue)


def edit_settings(parent, options):
    """Batch overrides. An empty field inherits the selected preset or the per-object setting."""
    import tkinter as tk
    from tkinter import messagebox, ttk

    dialog = tk.Toplevel(parent)
    dialog.title("TRELLIS.2 · Batch settings")
    panel = ttk.Frame(dialog, padding=16)
    panel.grid()
    policy = remeshing.config(options.config)
    ttk.Label(panel, text="Default: Solid 512. Empty fields inherit catalog or preset values.").grid(
        row=0, columnspan=3, sticky="w", pady=6
    )
    fields = (
        dict(
            preset=(
                None,
                None,
                None,
                "A preset overrides the catalog. Explicit fields override the preset.",
            ),
            mode=(None, None, None, "Manual selection takes priority over category rules."),
            category=(None, None, None, "Only used for AUTO. Unknown categories use UDF."),
        )
        | remeshing.FIELDS
    )
    choices = {
        "preset": list(policy["presets"]),
        "mode": list(remeshing.MODE_CHOICES),
        "category": list(policy["auto"]),
    }
    variables = {}
    for row, (key, (_default, lo, hi, hint)) in enumerate(fields.items(), 1):
        title = remeshing.ALIASES.get(key, key).replace("_", " ").replace("-", " ").title()
        ttk.Label(panel, text=title).grid(row=row, column=0, sticky="w")
        x = getattr(options, key)
        var = variables[key] = tk.StringVar(dialog, value="" if x is None else str(x))
        if lo is None:
            control = ttk.Combobox(
                panel,
                width=17,
                state="readonly",
                textvariable=var,
                values=[""] + choices.get(key, ["True", "False"]),
            )
        else:
            control = ttk.Entry(panel, textvariable=var, width=20)
            hint = f"{hint} [{lo}–{hi}]"
        control.grid(row=row, column=1, padx=10, pady=2)
        ttk.Label(panel, text=hint, wraplength=420).grid(row=row, column=2, sticky="w")

    def apply():
        try:
            values = {}
            for key, var in variables.items():
                value = var.get().strip()
                default, lo, *_ = fields[key]
                values[key] = (
                    None
                    if not value
                    else value
                    if key in choices
                    else value == "True"
                    if lo is None
                    else type(default)(value)
                )
            candidate = argparse.Namespace(**(vars(options) | values))
            remeshing.resolve({}, candidate)
        except ValueError as exc:
            messagebox.showerror("Invalid setting", str(exc), parent=dialog)
            return
        vars(options).update(values)
        dialog.destroy()

    ttk.Button(panel, text="Apply for this run", command=apply).grid(
        row=len(fields) + 1, column=2, sticky="e"
    )
    dialog.transient(parent)
    dialog.grab_set()
    parent.wait_window(dialog)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        nargs="?",
        default="run",
        choices=("run", "images", "models", "status"),
        help="run performs the full workflow. images stops before review.",
    )
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    remeshing.add_options(parser)
    args = parser.parse_args()
    configure()
    catalog = read_catalog(args.manifest)
    with single_writer(args.out):
        batch = Batch(catalog, args.out, args)
        print(
            f"{len(batch.rows)} objects   |   {len(batch.select('missing'))} images to render   |   "
            f"{len(batch.select('review'))} to review   |   {len(batch.select('approved'))} approved",
            flush=True,
        )
        if args.command == "status":
            return
        if args.command == "images":
            batch.images()
            print("Image batch complete. Start this program with run to review the images.")
            return
        if args.command == "run":
            while len(batch.select("approved")) < len(batch.rows):
                batch.images()
                if not review(batch):
                    print("Review paused. Start run again to continue.")
                    return
                batch.sync()
        if read_catalog(args.manifest) != catalog:
            raise RuntimeError(
                "The object catalog changed during this session. Restart to reconcile approvals."
            )
        batch.models()


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        sys.exit(f"Level object pipeline: {exc}")
