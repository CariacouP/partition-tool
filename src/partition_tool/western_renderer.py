"""Headless MusicXML -> Western PDF renderer (MuseScore CLI + LilyPond fallback)."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from partition_tool.not_angka_exporter import compile_lilypond_to_pdf, find_lilypond_binary

_MUSESCORE_CANDIDATES: tuple[str, ...] = (
    "/Applications/MuseScore 4.app/Contents/MacOS/mscore",
    "/Applications/MuseScore 3.app/Contents/MacOS/mscore",
    "/usr/bin/mscore4",
    "/usr/bin/mscore3",
    "/usr/bin/mscore",
    "/usr/bin/musescore3",
    "/usr/bin/musescore",
)


class WesternRenderError(RuntimeError):
    """Raised when rendering MusicXML to a Western notation PDF fails."""


def find_musescore_binary() -> Path | None:
    env_bin = os.environ.get("MUSESCORE_BIN", "").strip()
    if env_bin:
        cand = Path(env_bin).expanduser()
        if cand.is_file():
            return cand
    for name in ("mscore4", "mscore3", "mscore", "musescore4", "musescore3", "musescore"):
        found = shutil.which(name)
        if found:
            return Path(found)
    for raw in _MUSESCORE_CANDIDATES:
        cand = Path(raw)
        if cand.is_file():
            return cand
    return None


def _validate_pdf(pdf_path: Path) -> bool:
    if not pdf_path.is_file() or pdf_path.stat().st_size == 0:
        return False
    try:
        import pypdfium2 as pdfium  # type: ignore[import-untyped]
    except ImportError:
        return True
    doc = pdfium.PdfDocument(str(pdf_path))
    try:
        return len(doc) > 0
    finally:
        doc.close()


def _render_via_musescore(musicxml_path: Path, pdf_output_path: Path, binary: Path, timeout: int) -> Path:
    pdf_output_path.parent.mkdir(parents=True, exist_ok=True)
    if pdf_output_path.exists():
        pdf_output_path.unlink()

    env = os.environ.copy()
    cmd = [str(binary), str(musicxml_path), "-o", str(pdf_output_path)]

    # On headless Linux without DISPLAY, wrap with xvfb-run if available, else QT_QPA_PLATFORM=offscreen
    if sys.platform.startswith("linux") and not env.get("DISPLAY"):
        xvfb = shutil.which("xvfb-run")
        if xvfb:
            cmd = [xvfb, "-a", *cmd]
        else:
            env["QT_QPA_PLATFORM"] = "offscreen"

    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout,
        env=env,
        check=False,
    )
    # Note: MuseScore 4 on macOS sometimes exits 134 on shutdown after writing a valid PDF
    if _validate_pdf(pdf_output_path):
        return pdf_output_path

    err = (proc.stderr or proc.stdout or "").strip()
    raise WesternRenderError(f"MuseScore PDF export failed (exit={proc.returncode}): {err[-400:]}")


def _render_via_lilypond_fallback(musicxml_path: Path, pdf_output_path: Path, timeout: int) -> Path:
    musicxml2ly = shutil.which("musicxml2ly")
    lilypond = find_lilypond_binary()
    if not musicxml2ly or not lilypond:
        raise WesternRenderError("LilyPond fallback unavailable (musicxml2ly or lilypond missing).")

    with tempfile.TemporaryDirectory(prefix="mxml2ly_") as tmp:
        ly_path = Path(tmp) / f"{musicxml_path.stem}.ly"
        proc = subprocess.run(
            [musicxml2ly, "-o", str(ly_path), str(musicxml_path)],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        if proc.returncode != 0 or not ly_path.is_file():
            err = (proc.stderr or proc.stdout or "").strip()
            raise WesternRenderError(f"musicxml2ly failed (exit={proc.returncode}): {err[-400:]}")
        return compile_lilypond_to_pdf(ly_path, pdf_output_path, lilypond_bin=lilypond, timeout=timeout)


def render_musicxml_to_western_pdf(
    musicxml_path: Path,
    pdf_output_path: Path,
    timeout: int = 120,
) -> tuple[Path, str]:
    """Render MusicXML into a Western notation PDF. Returns (pdf_path, renderer_used)."""
    if not musicxml_path.is_file():
        raise WesternRenderError(f"MusicXML file not found: {musicxml_path}")

    errors: list[str] = []
    mscore_bin = find_musescore_binary()
    if mscore_bin is not None:
        try:
            return _render_via_musescore(musicxml_path, pdf_output_path, mscore_bin, timeout), f"musescore ({mscore_bin.name})"
        except Exception as exc:
            errors.append(str(exc))
    else:
        errors.append("MuseScore binary not found")

    try:
        return _render_via_lilypond_fallback(musicxml_path, pdf_output_path, timeout), "lilypond-fallback"
    except Exception as exc:
        errors.append(str(exc))

    raise WesternRenderError("All Western PDF renderers failed: " + " | ".join(errors))
