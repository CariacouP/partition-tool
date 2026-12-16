"""Pure-Python MusicXML transposition utility."""

from __future__ import annotations

from pathlib import Path
import xml.etree.ElementTree as ET

from partition_tool.not_angka_exporter import (
    FIFTHS_TO_KEY,
    STEP_TO_SEMITONE,
    TONIC_TABLE,
    load_musicxml_root,
)

# Pitch class -> (step, alter) for sharp keys vs flat keys
PC_TO_SHARP: dict[int, tuple[str, int]] = {
    0: ("C", 0),
    1: ("C", 1),
    2: ("D", 0),
    3: ("D", 1),
    4: ("E", 0),
    5: ("F", 0),
    6: ("F", 1),
    7: ("G", 0),
    8: ("G", 1),
    9: ("A", 0),
    10: ("A", 1),
    11: ("B", 0),
}

PC_TO_FLAT: dict[int, tuple[str, int]] = {
    0: ("C", 0),
    1: ("D", -1),
    2: ("D", 0),
    3: ("E", -1),
    4: ("E", 0),
    5: ("F", 0),
    6: ("G", -1),
    7: ("G", 0),
    8: ("A", -1),
    9: ("A", 0),
    10: ("B", -1),
    11: ("B", 0),
}


def _pc_to_fifths(pc: int) -> int:
    # Prefer standard choral keys (-5..+6)
    mapping = {0: 0, 1: -5, 2: 2, 3: -3, 4: 4, 5: -1, 6: 6, 7: 1, 8: -4, 9: 3, 10: -2, 11: 5}
    return mapping[pc % 12]


def transpose_musicxml(
    input_path: Path,
    output_path: Path,
    semitones: int | None = None,
    target_tonic: str | None = None,
) -> tuple[Path, int, int]:
    """Transpose a MusicXML file by semitones or to a target major tonic.

    Returns (output_path, applied_semitones, new_fifths).
    """
    root = load_musicxml_root(input_path)

    # Detect current fifths
    cur_fifths = 0
    for f_el in root.findall(".//attributes/key/fifths"):
        if f_el.text:
            cur_fifths = int(f_el.text.strip())
            break
    cur_pc = FIFTHS_TO_KEY[max(-7, min(7, cur_fifths))][0]

    if semitones is not None:
        delta = int(semitones)
        new_pc = (cur_pc + delta) % 12
        new_fifths = _pc_to_fifths(new_pc)
    elif target_tonic:
        key = target_tonic.strip().lower().replace("♭", "b").replace("♯", "#")
        if key not in TONIC_TABLE:
            raise ValueError(f"Unsupported target tonic: {target_tonic!r}")
        target_pc, new_fifths, _, _ = TONIC_TABLE[key]
        raw_delta = (target_pc - cur_pc) % 12
        # Shortest interval (-5..+6)
        delta = raw_delta - 12 if raw_delta > 6 else raw_delta
    else:
        raise ValueError("Provide either semitones or target_tonic.")

    if delta == 0:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        ET.ElementTree(root).write(output_path, encoding="utf-8", xml_declaration=True)
        return output_path, 0, cur_fifths

    use_flat = new_fifths < 0
    pc_map = PC_TO_FLAT if use_flat else PC_TO_SHARP

    # Update all key signatures
    for key_el in root.findall(".//attributes/key"):
        f_el = key_el.find("fifths")
        if f_el is not None and f_el.text:
            old_f = int(f_el.text.strip())
            old_pc = FIFTHS_TO_KEY[max(-7, min(7, old_f))][0]
            f_el.text = str(_pc_to_fifths((old_pc + delta) % 12))

    # Update all note pitches
    for pitch_el in root.findall(".//note/pitch"):
        step_el = pitch_el.find("step")
        oct_el = pitch_el.find("octave")
        if step_el is None or oct_el is None or not step_el.text or not oct_el.text:
            continue
        alter_el = pitch_el.find("alter")
        step = step_el.text.strip().upper()
        octave = int(oct_el.text.strip())
        alter = int(round(float(alter_el.text.strip()))) if (alter_el is not None and alter_el.text) else 0

        midi = (octave + 1) * 12 + STEP_TO_SEMITONE.get(step, 0) + alter + delta
        new_octave = (midi // 12) - 1
        new_step, new_alter = pc_map[midi % 12]

        step_el.text = new_step
        oct_el.text = str(new_octave)
        if new_alter == 0:
            if alter_el is not None:
                pitch_el.remove(alter_el)
        else:
            if alter_el is None:
                alter_el = ET.Element("alter")
                # Insert alter between step and octave per MusicXML schema
                idx = list(pitch_el).index(oct_el)
                pitch_el.insert(idx, alter_el)
            alter_el.text = str(new_alter)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(root).write(output_path, encoding="utf-8", xml_declaration=True)
    return output_path, delta, new_fifths
