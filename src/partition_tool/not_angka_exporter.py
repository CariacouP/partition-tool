"""Pure-Python MusicXML -> Indonesian Not Angka LilyPond (.ly) & PDF exporter.

Headless port of MuseScore 4 plugin `export_not_angka.qml` using `notangka_lib.ily`.
Supports uncompressed (.musicxml, .xml) and compressed (.mxl) MusicXML files.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
from typing import Any
import xml.etree.ElementTree as ET
import zipfile

ASSETS_DIR = Path(__file__).resolve().parent / "assets"
NOTANGKA_LIB_PATH = ASSETS_DIR / "notangka_lib.ily"

TICKS_PER_QUARTER = 480

# Key fifths -> (tonic_pc, major_label, relative_minor_label)
FIFTHS_TO_KEY: dict[int, tuple[int, str, str]] = {
    -7: (11, "Cb", "Ab"),
    -6: (6, "Gb", "Eb"),
    -5: (1, "Db", "Bb"),
    -4: (8, "Ab", "F"),
    -3: (3, "Eb", "C"),
    -2: (10, "Bb", "G"),
    -1: (5, "F", "D"),
    0: (0, "C", "A"),
    1: (7, "G", "E"),
    2: (2, "D", "B"),
    3: (9, "A", "F#"),
    4: (4, "E", "C#"),
    5: (11, "B", "G#"),
    6: (6, "F#", "D#"),
    7: (1, "C#", "A#"),
}

# Tonic name (normalized) -> (tonic_pc, fifths, label, rel_minor)
TONIC_TABLE: dict[str, tuple[int, int, str, str]] = {
    "c": (0, 0, "C", "A"),
    "c#": (1, 7, "C#", "A#"),
    "db": (1, -5, "Db", "Bb"),
    "d": (2, 2, "D", "B"),
    "d#": (3, -3, "Eb", "C"),
    "eb": (3, -3, "Eb", "C"),
    "e": (4, 4, "E", "C#"),
    "f": (5, -1, "F", "D"),
    "f#": (6, 6, "F#", "D#"),
    "gb": (6, -6, "Gb", "Eb"),
    "g": (7, 1, "G", "E"),
    "g#": (8, -4, "Ab", "F"),
    "ab": (8, -4, "Ab", "F"),
    "a": (9, 3, "A", "F#"),
    "a#": (10, -2, "Bb", "G"),
    "bb": (10, -2, "Bb", "G"),
    "b": (11, 5, "B", "G#"),
    "cb": (11, -7, "Cb", "Ab"),
    # French / solfège aliases
    "do": (0, 0, "C", "A"),
    "re": (2, 2, "D", "B"),
    "ré": (2, 2, "D", "B"),
    "mi": (4, 4, "E", "C#"),
    "fa": (5, -1, "F", "D"),
    "sol": (7, 1, "G", "E"),
    "la": (9, 3, "A", "F#"),
    "si": (11, 5, "B", "G#"),
}

STEP_TO_SEMITONE = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
# MuseScore TPC (Tonal Pitch Class): C=14, G=15, D=16, A=17, E=18, B=19, F=13; each sharp +7, flat -7
STEP_TO_TPC = {"F": 13, "C": 14, "G": 15, "D": 16, "A": 17, "E": 18, "B": 19}


class NotAngkaExportError(RuntimeError):
    """Raised when MusicXML -> Not Angka export or LilyPond compilation fails."""


@dataclass
class NoteEvent:
    abs_tick: int
    offset: int
    duration_ticks: int
    is_rest: bool
    midi: int = 0
    tpc: int | None = None
    tied_back: bool = False
    tied_forward: bool = False
    lyrics: list[tuple[int, str, str]] = field(default_factory=list)  # (verse, text, syllabic)


@dataclass
class MeasureEvents:
    measure_idx: int
    time_num: int
    time_den: int
    repeat_start: bool = False
    repeat_end: bool = False
    bar_style: str = ""
    start_tick: int = 0
    events: list[NoteEvent] = field(default_factory=list)


@dataclass
class VoiceTrack:
    track_id: int
    voice_id: str  # e.g. "soprano", "alto", "tenor", "bass"
    label: str     # e.g. "S", "A", "T", "B"
    measures: list[MeasureEvents] = field(default_factory=list)
    slur_ranges: list[tuple[int, int]] = field(default_factory=list)


@dataclass
class ParsedScore:
    title: str
    composer: str
    fifths: int
    mode: str  # "major" or "minor"
    time_sig: str
    tempo_text: str
    voices: list[VoiceTrack]


def load_musicxml_root(path: Path) -> ET.Element:
    """Load an XML root element from .musicxml, .xml, or compressed .mxl."""
    if not path.is_file():
        raise NotAngkaExportError(f"MusicXML file not found: {path}")

    suffix = path.suffix.lower()
    if suffix == ".mxl":
        with zipfile.ZipFile(path, "r") as zf:
            xml_target: str | None = None
            if "META-INF/container.xml" in zf.namelist():
                c_root = ET.fromstring(zf.read("META-INF/container.xml"))
                for elem in c_root.iter():
                    if elem.tag.endswith("rootfile") and elem.attrib.get("full-path"):
                        xml_target = elem.attrib["full-path"]
                        break
            if not xml_target:
                candidates = [
                    n for n in zf.namelist()
                    if n.lower().endswith((".musicxml", ".xml")) and not n.startswith("META-INF/")
                ]
                if not candidates:
                    raise NotAngkaExportError(f"No MusicXML entry found inside {path}")
                xml_target = candidates[0]
            raw_xml = zf.read(xml_target)
        return ET.fromstring(raw_xml)

    try:
        return ET.parse(path).getroot()
    except ET.ParseError as exc:
        raise NotAngkaExportError(f"Invalid MusicXML file {path}: {exc}") from exc


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _find_text(elem: ET.Element | None, path: str, default: str = "") -> str:
    if elem is None:
        return default
    node = elem.find(path)
    if node is not None and node.text:
        return node.text.strip()
    return default


def _parse_verse_number(raw: str | None) -> int:
    if not raw:
        return 0
    m = re.search(r"\d+", raw)
    return max(0, int(m.group(0)) - 1) if m else 0


def _assign_choral_labels(raw_voices: list[tuple[str, int, str, int]]) -> list[tuple[str, str]]:
    """Assign (voice_id, short_label) for detected (part_name, staff, voice_key, avg_midi)."""
    count = len(raw_voices)
    if count == 1:
        return [("melody", "M")]
    if count == 2:
        # Check if part names suggest SA or TB
        names = " ".join(p.lower() for p, _, _, _ in raw_voices)
        if "tenor" in names or "bass" in names:
            return [("tenor", "T"), ("bass", "B")]
        return [("soprano", "S"), ("alto", "A")]
    if count == 3:
        return [("soprano", "S"), ("alto", "A"), ("bass", "B")]
    if count == 4:
        return [("soprano", "S"), ("alto", "A"), ("tenor", "T"), ("bass", "B")]

    standard = [("soprano", "S"), ("alto", "A"), ("tenor", "T"), ("bass", "B")]
    out: list[tuple[str, str]] = []
    for idx in range(count):
        if idx < len(standard):
            out.append(standard[idx])
        else:
            out.append((f"voice{idx + 1}", f"V{idx + 1}"))
    return out


def parse_musicxml(path: Path) -> ParsedScore:
    """Parse a MusicXML score into normalized choral voice tracks."""
    root = load_musicxml_root(path)

    # Title and composer
    title = _find_text(root, "work/work-title") or _find_text(root, "movement-title")
    composer = ""
    for creator in root.findall("identification/creator"):
        if creator.attrib.get("type", "").lower() == "composer" and creator.text:
            composer = creator.text.strip()
            break
    if not title:
        for credit in root.findall("credit"):
            ctype = _find_text(credit, "credit-type").lower()
            words = " ".join((w.text or "").strip() for w in credit.findall("credit-words")).strip()
            if ctype == "title" and words:
                title = words
            elif ctype == "composer" and words and not composer:
                composer = words
    if not title:
        title = path.stem

    # Part names
    part_names: dict[str, str] = {}
    for sp in root.findall("part-list/score-part"):
        pid = sp.attrib.get("id", "")
        part_names[pid] = _find_text(sp, "part-name", pid)

    parts = root.findall("part")
    if not parts:
        raise NotAngkaExportError("No <part> elements found in MusicXML.")

    detected_fifths = 0
    detected_mode = "major"
    detected_time_sig = "4/4"
    detected_tempo = ""
    found_key = False
    found_time = False

    # Collect events per (part_idx, staff_num, voice_str)
    # Key -> { measure_idx -> MeasureEvents }
    voice_measures: dict[tuple[int, int, str], dict[int, MeasureEvents]] = {}
    voice_slurs: dict[tuple[int, int, str], list[tuple[int, int]]] = {}
    voice_pitches: dict[tuple[int, int, str], list[int]] = {}
    measure_meta: dict[int, tuple[int, int, bool, bool, str, int]] = {}
    total_measures = 0

    for p_idx, part in enumerate(parts):
        divisions = 1
        cur_num, cur_den = 4, 4
        measure_start_tick = 0
        open_slurs: dict[tuple[int, str, str], int] = {}  # (staff, voice, slur_num) -> start_tick

        for m_idx, measure in enumerate(part.findall("measure")):
            total_measures = max(total_measures, m_idx + 1)
            rep_start = False
            rep_end = False
            bar_style = ""

            for bl in measure.findall("barline"):
                loc = bl.attrib.get("location", "right")
                rep = bl.find("repeat")
                if rep is not None:
                    direction = rep.attrib.get("direction", "")
                    if direction == "forward":
                        rep_start = True
                    elif direction == "backward":
                        rep_end = True
                bs = _find_text(bl, "bar-style")
                if bs and loc == "right":
                    bar_style = bs

            attrs = measure.find("attributes")
            if attrs is not None:
                div_txt = _find_text(attrs, "divisions")
                if div_txt:
                    divisions = max(1, int(float(div_txt)))
                key_el = attrs.find("key")
                if key_el is not None and not found_key:
                    f_txt = _find_text(key_el, "fifths")
                    if f_txt:
                        detected_fifths = int(f_txt)
                        found_key = True
                    m_txt = _find_text(key_el, "mode").lower()
                    if m_txt in ("minor", "major"):
                        detected_mode = m_txt
                time_el = attrs.find("time")
                if time_el is not None:
                    b_txt = _find_text(time_el, "beats")
                    bt_txt = _find_text(time_el, "beat-type")
                    if b_txt and bt_txt:
                        cur_num = int(b_txt)
                        cur_den = int(bt_txt)
                        if not found_time:
                            detected_time_sig = f"{cur_num}/{cur_den}"
                            found_time = True

            if not detected_tempo:
                for sound in measure.findall(".//sound"):
                    t_attr = sound.attrib.get("tempo")
                    if t_attr:
                        try:
                            detected_tempo = f"♩ = {round(float(t_attr))}"
                        except ValueError:
                            pass
                        break

            measure_ticks = round((TICKS_PER_QUARTER * 4 * cur_num) / cur_den)
            if m_idx not in measure_meta:
                measure_meta[m_idx] = (cur_num, cur_den, rep_start, rep_end, bar_style, measure_start_tick)

            # Walk children in document order to track cursor position accurately
            cursor_div = 0
            last_note_div = 0
            # Group simultaneous chord notes at the same (staff, voice, offset)
            chord_buckets: dict[tuple[int, str, int], list[NoteEvent]] = {}

            for child in list(measure):
                tag = _local_tag(child.tag)
                if tag == "attributes":
                    div_txt = _find_text(child, "divisions")
                    if div_txt:
                        divisions = max(1, int(float(div_txt)))
                elif tag == "backup":
                    dur_d = int(float(_find_text(child, "duration", "0") or 0))
                    cursor_div = max(0, cursor_div - dur_d)
                elif tag == "forward":
                    dur_d = int(float(_find_text(child, "duration", "0") or 0))
                    cursor_div += dur_d
                elif tag == "note":
                    if child.find("grace") is not None:
                        continue
                    is_chord = child.find("chord") is not None
                    note_start_div = last_note_div if is_chord else cursor_div
                    dur_d = int(float(_find_text(child, "duration", "0") or 0))
                    if not is_chord:
                        last_note_div = cursor_div
                        cursor_div += dur_d

                    staff_num = int(_find_text(child, "staff", "1") or 1)
                    voice_str = _find_text(child, "voice", "1") or "1"

                    offset_ticks = round(Fraction(note_start_div * TICKS_PER_QUARTER, divisions))
                    dur_ticks = max(30, round(Fraction(dur_d * TICKS_PER_QUARTER, divisions))) if dur_d > 0 else TICKS_PER_QUARTER
                    abs_tick = measure_start_tick + offset_ticks

                    is_rest = child.find("rest") is not None
                    midi = 0
                    tpc: int | None = None
                    if not is_rest:
                        pitch_el = child.find("pitch")
                        if pitch_el is not None:
                            step = _find_text(pitch_el, "step", "C").upper()
                            alter = int(round(float(_find_text(pitch_el, "alter", "0") or 0)))
                            octave = int(_find_text(pitch_el, "octave", "4") or 4)
                            midi = (octave + 1) * 12 + STEP_TO_SEMITONE.get(step, 0) + alter
                            tpc = STEP_TO_TPC.get(step, 14) + alter * 7
                        else:
                            is_rest = True

                    tied_back = False
                    tied_fwd = False
                    for tie_el in child.findall("tie"):
                        tt = tie_el.attrib.get("type", "")
                        if tt == "stop":
                            tied_back = True
                        elif tt == "start":
                            tied_fwd = True
                    for tied_el in child.findall("notations/tied"):
                        tt = tied_el.attrib.get("type", "")
                        if tt == "stop":
                            tied_back = True
                        elif tt == "start":
                            tied_fwd = True

                    # Slurs
                    vkey = (p_idx, staff_num, voice_str)
                    for slur_el in child.findall("notations/slur"):
                        stype = slur_el.attrib.get("type", "")
                        snum = slur_el.attrib.get("number", "1")
                        skey = (staff_num, voice_str, snum)
                        if stype == "start":
                            open_slurs[skey] = abs_tick
                        elif stype == "stop" and skey in open_slurs:
                            s_start = open_slurs.pop(skey)
                            if abs_tick > s_start:
                                voice_slurs.setdefault(vkey, []).append((s_start, abs_tick))

                    # Lyrics
                    lyrics: list[tuple[int, str, str]] = []
                    for lyr_el in child.findall("lyric"):
                        v_num = _parse_verse_number(lyr_el.attrib.get("number"))
                        txt = _find_text(lyr_el, "text")
                        syllabic = _find_text(lyr_el, "syllabic", "single").lower()
                        if txt:
                            lyrics.append((v_num, txt, syllabic))

                    ev = NoteEvent(
                        abs_tick=abs_tick,
                        offset=offset_ticks,
                        duration_ticks=dur_ticks,
                        is_rest=is_rest,
                        midi=midi,
                        tpc=tpc,
                        tied_back=tied_back,
                        tied_forward=tied_fwd,
                        lyrics=lyrics,
                    )
                    bucket_key = (staff_num, voice_str, offset_ticks)
                    chord_buckets.setdefault(bucket_key, []).append(ev)

            # Reduce each chord bucket: take highest note (matching export_not_angka.qml) and merge lyrics/ties
            for (staff_num, voice_str, offset_ticks), evs in sorted(chord_buckets.items(), key=lambda x: x[0][2]):
                vkey = (p_idx, staff_num, voice_str)
                non_rests = [e for e in evs if not e.is_rest]
                if non_rests:
                    chosen = max(non_rests, key=lambda e: e.midi)
                    all_lyrics = list(chosen.lyrics)
                    for other in evs:
                        if other is not chosen:
                            all_lyrics.extend(other.lyrics)
                            chosen.tied_back = chosen.tied_back or other.tied_back
                            chosen.tied_forward = chosen.tied_forward or other.tied_forward
                    chosen.lyrics = all_lyrics
                    voice_pitches.setdefault(vkey, []).append(chosen.midi)
                else:
                    chosen = evs[0]

                v_dict = voice_measures.setdefault(vkey, {})
                if m_idx not in v_dict:
                    v_dict[m_idx] = MeasureEvents(
                        measure_idx=m_idx,
                        time_num=cur_num,
                        time_den=cur_den,
                        repeat_start=rep_start,
                        repeat_end=rep_end,
                        bar_style=bar_style,
                        start_tick=measure_start_tick,
                    )
                v_dict[m_idx].events.append(chosen)

            measure_start_tick += measure_ticks

    # Filter out completely silent voices (e.g., empty backup voice 2)
    active_keys = [
        vk for vk in sorted(voice_measures.keys())
        if voice_pitches.get(vk)
    ]
    if not active_keys:
        raise NotAngkaExportError("No pitched notes detected in MusicXML score.")

    # Build voice labels
    raw_info = [
        (
            part_names.get(parts[vk[0]].attrib.get("id", ""), ""),
            vk[1],
            vk[2],
            round(sum(voice_pitches[vk]) / len(voice_pitches[vk])),
        )
        for vk in active_keys
    ]
    labels = _assign_choral_labels(raw_info)

    tracks: list[VoiceTrack] = []
    for idx, (vk, (vid, vlabel)) in enumerate(zip(active_keys, labels)):
        m_list: list[MeasureEvents] = []
        v_dict = voice_measures[vk]
        for m_idx in range(total_measures):
            if m_idx in v_dict:
                me = v_dict[m_idx]
                me.events.sort(key=lambda e: e.offset)
                m_list.append(me)
            else:
                num, den, rs, re_flag, bs, st = measure_meta.get(m_idx, (4, 4, False, False, "", 0))
                m_list.append(
                    MeasureEvents(
                        measure_idx=m_idx,
                        time_num=num,
                        time_den=den,
                        repeat_start=rs,
                        repeat_end=re_flag,
                        bar_style=bs,
                        start_tick=st,
                        events=[],
                    )
                )
        tracks.append(
            VoiceTrack(
                track_id=idx,
                voice_id=vid,
                label=vlabel,
                measures=m_list,
                slur_ranges=voice_slurs.get(vk, []),
            )
        )

    return ParsedScore(
        title=title,
        composer=composer,
        fifths=detected_fifths,
        mode=detected_mode,
        time_sig=detected_time_sig,
        tempo_text=detected_tempo,
        voices=tracks,
    )


def pitch_to_not_angka(
    midi: int,
    tpc: int | None,
    tonic_pc: int,
    key_fifths: int,
    octave_shift: int = 0,
) -> tuple[int, int, int]:
    """Convert MIDI pitch + TPC to Not Angka (degree 1-7, alt -1/0/+1, octave)."""
    base_midi = (48 + tonic_pc) if tonic_pc >= 8 else (60 + tonic_pc)
    rel_semi = (midi + octave_shift) - base_midi
    oct_val = math.floor(rel_semi / 12)
    pc = rel_semi % 12

    diatonic = {0: 1, 2: 2, 4: 3, 5: 4, 7: 5, 9: 6, 11: 7}
    if pc in diatonic:
        return (diatonic[pc], 0, oct_val)

    if tpc is not None:
        rel_tpc = tpc - (14 + key_fifths)
        prefer_flat = rel_tpc <= -2
    else:
        prefer_flat = key_fifths < 0

    sharp_map = {1: (1, 1), 3: (2, 1), 6: (4, 1), 8: (5, 1), 10: (6, 1)}
    flat_map = {1: (2, -1), 3: (3, -1), 6: (5, -1), 8: (6, -1), 10: (7, -1)}
    deg, alt = flat_map[pc] if prefer_flat else sharp_map[pc]
    return (deg, alt, oct_val)


def ticks_to_ly_dur(ticks: int) -> str:
    dur_map = {
        1920: "1",
        960: "2",
        480: "4",
        240: "8",
        120: "16",
        60: "32",
        30: "64",
        320: "4",
        160: "8",
        80: "16",
    }
    if ticks in dur_map:
        return dur_map[ticks]
    # Snap to nearest binary duration
    best_t = min((1920, 960, 480, 240, 120, 60, 30), key=lambda x: abs(x - ticks))
    return dur_map[best_t]


def decompose_duration(dur_ticks: int, offset_in_measure: int, beat_ticks: int) -> list[tuple[int, int]]:
    """Split a duration into beat-aligned slices for Not Angka prolongation dots."""
    slices: list[tuple[int, int]] = []
    rem = dur_ticks
    pos = offset_in_measure
    std_units = (480, 240, 120, 60, 30)

    guard = 0
    while rem > 0 and guard < 64:
        guard += 1
        to_next_beat = beat_ticks - (pos % beat_ticks)
        if to_next_beat <= 0:
            to_next_beat = beat_ticks
        max_allowed = min(rem, to_next_beat)
        picked = 0
        for unit in std_units:
            if unit <= max_allowed:
                picked = unit
                break
        if picked == 0:
            picked = min(rem, max_allowed)
        slices.append((pos, picked))
        pos += picked
        rem -= picked
    return slices


def _apply_beaming_by_beat(slices: list[dict[str, Any]], beam_group_ticks: int) -> None:
    i = 0
    n = len(slices)
    while i < n:
        if not slices[i]["is_beamable"]:
            i += 1
            continue
        group_idx = slices[i]["offset"] // beam_group_ticks
        j = i
        while (
            j + 1 < n
            and slices[j + 1]["is_beamable"]
            and (slices[j + 1]["offset"] // beam_group_ticks) == group_idx
        ):
            j += 1
        if j > i:
            slices[i]["beam_start"] = True
            slices[j]["beam_end"] = True
        i = j + 1


def _extract_lyrics_database(voices: list[VoiceTrack]) -> dict[str, Any]:
    verses_found: set[int] = set()
    per_track: dict[int, dict[int, dict[int, dict[str, Any]]]] = {}
    global_by_tick: dict[int, dict[int, dict[str, Any]]] = {}

    for voice in voices:
        for me in voice.measures:
            for ev in me.events:
                if ev.is_rest or not ev.lyrics:
                    continue
                for v_num, txt, syllabic in ev.lyrics:
                    clean = txt.strip()
                    if not clean:
                        continue
                    verses_found.add(v_num)
                    entry = {
                        "text": clean,
                        "syllabic": syllabic,
                        "tick": ev.abs_tick,
                        "track": voice.track_id,
                    }
                    per_track.setdefault(v_num, {}).setdefault(voice.track_id, {})[ev.abs_tick] = entry
                    g_map = global_by_tick.setdefault(v_num, {})
                    if ev.abs_tick not in g_map or voice.track_id < g_map[ev.abs_tick]["track"]:
                        g_map[ev.abs_tick] = entry

    verses = sorted(verses_found)

    # Merge sparse stray verses (<20% overlap with verse 0)
    if len(verses) > 1 and verses[0] in global_by_tick:
        base_v = verses[0]
        kept = [base_v]
        for cand_v in verses[1:]:
            cand_ticks = list(global_by_tick.get(cand_v, {}).keys())
            overlap = sum(1 for tk in cand_ticks if tk in global_by_tick[base_v])
            if cand_ticks and (overlap / len(cand_ticks)) < 0.2:
                for tk in cand_ticks:
                    global_by_tick[base_v].setdefault(tk, global_by_tick[cand_v][tk])
                for tr_id, tr_map in per_track.get(cand_v, {}).items():
                    dst = per_track.setdefault(base_v, {}).setdefault(tr_id, {})
                    for tk, val in tr_map.items():
                        dst.setdefault(tk, val)
            else:
                kept.append(cand_v)
        verses = kept

    primary_track = 0
    max_count = -1
    if verses and verses[0] in per_track:
        for tr_id, tr_map in per_track[verses[0]].items():
            cnt = len(tr_map)
            if cnt > max_count or (cnt == max_count and tr_id < primary_track):
                max_count = cnt
                primary_track = tr_id

    primary_by_tick: dict[int, dict[int, dict[str, Any]]] = {}
    timelines: dict[int, list[dict[str, Any]]] = {}
    for vv in verses:
        primary_by_tick[vv] = per_track.get(vv, {}).get(primary_track, {})
        ticks = sorted(global_by_tick.get(vv, {}).keys())
        timelines[vv] = [global_by_tick[vv][tk] for tk in ticks]

    return {
        "verses": verses,
        "primary_track": primary_track,
        "primary_by_tick": primary_by_tick,
        "per_track": per_track,
        "global_by_tick": global_by_tick,
        "timelines": timelines,
    }


def _is_inside_slur_continuation(slur_ranges: list[tuple[int, int]], tick: int) -> bool:
    return any(start < tick <= end for start, end in slur_ranges)


def _reconstruct_lyrics_for_voice(
    track_id: int,
    attacks: list[tuple[int, int]],
    lyric_db: dict[str, Any],
    verse: int,
    slur_ranges: list[tuple[int, int]],
) -> list[dict[str, Any]]:
    own_map = lyric_db["per_track"].get(verse, {}).get(track_id, {})
    prim_map = lyric_db["primary_by_tick"].get(verse, {})
    glob_map = lyric_db["global_by_tick"].get(verse, {})
    timeline = lyric_db["timelines"].get(verse, [])

    prim_texts_by_measure: dict[int, set[str]] = {}
    for tick, m_idx in attacks:
        if tick in prim_map:
            prim_texts_by_measure.setdefault(m_idx, set()).add(prim_map[tick]["text"].lower())

    result: list[dict[str, Any]] = []
    cursor_idx = 0
    in_imitation = False

    for i, (tick, m_idx) in enumerate(attacks):
        if tick in own_map:
            own = own_map[tick]
            result.append({
                "kind": "syllable", "text": own["text"], "syllabic": own["syllabic"],
                "tick": tick, "measure_idx": m_idx, "src_track": own["track"],
            })
            in_imitation = False
            while cursor_idx < len(timeline) and timeline[cursor_idx]["tick"] <= tick:
                cursor_idx += 1
        elif tick in prim_map:
            pr = prim_map[tick]
            result.append({
                "kind": "syllable", "text": pr["text"], "syllabic": pr["syllabic"],
                "tick": tick, "measure_idx": m_idx, "src_track": pr["track"],
            })
            in_imitation = False
            while cursor_idx < len(timeline) and timeline[cursor_idx]["tick"] <= tick:
                cursor_idx += 1
        elif tick in glob_map:
            gl = glob_map[tick]
            dup_in_prim = gl["text"].lower() in prim_texts_by_measure.get(m_idx, set())
            if dup_in_prim:
                result.append({
                    "kind": "melisma", "text": "_", "syllabic": "single",
                    "tick": tick, "measure_idx": m_idx,
                })
            else:
                prev_word_end = (
                    i == 0
                    or result[i - 1]["kind"] != "syllable"
                    or result[i - 1]["syllabic"] in ("single", "end")
                )
                gl_mid_or_end = gl["syllabic"] in ("middle", "end")
                should_imitate = (
                    (in_imitation or (prev_word_end and gl_mid_or_end))
                    and cursor_idx < len(timeline)
                    and timeline[cursor_idx]["tick"] < tick
                )
                if should_imitate:
                    imm = timeline[cursor_idx]
                    result.append({
                        "kind": "syllable", "text": imm["text"], "syllabic": imm["syllabic"],
                        "tick": tick, "measure_idx": m_idx, "src_track": imm["track"],
                    })
                    in_imitation = imm["syllabic"] in ("begin", "middle")
                    cursor_idx += 1
                else:
                    result.append({
                        "kind": "syllable", "text": gl["text"], "syllabic": gl["syllabic"],
                        "tick": tick, "measure_idx": m_idx, "src_track": gl["track"],
                    })
                    in_imitation = False
                    while cursor_idx < len(timeline) and timeline[cursor_idx]["tick"] <= tick:
                        cursor_idx += 1
        elif _is_inside_slur_continuation(slur_ranges, tick):
            result.append({
                "kind": "melisma", "text": "_", "syllabic": "single",
                "tick": tick, "measure_idx": m_idx,
            })
        elif cursor_idx < len(timeline) and timeline[cursor_idx]["tick"] < tick:
            pending = timeline[cursor_idx]
            if pending["text"].lower() in prim_texts_by_measure.get(m_idx, set()):
                result.append({
                    "kind": "melisma", "text": "_", "syllabic": "single",
                    "tick": tick, "measure_idx": m_idx,
                })
            else:
                result.append({
                    "kind": "syllable", "text": pending["text"], "syllabic": pending["syllabic"],
                    "tick": tick, "measure_idx": m_idx, "src_track": pending["track"],
                })
                in_imitation = pending["syllabic"] in ("begin", "middle")
                cursor_idx += 1
        else:
            result.append({
                "kind": "melisma", "text": "_", "syllabic": "single",
                "tick": tick, "measure_idx": m_idx,
            })
    return result


def _escape_ly_string(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"').replace("\r", " ").replace("\n", " ")


def _escape_lyric_word(text: str) -> str:
    clean = re.sub(r"[\r\n\t]+", " ", text or "").replace("\\", "").replace('"', '\\"').strip()
    return f'"{clean}"' if clean else "_"


def _format_lyrics_to_lilypond(
    reconstructed: list[dict[str, Any]],
    skip_measures: set[int] | None = None,
    label_prefix: str | None = None,
) -> str:
    syl_indices = [i for i, item in enumerate(reconstructed) if item["kind"] == "syllable"]
    if not syl_indices:
        return ""
    first_syl, last_syl = syl_indices[0], syl_indices[-1]

    tokens: list[str] = []
    prev_skipped = True
    n = len(reconstructed)
    for i, item in enumerate(reconstructed):
        if skip_measures and item["measure_idx"] in skip_measures:
            tokens.append("\\skip 1")
            prev_skipped = True
            continue
        if item["kind"] == "melisma":
            if i < first_syl or i > last_syl + 3:
                tokens.append("\\skip 1")
            else:
                tokens.append("_")
            continue

        word = _escape_lyric_word(item["text"])
        if label_prefix and prev_skipped:
            clean_p = re.sub(r"[\r\n\t]+", " ", label_prefix).replace("\\", "").replace('"', '\\"')
            clean_t = re.sub(r"[\r\n\t]+", " ", item["text"]).replace("\\", "").replace('"', '\\"').strip()
            word = f'\\markup \\concat {{ \\italic "{clean_p} " "{clean_t}" }}'
        prev_skipped = False

        next_skipped = (i + 1 >= n) or bool(skip_measures and reconstructed[i + 1]["measure_idx"] in skip_measures)
        is_mid = item["syllabic"] in ("begin", "middle") and not next_skipped
        next_melisma = (
            i + 1 < n
            and reconstructed[i + 1]["kind"] == "melisma"
            and i + 1 <= last_syl + 3
            and not next_skipped
        )
        if is_mid:
            tokens.append(f"{word} --")
        elif next_melisma:
            tokens.append(f"{word} __")
        else:
            tokens.append(word)
    return " ".join(tokens)


def _compute_matching_measures(
    ref_rec: list[dict[str, Any]],
    other_rec: list[dict[str, Any]],
    total_measures: int,
) -> tuple[set[int], bool]:
    ref_by_m: dict[int, list[str]] = {}
    other_by_m: dict[int, list[str]] = {}
    for r in ref_rec:
        if r["kind"] == "syllable":
            ref_by_m.setdefault(r["measure_idx"], []).append(r["text"].lower())
    for o in other_rec:
        if o["kind"] == "syllable":
            other_by_m.setdefault(o["measure_idx"], []).append(o["text"].lower())

    matching: set[int] = set()
    all_match = True
    for m in range(total_measures):
        r_sig = " ".join(ref_by_m.get(m, []))
        o_sig = " ".join(other_by_m.get(m, []))
        if r_sig == o_sig or not o_sig:
            matching.add(m)
        else:
            all_match = False
    return matching, all_match


def _get_barline_cmd(me: MeasureEvents, is_last: bool) -> str:
    if me.repeat_end:
        return '\\bar ":|."'
    if is_last or me.bar_style == "light-heavy":
        return '\\bar "|."'
    if me.bar_style == "light-light":
        return '\\bar "||"'
    return "|"


def _extract_voice_music(
    voice: VoiceTrack,
    tonic_pc: int,
    key_fifths: int,
) -> tuple[list[dict[str, Any]], list[tuple[int, int]]]:
    octave_shift = 12 if voice.label in ("T", "B") else 0
    measures_data: list[dict[str, Any]] = []
    attacks: list[tuple[int, int]] = []

    prev_num, prev_den = -1, -1
    total_m = len(voice.measures)

    for idx, me in enumerate(voice.measures):
        num, den = me.time_num, me.time_den
        measure_ticks = round((TICKS_PER_QUARTER * 4 * num) / den)
        is_compound = den == 8 and (num % 3 == 0) and num >= 6
        beat_ticks = 240 if is_compound else round(TICKS_PER_QUARTER * (4 / den))
        beam_group_ticks = 720 if is_compound else beat_ticks

        prefix = ""
        if num != prev_num or den != prev_den:
            prefix += f"\\time {num}/{den} "
            prev_num, prev_den = num, den
        if me.repeat_start:
            prefix += '\\bar ".|:" '

        slices: list[dict[str, Any]] = []
        if me.events:
            for ev in me.events:
                parts = decompose_duration(ev.duration_ticks, ev.offset, beat_ticks)
                if ev.is_rest:
                    for p_off, p_ticks in parts:
                        ly_dur = ticks_to_ly_dur(p_ticks)
                        slices.append({
                            "abs_tick": me.start_tick + p_off,
                            "offset": p_off,
                            "ticks": p_ticks,
                            "ly_dur": ly_dur,
                            "base_token": f"r{ly_dur}",
                            "is_rest": True,
                            "is_dot": False,
                            "is_beamable": False,
                            "tie_out": False,
                        })
                else:
                    deg, alt, oct_val = pitch_to_not_angka(
                        ev.midi, ev.tpc, tonic_pc, key_fifths, octave_shift
                    )
                    if not ev.tied_back:
                        attacks.append((ev.abs_tick, me.measure_idx))
                    for pi, (p_off, p_ticks) in enumerate(parts):
                        ly_dur = ticks_to_ly_dur(p_ticks)
                        is_last_part = pi == len(parts) - 1
                        is_dot = ev.tied_back or (pi > 0)
                        tok = (
                            f"\\naDot {ly_dur}"
                            if is_dot
                            else f"\\na #{deg} #{alt} #{oct_val} {ly_dur}"
                        )
                        slices.append({
                            "abs_tick": me.start_tick + p_off,
                            "offset": p_off,
                            "ticks": p_ticks,
                            "ly_dur": ly_dur,
                            "base_token": tok,
                            "is_rest": False,
                            "is_dot": is_dot,
                            "is_beamable": p_ticks < 480,
                            "tie_out": (not is_last_part) or (is_last_part and ev.tied_forward),
                        })
        else:
            for p_off, p_ticks in decompose_duration(measure_ticks, 0, beat_ticks):
                ly_dur = ticks_to_ly_dur(p_ticks)
                slices.append({
                    "abs_tick": me.start_tick + p_off,
                    "offset": p_off,
                    "ticks": p_ticks,
                    "ly_dur": ly_dur,
                    "base_token": f"r{ly_dur}",
                    "is_rest": True,
                    "is_dot": False,
                    "is_beamable": False,
                    "tie_out": False,
                })

        _apply_beaming_by_beat(slices, beam_group_ticks)
        measures_data.append({
            "measure_idx": me.measure_idx,
            "prefix": prefix,
            "slices": slices,
            "bar_cmd": _get_barline_cmd(me, is_last=(idx == total_m - 1)),
        })

    return measures_data, attacks


def _render_voice_music_code(
    measures_data: list[dict[str, Any]],
    explicit_slurs: list[tuple[int, int]],
    reconstructed_lyrics: list[dict[str, Any]],
) -> str:
    spans: list[tuple[int, int]] = list(explicit_slurs)
    ri = 0
    n_lyr = len(reconstructed_lyrics)
    while ri < n_lyr:
        if reconstructed_lyrics[ri]["kind"] == "syllable":
            rj = ri + 1
            while rj < n_lyr and reconstructed_lyrics[rj]["kind"] == "melisma":
                rj += 1
            if 2 <= (rj - ri) <= 5:
                spans.append((reconstructed_lyrics[ri]["tick"], reconstructed_lyrics[rj - 1]["tick"]))
            ri = rj
        else:
            ri += 1

    note_slices = [
        sl
        for md in measures_data
        for sl in md["slices"]
        if not sl["is_rest"] and not sl["is_dot"]
    ]

    spans.sort(key=lambda s: s[0])
    last_end_tick = -1
    for s_start, s_end in spans:
        if s_start <= last_end_tick:
            continue
        start_sl = None
        end_sl = None
        for sl in note_slices:
            if start_sl is None and s_start <= sl["abs_tick"] < s_end:
                start_sl = sl
            if s_start < sl["abs_tick"] <= s_end:
                end_sl = sl
        if start_sl is not None and end_sl is not None and start_sl is not end_sl:
            start_sl["slur_start"] = True
            end_sl["slur_end"] = True
            last_end_tick = end_sl["abs_tick"]

    lines: list[str] = []
    for md in measures_data:
        toks: list[str] = []
        for sl in md["slices"]:
            out = sl["base_token"]
            if sl.get("beam_start"):
                out += "["
            if sl.get("beam_end"):
                out += "]"
            if sl.get("slur_start"):
                out += "("
            if sl.get("slur_end"):
                out += ")"
            if sl.get("tie_out"):
                out += "~"
            toks.append(out)
        lines.append(f"    {md['prefix']}{' '.join(toks)} {md['bar_cmd']} % m.{md['measure_idx'] + 1}")
    return "\n".join(lines)


def resolve_tonic(tonic: str | None, detected_fifths: int) -> tuple[int, int, str, str]:
    """Resolve tonic override or detected fifths into (tonic_pc, fifths, label, rel_minor)."""
    if tonic:
        key = tonic.strip().lower().replace("♭", "b").replace("♯", "#")
        if key in TONIC_TABLE:
            return TONIC_TABLE[key]
        raise NotAngkaExportError(f"Unsupported tonic: {tonic!r}. Examples: C, D, Eb, F#, Bb.")
    clamped = max(-7, min(7, detected_fifths))
    pc, label, rel_min = FIFTHS_TO_KEY[clamped]
    return (pc, clamped, label, rel_min)


def musicxml_to_not_angka_lilypond(
    musicxml_path: Path,
    tonic: str | None = None,
    mode: str | None = None,
    lyrics_layout: str = "compact",
    title: str | None = None,
    composer: str | None = None,
) -> tuple[str, dict[str, Any]]:
    """Convert a MusicXML (.musicxml/.mxl) file into a self-contained Not Angka LilyPond string."""
    score = parse_musicxml(musicxml_path)
    tonic_pc, key_fifths, tonic_label, rel_minor = resolve_tonic(tonic, score.fifths)
    use_mode = (mode or score.mode or "major").strip().lower()
    is_minor = use_mode in ("minor", "mineur", "min")
    compact_mode = lyrics_layout.strip().lower() != "full"

    tonic_header = (
        f"6 = {rel_minor}  (1 = {tonic_label}, minor)"
        if is_minor
        else f"1 = {tonic_label}"
    )

    lyric_db = _extract_lyrics_database(score.voices)
    verses: list[int] = lyric_db["verses"]

    voice_data: list[dict[str, Any]] = []
    for voice in score.voices:
        measures_data, attacks = _extract_voice_music(voice, tonic_pc, key_fifths)
        rec_by_verse = {
            v_num: _reconstruct_lyrics_for_voice(
                voice.track_id, attacks, lyric_db, v_num, voice.slur_ranges
            )
            for v_num in verses
        }
        first_rec = rec_by_verse[verses[0]] if verses else []
        rendered_music = _render_voice_music_code(measures_data, voice.slur_ranges, first_rec)
        voice_data.append({
            "voice": voice,
            "music_code": rendered_music,
            "measure_count": len(measures_data),
            "lyrics_by_verse": rec_by_verse,
        })

    if not NOTANGKA_LIB_PATH.is_file():
        raise NotAngkaExportError(f"Missing embedded LilyPond library: {NOTANGKA_LIB_PATH}")
    lib_text = NOTANGKA_LIB_PATH.read_text(encoding="utf-8")
    # Strip the standalone \version line from the library before inlining
    lib_lines = [ln for ln in lib_text.splitlines() if not ln.strip().startswith("\\version")]

    score_title = _escape_ly_string((title or score.title).strip())
    score_composer = _escape_ly_string((composer if composer is not None else score.composer).strip())

    out: list[str] = [
        '\\version "2.24.0"',
        "#(set-global-staff-size 16.5)",
        "",
        *lib_lines,
        "",
        "\\header {",
        f'  title = "{score_title}"',
    ]
    if score_composer:
        out.append(f'  composer = "{score_composer}"')
    out.extend([
        "  tagline = ##f",
        "}",
        "",
        "\\paper {",
        "  top-margin = 10\\mm",
        "  bottom-margin = 10\\mm",
        "  left-margin = 12\\mm",
        "  right-margin = 12\\mm",
        "  indent = 8\\mm",
        "  short-indent = 6\\mm",
        "  system-system-spacing = #'((basic-distance . 8.5) (minimum-distance . 7.0) (padding . 1.2))",
        "}",
        "",
        "\\markup \\fill-line {",
        f'  \\bold \\sans "{_escape_ly_string(tonic_header + "   " + score.time_sig + ("   " + score.tempo_text if score.tempo_text else ""))}"',
        '  ""',
        "}",
        "",
    ])

    for vd in voice_data:
        vid = vd["voice"].voice_id
        out.extend([
            f"{vid}Music = {{",
            "  \\notAngkaVoiceSettings",
            vd["music_code"],
            "}",
            "",
        ])

    out.extend([
        "\\score {",
        "  \\new ChoirStaff \\with {",
        "    \\override SystemStartBracket.stencil = ##f",
        "    \\override SystemStartBar.stencil = ##f",
        "  } <<",
        "    \\set Score.melismaBusyProperties = #'(tieMelismaBusy)",
        "",
    ])

    if not compact_mode or len(voice_data) < 2:
        for vd in voice_data:
            v = vd["voice"]
            out.extend([
                f'    \\new Staff = "staff{v.voice_id}" \\with {{',
                "      \\notAngkaStaffSettings",
                f'      instrumentName = "{v.label} |"',
                f'      shortInstrumentName = "{v.label} |"',
                f'    }} \\new Voice = "{v.voice_id}" {{ \\{v.voice_id}Music }}',
            ])
            for fv in verses:
                lyr_str = _format_lyrics_to_lilypond(vd["lyrics_by_verse"][fv])
                if lyr_str.strip():
                    out.extend([
                        f'    \\new Lyrics \\lyricsto "{v.voice_id}" {{',
                        f"      {lyr_str}",
                        "    }",
                    ])
            out.append("")
    else:
        ref_voice = voice_data[0]
        last_voice = voice_data[-1]
        last_staff = f'staff{last_voice["voice"].voice_id}'
        above_last_staff = (
            f'staff{voice_data[-2]["voice"].voice_id}' if len(voice_data) >= 2 else last_staff
        )

        cmp_map: dict[int, dict[int, tuple[set[int], bool]]] = {}
        for cv in range(1, len(voice_data)):
            cmp_map[cv] = {}
            for vv in verses:
                cmp_map[cv][vv] = _compute_matching_measures(
                    ref_voice["lyrics_by_verse"][vv],
                    voice_data[cv]["lyrics_by_verse"][vv],
                    voice_data[cv]["measure_count"],
                )

        for sv, vd in enumerate(voice_data):
            v = vd["voice"]
            out.extend([
                f'    \\new Staff = "staff{v.voice_id}" \\with {{',
                "      \\notAngkaStaffSettings",
                f'      instrumentName = "{v.label} |"',
                f'      shortInstrumentName = "{v.label} |"',
                f'    }} \\new Voice = "{v.voice_id}" {{ \\{v.voice_id}Music }}',
            ])
            if 0 < sv < len(voice_data) - 1:
                for dv in verses:
                    matching, all_match = cmp_map[sv][dv]
                    if not all_match:
                        div_mid = _format_lyrics_to_lilypond(
                            vd["lyrics_by_verse"][dv], matching, f"{v.label}:"
                        )
                        if div_mid.strip():
                            out.extend([
                                f'    \\new Lyrics \\lyricsto "{v.voice_id}" {{',
                                f"      {div_mid}",
                                "    }",
                            ])
        out.append("")

        last_idx = len(voice_data) - 1
        for rv in verses:
            bass_matching, bass_all_match = cmp_map[last_idx][rv]
            if not bass_all_match and len(voice_data) >= 3:
                upper_label = "".join(x["voice"].label for x in voice_data[:last_idx]) + ":"
                sat_div = _format_lyrics_to_lilypond(
                    ref_voice["lyrics_by_verse"][rv], bass_matching, upper_label
                )
                if sat_div.strip():
                    out.extend([
                        f'    \\new Lyrics \\with {{ alignBelowContext = "{above_last_staff}" }} \\lyricsto "{ref_voice["voice"].voice_id}" {{',
                        f"      {sat_div}",
                        "    }",
                    ])
                non_bass_matching = {
                    m for m in range(last_voice["measure_count"]) if m not in bass_matching
                }
                homo_main = _format_lyrics_to_lilypond(
                    ref_voice["lyrics_by_verse"][rv], non_bass_matching
                )
                if homo_main.strip():
                    out.extend([
                        f'    \\new Lyrics \\with {{ alignBelowContext = "{last_staff}" }} \\lyricsto "{ref_voice["voice"].voice_id}" {{',
                        f"      {homo_main}",
                        "    }",
                    ])
                bass_div = _format_lyrics_to_lilypond(
                    last_voice["lyrics_by_verse"][rv], bass_matching, f'{last_voice["voice"].label}:'
                )
                if bass_div.strip():
                    out.extend([
                        f'    \\new Lyrics \\with {{ alignBelowContext = "{last_staff}" }} \\lyricsto "{last_voice["voice"].voice_id}" {{',
                        f"      {bass_div}",
                        "    }",
                    ])
            else:
                main_lyr = _format_lyrics_to_lilypond(ref_voice["lyrics_by_verse"][rv])
                if main_lyr.strip():
                    out.extend([
                        f'    \\new Lyrics \\with {{ alignBelowContext = "{last_staff}" }} \\lyricsto "{ref_voice["voice"].voice_id}" {{',
                        f"      {main_lyr}",
                        "    }",
                    ])
        out.append("")

    out.extend([
        "  >>",
        "  \\layout {",
        "    \\context {",
        "      \\Lyrics",
        "      \\override LyricText.font-size = #-1.0",
        "      \\override VerticalAxisGroup.nonstaff-relatedstaff-spacing.padding = #0.3",
        "      \\override VerticalAxisGroup.nonstaff-nonstaff-spacing.padding = #0.15",
        "    }",
        "  }",
        "}",
        "",
    ])

    meta = {
        "title": title or score.title,
        "composer": composer if composer is not None else score.composer,
        "tonic": tonic_label,
        "mode": "minor" if is_minor else "major",
        "time_sig": score.time_sig,
        "voices": [vd["voice"].label for vd in voice_data],
        "measures": voice_data[0]["measure_count"] if voice_data else 0,
        "lyrics_layout": "compact" if compact_mode else "full",
    }
    return "\n".join(out), meta


def find_lilypond_binary() -> Path | None:
    env_bin = os.environ.get("LILYPOND_BIN", "").strip()
    if env_bin:
        cand = Path(env_bin).expanduser()
        if cand.is_file():
            return cand
    found = shutil.which("lilypond")
    if found:
        return Path(found)
    for raw in ("/opt/homebrew/bin/lilypond", "/usr/local/bin/lilypond", "/usr/bin/lilypond"):
        cand = Path(raw)
        if cand.is_file():
            return cand
    return None


def compile_lilypond_to_pdf(
    ly_path: Path,
    pdf_output_path: Path | None = None,
    lilypond_bin: Path | None = None,
    timeout: int = 120,
) -> Path:
    """Compile a .ly file to PDF using LilyPond."""
    binary = lilypond_bin or find_lilypond_binary()
    if binary is None:
        raise NotAngkaExportError(
            "LilyPond binary not found (install lilypond or set LILYPOND_BIN)."
        )
    if not ly_path.is_file():
        raise NotAngkaExportError(f"LilyPond source file not found: {ly_path}")

    target_pdf = pdf_output_path or ly_path.with_suffix(".pdf")
    target_pdf.parent.mkdir(parents=True, exist_ok=True)
    out_prefix = target_pdf.with_suffix("")

    proc = subprocess.run(
        [str(binary), "-dno-point-and-click", "-o", str(out_prefix), str(ly_path)],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    if proc.returncode != 0 or not target_pdf.is_file() or target_pdf.stat().st_size == 0:
        err = (proc.stderr or proc.stdout or "").strip()
        raise NotAngkaExportError(
            f"LilyPond compilation failed (exit={proc.returncode}): {err[-600:]}"
        )
    return target_pdf
