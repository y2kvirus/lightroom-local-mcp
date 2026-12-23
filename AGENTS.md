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

## MCP clients

Setup steps are in the README. What each client needs from the server:

- Standard input and output only; nothing but JSON-RPC on standard output.
- Protocol versions 2024-11-05 through 2025-11-25 are tested in `tests/test_clients.py`.
- No tool may return `structuredContent` or declare an output schema. When an answer has both, Codex passes only `structuredContent` to the model, by design ([openai/codex#10334](https://github.com/openai/codex/issues/10334)), and the previews in `content` are lost. That's why every tool sets `structured_output=False`; a test checks it.
- Every tool is marked read only, so a client can run it without asking each time (Codex does).

| Client | Tools | Previews |
| --- | --- | --- |
| Codex CLI 0.180.0 | Work | Reach the model as images, at 640 and 2048 px |
| ChatGPT desktop app on Windows, December 2026 | Work | Shown in the chat's steps, and the model describes them correctly, at 640 px |
| ChatGPT on the web, through a tunnel | Not tested | Not tested; [openai/codex#46927](https://github.com/openai/codex/issues/46927) reports that images from MCP tools failed there in September 2026 |

The Codex check used the real command-line tool, the made-up library from `tests/fakelr.py` and a stand-in for OpenAI's API that recorded what Codex sent. No model looked at the pictures in that check.

The ChatGPT check used a real library, where the server ran the same `show_photo` code. The photo had no larger preview, so 2048 px wasn't seen there. ChatGPT found all eight tools without a restart. OpenAI's docs put the setting at Settings > MCP servers; the app tested has it under Settings > Plugins > MCPs.

### Codex settings

The ChatGPT desktop app, the Codex CLI and the Codex IDE extension all read `~/.codex/config.toml` ([OpenAI's MCP docs](https://learn.chatgpt.com/docs/extend/mcp)). A fuller Windows example, with the optional settings:

```toml
[mcp_servers.lightroom]
command = 'C:\Users\you\lightroom-local-mcp\.venv\Scripts\lightroom-local-mcp.exe'
tool_timeout_sec = 120  # default 60; for a very large catalog on a slow disk

[mcp_servers.lightroom.env]
LRMCP_EXPORT_DIR = 'D:\Photos\Export'
```

Single quotes keep Windows backslashes as they are. From the command line, put `--env "LRMCP_EXPORT_DIR=..."` after the name and before `--`.

### ChatGPT on the web

Optional, and not tested with this server. ChatGPT on the web can't start a local program, but OpenAI's [Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels) can connect it to one. It needs an OpenAI Platform organization, a tunnel with Tunnels Read + Use permission (Read + Manage to create one), an API key, and `tunnel-client` running on the computer that has Lightroom. In outline:

1. Create a tunnel in OpenAI's Platform tunnel settings, link it to your ChatGPT workspace, and download `tunnel-client`.
2. Set `CONTROL_PLANE_API_KEY` to your key. Keep the key out of this repository and out of config files you share.
3. Set up and start the client:

   ```
   tunnel-client init --sample sample_mcp_stdio_local --profile lightroom --tunnel-id <your tunnel id> --mcp-command "/Users/you/lightroom-local-mcp/.venv/bin/lightroom-local-mcp"
   tunnel-client doctor --profile lightroom --explain
   tunnel-client run --profile lightroom
   ```

4. In ChatGPT, open Plugins, click the plus button, choose Add custom MCP server, then choose Tunnel and select yours.

While the tunnel runs, people who can use it in that workspace may be able to search the library and see previews. Stop `tunnel-client` to close it. The desktop app needs none of this.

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
