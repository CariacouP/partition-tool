"""Unit and integration tests for partition-tool."""

from __future__ import annotations

import json
from pathlib import Path
import shutil

import pytest

from partition_tool.not_angka_exporter import (
    compile_lilypond_to_pdf,
    decompose_duration,
    find_lilypond_binary,
    musicxml_to_not_angka_lilypond,
    pitch_to_not_angka,
)
from partition_tool.pipelines import check_environment_health, render_musicxml
from partition_tool.transpose import transpose_musicxml
from partition_tool.western_renderer import find_musescore_binary

SAMPLE_SATB_XML = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML 3.1 Partwise//EN"
  "http://www.musicxml.org/dtds/partwise.dtd">
<score-partwise version="3.1">
  <work><work-title>Hymne Test</work-title></work>
  <identification><creator type="composer">Test Composer</creator></identification>
  <part-list>
    <score-part id="P1"><part-name>Soprano &amp; Alto</part-name></score-part>
    <score-part id="P2"><part-name>Tenor &amp; Bass</part-name></score-part>
  </part-list>
  <part id="P1">
    <measure number="1">
      <attributes>
        <divisions>2</divisions>
        <key><fifths>0</fifths><mode>major</mode></key>
        <time><beats>4</beats><beat-type>4</beat-type></time>
      </attributes>
      <note>
        <pitch><step>C</step><octave>5</octave></pitch>
        <duration>2</duration><voice>1</voice><staff>1</staff>
        <lyric number="1"><syllabic>begin</syllabic><text>A</text></lyric>
      </note>
      <note>
        <pitch><step>D</step><octave>5</octave></pitch>
        <duration>2</duration><voice>1</voice><staff>1</staff>
        <lyric number="1"><syllabic>end</syllabic><text>men</text></lyric>
      </note>
      <note>
        <pitch><step>E</step><octave>5</octave></pitch>
        <duration>4</duration><voice>1</voice><staff>1</staff>
        <lyric number="1"><syllabic>single</syllabic><text>la</text></lyric>
      </note>
      <backup><duration>8</duration></backup>
      <note>
        <pitch><step>E</step><octave>4</octave></pitch>
        <duration>2</duration><voice>2</voice><staff>1</staff>
      </note>
      <note>
        <pitch><step>F</step><octave>4</octave></pitch>
        <duration>2</duration><voice>2</voice><staff>1</staff>
      </note>
      <note>
        <pitch><step>G</step><octave>4</octave></pitch>
        <duration>4</duration><voice>2</voice><staff>1</staff>
      </note>
    </measure>
  </part>
  <part id="P2">
    <measure number="1">
      <attributes>
        <divisions>2</divisions>
        <key><fifths>0</fifths><mode>major</mode></key>
        <time><beats>4</beats><beat-type>4</beat-type></time>
      </attributes>
      <note>
        <pitch><step>G</step><octave>3</octave></pitch>
        <duration>2</duration><voice>1</voice><staff>1</staff>
      </note>
      <note>
        <pitch><step>B</step><octave>3</octave></pitch>
        <duration>2</duration><voice>1</voice><staff>1</staff>
      </note>
      <note>
        <pitch><step>C</step><octave>4</octave></pitch>
        <duration>4</duration><voice>1</voice><staff>1</staff>
      </note>
      <backup><duration>8</duration></backup>
      <note>
        <pitch><step>C</step><octave>3</octave></pitch>
        <duration>2</duration><voice>2</voice><staff>1</staff>
      </note>
      <note>
        <pitch><step>G</step><octave>2</octave></pitch>
        <duration>2</duration><voice>2</voice><staff>1</staff>
      </note>
      <note>
        <pitch><step>C</step><octave>3</octave></pitch>
        <duration>4</duration><voice>2</voice><staff>1</staff>
      </note>
    </measure>
  </part>
