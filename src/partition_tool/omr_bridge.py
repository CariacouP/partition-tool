"""Bridge to musescore-pdf-scanner (omr_worker.py) for Western & Not Angka OMR."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


class OmrBridgeError(RuntimeError):
    """Raised when OMR scanning via musescore-pdf-scanner fails."""


def find_omr_scanner_dir() -> Path | None:
    """Locate musescore-pdf-scanner directory via env var or standard paths."""
    env_dir = os.environ.get("OMR_SCANNER_DIR", "").strip()
    if env_dir:
        cand = Path(env_dir).expanduser().resolve()
        if (cand / "omr_worker.py").is_file():
            return cand

    repo_root = Path(__file__).resolve().parents[2]
    candidates = [
        repo_root / "vendor" / "musescore-pdf-scanner",
        repo_root.parent / "musescore-pdf-scanner",
        Path.home() / "musescore-pdf-scanner",
        Path.home() / ".local" / "share" / "partition-tool" / "musescore-pdf-scanner",
    ]
    for cand in candidates:
        if (cand / "omr_worker.py").is_file():
            return cand.resolve()
    return None


def find_omr_python(scanner_dir: Path) -> Path:
    """Return the Python interpreter for musescore-pdf-scanner (.venv preferred)."""
    env_py = os.environ.get("OMR_PYTHON_BIN", "").strip()
    if env_py:
        cand = Path(env_py).expanduser()
        if cand.is_file():
            return cand
    for rel in (".venv/bin/python", ".venv/Scripts/python.exe"):
        cand = scanner_dir / rel
        if cand.is_file():
            return cand
    return Path(sys.executable)


def run_omr_scan(
    input_path: Path,
    output_dir: Path,
    engine: str = "homr",
    dpi: int = 300,
    timeout: int = 300,
) -> dict[str, object]:
    """Run musescore-pdf-scanner on a PDF or image and return parsed status metadata."""
    if not input_path.is_file():
        raise OmrBridgeError(f"Input score file not found: {input_path}")

    scanner_dir = find_omr_scanner_dir()
    if scanner_dir is None:
        raise OmrBridgeError(
            "musescore-pdf-scanner not found. Set OMR_SCANNER_DIR or clone it into vendor/musescore-pdf-scanner."
        )

    py_bin = find_omr_python(scanner_dir)
    worker_script = scanner_dir / "omr_worker.py"
    output_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.NamedTemporaryFile(suffix=".json", prefix="omr_status_", delete=False) as tf:
        status_file = Path(tf.name)

    cmd = [
        str(py_bin),
        str(worker_script),
        str(input_path),
        str(output_dir),
        "--engine",
        engine,
        "--dpi",
        str(dpi),
        "--status-file",
        str(status_file),
    ]

    try:
        proc = subprocess.run(
            cmd,
            cwd=str(scanner_dir),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        payload: dict[str, object] = {}
        if status_file.is_file() and status_file.stat().st_size > 0:
            try:
                payload = json.loads(status_file.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                payload = {}

        if proc.returncode != 0 or payload.get("status") != "done":
            err_msg = str(payload.get("message") or proc.stderr or proc.stdout or "Unknown OMR failure").strip()
            raise OmrBridgeError(f"OMR engine '{engine}' failed (exit={proc.returncode}): {err_msg[-600:]}")

        out_xml = Path(str(payload.get("output_musicxml", "")))
        if not out_xml.is_file():
            raise OmrBridgeError(f"OMR completed but output MusicXML is missing: {out_xml}")
        return payload
    finally:
        if status_file.exists():
            status_file.unlink(missing_ok=True)
