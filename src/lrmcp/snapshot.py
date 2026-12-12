"""Private snapshot copies of Lightroom's catalog and previews.db.

Hard rule: nothing here ever opens a file inside Lightroom's data
folder with SQLite, not even read only, because SQLite can create -wal and -shm files beside a WAL database and
share Lightroom's locks. Lightroom's files are only read as plain bytes and copied. SQLite opens the copies only.

A snapshot is taken like this:
1. Note the size and modified time of the database, copy it, then its change log (-wal), then check that the
   database didn't change meanwhile. If it did (Lightroom checkpointed), try again a few times, then report
   Lightroom busy. The -wal may change during its copy: with Lightroom open,
   Lightroom writes it every minute or so. That's safe, because SQLite ignores frames that fail their checksum,
   and a -wal restart can only follow a checkpoint, which changes the database and so forces a retry.
   quick_check on the settled copy is the backstop.
2. Settle the copy, which is ours: open it read-write so SQLite folds in the -wal, run quick_check, checkpoint, and
   switch it to a single file (journal_mode=DELETE). Check the format version.
3. Only a copy that passes replaces the current one. Readers open it with immutable=1.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path

CATALOG_NAME = "Managed Catalog.mcat"
PREVIEWS_NAME = "previews.db"
REUSE_SECONDS = 60          # a copy younger than this is reused without even looking at Lightroom's files
COPY_TRIES = 4
TRY_PAUSE = 0.5
KEEP_OLD = 0                # older snapshot folders kept besides the current one


class SnapshotError(Exception):
    """A plain-words reason the library can't be read right now."""


class LightroomBusy(SnapshotError):
    pass


class FormatChanged(SnapshotError):
    pass


@dataclass(frozen=True)
class Source:
    """One database in Lightroom's folder: where it is, what to call the copy, and the format it must have."""
    path: Path
    copy_name: str
    check_version: "callable"   # (sqlite3.Connection) -> str | None: the version found, or None if unknown
    optional: bool = False      # previews.db exists only while Lightroom is closed: carry the last copy over


def file_sig(path: Path) -> list[int] | None:
    try:
        st = path.stat()
    except FileNotFoundError:
        return None
    return [st.st_size, st.st_mtime_ns]


def sigs(db: Path) -> dict[str, list[int] | None]:
    """Size and time of a database and its side files. A -journal means a write is under way right now."""
    return {s: file_sig(Path(str(db) + s)) for s in ("", "-wal", "-journal")}


def _copy_plain(src: Path, dst: Path) -> None:
    """Byte copy that opens the source read only and nothing else (no metadata, no locks we hold afterwards)."""
    with open(src, "rb") as fin, open(dst, "wb") as fout:
        shutil.copyfileobj(fin, fout, 1 << 20)


def copy_consistent(db: Path, dest_dir: Path, copy_name: str, *, tries: int = COPY_TRIES,
                    pause: float = TRY_PAUSE) -> dict:
    """Copy a database and its -wal so that the database didn't change during the copy. Returns the signatures
    noted before the copy."""
    if not db.exists():
        raise SnapshotError(f"{db.name} isn't in Lightroom's folder.")
    for attempt in range(tries):
        before = sigs(db)
        if before["-journal"] is None:
            target = dest_dir / copy_name
            wal_target = dest_dir / (copy_name + "-wal")
            for p in (target, wal_target):
                p.unlink(missing_ok=True)
            try:
                _copy_plain(db, target)
                if before["-wal"] is not None:
                    _copy_plain(Path(str(db) + "-wal"), wal_target)
            except FileNotFoundError:
                pass    # the -wal went away mid-copy (Lightroom closed): the check below sees the change
            except PermissionError as e:
                raise SnapshotError(f"This computer didn't allow reading {db.name} ({e.strerror}). On a Mac, allow "
                                    "your MCP client in System Settings > Privacy & Security.") from e
            after = sigs(db)
            if after[""] == before[""] and after["-journal"] is None:
                return before
        if attempt + 1 < tries:
            time.sleep(pause)
    raise LightroomBusy("Lightroom is busy saving its library. Try again in a moment.")


def settle(copy: Path, check_version, expected: str) -> None:
    """Fold the -wal into our copy, check it, and make it one frozen file. Only ever called on our copy."""
    conn = sqlite3.connect(str(copy), isolation_level=None)
    try:
        ok = conn.execute("PRAGMA quick_check").fetchone()[0]
        if ok != "ok":
            raise SnapshotError(f"The copy of {copy.name} failed its check: {ok}")
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        mode = conn.execute("PRAGMA journal_mode=DELETE").fetchone()[0]
        if mode.lower() != "delete":
            raise SnapshotError(f"Couldn't settle the copy of {copy.name}.")
        found = check_version(conn)
    finally:
        conn.close()
    for s in ("-wal", "-shm"):
        Path(str(copy) + s).unlink(missing_ok=True)
    if found != expected:
        raise FormatChanged(
            f"Lightroom's {copy.name} format is {found or 'unknown'}, and this server knows {expected}. "
            "Lightroom may have been updated; the server needs a fix before it can read the library.")