</score-partwise>
"""


def test_pitch_to_not_angka_c_major_and_chromatics() -> None:
    # C4 = 1, oct 0 in C major
    assert pitch_to_not_angka(60, 14, tonic_pc=0, key_fifths=0) == (1, 0, 0)
    # C5 = 1, oct +1
    assert pitch_to_not_angka(72, 14, tonic_pc=0, key_fifths=0) == (1, 0, 1)
    # F#4 (tpc=20) -> 4# (alt=+1)
    assert pitch_to_not_angka(66, 20, tonic_pc=0, key_fifths=0) == (4, 1, 0)
    # Bb4 (tpc=12) -> 7b (alt=-1)
    assert pitch_to_not_angka(70, 12, tonic_pc=0, key_fifths=0) == (7, -1, 0)
    # Bass C3 (48) with +12 choral shift -> 1, oct 0
    assert pitch_to_not_angka(48, 14, tonic_pc=0, key_fifths=0, octave_shift=12) == (1, 0, 0)


def test_decompose_duration_half_note() -> None:
    # Half note (960 ticks) on beat 1 in 4/4 (beat=480) -> two quarter slices
    assert decompose_duration(960, 0, 480) == [(0, 480), (480, 480)]


def test_musicxml_to_not_angka_lilypond_compact_and_full(tmp_path: Path) -> None:
    xml_path = tmp_path / "hymn.musicxml"
    xml_path.write_text(SAMPLE_SATB_XML, encoding="utf-8")

    ly_compact, meta = musicxml_to_not_angka_lilypond(xml_path, lyrics_layout="compact")
    assert meta["tonic"] == "C"
    assert meta["voices"] == ["S", "A", "T", "B"]
    assert meta["measures"] == 1
    assert "\\na #1 #0 #1 4" in ly_compact
    assert "\\naDot 4" in ly_compact
    assert '"A" -- "men" "la"' in ly_compact
    assert 'title = "Hymne Test"' in ly_compact

    ly_full, meta_full = musicxml_to_not_angka_lilypond(xml_path, tonic="G", mode="minor", lyrics_layout="full")
    assert meta_full["tonic"] == "G"
    assert meta_full["mode"] == "minor"
    assert meta_full["lyrics_layout"] == "full"
    assert "6 = E  (1 = G, minor)" in ly_full


def test_transpose_musicxml_semitones_and_target_tonic(tmp_path: Path) -> None:
    xml_path = tmp_path / "hymn.musicxml"
    xml_path.write_text(SAMPLE_SATB_XML, encoding="utf-8")

    out_d = tmp_path / "hymn_d.musicxml"
    _, delta, fifths = transpose_musicxml(xml_path, out_d, semitones=2)
    assert delta == 2
    assert fifths == 2
    content = out_d.read_text(encoding="utf-8")
    assert "<fifths>2</fifths>" in content
    assert "<step>D</step>" in content

    out_f = tmp_path / "hymn_f.musicxml"
    _, delta_f, fifths_f = transpose_musicxml(xml_path, out_f, target_tonic="F")
    assert delta_f == 5
    assert fifths_f == -1


@pytest.mark.skipif(find_lilypond_binary() is None, reason="LilyPond not installed")
def test_compile_not_angka_pdf_end_to_end(tmp_path: Path) -> None:
    xml_path = tmp_path / "hymn.musicxml"
    xml_path.write_text(SAMPLE_SATB_XML, encoding="utf-8")

    res = render_musicxml(
        xml_path,
        target_format="not_angka",
        output_dir=tmp_path / "out",
        include_lilypond=True,
    )
    pdf = Path(res["pdf_path"])
    assert pdf.is_file()
    assert pdf.stat().st_size > 1000
    assert Path(res["lilypond_path"]).is_file()


@pytest.mark.skipif(
    find_musescore_binary() is None and shutil.which("musicxml2ly") is None,
    reason="No Western PDF renderer available",
)
def test_render_western_pdf_end_to_end(tmp_path: Path) -> None:
    xml_path = tmp_path / "hymn.musicxml"
    xml_path.write_text(SAMPLE_SATB_XML, encoding="utf-8")

    res = render_musicxml(
        xml_path,
        target_format="western",
        output_dir=tmp_path / "out",
        transpose_semitones=2,
    )
    pdf = Path(res["pdf_path"])
    assert pdf.is_file()
    assert pdf.stat().st_size > 1000
    assert res["transposed_semitones"] == 2


def test_mcp_server_tools_and_health() -> None:
    from partition_tool.mcp_server import mcp, partition_tool_health

    health = json.loads(partition_tool_health())
    assert "lilypond" in health
    assert "omr_scanner_dir" in health
    assert mcp.name == "partition-tool"
