"""Installation, process isolation and model store checks without network access."""

import hashlib
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import level_objects
from assetgen import comfy_driver as driver
from assetgen.download import ensure_weight


class InstallationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.shared = self.home / "shared"
        self.private = self.home / "private"
        self.item = dict(
            file="vae/test.bin", repo="test", bytes=3, sha256=hashlib.sha256(b"abc").hexdigest()
        )

    def test_platform_defaults(self):
        for platform, data in [("linux", ".local/share"), ("darwin", "Library/Application Support")]:
            with self.subTest(platform=platform):
                local, root, python, models = driver.default_paths(platform, self.home, {})
                self.assertEqual(local, self.home / data)
                self.assertEqual(root, self.home / "ComfyUI")
                self.assertEqual(python, root / ".venv/bin/python")
                self.assertEqual(models, root / "models")
        local, root, python, models = driver.default_paths("win32", self.home, {})
        self.assertEqual(python, root / ".venv/Scripts/python.exe")
        self.assertEqual(models, local / "Comfy-Desktop/ComfyUI-Shared/models")

    def test_custom_comfy_environment(self):
        env = dict(
            COMFYUI_ROOT=str(self.home), COMFYUI_PYTHON=sys.executable, XDG_DATA_HOME=str(self.private)
        )
        local, root, python, models = driver.default_paths("linux", self.home, env)
        self.assertEqual(
            (local, root, python, models),
            (self.private, self.home, Path(sys.executable), self.home / "models"),
        )

    def test_review_lock(self):
        with (
            level_objects.single_writer(self.home),
            self.assertRaises(RuntimeError),
            level_objects.single_writer(self.home),
        ):
            self.fail("A concurrent review must not enter")
        with level_objects.single_writer(self.home):
            self.assertTrue((self.home / "pipeline.lock").exists())

    @unittest.skipUnless(os.name == "posix", "POSIX process groups")
    def test_server_owns_its_session(self):
        (self.home / "main.py").write_text("import time\ntime.sleep(30)\n", encoding="utf-8")
        with (
            patch.object(driver, "COMFY_ROOT", self.home),
            patch.object(driver, "PYTHON", Path(sys.executable)),
            patch.object(driver, "PRIVATE_MODELS", self.private),
            patch.object(driver.ComfyServer, "get", return_value={}),
            patch.object(driver.GpuSampler, "start"),
        ):
            with driver.ComfyServer("test", tools=self.home, port=0) as server:
                self.assertEqual(os.getsid(server.proc.pid), server.proc.pid)
            self.assertIsNotNone(server.proc.poll())

    def test_shared_weight_is_verified_without_download(self):
        target = self.shared / self.item["file"]
        target.parent.mkdir(parents=True)
        with patch("assetgen.download.subprocess.run") as curl:
            with self.assertRaises(FileNotFoundError):
                ensure_weight(self.item, self.private, self.shared, check=True)
            target.write_bytes(b"abc")
            ensure_weight(self.item, self.private, self.shared, check=False)
            target.write_bytes(b"bad")
            with self.assertRaisesRegex(ValueError, "Checksum"):
                ensure_weight(self.item, self.private, self.shared, check=False)
            curl.assert_not_called()
        self.assertFalse(self.private.exists())

    def test_resume_and_verify_before_publish(self):
        target = self.private / self.item["file"]
        target.parent.mkdir(parents=True)
        partial = target.with_suffix(".bin.part")
        partial.write_bytes(b"a")

        def finish(command, check):
            self.assertIn("-C", command)
            self.assertTrue(check)
            self.assertEqual(Path(command[command.index("-o") + 1]), partial)
            self.assertFalse(target.exists())
            partial.write_bytes(partial.read_bytes() + b"bc")

        with patch("assetgen.download.subprocess.run", side_effect=finish):
            ensure_weight(self.item, self.private, self.shared, check=False)
        self.assertEqual(target.read_bytes(), b"abc")
        self.assertFalse(partial.exists())
