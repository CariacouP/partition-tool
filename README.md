# partition-tool

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

Headless MCP server (`stdio`) and Hermes Agent skill for bidirectional sheet music conversion:
- **Not Angka (PDF / photo) → Western PDF** (`musescore-omr-importer` `NotAngkaEngine` → MusicXML → headless MuseScore / LilyPond)
- **Western (PDF / photo / MusicXML / MXL) → Not Angka PDF** (`musescore-omr-importer` `homr` → MusicXML → pure-Python port of `export_not_angka.qml` + `notangka_lib.ily` + LilyPond)
- **Transposition & options**: tonic (`1 = X`), mode (`major` / `minor`), lyrics layout (`compact` / `full`), semitone or target-key transposition, optional `.musicxml` / `.ly` output.

## Local Setup & Tests

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ".[dev]"
.venv/bin/pytest -q
```

## Run MCP Server (stdio)

```bash
.venv/bin/partition-tool-mcp
```

## Embed in Another MCP Server

Any `FastMCP` / `MCPServer` instance can inherit all 5 tools:

```python
from partition_tool.mcp_server import register_partition_tools
register_partition_tools(mcp)
```

## Deploy on a Linux VPS with Hermes Agent

1. Clone `partition-tool` and `musescore-omr-importer` into `~/projects/`.
2. Run `bash deploy/deploy_vps.sh`.
3. Add `deploy/hermes_mcp_snippet.yaml` into `~/.hermes/config.yaml` (or `~/.hermes/profiles/<profile>/config.yaml`) and restart `hermes-gateway.service`.
4. Optional: schedule `deploy/update_vps.sh` via `cron` for automatic git updates.
