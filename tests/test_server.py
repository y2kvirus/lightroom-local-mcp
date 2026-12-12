"""The server over standard input and output, the way Claude Desktop and Claude Code start it."""

import asyncio
import json
import os
import sys

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client


async def _session(lr, tmp_path, fn):
    env = dict(os.environ, LRMCP_DATA_DIR=str(lr.data), LRMCP_HOME=str(tmp_path / "home"),
               LRMCP_EXPORT_DIR=str(tmp_path / "no-export"))
    params = StdioServerParameters(command=sys.executable, args=["-m", "lrmcp"], env=env)
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as s:
            await s.initialize()
            return await fn(s)


def test_eight_read_only_tools_over_stdio(lr, tmp_path):
    async def go(s):
        tools = (await s.list_tools()).tools
        status = await s.call_tool("library_status", {})
        shown = await s.call_tool("show_photo", {"photo_ids": [lr.ids["pick5"]]})
        return tools, status, shown

    tools, status, shown = asyncio.run(_session(lr, tmp_path, go))
    assert sorted(t.name for t in tools) == ["edit_settings", "find_photos", "library_status", "list_albums",
                                             "match_export", "photo_details", "shoot_days", "show_photo"]
    assert all(t.annotations.read_only_hint for t in tools)
    s = json.loads(status.content[0].text)
    assert s["photos"] == 7 and s["export_folder"] == "can't be reached"
    kinds = [c.type for c in shown.content]
    assert kinds == ["text", "image"]
