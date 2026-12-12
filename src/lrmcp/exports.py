"""The export folder, read only: filenames and each export's own capture time.

The export folder is optional (LRMCP_EXPORT_DIR) and may be on a network drive. When it's set but can't be reached,
every "in export" answer is "unknown", never "not exported". Nothing here writes, moves or renames anything in the
folder: files are listed and their EXIF header is read.

Matching: the filename without Lightroom's -2 and -3 endings, plus the capture time read
from the export. Camera counters wrap, so one name can belong to photos years apart; if more than one photo fits,
all of them are returned as possible matches.
"""

from __future__ import annotations

import json
import os
import re
import time
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

SUFFIX_RE = re.compile(r"-\d{1,2}$")                 # Lightroom's second and later copies: DSC_1234-2
CAMERA_RE = re.compile(r"(_?dsc_?\d{4}|img_\d{4})")  # a camera name inside a longer one: trip_DSC_1234
IMAGE_EXT = {".jpg", ".jpeg", ".tif", ".tiff", ".png", ".heic", ".webp", ".avif"}
LIST_SECONDS = 300                                   # how long a listing of the export folder is reused


def stem_key(filename: str) -> str:
    """The name a Lightroom photo and its exports share: lowercased stem, -2 and -3 endings left off.

    Normalized to NFC, because a Mac can list an accented filename decomposed (NFD) while the catalog has it
    composed: "Café" must match "Café" either way.
    """
    return SUFFIX_RE.sub("", fold(Path(filename).stem))


def fold(name: str) -> str:
    """A filename or folder name for comparing: NFC, lowercased."""
    return unicodedata.normalize("NFC", name).lower()


def name_keys(filename: str) -> set[str]:
    """Every key an export's name can match: its own stem, and a camera name inside a longer one."""
    key = stem_key(filename)
    keys = {key}
    for m in CAMERA_RE.findall(key):
        keys.add(m.lstrip("_"))
    return keys


def parse_time(value) -> str | None:
    """A capture time as 'YYYY-MM-DDTHH:MM:SS' (no fraction, no zone), from EXIF or XMP text."""
    if not value:
        return None
    s = str(value).strip().replace("\x00", "")
    m = re.match(r"(\d{4})[:-](\d\d)[:-](\d\d)[T ](\d\d):(\d\d)(?::(\d\d))?", s)
    if not m:
        return None
    y, mo, d, h, mi, sec = m.groups()
    return f"{y}-{mo}-{d}T{h}:{mi}:{sec or '00'}"


def same_time(a: str | None, b: str | None, slack: int = 1) -> bool:
    if not a or not b:
        return False
    try:
        return abs((datetime.fromisoformat(a) - datetime.fromisoformat(b)).total_seconds()) <= slack
    except ValueError:
        return False


def read_capture_time(path: Path) -> str | None:
    """DateTimeOriginal from an export's EXIF header. Opens the file read only."""
    try:
        from PIL import Image
        with Image.open(path) as im:
            exif = im.getexif()
            sub = exif.get_ifd(0x8769)
            return parse_time(sub.get(0x9003) or sub.get(0x9004) or exif.get(0x0132))
    except Exception:
        return None


@dataclass
class ExportFile:
    name: str
    folder: str           # top-level folder inside the export folder, like "2026-11-16 Coast"
    keys: tuple
    taken: str | None     # capture time from the export's EXIF, if readable


class ExportIndex:
    """A cached listing of the export folder. `files()` is None when it isn't set or can't be reached."""

    def __init__(self, root: Path | None, cache_file: Path | None = None):
        self.root = Path(root) if root else None
        self.cache_file = cache_file
        self._files: list[ExportFile] | None = None
        self._listed_at = 0.0
        self._times: dict[str, list] = {}       # "folder/name" -> [size, mtime_ns, taken]
        if cache_file and cache_file.exists():
            try:
                self._times = json.loads(cache_file.read_text("utf-8"))
            except (OSError, ValueError):
                self._times = {}

    @property
    def configured(self) -> bool:
        return self.root is not None

    def reachable(self) -> bool:
        return bool(self.root) and self.root.is_dir()

    def files(self, refresh: bool = False) -> list[ExportFile] | None:
        if not self.reachable():
            self._files = None
            return None
        if self._files is not None and not refresh and time.time() - self._listed_at < LIST_SECONDS:
            return self._files
        out: list[ExportFile] = []
        seen = {}

        def fail(err):
            raise err

        try:
            # A folder that can't be listed, or a file that can't be looked at, means the listing is incomplete
            # (a network drive dropped mid-walk). Then the answer is "unknown", never a short list that says "not exported".
            for dirpath, dirnames, filenames in os.walk(self.root, onerror=fail):
                dirnames[:] = [d for d in dirnames if not d.startswith(".")]
                rel = Path(dirpath).relative_to(self.root)
                folder = rel.parts[0] if rel.parts else ""
                for f in filenames:
                    if f.startswith(".") or Path(f).suffix.lower() not in IMAGE_EXT:
                        continue
                    p = Path(dirpath) / f
                    rel_name = str(rel / f).replace("\\", "/")
                    st = p.stat()
                    cached = self._times.get(rel_name)
                    if cached and cached[0] == st.st_size and cached[1] == st.st_mtime_ns:
                        taken = cached[2]
                    else:
                        taken = read_capture_time(p)
                    seen[rel_name] = [st.st_size, st.st_mtime_ns, taken]
                    out.append(ExportFile(f, folder, tuple(sorted(name_keys(f))), taken))
        except OSError:
            self._files = None
            return None
        self._times = seen
        if self.cache_file:
            try:
                self.cache_file.parent.mkdir(parents=True, exist_ok=True)
                self.cache_file.write_text(json.dumps(self._times), "utf-8")
            except OSError:
                pass
        self._files = out
        self._listed_at = time.time()
        return out

    def by_key(self, refresh: bool = False) -> dict[str, list[ExportFile]] | None:
        files = self.files(refresh)
        if files is None:
            return None
        idx: dict[str, list[ExportFile]] = {}
        for f in files:
            for k in f.keys:
                idx.setdefault(k, []).append(f)
        return idx


def export_state(stem: str, taken: str | None, index: dict[str, list[ExportFile]] | None) -> str:
    """'yes', 'no' or 'unknown' for one Lightroom photo.

    yes: an export has the same name and the same capture time, or the same name and no readable time (counted as
    exported, so Claude never suggests a photo that may already be out). no: no export has the name, or every one
    with the name was taken at another time. unknown: the export folder can't be reached.
    """
    if index is None:
        return "unknown"
    for f in index.get(stem, ()):
        if f.taken is None or taken is None or same_time(f.taken, taken):
            return "yes"
    return "no"
