"""The MCP server: eight read-only tools over standard input and output. No port, no network.

An MCP client such as Claude Desktop or Claude Code starts it as `lightroom-local-mcp` (or `python -m lrmcp`).
It sits idle until a tool is called; only then does it copy Lightroom's catalog (when Lightroom saved since the last copy) and read the copy.
"""

from __future__ import annotations

import json
from typing import Annotated, Literal

from pydantic import Field

from mcp.server.mcpserver import Image, MCPServer
from mcp.types import ToolAnnotations

from . import __version__
from .library import MAX_ROWS, MAX_SHOW, Library
from .snapshot import SnapshotError

READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)

INSTRUCTIONS = (
    "Reads the Lightroom library on this computer, read only: albums, flags, stars, edits, Lightroom's photo "
    "scores and previews. It never changes anything. Start with find_photos or shoot_days; ids from those go to "
    "photo_details, edit_settings and show_photo. If an export folder is set, in_export says whether a photo was "
    "already exported; it's 'unknown' when the folder can't be reached, so don't assume a photo isn't exported "
    "then. Previews may lag an edit made moments ago."
)

mcp = MCPServer("lightroom", instructions=INSTRUCTIONS, version=__version__)
lib = Library()

Day = Annotated[str | None, Field(description="A day as YYYY-MM-DD.", pattern=r"^\d{4}-\d{2}-\d{2}$")]


def _answer(fn, *args, **kwargs) -> str:
    try:
        result = fn(*args, **kwargs)
    except SnapshotError as e:
        result = {"readable": False, "error": str(e)}
    return json.dumps(result, ensure_ascii=False, separators=(",", ":"))


@mcp.tool(annotations=READ_ONLY, structured_output=False)
def library_status(refresh: Annotated[bool, Field(description="Copy Lightroom's catalog again now, even if the copy is recent.")] = False) -> str:
    """Can the Lightroom library be read? Photo, pick, rated and edited counts; when Lightroom last saved; how old
    the server's copy is; whether the export folder is set and can be reached."""
    return _answer(lib.status, refresh)


@mcp.tool(annotations=READ_ONLY, structured_output=False)
def list_albums() -> str:
    """Albums with photo counts, and smart albums worked out from their rules. A rule the server doesn't know is
    named, with no count. Folders aren't listed on their own; an album in a folder names it."""
    return _answer(lib.albums)


@mcp.tool(annotations=READ_ONLY, structured_output=False)
def find_photos(
    album: Annotated[str | None, Field(description="An album or smart album name, from list_albums.")] = None,
    day_from: Day = None,
    day_to: Day = None,
    flag: Annotated[Literal["pick", "reject", "none"] | None, Field(description="Lightroom flag.")] = None,
    min_stars: Annotated[int | None, Field(ge=1, le=5)] = None,
    edited: Annotated[bool | None, Field(description="True for edited photos, False for unedited.")] = None,
    in_export: Annotated[bool | None, Field(description="True: already exported. False: not exported yet. Needs an export folder.")] = None,
    min_score: Annotated[int | None, Field(ge=0, le=100, description="Lightroom's quality score.")] = None,
    camera: Annotated[str | None, Field(description="Part of a camera name, like D750 or iPhone.")] = None,
    file_name: Annotated[str | None, Field(description="Part of a filename, like DSC_1234.")] = None,
    sort: Annotated[Literal["score", "date", "recent"], Field(description="score: Lightroom's score, best first. date: newest taken first. recent: most recently edited, flagged or rated first.")] = "score",
    limit: Annotated[int, Field(ge=1, le=MAX_ROWS)] = 20,
    offset: Annotated[int, Field(ge=0)] = 0,
) -> str:
    """Photos that match every filter given, as a short list: id, filename, date taken, flag, stars, edited and
    Lightroom's score. Up to 50 at a time."""
    return _answer(lib.find, album=album, day_from=day_from, day_to=day_to, flag=flag, min_stars=min_stars,
                   edited=edited, in_export=in_export, min_score=min_score, camera=camera, file_name=file_name,
                   sort=sort, limit=limit, offset=offset)


@mcp.tool(annotations=READ_ONLY, structured_output=False)
def shoot_days(day_from: Day = None, day_to: Day = None,
               limit: Annotated[int, Field(ge=1, le=MAX_ROWS)] = 30,
               offset: Annotated[int, Field(ge=0)] = 0) -> str:
    """Photos grouped by the day they were taken, newest first, with counts of picks, 5 stars and edited, the best
    Lightroom score and the cameras used."""
    return _answer(lib.shoot_days, day_from=day_from, day_to=day_to, limit=limit, offset=offset)


@mcp.tool(annotations=READ_ONLY, structured_output=False)
def photo_details(photo_id: Annotated[int, Field(description="An id from find_photos.")]) -> str:
    """One photo: filename, date, camera and lens, exposure, size, flag, stars, Lightroom's scores, albums, its
    Lightroom copies, and whether it's exported (when an export folder is set). Saved edit versions aren't listed."""
    return _answer(lib.details, photo_id)


@mcp.tool(annotations=READ_ONLY, structured_output=False)
def edit_settings(photo_id: Annotated[int, Field(description="An id from find_photos.")]) -> str:
    """How a photo was edited, in plain words: profile, white balance, light, presence, color mixer, color grading,
    effects, detail, crop and number of masks. Only settings changed from zero are listed."""
    return _answer(lib.edit_settings, photo_id)


@mcp.tool(annotations=READ_ONLY, structured_output=False)
def show_photo(
    photo_ids: Annotated[list[int], Field(min_length=1, max_length=MAX_SHOW, description="Up to 6 ids from find_photos.")],
    large: Annotated[bool, Field(description="One photo at 2048 pixels instead of 640. Only the first id is used.")] = False,
) -> list:
    """Lightroom's preview of each photo, 640 pixels on the long side (or one at 2048). Falls back to a larger
    preview scaled down, then to 320, and says which size came back. A preview can lag a just-made edit."""
    try:
        shown = lib.show(photo_ids, large)
    except SnapshotError as e:
        return [json.dumps({"readable": False, "error": str(e)})]
    out: list = []
    for info, data in shown:
        out.append(json.dumps(info, ensure_ascii=False, separators=(",", ":")))
        if data:
            out.append(Image(data=data, format="jpeg"))
    return out


@mcp.tool(annotations=READ_ONLY, structured_output=False)
def match_export(
    file_name: Annotated[str, Field(description="The exported file's name, like DSC_1234-2.jpg.")],
    folder: Annotated[str | None, Field(description="The folder it's in, inside the export folder, if known.")] = None,
) -> str:
    """Which Lightroom photo an exported file came from, with its flag, stars and score. Matches the filename
    (without Lightroom's -2 and -3 endings) and the capture time read from the export. When more than one photo
    fits, lists them all as possible matches. Needs an export folder."""
    return _answer(lib.match_export, file_name, folder)


def main() -> None:
    mcp.run("stdio")


if __name__ == "__main__":
    main()
