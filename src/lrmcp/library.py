"""The library behind the eight tools: snapshot, catalog, previews, edit settings and the export folder, read only.

Every answer is built from an explicit list of fields, so nothing private rides along by accident: no face
regions, people, Lightroom's face and eye scores (cullingScores.db is never read), camera serial numbers, account
ids or device names.
"""

from __future__ import annotations

import os
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from . import develop, images
from .catalog import (CATALOG_VERSION, PREVIEWS_VERSION, Catalog, Photo, UnknownRule, describe_rule,
                      schema_version, smart_members)
from .exports import ExportIndex, export_state, fold, name_keys, same_time, stem_key
from .snapshot import CATALOG_NAME, PREVIEWS_NAME, SnapshotError, SnapshotStore, Source, open_frozen

MAX_ROWS = 50
MAX_SHOW = 6
SORTS = ("score", "date", "recent")


def _local_appdata() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))


def default_data_root(platform: str | None = None) -> Path:
    """The folder that holds Lightroom's <catalog id> folder.

    Windows: %LOCALAPPDATA%\\Adobe\\Lightroom CC\\Data. Mac: ~/Pictures/Lightroom Library.lrlibrary (a package).
    Both hold the same <catalog id> folder. If someone moved the library (Lightroom's Local Storage setting),
    LRMCP_DATA_DIR points to it.
    """
    if os.environ.get("LRMCP_DATA_DIR"):
        return Path(os.environ["LRMCP_DATA_DIR"])
    platform = platform or sys.platform
    if platform == "darwin":
        return Path.home() / "Pictures" / "Lightroom Library.lrlibrary"
    return _local_appdata() / "Adobe" / "Lightroom CC" / "Data"


def default_home(platform: str | None = None) -> Path:
    """The server's own folder for its copies."""
    if os.environ.get("LRMCP_HOME"):
        return Path(os.environ["LRMCP_HOME"])
    platform = platform or sys.platform
    if platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "lightroom-local-mcp"
    if platform == "win32":
        return _local_appdata() / "lightroom-local-mcp"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "lightroom-local-mcp"


def find_catalog_dir(data_root: Path) -> Path:
    """The one folder under Lightroom's Data that holds the catalog. Stops if there are none or several."""
    if not data_root.is_dir():
        raise SnapshotError("Lightroom's library folder isn't on this computer. If you moved it, set LRMCP_DATA_DIR "
                            "to its new location.")
    found = [d for d in data_root.iterdir() if d.is_dir() and (d / CATALOG_NAME).is_file()]
    if not found:
        raise SnapshotError("No Lightroom catalog was found. Open Lightroom once so it can make one.")
    if len(found) > 1:
        raise SnapshotError("There's more than one Lightroom catalog folder, so the server stopped instead of "
                            "guessing which library to read.")
    return found[0]


def serial(fn):
    """Run a whole tool call under the library's lock (see Library.lock)."""
    def run(self, *args, **kwargs):
        with self.lock:
            return fn(self, *args, **kwargs)
    run.__name__, run.__doc__ = fn.__name__, fn.__doc__
    return run


def _lightroom_open(sources: dict) -> bool:
    """Lightroom is open if its catalog's -wal has changes in it, or if the -wal is there and previews.db isn't
    (Lightroom removes previews.db while it runs). A Mac keeps an empty -wal after Lightroom quits."""
    wal = sources.get("catalog.mcat", {}).get("-wal")
    previews = sources.get("previews.db", {}).get("")
    return bool(wal) and (wal[0] > 0 or previews is None)


