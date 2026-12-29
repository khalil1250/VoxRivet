"""Offline tests for the Pixal3D multiview command, including an optional real GLB."""

import argparse
import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from assetgen import cli as assetgen
from assetgen import glb, graphs, pixal3d
from benchmarks.run import ROOT

SAMPLE = Path(os.getenv("ASSETGEN_PIXAL_SAMPLE", ROOT / "pixal3d/bunny"))


class MultiView(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.paths = {}
        for i, side in enumerate(pixal3d.SIDES):
            path = self.root / f"{side}.png"
            img = Image.new("RGBA", (16, 16), (i * 50, 80, 120, 255))
            if side == "front":
                img.putpixel((0, 0), (0, 0, 0, 0))
            img.save(path)
            self.paths[side] = path

    def test_graph(self):
        views = pixal3d.prepare(self.paths)
        g = graphs.trellis2("", "model", multiview=views)
        self.assertEqual(g["cond"]["class_type"], "Pixal3DMultiViewConditioning")
        for side in self.paths:
            self.assertEqual(g["cond"]["inputs"][side], [f"crop_{side}", 0])
        self.assertEqual(g["mask_front"]["class_type"], "InvertMask")
        self.assertEqual(g["mask_back"]["class_type"], "RemoveBackground")
        self.assertEqual(g["unet"]["inputs"]["unet_name"], graphs.PIXAL_UNET)
        self.assertEqual(g["clipv"]["inputs"]["clip_name"], graphs.PIXAL_DINO)
        self.assertEqual(g["lat0"]["inputs"]["batch_size"], 1)
        self.assertEqual(g["remesh"]["inputs"]["sign_mode"], "solid")
        self.assertEqual(g["remesh"]["inputs"]["resolution"], 512)
        self.assertEqual(g["bake"]["inputs"]["voxel_colors"], ["colors", 0])
        self.assertEqual(sum(n["class_type"] == "Save3DAdvanced" for n in g.values()), 1)
        with self.assertRaises(ValueError):
            graphs.trellis2("", "model", source_key="a" * 64, multiview=views)

    def test_validation(self):
        for bad in [
            {"front": self.paths["front"]},
            {"left": self.paths["left"], "right": self.paths["right"]},
            {"front": self.paths["front"], "left": self.paths["front"]},
            self.paths | {"top": ""},
        ]:
            with self.assertRaises(ValueError):
                pixal3d.prepare(bad)
        for fov in (0, 180, float("nan")):
            with self.assertRaises(ValueError):
                pixal3d.prepare(self.paths, fov=fov)
        views = pixal3d.prepare(self.paths)
        Image.new("RGB", (20, 10)).save(self.paths["right"])
        with self.assertRaisesRegex(ValueError, "changed"):
            pixal3d.stage(self.paths, views, self.root)
        with self.assertRaisesRegex(ValueError, "square"):
            pixal3d.prepare(self.paths, framed=True)

    def test_cli_and_resume(self):
        argv = [
            "assetgen.py",
            "pixal3d",
            "--front",
            str(self.paths["front"]),
            "--back",
            str(self.paths["back"]),
            "--out",
            str(self.root),
            "--name",
            "test",
            "--preset",
            "solid-384",
            "--framed",
            "--resume",
            "--no-validate",
        ]
        with (
            patch.object(assetgen, "ComfyServer") as server,
            patch.object(sys, "argv", argv),
            patch.object(glb, "read_glb"),
        ):

            def render(graph, **kwargs):
                self.assertEqual(graph["remesh"]["inputs"]["resolution"], 384)
                self.assertNotIn("bgm", graph)
                self.assertEqual(graph["crop_front"]["class_type"], "JoinImageWithAlpha")
                self.assertEqual(
                    graph["cond"]["inputs"].keys() & set(pixal3d.SIDES), {"front", argv[4][2:]}
                )
                path = (self.root / "output" / graph["save"]["inputs"]["filename_prefix"]).with_suffix(
                    ".glb"
                )
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"fixture")
                return {"outputs": {}}

            live = server.return_value.__enter__.return_value
            live.work = self.root
            live.run.side_effect = render
            live.error_of.return_value = None
            live.gpu.peak_mib = 0
            self.assertEqual(assetgen.main(), 0)
            self.assertEqual(assetgen.main(), 0)
            self.assertEqual(live.run.call_count, 1)
            argv.extend(["--fov", "25"])
            self.assertEqual(assetgen.main(), 0)
            argv[4] = "--left"
            self.assertEqual(assetgen.main(), 0)
            Image.new("RGB", (16, 16), "white").save(self.paths["back"])
            self.assertEqual(assetgen.main(), 0)
            self.assertEqual(live.run.call_count, 4)
            self.assertEqual(len(list((self.root / "test").rglob("*.glb"))), 4)

    def test_picker(self):
        try:
            import tkinter as tk
            from tkinter import ttk
        except ImportError as exc:
            self.skipTest(str(exc))

        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(str(exc))
        root.withdraw()
        args = argparse.Namespace(**self.paths, name="test", out=self.root, fov=20.0, framed=False)

        def submit():
            (panel,) = root.winfo_children()
            next(
                w
                for w in panel.winfo_children()
                if isinstance(w, ttk.Button) and w.cget("text") == "Generate GLB"
            ).invoke()

        root.after(100, submit)
        root.after(3000, root.destroy)
        with patch.object(tk, "Tk", return_value=root):
            self.assertTrue(pixal3d.pick(args))
        self.assertEqual((args.mode, args.remesh), ("solid", 512))

    @unittest.skipUnless((SAMPLE / f"{SAMPLE.name}.glb").exists(), "Run the four-view demo first")
    def test_native_export(self):
        (model,) = SAMPLE.glob("*.glb")
        report = json.loads((SAMPLE / f"{SAMPLE.name}_summary.json").read_text())
        self.assertNotIn("error", report)
        self.assertEqual(set(report["multiview"]["images"]), set(pixal3d.SIDES))
        self.assertEqual(report["sha256"], hashlib.sha256(model.read_bytes()).hexdigest())
        self.assertTrue(all(item["valid"] for item in report["exported"]["textures"].values()))
        doc, _ = glb.read_glb(model)
        self.assertEqual(len(doc["meshes"]), 1)
        self.assertEqual(len(doc["meshes"][0]["primitives"]), 1)
        self.assertEqual(report["params"]["mode"], "solid")
        self.assertEqual(report["params"]["remesh"], 512)
