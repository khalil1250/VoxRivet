"""Private ComfyUI server driver for asset generation, standard library only.

It starts the ComfyUI you already have installed (ComfyUI Desktop by default) on a private port with
its own input, output, temp and user folders, only private helper nodes and no API nodes, so nothing here
changes your normal ComfyUI setup. Model files are read from the shared model store, plus a small
private folder for the weights this project added (the TRELLIS.2 files). One server runs per stage
and the context manager kills its whole process tree on exit, so VRAM is clean between stages.

See docs/setup.md for platform defaults and environment overrides.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from contextlib import suppress
from pathlib import Path


def default_paths(platform, home, env):
    if platform == "win32":
        local = Path(env.get("LOCALAPPDATA") or home / "AppData/Local")
        desktop = local / "Comfy-Desktop"
        root = desktop / "ComfyUI-Installs/ComfyUI/ComfyUI"
        models = desktop / "ComfyUI-Shared/models"
        interpreter = ".venv/Scripts/python.exe"
    else:
        local = (
            home / "Library/Application Support"
            if platform == "darwin"
            else Path(env.get("XDG_DATA_HOME") or home / ".local/share")
        )
        root = home / "ComfyUI"
        models = None
        interpreter = ".venv/bin/python"
    root = Path(env.get("COMFYUI_ROOT") or root).expanduser().resolve()
    # Resolving a POSIX venv's python symlink would bypass its site-packages.
    python = Path(env.get("COMFYUI_PYTHON") or root / interpreter).expanduser().absolute()
    shared = Path(env.get("COMFYUI_MODELS") or models or root / "models").expanduser().resolve()
    return local, root, python, shared


LOCAL, COMFY_ROOT, PYTHON, SHARED_MODELS = default_paths(sys.platform, Path.home(), os.environ)
TOOLS = Path(
    os.getenv("ASSETGEN_TOOLS") or os.getenv("FORCAFE_TOOLS") or LOCAL / "AssetGen"
).expanduser()
# Reuse existing installations without moving multi-gigabyte checkpoints.
legacy_models = LOCAL / "ForCafeTools/comfy-models"
default_models = TOOLS / "comfy-models"
if not default_models.exists() and legacy_models.is_dir() and TOOLS == LOCAL / "AssetGen":
    default_models = legacy_models
PRIVATE_MODELS = (
    Path(os.getenv("ASSETGEN_MODELS") or os.getenv("FORCAFE_MODELS") or default_models)
    .expanduser()
    .resolve()
)
EXTENSIONS = Path(__file__).resolve().parents[1] / "comfy_nodes"
PORT = int(os.environ.get("COMFYUI_PORT", "8199"))
#: Model folders the private weights live in. They are added to the shared store's search paths.
PRIVATE_FOLDERS = ("diffusion_models", "clip_vision", "vae", "background_removal")


def prepare_private_folders(tools: Path) -> Path:
    """Expose the private weights and bundled nodes to this server only."""
    for sub in ("input", "output", "temp", "user"):
        (tools / "comfy" / sub).mkdir(parents=True, exist_ok=True)
    for folder in PRIVATE_FOLDERS:
        (PRIVATE_MODELS / folder).mkdir(parents=True, exist_ok=True)
    config = tools / "extra_model_paths.yaml"
    lines = ["assetgen_models:", f"    base_path: {json.dumps(PRIVATE_MODELS.resolve().as_posix())}"]
    lines.extend(f"    {folder}: {folder}" for folder in PRIVATE_FOLDERS)
    lines += ["assetgen_nodes:", f"    custom_nodes: {json.dumps(EXTENSIONS.as_posix())}"]
    config.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return config


class GpuSampler(threading.Thread):
    """Samples whole-GPU memory once a second. The peak includes the desktop's own share (about 1 GB)."""

    def __init__(self, interval: float = 1.0) -> None:
        super().__init__(daemon=True)
        self.interval = interval
        self.peak_mib = 0
        self._halt = threading.Event()

    def run(self) -> None:
        if not shutil.which("nvidia-smi"):
            return
        while not self._halt.is_set():
            try:
                out = subprocess.run(
                    ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                    capture_output=True,
                    text=True,
                    timeout=10,
                ).stdout.strip()
                self.peak_mib = max(self.peak_mib, int(out.splitlines()[0]))
            except (OSError, ValueError, IndexError, subprocess.SubprocessError):
                pass
            self._halt.wait(self.interval)

    def stop(self) -> None:
        self._halt.set()


def port_in_use(port: int) -> bool:
    with socket.socket() as probe:
        probe.settimeout(0.5)
        return probe.connect_ex(("127.0.0.1", port)) == 0


