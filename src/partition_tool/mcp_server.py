"""MCP stdio server exposing bidirectional Not Angka <-> Western sheet music tools.

Also exports `register_partition_tools(mcp)` so other MCP servers (such as
`mcp-musescore`) can inherit all partition conversion tools without duplication.
"""

from __future__ import annotations

import json
from typing import Any

try:
    from mcp.server.mcpserver import MCPServer as _ServerClass
except ImportError:
    from mcp.server.fastmcp import FastMCP as _ServerClass

from partition_tool.pipelines import (
    check_environment_health,
    convert_not_angka_to_western,
    convert_western_to_not_angka,
    render_musicxml,
    scan_score_to_musicxml,
)


def _json(data: dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2)


def convert_not_angka_pdf_to_western(
    input_path: str,
    transpose_semitones: int | None = None,
    target_tonic: str | None = None,
    include_musicxml: bool = False,
) -> str:
    """Convert an Indonesian Not Angka PDF or image into a Western staff notation PDF.

    Args:
        input_path: Absolute path to the Not Angka PDF, PNG, or JPG file.
        transpose_semitones: Optional semitone shift (e.g. +2, -3).
        target_tonic: Optional target major key (e.g. 'C', 'D', 'Eb', 'G', 'F#').
        include_musicxml: Set True only if the user explicitly asks for the intermediate .musicxml file.
    """
    res = convert_not_angka_to_western(
        input_path=input_path,
        transpose_semitones=transpose_semitones,
        target_tonic=target_tonic,
        include_musicxml=include_musicxml,
    )
    return _json(res)


def convert_western_score_to_not_angka(
    input_path: str,
    tonic: str | None = None,
    mode: str | None = None,
    lyrics_layout: str = "compact",
    transpose_semitones: int | None = None,
    target_tonic: str | None = None,
    omr_engine: str = "homr",
    include_musicxml: bool = False,
    include_lilypond: bool = False,
) -> str:
    """Convert a Western sheet music PDF, image, or MusicXML/MXL file into a Not Angka PDF.

    Args:
        input_path: Absolute path to a PDF, PNG, JPG, .musicxml, .xml, or .mxl file.
        tonic: Optional tonic override for '1 = X' (e.g. 'C', 'D', 'Eb', 'F', 'G', 'Bb'). Auto-detected if omitted.
        mode: Optional mode: 'major' or 'minor'. Auto-detected if omitted.
        lyrics_layout: 'compact' (shared lyric line under Bass, default) or 'full' (lyrics under every voice).
        transpose_semitones: Optional semitone transposition before export.
        target_tonic: Optional target key for transposition (e.g. 'G', 'Eb').
        omr_engine: OMR backend for PDF/image inputs ('homr' default, 'oemer', or 'audiveris').
        include_musicxml: Set True only if the user explicitly asks for the .musicxml file.
        include_lilypond: Set True only if the user explicitly asks for the .ly LilyPond source.
    """
    res = convert_western_to_not_angka(
        input_path=input_path,
        tonic=tonic,
        mode=mode,
        lyrics_layout=lyrics_layout,
        transpose_semitones=transpose_semitones,
        target_tonic=target_tonic,
        omr_engine=omr_engine,
        include_musicxml=include_musicxml,
        include_lilypond=include_lilypond,
    )
    return _json(res)


def scan_score_omr(
    input_path: str,
    notation_type: str = "western",
    omr_engine: str | None = None,
) -> str:
    """Scan a PDF or image score with OMR and return only the extracted .musicxml file.

    Args:
        input_path: Absolute path to the PDF, PNG, or JPG file.
        notation_type: 'western' or 'not_angka'.
        omr_engine: Optional explicit OMR engine ('homr', 'not_angka', 'oemer', 'audiveris').
    """
    res = scan_score_to_musicxml(
        input_path=input_path,
        notation_type=notation_type,
        omr_engine=omr_engine,
    )
    return _json(res)


def render_or_transpose_musicxml(
    musicxml_path: str,
    target_format: str = "western",
    tonic: str | None = None,
    mode: str | None = None,
    lyrics_layout: str = "compact",
    transpose_semitones: int | None = None,
    target_tonic: str | None = None,
    include_lilypond: bool = False,
) -> str:
    """Render and/or transpose an existing MusicXML (.musicxml/.mxl) file to Western or Not Angka PDF.

    Args:
        musicxml_path: Absolute path to the .musicxml, .xml, or .mxl file.
        target_format: 'western' or 'not_angka'.
        tonic: Optional tonic override for Not Angka ('C', 'D', 'Eb', ...).
        mode: Optional mode for Not Angka ('major' or 'minor').
        lyrics_layout: 'compact' or 'full' (Not Angka only).
        transpose_semitones: Optional semitone shift (e.g. +2, -1).
        target_tonic: Optional target major key (e.g. 'G', 'F').
        include_lilypond: Set True to also return the .ly file path (Not Angka only).
    """
    res = render_musicxml(
        musicxml_path=musicxml_path,
        target_format=target_format,
        tonic=tonic,
        mode=mode,
        lyrics_layout=lyrics_layout,
        transpose_semitones=transpose_semitones,
        target_tonic=target_tonic,
        include_lilypond=include_lilypond,
    )
    return _json(res)


def partition_tool_health() -> str:
    """Check whether LilyPond, MuseScore, and musescore-pdf-scanner OMR are available."""
    return _json(check_environment_health())


def register_partition_tools(server: Any) -> None:
    """Register all 5 partition-tool MCP tools onto any FastMCP / MCPServer instance."""
    for fn in (
        convert_not_angka_pdf_to_western,
        convert_western_score_to_not_angka,
        scan_score_omr,
        render_or_transpose_musicxml,
        partition_tool_health,
    ):
        server.tool()(fn)


mcp = _ServerClass(
    "partition-tool",
    instructions=(
        "Bidirectional sheet music conversion server: Indonesian Not Angka <-> Western staff notation. "
        "Converts PDF, PNG, JPG, and MusicXML/MXL scores into rendered PDFs (plus optional MusicXML/LilyPond)."
    ),
)
register_partition_tools(mcp)


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
