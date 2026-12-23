# lightroom-local-mcp

Lets Claude, ChatGPT, Codex or any other MCP client browse the Lightroom library on your Mac or Windows PC. Read only.

- Works with Lightroom (the cloud-based app), not Lightroom Classic
- Runs on Macs with Apple silicon or Intel, and on Windows
- No Adobe account or API key needed
- Never changes your photos, flags, ratings or albums

Not affiliated with Adobe.

## Ask things like

- "Which of last weekend's picks have I edited but not exported?"
- "Show me my best unedited photos from October."
- "How did I edit this photo?"

## Install

Needs Lightroom and Python 3.11 or later. On a Mac, get Python from [python.org](https://www.python.org/downloads/) or Homebrew; the `python3` that comes with macOS is too old.

Run these in your home folder. If you clone it somewhere else, use that path in the steps that follow.

Mac:

```
git clone https://github.com/y2kvirus/lightroom-local-mcp
cd lightroom-local-mcp
python3 -m venv .venv
.venv/bin/pip install .
```

Windows:

```
git clone https://github.com/y2kvirus/lightroom-local-mcp
cd lightroom-local-mcp
py -3 -m venv .venv
.venv\Scripts\pip install .
```

The server is now at this path, with your user name in place of `you`:

- Mac: `/Users/you/lightroom-local-mcp/.venv/bin/lightroom-local-mcp`
- Windows: `C:\Users\you\lightroom-local-mcp\.venv\Scripts\lightroom-local-mcp.exe`

## Connect your app

Follow the steps for the app you use, then ask it to "check my Lightroom library status."

If your Mac asks whether the app can access your Pictures folder, allow it: that's where Lightroom keeps its library.

### Claude Desktop

1. Open Claude's settings, click Developer, then click Edit Config.
2. Add this to the file, with your path from above:

   ```json
   {
     "mcpServers": {
       "lightroom": {
         "command": "/Users/you/lightroom-local-mcp/.venv/bin/lightroom-local-mcp"
       }
     }
   }
   ```

   On Windows, double each backslash: `"C:\\Users\\you\\lightroom-local-mcp\\.venv\\Scripts\\lightroom-local-mcp.exe"`. If the file already has an `mcpServers` section, add only the `"lightroom"` part to it.
3. Quit and reopen Claude.

### Claude Code

Mac:

```
claude mcp add --scope user lightroom -- ~/lightroom-local-mcp/.venv/bin/lightroom-local-mcp
```

Windows:

```
claude mcp add --scope user lightroom -- "C:\Users\you\lightroom-local-mcp\.venv\Scripts\lightroom-local-mcp.exe"
```

### ChatGPT desktop app

1. Open ChatGPT's settings, click Plugins, then click MCPs.
2. Choose Add > Add MCP server.
3. Name it `lightroom`, leave the type as STDIO, and enter your path from above under "Command to launch."
4. Click Save, then start a new chat.

Pictures appear with the steps ChatGPT took: click "Worked for," then "Show photo."

ChatGPT on the web can't start a program on your computer. For a way around that, see [AGENTS.md](AGENTS.md#chatgpt-on-the-web).

### Codex

Codex shares its MCP settings with the ChatGPT desktop app, so you only need to add the server once.

Mac:

```
codex mcp add lightroom -- ~/lightroom-local-mcp/.venv/bin/lightroom-local-mcp
```

Windows:

```
codex mcp add lightroom -- "C:\Users\you\lightroom-local-mcp\.venv\Scripts\lightroom-local-mcp.exe"
```

Or add it to `~/.codex/config.toml` yourself:

```toml
[mcp_servers.lightroom]
command = '/Users/you/lightroom-local-mcp/.venv/bin/lightroom-local-mcp'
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

The server itself sends nothing over the internet. The app you connect sends the answers it gets, including any previews, to the company that runs its AI model.

## Settings

Optional environment variables, set where you added the server:

- `LRMCP_EXPORT_DIR`: your export folder. Turns on "exported or not" filters and `match_export`.
- `LRMCP_DATA_DIR`: Lightroom's library folder, if you moved it from the usual place.

## Uninstall

Remove it from your MCP client, then delete the folder you cloned and the server's copies: `~/Library/Application Support/lightroom-local-mcp` on a Mac, `%LOCALAPPDATA%\lightroom-local-mcp` on Windows.

## License

MIT
