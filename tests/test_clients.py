"""What MCP clients rely on, checked on the raw messages rather than through the Python client.

Codex passes `structuredContent` to the model instead of `content` when an answer has both, which would drop the
previews. So no tool may send it.
"""

import base64
import io
import json
import os
import subprocess
import sys

import pytest
from PIL import Image


def _talk(lr, tmp_path, messages):
    """Start the server as a client does, send the messages, and return its answers by id."""
    env = dict(os.environ, LRMCP_DATA_DIR=str(lr.data), LRMCP_HOME=str(tmp_path / "home"))
    env.pop("LRMCP_EXPORT_DIR", None)
    p = subprocess.Popen([sys.executable, "-m", "lrmcp"], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL)
    answers = {}
    try:
        for m in messages:
            p.stdin.write(json.dumps({"jsonrpc": "2.0", **m}).encode() + b"\n")
            p.stdin.flush()
            while "id" in m and m["id"] not in answers:
                line = p.stdout.readline()
                assert line, "the server stopped"
                answer = json.loads(line)      # anything but JSON on standard output breaks a client
                if "id" in answer:
                    answers[answer["id"]] = answer
    finally:
        p.stdin.close()
        p.stdout.close()
        p.kill()
        p.wait()
    return answers


def _hello(version):
    return [{"id": 1, "method": "initialize", "params": {"protocolVersion": version, "capabilities": {},
                                                         "clientInfo": {"name": "test", "version": "1"}}},
            {"method": "notifications/initialized"}]


@pytest.mark.parametrize("version", ["2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"])
def test_starts_with_older_and_newer_clients(lr, tmp_path, version):
    got = _talk(lr, tmp_path, _hello(version) + [{"id": 2, "method": "tools/list"}])
    assert got[1]["result"]["protocolVersion"] == version
    assert len(got[2]["result"]["tools"]) == 8


def test_previews_reach_clients_that_prefer_structured_content(lr, tmp_path):
    got = _talk(lr, tmp_path, _hello("2025-06-18") + [
        {"id": 2, "method": "tools/list"},
        {"id": 3, "method": "tools/call", "params": {"name": "show_photo", "arguments": {"photo_ids": [lr.ids["pick5"]]}}}])
    assert not [t["name"] for t in got[2]["result"]["tools"] if t.get("outputSchema")]
    shown = got[3]["result"]
    assert shown.get("structuredContent") is None
    picture = shown["content"][1]
    assert (picture["type"], picture["mimeType"]) == ("image", "image/jpeg")
    with Image.open(io.BytesIO(base64.b64decode(picture["data"]))) as im:
        assert im.format == "JPEG" and max(im.size) == 640
