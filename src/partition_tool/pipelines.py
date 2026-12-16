"""High-level bidirectional sheet music conversion pipelines."""

from __future__ import annotations

from datetime import datetime, timezone
import os
from pathlib import Path
import re
from typing import Any

from partition_tool.not_angka_exporter import (
    compile_lilypond_to_pdf,
    find_lilypond_binary,
    musicxml_to_not_angka_lilypond,
)
from partition_tool.omr_bridge import find_omr_python, find_omr_scanner_dir, run_omr_scan
from partition_tool.transpose import transpose_musicxml
from partition_tool.western_renderer import find_musescore_binary, render_musicxml_to_western_pdf

MUSICXML_EXTS = {".musicxml", ".xml", ".mxl"}
IMAGE_OR_PDF_EXTS = {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff"}


def _default_output_root() -> Path:
    raw = os.environ.get("PARTITION_TOOL_OUTPUT_DIR", "").strip()
    if raw:
        return Path(raw).expanduser().resolve()
    return (Path.home() / ".cache" / "partition-tool" / "outputs").resolve()


def _safe_stem(path: Path) -> str:
    cleaned = re.sub(r"[^\w\-]+", "_", path.stem, flags=re.UNICODE).strip("_")
    return cleaned or "score"


def _make_job_dir(output_dir: str | Path | None, stem: str) -> Path:
    base = Path(output_dir).expanduser().resolve() if output_dir else _default_output_root()
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    job_dir = base / f"{stem}_{ts}"
    job_dir.mkdir(parents=True, exist_ok=True)
    return job_dir


def convert_not_angka_to_western(
    input_path: str | Path,
    output_dir: str | Path | None = None,
    transpose_semitones: int | None = None,
    target_tonic: str | None = None,
    include_musicxml: bool = False,
) -> dict[str, Any]:
    """Convert a Not Angka PDF/image into a Western notation PDF (and optionally MusicXML)."""
    src = Path(input_path).expanduser().resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Input file not found: {src}")

    stem = _safe_stem(src)
    job_dir = _make_job_dir(output_dir, f"{stem}_western")

    omr_res = run_omr_scan(src, job_dir, engine="not_angka")
    xml_path = Path(str(omr_res["output_musicxml"]))

    applied_semitones = 0
    if transpose_semitones is not None or target_tonic:
        transposed_xml = job_dir / f"{stem}_transposed.musicxml"
        xml_path, applied_semitones, _ = transpose_musicxml(
            xml_path,
            transposed_xml,
            semitones=transpose_semitones,
            target_tonic=target_tonic,
        )

    pdf_path = job_dir / f"{stem}_western.pdf"
    rendered_pdf, renderer = render_musicxml_to_western_pdf(xml_path, pdf_path)

    result: dict[str, Any] = {
        "status": "ok",
        "direction": "not_angka_to_western",
        "pdf_path": str(rendered_pdf),
        "renderer": renderer,
        "pages_scanned": omr_res.get("pages", 1),
        "transposed_semitones": applied_semitones,
    }
    if include_musicxml:
        result["musicxml_path"] = str(xml_path)
    return result


def convert_western_to_not_angka(
    input_path: str | Path,
    output_dir: str | Path | None = None,
    tonic: str | None = None,
    mode: str | None = None,
    lyrics_layout: str = "compact",
    transpose_semitones: int | None = None,
    target_tonic: str | None = None,
    omr_engine: str = "homr",
    include_musicxml: bool = False,
    include_lilypond: bool = False,
) -> dict[str, Any]:
    """Convert a Western score (PDF/image/MusicXML/MXL) into a Not Angka PDF."""
    src = Path(input_path).expanduser().resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Input file not found: {src}")

    stem = _safe_stem(src)
    job_dir = _make_job_dir(output_dir, f"{stem}_not_angka")

    ext = src.suffix.lower()
    if ext in MUSICXML_EXTS:
        xml_path = src
        omr_used = None
    elif ext in IMAGE_OR_PDF_EXTS:
        omr_res = run_omr_scan(src, job_dir, engine=omr_engine)
        xml_path = Path(str(omr_res["output_musicxml"]))
        omr_used = omr_engine
    else:
        raise ValueError(f"Unsupported input format: {src.suffix}")

    applied_semitones = 0
    if transpose_semitones is not None or target_tonic:
        transposed_xml = job_dir / f"{stem}_transposed.musicxml"
        xml_path, applied_semitones, _ = transpose_musicxml(
            xml_path,
            transposed_xml,
            semitones=transpose_semitones,
            target_tonic=target_tonic,
        )

    ly_content, meta = musicxml_to_not_angka_lilypond(
        xml_path,
        tonic=tonic or target_tonic,
        mode=mode,
        lyrics_layout=lyrics_layout,
    )
    ly_path = job_dir / f"{stem}_not_angka.ly"
    ly_path.write_text(ly_content, encoding="utf-8")

    pdf_path = compile_lilypond_to_pdf(ly_path, job_dir / f"{stem}_not_angka.pdf")

    result: dict[str, Any] = {
        "status": "ok",
        "direction": "western_to_not_angka",
        "pdf_path": str(pdf_path),
        "omr_engine": omr_used,
        "transposed_semitones": applied_semitones,
        "metadata": meta,
    }
    if include_musicxml:
        result["musicxml_path"] = str(xml_path)
    if include_lilypond:
        result["lilypond_path"] = str(ly_path)
    return result


def scan_score_to_musicxml(
    input_path: str | Path,
    notation_type: str = "western",
    output_dir: str | Path | None = None,
    omr_engine: str | None = None,
) -> dict[str, Any]:
    """Run OMR only on a PDF or image and return the generated MusicXML file."""
    src = Path(input_path).expanduser().resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Input file not found: {src}")

    nt = notation_type.strip().lower()
    engine = omr_engine or ("not_angka" if nt in ("not_angka", "not-angka", "numerical", "angka") else "homr")
    stem = _safe_stem(src)
    job_dir = _make_job_dir(output_dir, f"{stem}_omr")

    omr_res = run_omr_scan(src, job_dir, engine=engine)
    return {
        "status": "ok",
        "engine": engine,
        "musicxml_path": str(omr_res["output_musicxml"]),
        "pages_scanned": omr_res.get("pages", 1),
    }


def render_musicxml(
    musicxml_path: str | Path,
    target_format: str = "western",
    output_dir: str | Path | None = None,
    tonic: str | None = None,
    mode: str | None = None,
    lyrics_layout: str = "compact",
    transpose_semitones: int | None = None,
    target_tonic: str | None = None,
    include_lilypond: bool = False,
) -> dict[str, Any]:
    """Render an existing MusicXML/.mxl file to Western PDF or Not Angka PDF (with optional transposition)."""
    src = Path(musicxml_path).expanduser().resolve()
    if not src.is_file():
        raise FileNotFoundError(f"MusicXML file not found: {src}")

    fmt = target_format.strip().lower()
    if fmt in ("not_angka", "not-angka", "numerical", "angka"):
        return convert_western_to_not_angka(
            src,
            output_dir=output_dir,
            tonic=tonic,
            mode=mode,
            lyrics_layout=lyrics_layout,
            transpose_semitones=transpose_semitones,
            target_tonic=target_tonic,
            include_lilypond=include_lilypond,
        )

    stem = _safe_stem(src)
    job_dir = _make_job_dir(output_dir, f"{stem}_western")
    work_xml = src
    applied_semitones = 0
    if transpose_semitones is not None or target_tonic:
        work_xml = job_dir / f"{stem}_transposed.musicxml"
        work_xml, applied_semitones, _ = transpose_musicxml(
            src,
            work_xml,
            semitones=transpose_semitones,
            target_tonic=target_tonic,
        )

    pdf_path, renderer = render_musicxml_to_western_pdf(work_xml, job_dir / f"{stem}_western.pdf")
    return {
        "status": "ok",
        "target_format": "western",
        "pdf_path": str(pdf_path),
        "renderer": renderer,
        "transposed_semitones": applied_semitones,
        "musicxml_path": str(work_xml),
    }


def check_environment_health() -> dict[str, Any]:
    """Check availability of LilyPond, MuseScore, and musescore-pdf-scanner."""
    lilypond = find_lilypond_binary()
    musescore = find_musescore_binary()
    scanner_dir = find_omr_scanner_dir()
    scanner_py = find_omr_python(scanner_dir) if scanner_dir else None

    return {
        "lilypond": str(lilypond) if lilypond else None,
        "musescore": str(musescore) if musescore else None,
        "omr_scanner_dir": str(scanner_dir) if scanner_dir else None,
        "omr_python": str(scanner_py) if scanner_py else None,
        "output_root": str(_default_output_root()),
        "ready_not_angka_pdf": lilypond is not None,
        "ready_western_pdf": (musescore is not None) or (lilypond is not None),
        "ready_omr": scanner_dir is not None,
    }
