# lightroom-local-mcp

Lets Claude, or any MCP client, browse the Lightroom library on your Mac or Windows PC. Read only.

- Works with Lightroom (the cloud-based app), not Lightroom Classic
- Runs on Macs with Apple silicon or Intel, and on Windows
- No Adobe account, API key or internet needed
- Never changes your photos, flags, ratings or albums

Not affiliated with Adobe.

## Ask things like

- "Which of last weekend's picks have I edited but not exported?"
- "Show me my best unedited photos from October."
- "How did I edit this photo?"

## Install

Needs Lightroom and Python 3.11 or later. On a Mac, get Python from [python.org](https://www.python.org/downloads/) or Homebrew; the `python3` that comes with macOS is too old.

The examples assume you clone it into your home folder. If you put it somewhere else, use that path instead.

### Mac

```
git clone https://github.com/y2kvirus/lightroom-local-mcp
cd lightroom-local-mcp
python3 -m venv .venv
.venv/bin/pip install .
```

**Claude Desktop:** choose Claude > Settings, click Developer, then click Edit Config. Add this to the file, replacing `you` with your user name, then quit and reopen Claude.

```json
{
  "mcpServers": {
    "lightroom": {
      "command": "/Users/you/lightroom-local-mcp/.venv/bin/lightroom-local-mcp"
    }
  }
}
```

**Claude Code:**

```
claude mcp add --scope user lightroom -- ~/lightroom-local-mcp/.venv/bin/lightroom-local-mcp
```

If macOS asks whether Claude can access your Pictures folder, allow it: that's where Lightroom keeps its library.

### Windows

```
git clone https://github.com/y2kvirus/lightroom-local-mcp
cd lightroom-local-mcp
py -3 -m venv .venv
.venv\Scripts\pip install .
```

**Claude Desktop:** open Claude's settings, click Developer, then click Edit Config. Add this to the file, replacing `you` with your user name, then quit and reopen Claude.

```json
{
  "mcpServers": {
    "lightroom": {
      "command": "C:\\Users\\you\\lightroom-local-mcp\\.venv\\Scripts\\lightroom-local-mcp.exe"
    }
  }
}
```

**Claude Code:**

```
claude mcp add --scope user lightroom -- "C:\Users\you\lightroom-local-mcp\.venv\Scripts\lightroom-local-mcp.exe"
```

## Tools

| Tool | Does |
| --- | --- |
| `find_photos` | Find photos by album, date, flag, stars, edited, camera or Lightroom's quality score |
| `shoot_days` | List shoots by day |
| `list_albums` | List albums |
| `photo_details` | Show one photo's details |
| `edit_settings` | Show how a photo was edited |
| `show_photo` | Show previews |
| `match_export` | Find the Lightroom photo an exported file came from |
| `library_status` | Check the library can be read |

## Where it looks

The server finds Lightroom's library where Lightroom keeps it:

- Mac: `~/Pictures/Lightroom Library.lrlibrary`
- Windows: `%LOCALAPPDATA%\Adobe\Lightroom CC\Data`

It reads a private copy of Lightroom's catalog and never changes anything in the library.

## Settings

Optional environment variables:

- `LRMCP_EXPORT_DIR`: your export folder. Turns on "exported or not" filters and `match_export`.
- `LRMCP_DATA_DIR`: Lightroom's library folder, if you moved it from the usual place.

## Uninstall

Remove it from your MCP client, then delete the folder you cloned and the server's copies: `~/Library/Application Support/lightroom-local-mcp` on a Mac, `%LOCALAPPDATA%\lightroom-local-mcp` on Windows.

## License

MIT
