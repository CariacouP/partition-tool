---
name: partition-converter
description: "Convert sheet music (PDF, photos, MusicXML) bidirectionally between Indonesian Not Angka and Western staff notation."
version: 0.1.0
author: CariacouP
license: MIT
dependencies: []
platforms: [linux, macos]
metadata:
  hermes:
    tags: [Music, Sheet Music, Not Angka, MuseScore, LilyPond, OMR, PDF, Telegram]
    related_skills: []
---

# Partition Converter (Not Angka <-> Occidental)

Convert sheet music sent by the user (PDF, photo/image, `.musicxml`, `.mxl`) between Indonesian numerical notation (**Not Angka**) and **Western staff notation** using the `partition-tool` MCP server.

## When to use

- The user sends a PDF, photo, or MusicXML/MXL file of a musical score.
- The user asks to convert between **Not Angka** (numerical notation) and **Western notation** (notes occidentales / portée).
- The user asks to transpose a score, change tonic (`1 = C`, `1 = G`, etc.), change lyrics layout (`compact` vs `full`), or extract `.musicxml` / `.ly`.

## Mandatory Interaction Rules

1. **No instructions attached to a file**:
   - If the user sends a PDF, photo, or score file with **no text / no clear instruction**, DO NOT start converting yet.
   - Ask one short confirmation question, e.g.:
     > "Tu veux convertir cette partition en **notes occidentales** ou en **Not Angka** ? (Optionnel : tonalité ou transposition)"
2. **Clear natural-language instruction**:
   - Act immediately without asking for confirmation.
   - Examples:
     - "Mets-moi ça en occidental" → call `convert_not_angka_pdf_to_western`.
     - "Passe cette partition en Not Angka en Sol majeur" → call `convert_western_score_to_not_angka(tonic="G", mode="major")`.
     - "Transpose de +2 demi-tons et mets en Not Angka paroles complètes" → call `convert_western_score_to_not_angka(transpose_semitones=2, lyrics_layout="full")`.
     - "Scanne juste en MusicXML" → call `scan_score_omr`.
3. **Default attachments returned on Telegram**:
   - Return **ONLY the converted PDF** (`pdf_path`) by default.
   - Only set `include_musicxml=True` or `include_lilypond=True` and send those extra files if the user explicitly asks for `.musicxml` or `.ly`.
4. **Long-running OMR notice**:
   - OMR on multi-page PDFs can take 20–90 seconds. Send a brief acknowledgment before calling the tool if helpful, then deliver the final PDF file once complete.

## MCP Tools Reference (`partition-tool`)

- `convert_not_angka_pdf_to_western(input_path, transpose_semitones?, target_tonic?, include_musicxml=False)`
- `convert_western_score_to_not_angka(input_path, tonic?, mode?, lyrics_layout="compact", transpose_semitones?, target_tonic?, omr_engine="homr", include_musicxml=False, include_lilypond=False)`
- `scan_score_omr(input_path, notation_type="western"|"not_angka", omr_engine?)`
- `render_or_transpose_musicxml(musicxml_path, target_format="western"|"not_angka", tonic?, mode?, lyrics_layout="compact", transpose_semitones?, target_tonic?, include_lilypond=False)`
- `partition_tool_health()` — call if a conversion fails to diagnose missing binaries (`lilypond`, `musescore`, `musescore-pdf-scanner`).
