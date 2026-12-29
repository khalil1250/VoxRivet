"""Local ComfyUI generation and GLB processing."""

from pathlib import Path

# Wheels bundle the catalog and configuration inside the package.
_PACKAGE = Path(__file__).resolve().parent
DATA = _PACKAGE if (_PACKAGE / "config/remesh.json").is_file() else _PACKAGE.parent