def open_frozen(path: Path) -> sqlite3.Connection:
    """Open a settled copy for reading. immutable=1: no locks, no side files, no writes."""
    uri = Path(path).resolve().as_uri() + "?mode=ro&immutable=1"
    conn = sqlite3.connect(uri, uri=True, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


@dataclass
class Snapshot:
    folder: Path
    made_at: float
    sources: dict = field(default_factory=dict)   # copy_name -> signatures at copy time
    carried: list = field(default_factory=list)   # optional copies carried over from an earlier snapshot

    def path(self, copy_name: str) -> Path:
        return self.folder / copy_name

    @property
    def age(self) -> float:
        return time.time() - self.made_at


class SnapshotStore:
    """Keeps the current snapshot under the server's own folder and refreshes it when Lightroom has saved."""

    def __init__(self, root: Path, sources: list[Source], expected: dict[str, str]):
        self.root = Path(root)
        self.sources = sources
        self.expected = expected          # copy_name -> format version
        self.current: Snapshot | None = None
        self._on_swap = []                # callbacks to close connections to the old copy

    def on_swap(self, fn) -> None:
        self._on_swap.append(fn)

    # --- current snapshot ---------------------------------------------------------------------------------------

    def _load_latest(self) -> Snapshot | None:
        if not self.root.exists():
            return None
        best = None
        for d in self.root.iterdir():
            m = d / "snapshot.json"
            if d.is_dir() and m.exists():
                try:
                    info = json.loads(m.read_text("utf-8"))
                except (OSError, ValueError):
                    continue
                if all((d / s.copy_name).exists() for s in self.sources if not s.optional):
                    if best is None or info["made_at"] > best.made_at:
                        best = Snapshot(d, info["made_at"], info["sources"], info.get("carried", []))
        return best

    def _unchanged(self, snap: Snapshot) -> bool:
        return all(snap.sources.get(s.copy_name) == _jsonable(sigs(s.path)) for s in self.sources)

    def get(self, refresh: bool = False) -> Snapshot:
        """The snapshot to read. Copies again only when Lightroom saved since the last copy."""
        if self.current is None:
            self.current = self._load_latest()
        cur = self.current
        if cur is not None and not refresh and (cur.age < REUSE_SECONDS or self._unchanged(cur)):
            return cur
        try:
            fresh = self._take()
        except LightroomBusy:
            if cur is not None and not refresh:
                return cur                # an older good copy still answers; its age shows in Library status
            raise
        self._swap(fresh)
        return fresh

    def _take(self) -> Snapshot:
        self.root.mkdir(parents=True, exist_ok=True)
        folder = self.root / f"snap-{time.time_ns()}"
        work = folder.with_name(folder.name + ".partial")
        work.mkdir()
        try:
            copied, carried = {}, []
            for s in self.sources:
                if s.optional and not s.path.exists():
                    copied[s.copy_name] = _jsonable(sigs(s.path))       # all None: noted as missing
                    old = self.current.path(s.copy_name) if self.current else None
                    if old is not None and old.exists():
                        shutil.copyfile(old, work / s.copy_name)       # our own earlier copy, already settled
                        carried.append(s.copy_name)
                    continue
                copied[s.copy_name] = _jsonable(copy_consistent(s.path, work, s.copy_name))
                settle(work / s.copy_name, s.check_version, self.expected[s.copy_name])
            made_at = time.time()
            (work / "snapshot.json").write_text(json.dumps({"made_at": made_at, "sources": copied, "carried": carried}), "utf-8")
            work.rename(folder)
        except BaseException:
            shutil.rmtree(work, ignore_errors=True)
            raise
        return Snapshot(folder, made_at, copied, carried)

    def _swap(self, fresh: Snapshot) -> None:
        old = self.current
        self.current = fresh
        if old is not None and old.folder != fresh.folder:
            for fn in self._on_swap:
                fn()
        self.prune()

    def prune(self) -> None:
        """Remove older snapshot folders and failed partial ones. A folder Windows still holds open is left for later."""
        if not self.root.exists():
            return
        snaps = sorted((d for d in self.root.iterdir() if d.is_dir() and d.name.startswith("snap-")),
                       key=lambda d: d.name, reverse=True)
        keep = {self.current.folder.name} if self.current else set()
        kept_old = 0
        for d in snaps:
            if d.name in keep:
                continue
            if d.name.endswith(".partial"):
                shutil.rmtree(d, ignore_errors=True)
            elif kept_old < KEEP_OLD:
                kept_old += 1
            else:
                shutil.rmtree(d, ignore_errors=True)


def _jsonable(s: dict) -> dict:
    return {k: (list(v) if v is not None else None) for k, v in s.items()}
