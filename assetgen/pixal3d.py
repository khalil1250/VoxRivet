"""Prepare one fixed-orbit multi-view input for the native ComfyUI Pixal3D model."""

import hashlib
import io
import re
from pathlib import Path

SIDES = ("front", "left", "back", "right")


def prepare(paths, fov=20.0, framed=False):
    from PIL import Image

    if "front" not in paths or len(paths) < 2 or paths.keys() - set(SIDES):
        raise ValueError("Pixal3D requires front and at least one of left, back or right.")
    if type(fov) not in (int, float) or not 1 <= fov <= 170 or type(framed) is not bool:
        raise ValueError("Expected a FOV of 1 to 170 degrees and a boolean framed setting.")
    images = {}
    seen = {}
    for side in SIDES:
        if side not in paths:
            continue
        path = Path(paths[side])
        data = path.read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        if sha in seen:
            raise ValueError(f"{side} and {seen[sha]} contain the same image.")
        seen[sha] = side
        with Image.open(io.BytesIO(data)) as im:
            if im.format not in ("PNG", "JPEG", "WEBP") or getattr(im, "n_frames", 1) != 1:
                raise ValueError(f"{side} must be a single PNG, JPEG or WebP image.")
            if framed and im.width != im.height:
                raise ValueError(f"{side} must be square when using --framed.")
            im.load()
            lo, hi = im.convert("RGBA").getchannel("A").getextrema()
            if not hi:
                raise ValueError(f"{side} is completely transparent.")
            suffix = im.format.lower()
        images[side] = dict(file=path.name, sha256=sha, alpha=lo != hi, staged=f"pixal_{sha}.{suffix}")
    return dict(images=images, fov=float(fov), framed=framed)


def stage(paths, views, folder):
    for side, item in views["images"].items():
        data = Path(paths[side]).read_bytes()
        if hashlib.sha256(data).hexdigest() != item["sha256"]:
            raise ValueError(f"Image changed during preparation: {side}")
        (folder / item["staged"]).write_bytes(data)


def pick(args):
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    root = tk.Tk()
    root.title("AssetGen · Pixal3D")
    panel = ttk.Frame(root, padding=20)
    panel.grid(sticky="nsew")
    root.columnconfigure(0, weight=1)
    panel.columnconfigure(1, weight=1)
    ttk.Label(panel, text="Create a 3D model from multiple views", font=("Segoe UI", 14, "bold")).grid(
        row=0, columnspan=3, sticky="w"
    )
    ttk.Label(
        panel,
        text="Add the front view and another angle of the same object at the same scale.",
    ).grid(row=1, columnspan=3, sticky="w", pady=(4, 14))
    fields = {}

    def browse(key):
        path = (
            filedialog.askdirectory(parent=root)
            if key == "out"
            else filedialog.askopenfilename(
                parent=root, filetypes=[("Images", "*.png *.jpg *.jpeg *.webp")]
            )
        )
        if path:
            fields[key].set(path)

    defaults = {"name": "model", "out": Path(__file__).resolve().parent.parent / "outputs"}
    labels = dict(
        front="Front",
        left="Left profile",
        back="Back",
        right="Right profile",
        name="Model name",
        out="Output folder",
        fov="Horizontal FOV (°)",
    )
    for row, (key, label) in enumerate(labels.items(), 2):
        fields[key] = tk.StringVar(root, value=str(getattr(args, key) or defaults.get(key, "")))
        ttk.Label(panel, text=label).grid(row=row, column=0, sticky="w")
        ttk.Entry(panel, textvariable=fields[key], width=50).grid(
            row=row, column=1, sticky="ew", padx=12, pady=4
        )
        if key in SIDES or key == "out":
            ttk.Button(panel, text="Browse…", command=lambda k=key: browse(k)).grid(row=row, column=2)
    framed = tk.BooleanVar(root, value=args.framed)
    ttk.Checkbutton(
        panel, variable=framed, text="Keep aligned square views with transparent or black backgrounds"
    ).grid(row=9, columnspan=3, sticky="w", pady=6)
    choices = {"Solid 512": ("solid", 512), "Solid 384": ("solid", 384), "UDF 512": ("udf", 512)}
    ttk.Label(panel, text="Remeshing").grid(row=10, column=0, sticky="w")
    remesh = ttk.Combobox(panel, values=list(choices), state="readonly")
    remesh.current(0)
    remesh.grid(row=10, column=1, padx=12, pady=8, sticky="w")
    confirmed = False

    def apply():
        nonlocal confirmed
        values = {k: var.get().strip() for k, var in fields.items()}
        try:
            if not re.fullmatch(r"[a-zA-Z0-9_-]+", values["name"]) or not values["out"]:
                raise ValueError(
                    "Choose a folder and use only letters A-Z, digits, underscores or hyphens in the name."
                )
            paths = {side: Path(values[side]) for side in SIDES if values[side]}
            if "front" not in paths or len(paths) < 2:
                raise ValueError("Select the front view and at least one other view.")
            fov = float(values["fov"].replace(",", "."))
            prepare(paths, fov, framed.get())
        except (ValueError, OSError) as exc:
            messagebox.showerror("Pixal3D", str(exc), parent=root)
            return
        for side in SIDES:
            setattr(args, side, paths.get(side))
        args.framed, args.fov = framed.get(), fov
        args.name, args.out = values["name"], Path(values["out"])
        args.mode, args.remesh = choices[remesh.get()]
        confirmed = True
        root.destroy()

    ttk.Button(panel, text="Generate GLB", command=apply).grid(
        row=11, column=1, columnspan=2, sticky="e", pady=(12, 0)
    )
    root.mainloop()
    return confirmed