def _utc(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Library:
    def __init__(self, data_root: Path | None = None, home: Path | None = None, export_root: Path | None = None):
        self.data_root = Path(data_root) if data_root else default_data_root()
        self.home = Path(home) if home else default_home()
        env_export = os.environ.get("LRMCP_EXPORT_DIR")
        self.export_root = Path(export_root) if export_root else (Path(env_export) if env_export else None)
        self.exports = ExportIndex(self.export_root, self.home / "export-times.json")
        # One lock for each whole tool call: MCP runs sync tools in worker threads and Claude calls tools in
        # parallel, so a snapshot swap must never close the previews connection under another call.
        self.lock = threading.RLock()
        self._store: SnapshotStore | None = None
        self._catalog: Catalog | None = None
        self._catalog_for: Path | None = None
        self._previews = None
        self.catalog_dir: Path | None = None

    # --- snapshot ------------------------------------------------------------------------------------------------

    def _ensure_store(self) -> SnapshotStore:
        if self._store is None:
            self.catalog_dir = find_catalog_dir(self.data_root)
            sources = [
                Source(self.catalog_dir / CATALOG_NAME, "catalog.mcat", schema_version),
                # Lightroom writes previews.db when it closes and removes it while it's open.
                Source(self.catalog_dir / PREVIEWS_NAME, "previews.db", schema_version, optional=True),
            ]
            self._store = SnapshotStore(self.home / "snapshots", sources,
                                        {"catalog.mcat": CATALOG_VERSION, "previews.db": PREVIEWS_VERSION})
            self._store.on_swap(self._close)
        return self._store

    def _close(self) -> None:
        if self._previews is not None:
            self._previews.close()
            self._previews = None
        self._catalog = None
        self._catalog_for = None

    def catalog(self, refresh: bool = False) -> Catalog:
        with self.lock:
            snap = self._ensure_store().get(refresh)
            if self._catalog is None or self._catalog_for != snap.folder:
                self._close()
                self._catalog = Catalog(snap.path("catalog.mcat"))
                self._catalog_for = snap.folder
            self._snap = snap
            return self._catalog

    def _preview_conn(self):
        if self._previews is None:
            path = self._snap.path("previews.db")
            if not path.exists():
                return None
            self._previews = open_frozen(path)
        return self._previews

    def previews_list(self) -> str:
        if not self._snap.path("previews.db").exists():
            return "missing"
        return "from the last time Lightroom closed" if "previews.db" in self._snap.carried else "current"

    def renditions(self, photo_id: int) -> list[tuple[int, Path]] | None:
        conn = self._preview_conn()
        if conn is None:
            return None
        rows = conn.execute(
            "SELECT longSide, path FROM RenditionPath WHERE localAssetId = ?", (photo_id,)).fetchall()
        out = []
        for ls, p in rows:
            local = self._local_preview(str(p))
            if local is not None:
                out.append((int(ls), local))
        return out

    def _local_preview(self, recorded: str) -> Path | None:
        """previews.db records full paths (C:\\...\\previews\\ab\\name on Windows, /Users/.../previews/ab/name on a
        Mac). Rebuild them under this catalog's previews folder and refuse anything that would point elsewhere."""
        parts = recorded.replace("\\", "/").split("/")
        if "previews" not in parts:
            return None
        rest = parts[len(parts) - 1 - parts[::-1].index("previews") + 1:]
        if not rest or any(x in ("", ".", "..") for x in rest):
            return None
        p = self.catalog_dir / "previews" / Path(*rest)
        return p if images.inside(p, self.catalog_dir / "previews") else None

    # --- Export --------------------------------------------------------------------------------------------------

    def export_index(self, refresh: bool = False):
        return self.exports.by_key(refresh)

    def export_folder(self) -> str:
        if not self.exports.configured:
            return "not set"
        return "found" if self.exports.reachable() else "can't be reached"

    # --- answers -------------------------------------------------------------------------------------------------

    def row(self, p: Photo, export_idx=None, with_export=False) -> dict:
        r = {"id": p.id, "file": p.file_name, "taken": p.taken, "flag": p.flag, "stars": p.stars,
             "edited": p.edited, "score": p.score}
        if with_export:
            r["in_export"] = export_state(p.stem, p.taken, export_idx)
        return {k: v for k, v in r.items() if v is not None}

    @serial
    def status(self, refresh: bool = False) -> dict:
        cat = self.catalog(refresh)
        snap = self._snap
        lr_saved = max((s[1] for src in snap.sources.values() for s in src.values() if s), default=None)
        imgs = cat.images()
        folder = self.export_folder()
        return {
            "readable": True,
            "photos": len(imgs),
            "videos": sum(1 for p in cat.photos.values() if p.kind == "video"),
            "picks": sum(1 for p in imgs if p.flag == "pick"),
            "rated": sum(1 for p in imgs if p.stars),
            "edited": sum(1 for p in imgs if p.edited),
            "lightroom_last_saved": _utc(lr_saved / 1e9) if lr_saved else None,
            "copy_age_seconds": round(snap.age),
            "lightroom_open": _lightroom_open(snap.sources),
            "preview_list": self.previews_list(),
            "export_folder": folder,
            "note": {"found": None,
                     "not set": "No export folder is set, so in_export and match_export are off. Set LRMCP_EXPORT_DIR "
                                "to the folder you export to.",
                     "can't be reached": "The export folder can't be reached, so in_export answers are unknown.",
                     }[folder],
        }

    @serial
    def albums(self) -> list[dict]:
        cat = self.catalog()
        folders = {a.doc_id: a.name for a in cat.albums.values() if a.kind == "folder"}
        out = []
        for a in sorted(cat.albums.values(), key=lambda a: (a.kind != "album", a.name.lower())):
            if a.kind == "folder":
                continue
            item = {"name": a.name, "kind": "smart album" if a.kind == "smart" else "album"}
            if a.parent in folders:
                item["folder"] = folders[a.parent]
            if a.hidden:
                item["hidden_in_lightroom"] = True
            if a.kind == "album":
                item["photos"] = len(a.photo_ids)
            else:
                item["rule"] = describe_rule(a.rules)
                try:
                    item["photos"] = len(smart_members(cat, a))
                except UnknownRule:
                    item["note"] = "This rule isn't one the server knows, so there's no count."
            out.append(item)
        return out

    @serial
    def find(self, *, album=None, day_from=None, day_to=None, flag=None, min_stars=None, edited=None,
             in_export=None, min_score=None, camera=None, file_name=None, sort="score", limit=20, offset=0) -> dict:
        cat = self.catalog()
        pool = cat.images()
        if album:
            a = cat.album_by_name(album)
            if a is None:
                return {"error": f"No album is named \"{album}\". Use Albums to see their names."}
            if a.kind == "smart":
                try:
                    pool = smart_members(cat, a)
                except UnknownRule:
                    return {"error": f"\"{a.name}\" uses a rule the server doesn't know: {describe_rule(a.rules)}."}
            else:
                ids = set(a.photo_ids)
                pool = [p for p in pool if p.id in ids]
        if day_from:
            pool = [p for p in pool if p.day and p.day >= day_from]
        if day_to:
            pool = [p for p in pool if p.day and p.day <= day_to]
        if flag:
            want = None if flag == "none" else flag
            pool = [p for p in pool if p.flag == want]
        if min_stars:
            pool = [p for p in pool if (p.stars or 0) >= min_stars]
        if edited is not None:
            pool = [p for p in pool if p.edited == edited]
        if min_score is not None:
            pool = [p for p in pool if p.score is not None and p.score >= min_score]
        if camera:
            pool = [p for p in pool if p.camera and camera.lower() in p.camera.lower()]
        if file_name:
            pool = [p for p in pool if file_name.lower() in p.file_name.lower()]
        idx = None
        note = None
        if in_export is not None:
            if not self.exports.configured:
                return {"error": "No export folder is set, so the server can't tell which photos are exported. "
                                 "Set LRMCP_EXPORT_DIR, or leave out in_export."}
            idx = self.export_index()
            if idx is None:
                return {"error": "The export folder can't be reached, so the server can't tell which photos are "
                                 "exported. Try again when it's available, or leave out in_export."}
            want = "yes" if in_export else "no"
            pool = [p for p in pool if export_state(p.stem, p.taken, idx) == want]
        key = {"score": lambda p: (p.score or -1, p.taken or ""),
               "date": lambda p: p.taken or "",
               "recent": lambda p: p.changed or ""}[sort if sort in SORTS else "score"]
        pool.sort(key=key, reverse=True)
        limit = max(1, min(int(limit or 20), MAX_ROWS))
        page = pool[offset:offset + limit]
        out = {"total": len(pool), "showing": len(page), "photos": [self.row(p, idx, in_export is not None) for p in page]}
        if offset + limit < len(pool):
            out["more"] = f"Ask again with offset {offset + limit} for the next ones."
        if note:
            out["note"] = note
        return out

    @serial
    def shoot_days(self, *, day_from=None, day_to=None, limit=30, offset=0) -> dict:
        cat = self.catalog()
        days: dict[str, dict] = {}
        for p in cat.images():
            if not p.day or (day_from and p.day < day_from) or (day_to and p.day > day_to):
                continue
            d = days.setdefault(p.day, {"day": p.day, "photos": 0, "picks": 0, "five_stars": 0, "edited": 0,
                                        "best_score": None, "cameras": set()})
            d["photos"] += 1
            d["picks"] += p.flag == "pick"
            d["five_stars"] += p.stars == 5
            d["edited"] += p.edited
            if p.score is not None and (d["best_score"] is None or p.score > d["best_score"]):
                d["best_score"] = p.score
            if p.camera:
                d["cameras"].add(p.camera)
        rows = sorted(days.values(), key=lambda d: d["day"], reverse=True)
        limit = max(1, min(int(limit or 30), MAX_ROWS))
        page = rows[offset:offset + limit]
        for d in page:
            d["cameras"] = sorted(d["cameras"])
        out = {"total_days": len(rows), "days": page}
        if offset + limit < len(rows):
            out["more"] = f"Ask again with offset {offset + limit} for older days."
        return out

    def _photo(self, photo_id) -> Photo | None:
        try:
            return self.catalog().photos.get(int(photo_id))
        except (TypeError, ValueError):
            return None

    @serial
    def details(self, photo_id) -> dict:
        p = self._photo(photo_id)
        if p is None:
            return {"error": f"No photo has id {photo_id}. Ids come from Find photos."}
        cat = self.catalog()
        out = {
            "id": p.id, "file": p.file_name, "kind": p.kind, "taken": p.taken, "camera": p.camera, "lens": p.lens,
            "exposure": p.exposure or None, "size": f"{p.width} × {p.height}" if p.width else None,
            "orientation": p.orientation, "flag": p.flag, "stars": p.stars, "edited": p.edited,
            "lightroom_score": p.score, "scores": p.subscores or None, "albums": sorted(p.albums) or None,
            "last_changed": p.changed,
        }
        copies = cat.other_copies(p)
        if copies:
            out["lightroom_copies"] = [self.row(c) for c in copies]
        if self.exports.configured:
            out["in_export"] = export_state(p.stem, p.taken, self.export_index())
        return {k: v for k, v in out.items() if v is not None}

    @serial
    def edit_settings(self, photo_id) -> dict:
        p = self._photo(photo_id)
        if p is None:
            return {"error": f"No photo has id {photo_id}. Ids come from Find photos."}
        if p.kind != "image" or not p.settings_sha or not all(c in "0123456789abcdef" for c in p.settings_sha):
            return {"id": p.id, "file": p.file_name, "error": "This photo has no edit settings."}
        f = self.catalog_dir / "settings" / p.settings_sha
        try:
            text = f.read_text("utf-8", errors="replace")
        except OSError:
            return {"id": p.id, "file": p.file_name,
                    "error": "The edit settings file isn't on this computer yet. Lightroom may still be syncing it."}
        out = {"id": p.id, "file": p.file_name, "edited": p.edited}
        out.update(develop.describe(develop.parse(text)))
        if not p.edited:
            out["note"] = "Lightroom's defaults: this photo hasn't been edited."
        return out

    @serial
    def show(self, photo_ids, large: bool = False) -> list:
        """[(photo dict, jpeg bytes or None)] for up to 6 photos, or one when large."""
        ids = list(photo_ids or [])[: (1 if large else MAX_SHOW)]
        out = []
        for pid in ids:
            p = self._photo(pid)
            if p is None:
                out.append(({"id": pid, "error": "No photo has this id."}, None))
                continue
            info = {"id": p.id, "file": p.file_name}
            found = self.renditions(p.id)
            if found is None:
                info["error"] = ("Lightroom's list of previews isn't on this computer yet. Lightroom writes it "
                                 "when it closes; close Lightroom once, then try again.")
                out.append((info, None))
                continue
            tries = images.choose(found, large)
            if not tries:
                if "previews.db" in self._snap.carried:
                    info["error"] = ("No preview of this photo is listed yet. Lightroom is open, and its list of "
                                     "previews is from the last time it closed; close Lightroom to update it.")
                else:
                    info["error"] = "No preview of this photo is on this computer (it may be only in the cloud)."
                out.append((info, None))
                continue
            for src_side, path, size in tries:
                try:
                    data, (w, h) = images.render(path, size)
                    break
                except OSError:
                    continue
            else:
                info["error"] = "The preview files listed for this photo couldn't be read."
                out.append((info, None))
                continue
            info["size"] = f"{w} × {h}"
            info["from"] = f"Lightroom's {src_side}-pixel preview" + (", scaled down" if src_side > size else "")
            out.append((info, data))
        return out

    @serial
    def match_export(self, file_name: str, folder: str | None = None) -> dict:
        if not self.exports.configured:
            return {"error": "No export folder is set. Set LRMCP_EXPORT_DIR to the folder you export to."}
        cat = self.catalog()
        files = self.exports.files()
        taken = None
        found_in_export = False
        if files is not None:
            for f in files:
                if fold(f.name) == fold(file_name) and (not folder or fold(f.folder) == fold(folder)):
                    taken, found_in_export = f.taken, True
                    break
        keys = name_keys(file_name)
        named = [p for p in cat.images() if p.stem in keys]
        out = {"export_file": file_name}
        if files is None:
            out["note"] = "The export folder can't be reached, so the capture time is unknown; matched by name only."
        elif not found_in_export:
            out["note"] = "That file isn't in the export folder, so it was matched by name only."
        elif taken is None:
            out["note"] = "The export has no capture time, so it was matched by name only."
        if taken:
            out["export_taken"] = taken
            timed = [p for p in named if same_time(p.taken, taken)]
            if timed:
                named = timed
            elif named:
                out["note"] = "Photos with this name were taken at other times, so none is a sure match."
                named = []
        if not named:
            out["match"] = None
            return out
        rows = [{**self.row(p), "camera": p.camera} for p in named]
        if len(rows) == 1:
            out["match"] = rows[0]
        else:
            out["match"] = None
            out["possible_matches"] = sorted(rows, key=lambda r: r.get("taken") or "", reverse=True)[:MAX_ROWS]
        return out
