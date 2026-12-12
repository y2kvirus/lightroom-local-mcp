# lightroom-local-mcp

Lets Claude, or any MCP client, browse the Lightroom library on your PC. Read only.

- Works with Lightroom (the cloud-based app), not Lightroom Classic
- No Adobe account, API key or internet needed
- Never changes your photos, flags, ratings or albums

Not affiliated with Adobe.

## Ask things like

- "Which of last weekend's picks have I edited but not exported?"
- "Show me my best unedited photos from October."
- "How did I edit this photo?"

## Install

Needs Windows, Lightroom and Python 3.11 or later.

```
git clone https://github.com/y2kvirus/lightroom-local-mcp
cd lightroom-local-mcp
py -3 -m venv .venv
.venv\Scripts\pip install .
```

Then add it to your MCP client.

**Claude Desktop:** add this to `%APPDATA%\Claude\claude_desktop_config.json`, then restart Claude Desktop.

```json
{
  "mcpServers": {
    "lightroom": {
      "command": "C:\\path\\to\\lightroom-local-mcp\\.venv\\Scripts\\lightroom-local-mcp.exe"
    }
  }
}
```

**Claude Code:**

```
claude mcp add --scope user lightroom -- "C:\path\to\lightroom-local-mcp\.venv\Scripts\lightroom-local-mcp.exe"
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

## Settings

Optional environment variables:

- `LRMCP_EXPORT_DIR`: your export folder. Turns on "exported or not" filters and `match_export`.
- `LRMCP_DATA_DIR`: Lightroom's data folder, if it isn't in the usual place.

## Uninstall

Remove it from your MCP client, then delete the folder and `%LOCALAPPDATA%\lightroom-local-mcp`.

## License

MIT
