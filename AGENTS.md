# Notes for agents and contributors

## Layout

- `src/lrmcp/server.py`: the eight MCP tools, over stdio.
- `library.py`: answers for each tool. `snapshot.py`: catalog copies. `catalog.py`: catalog records. `develop.py`: edit settings. `images.py`: previews. `exports.py`: the export folder.
- `tests/fakelr.py`: a small made-up Lightroom library. Tests never use a real catalog.

## How it reads Lightroom

- Lightroom's data is in `%LOCALAPPDATA%\Adobe\Lightroom CC\Data\<catalog id>\`. The catalog is `Managed Catalog.mcat`, a SQLite file (format 1.2). Records are MessagePack in `revs.content`.
- The server never opens Lightroom's own files with SQLite. It copies `Managed Catalog.mcat`, its `-wal` and `previews.db` as plain bytes into `LRMCP_HOME\snapshots`, then opens only the copy.
- A copy is retried if the catalog changed during it, then checked (`quick_check`, format version) and used only if it passes. A copy under a minute old is reused; after that, it's renewed only if Lightroom saved since.
- `previews.db` exists only while Lightroom is closed. While it's open, the last copy is used.
- Preview JPEGs and edit settings files (`settings\<sha256>`) are read in place.
- If the format version is unknown, tools answer with a message instead of guessing.

## Export folder

- Optional (`LRMCP_EXPORT_DIR`). Files are listed and their EXIF capture time is read; nothing is written.
- Matching uses the filename without Lightroom's `-2` and `-3` endings, plus capture time.
- If the folder is set but can't be reached, `in_export` is `unknown`, never `no`.

## Privacy rules

No tool returns face regions, people, face and eye scores, camera serial numbers, Adobe account ids or device names. `test_no_private_data_in_any_answer` checks this; keep it passing.

## Settings

`LRMCP_DATA_DIR`, `LRMCP_HOME` (default `%LOCALAPPDATA%\lightroom-local-mcp`), `LRMCP_EXPORT_DIR`.

## Test

```
python -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest -q
```

CI runs on Windows and Linux.
