# Notes for agents and contributors

## Layout

- `src/lrmcp/server.py`: the eight MCP tools, over stdio.
- `library.py`: answers for each tool. `snapshot.py`: catalog copies. `catalog.py`: catalog records. `develop.py`: edit settings. `images.py`: previews. `exports.py`: the export folder.
- `tests/fakelr.py`: a small made-up Lightroom library. Tests never use a real catalog.

## How it reads Lightroom

- Lightroom keeps its library in one `<catalog id>` folder, laid out the same on both systems:
  - Windows: `%LOCALAPPDATA%\Adobe\Lightroom CC\Data\<catalog id>\`
  - Mac: `~/Pictures/Lightroom Library.lrlibrary/<catalog id>/` (a package; Finder shows it as one file). Beside it are `profiles/`, `user/` and others, which the server ignores.
  - If someone moved the library (Lightroom's Local Storage setting), `LRMCP_DATA_DIR` names the folder that holds `<catalog id>`.
- The catalog is `Managed Catalog.mcat`, a SQLite file (format 1.2). Records are MessagePack in `revs.content`.
- The server never opens Lightroom's own files with SQLite. It copies `Managed Catalog.mcat`, its `-wal` and `previews.db` as plain bytes into `LRMCP_HOME/snapshots`, then opens only the copy.
- A copy is retried if the catalog changed during it, then checked (`quick_check`, format version) and used only if it passes. A copy under a minute old is reused; after that, it's renewed only if Lightroom saved since.
- `previews.db` exists only while Lightroom is closed. While it's open, the last copy is used.
- `previews.db` records full paths from the computer that wrote it (`C:\...\previews\ab\name` or `/Users/.../previews/ab/name`). They're rebuilt under this library's `previews` folder; anything that leads outside it is refused.
- Preview JPEGs and edit settings files (`settings\<sha256>`) are read in place.
- If the format version is unknown, tools answer with a message instead of guessing.

## Export folder

- Optional (`LRMCP_EXPORT_DIR`). Files are listed and their EXIF capture time is read; nothing is written.
- Matching uses the filename without Lightroom's `-2` and `-3` endings, plus capture time. Names are compared in Unicode NFC, because a Mac can list accented names decomposed.
- If the folder is set but can't be reached, `in_export` is `unknown`, never `no`.

## Privacy rules

No tool returns face regions, people, face and eye scores, camera serial numbers, Adobe account ids or device names. `test_no_private_data_in_any_answer` checks this; keep it passing.

## Settings

`LRMCP_DATA_DIR`, `LRMCP_HOME`, `LRMCP_EXPORT_DIR`. `LRMCP_HOME` defaults to `%LOCALAPPDATA%\lightroom-local-mcp` on Windows, `~/Library/Application Support/lightroom-local-mcp` on a Mac, and `$XDG_DATA_HOME/lightroom-local-mcp` elsewhere (tests only).

## Test

```
python -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest -q
```

CI runs on Windows, macOS (Apple silicon and Intel) and Linux. GitHub plans to retire its last Intel Mac runner (`macos-15-intel`) in fall 2027. Every test runs against a fake library in the Windows layout and again in the Mac layout (`tests/fakelr.py`).

## Mac status

Checked on a real Mac with Apple silicon, read only, on copies: the library location and layout above; the catalog and `previews.db` formats match (same version checks pass); `previews.db` paths are `/Users/<name>/Pictures/Lightroom Library.lrlibrary/<catalog id>/previews/<2 chars>/<name>`; status, albums, finding photos, shoot days, edit settings and previews all answer.

Mac differences found: previews come in 320, 640, 1280 and 2048 px, mostly 1280; only some edit settings files are kept locally (Lightroom downloads them as needed), so `edit_settings` says more often that a file "isn't on this computer yet"; after Lightroom quits, an empty `-wal` stays beside the catalog, so "open" also looks at `previews.db`.

Not yet checked on a real Mac: the server running under a Mac MCP client, and whether macOS asks for permission the first time that client reads `~/Pictures`.
