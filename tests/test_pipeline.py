"""Regression tests that run without a model store, GPU or benchmark files."""

import argparse
import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from assetgen import cli, glb, settings
from assetgen.comfy_driver import ComfyServer
from benchmarks import run


class PipelineTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()

    def test_isolated_benchmark(self):
        with patch.object(run, "ROOT", self.folder):
            server = run.benchmark_server("sample")
        self.assertEqual(server.work, self.folder / "runtime/comfy")
        self.assertTrue(server.offline)
        self.assertNotEqual(server.work, ComfyServer("sample").work)

    def test_invalid_jobs_fail_before_server_start(self):
        for job in ("missing-format", "../outside=sample.png", "chair=missing.png"):
            with self.subTest(job=job), patch.object(cli, "ComfyServer") as server:
                with self.assertRaises(ValueError):
                    cli.command_model(argparse.Namespace(subjects_file=None, jobs=[job]))
                server.assert_not_called()

    def test_model_budget_and_at_sign_in_path(self):
        image = self.folder / "photo@studio.png"
        image.touch()
        args = argparse.Namespace(
            subjects_file=None,
            jobs=[f"lamp={image}@12345"],
            out=self.folder,
            timeout=60,
            seed=4,
            resume=True,
        )
        with patch.object(cli, "ComfyServer"), patch.object(cli, "run_model", return_value={}) as render:
            self.assertEqual(cli.command_model(args), 0)
        self.assertEqual(render.call_args.args[2], image)
        self.assertEqual(render.call_args.args[4], 12345)

    def test_resume_requires_both_verified_files(self):
        source = self.folder / "test.glb"
        target = self.folder / "test_fit.glb"
        receipt = self.folder / "test_summary.json"
        source.write_bytes(b"original")
        target.write_bytes(b"scaled")
        summary = {
            "signature": "key",
            "sha256": cli.file_digest(source),
            "fit": {"file": target.name, "sha256": cli.file_digest(target)},
        }
        receipt.write_text(json.dumps(summary))
        self.assertEqual(cli.verified_summary(self.folder, "test", "key", fitted=True), summary)
        target.write_bytes(b"modified")
        self.assertIsNone(cli.verified_summary(self.folder, "test", "key", fitted=True))
        receipt.write_text("{")
        self.assertIsNone(cli.verified_summary(self.folder, "test", "key", fitted=True))

    def test_invalid_glb_headers_and_chunks(self):
        src = self.folder / "bad.glb"
        header = struct.pack("<4sII", b"glTF", 2, 20)
        for data in (b"", header, header + struct.pack("<I4s", 4, b"JSON")):
            with self.subTest(data=data), self.assertRaises(ValueError):
                src.write_bytes(data)
                glb.read_glb(src)

    def test_fit_checks_size_and_mesh_extent(self):
        src, dst = self.folder / "plane.glb", self.folder / "fit.glb"
        doc = {
            "nodes": [{}],
            "scenes": [{"nodes": [0]}],
            "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
            "bufferViews": [{"buffer": 0, "byteLength": 36}],
            "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3"}],
        }
        blob = struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 0, 1)
        glb.write_glb(src, doc, blob)
        for size in (-1, 0, float("inf"), float("nan"), 10):
            with self.subTest(size=size), self.assertRaises(ValueError):
                glb.fit(src, dst, height_cm=size)
            self.assertFalse(dst.exists())
        self.assertEqual(glb.fit(src, dst, largest_cm=25)["size_cm"], [25, 0, 25])
        self.assertEqual(glb.read_glb(dst)[1], blob)

    def test_explicit_preserve_flag_overrides_auto(self):
        base = {"category": "moving", "mode": "auto"}
        self.assertTrue(settings.resolve(base)["preserve"])
        self.assertFalse(settings.resolve(base, argparse.Namespace(preserve=False))["preserve"])