class ComfyServer:
    def __init__(
        self,
        tag: str,
        extra_args: tuple[str, ...] = (),
        *,
        tools: Path = TOOLS,
        port: int = PORT,
        offline: bool = False,
    ) -> None:
        self.tools = tools.resolve()
        self.work = self.tools / "comfy"
        self.port = port
        self.base = f"http://127.0.0.1:{port}"
        self.offline = offline
        self.tag = tag
        self.extra_args = extra_args
        self.proc: subprocess.Popen | None = None
        self.err_path = self.tools / f"{tag}.err.log"
        self.out_path = self.tools / f"{tag}.out.log"
        self.gpu = GpuSampler()

    def __enter__(self) -> ComfyServer:
        try:
            self.start()
        except BaseException:
            self.stop()
            raise
        return self

    def __exit__(self, *exc) -> None:
        self.stop()

    def start(self, ready_timeout: float = 240.0) -> None:
        if not (COMFY_ROOT / "main.py").is_file():
            raise RuntimeError(f"Missing main.py in {COMFY_ROOT}. Set COMFYUI_ROOT.")
        if not PYTHON.is_file():
            raise RuntimeError(f"ComfyUI's Python was not found at {PYTHON}. Set COMFYUI_PYTHON.")
        # A server we stopped a moment ago can hold the port for a few seconds. Wait for it, and only refuse when
        # something else keeps it, because that is somebody else's server and not ours to touch.
        release_deadline = time.monotonic() + 60.0
        while port_in_use(self.port) and time.monotonic() < release_deadline:
            time.sleep(1.0)
        if port_in_use(self.port):
            raise RuntimeError(f"port {self.port} is already in use; refusing to touch another server")
        config = prepare_private_folders(self.tools)
        command = [
            str(PYTHON),
            "main.py",
            "--listen",
            "127.0.0.1",
            "--port",
            str(self.port),
            "--models-directory",
            str(SHARED_MODELS),
            "--extra-model-paths-config",
            str(config),
            "--input-directory",
            str(self.work / "input"),
            "--output-directory",
            str(self.work / "output"),
            "--temp-directory",
            str(self.work / "temp"),
            "--user-directory",
            str(self.work / "user"),
            "--disable-auto-launch",
            "--disable-all-custom-nodes",
            "--disable-api-nodes",
            "--disable-metadata",
            "--whitelist-custom-nodes",
            "assetgen_nodes",
            *self.extra_args,
        ]
        env = dict(
            os.environ,
            PYTHONUNBUFFERED="1",
            PYTHONIOENCODING="utf-8",
            PYTHONUTF8="1",
            PYTHONDONTWRITEBYTECODE="1",
        )
        env.setdefault("MPLCONFIGDIR", str(self.tools / "mpl"))
        env.setdefault("NUMBA_CACHE_DIR", str(self.tools / "numba-cache"))
        if self.offline:
            env.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
        if sys.platform == "darwin":
            env.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")
        if os.name == "nt":
            launch = {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
        else:
            launch = {"start_new_session": True}
        # Popen inherits the file handles, so the parent can close its copies immediately.
        with self.out_path.open("ab") as stdout, self.err_path.open("ab") as stderr:
            self.proc = subprocess.Popen(
                command,
                cwd=COMFY_ROOT,
                stdout=stdout,
                stderr=stderr,
                env=env,
                **launch,
            )
        deadline = time.monotonic() + ready_timeout
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError("ComfyUI exited during start-up:\n" + self.tail_log())
            try:
                self.get("/system_stats", timeout=3)
                self.gpu.start()
                return
            except (OSError, ValueError):
                time.sleep(1.5)
        raise TimeoutError("ComfyUI did not become ready:\n" + self.tail_log())

    def stop(self) -> None:
        self.gpu.stop()
        if self.proc is not None and self.proc.poll() is None:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(self.proc.pid), "/T", "/F"], capture_output=True)
            else:
                # Only this server and its workers belong to the new session.
                with suppress(ProcessLookupError):
                    os.killpg(self.proc.pid, signal.SIGKILL)
            try:
                self.proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=10)

    # ---- http ----------------------------------------------------------------------------------
    def get(self, path: str, timeout: float = 30.0):
        with urllib.request.urlopen(self.base + path, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))

    def get_bytes(self, path: str, timeout: float = 120.0) -> bytes:
        with urllib.request.urlopen(self.base + path, timeout=timeout) as response:
            return response.read()

    def post(self, path: str, body: dict, timeout: float = 60.0):
        request = urllib.request.Request(
            self.base + path,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))

    # ---- helpers -------------------------------------------------------------------------------
    def tail_log(self, lines: int = 25) -> str:
        try:
            text = self.err_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return "(no log)"
        return "\n".join(text.splitlines()[-lines:])

    def run(self, graph: dict, timeout: float = 3600.0, poll: float = 2.0) -> dict:
        """Queue one API-format graph and block until it finishes. Returns the history entry."""
        self.gpu.peak_mib = 0
        try:
            queued = self.post("/prompt", {"prompt": graph, "client_id": uuid.uuid4().hex})
        except urllib.error.HTTPError as error:
            raise RuntimeError("graph rejected: " + error.read().decode("utf-8", "replace")) from None
        prompt_id = queued["prompt_id"]
        started = time.monotonic()
        while True:
            if self.proc is not None and self.proc.poll() is not None:
                raise RuntimeError("ComfyUI died while running:\n" + self.tail_log())
            history = self.get(f"/history/{prompt_id}")
            if prompt_id in history:
                entry = history[prompt_id]
                state = entry.get("status", {})
                if state.get("completed") or state.get("status_str") in ("success", "error"):
                    entry["_seconds"] = round(time.monotonic() - started, 1)
                    return entry
            if time.monotonic() - started > timeout:
                raise TimeoutError(f"graph still running after {timeout:.0f}s\n" + self.tail_log())
            time.sleep(poll)

    @staticmethod
    def error_of(entry: dict) -> str | None:
        for kind, payload in entry.get("status", {}).get("messages", []):
            if kind == "execution_error":
                return (
                    f"{payload.get('node_type')} (node {payload.get('node_id')}): "
                    f"{payload.get('exception_type')}: {payload.get('exception_message')}"
                )
        if entry.get("status", {}).get("status_str") == "error":
            return str(entry["status"])
        return None

    def view(self, item: dict) -> bytes:
        query = urllib.parse.urlencode(
            {
                "filename": item["filename"],
                "subfolder": item.get("subfolder", ""),
                "type": item.get("type", "output"),
            }
        )
        return self.get_bytes("/view?" + query)


def node(class_type: str, **inputs) -> dict:
    return {"class_type": class_type, "inputs": inputs}
