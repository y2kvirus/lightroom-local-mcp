"""The snapshot rules: only copies are opened, and only a copy that passes its checks is used."""

import sqlite3

import msgpack
import pytest

from lrmcp import snapshot
from lrmcp.library import Library
from lrmcp.snapshot import FormatChanged, LightroomBusy, SnapshotError


def test_never_opens_lightroom_files_with_sqlite(lr, lib, monkeypatch):
    """Only plain file copies touch Lightroom's folder; SQLite opens only our copies."""
    opened = []
    real = sqlite3.connect

    def spy(database, *a, **k):
        opened.append(str(database))
        return real(database, *a, **k)

    monkeypatch.setattr(sqlite3, "connect", spy)
    before = lr.snapshot_of_files()
    lib.status()
    lib.albums()
    lib.find(flag="pick")
    lib.details(lr.ids["pick5"])
    lib.edit_settings(lr.ids["pick5"])
    lib.show([lr.ids["pick5"], lr.ids["pick"]])
    lib.status(refresh=True)
    assert opened, "the spy saw no connections at all"
    data = str(lr.data.resolve())
    assert not [p for p in opened if data in p], opened
    assert lr.snapshot_of_files() == before, "something in Lightroom's folder changed"


def test_copies_the_change_log_while_lightroom_is_open(lr, tmp_path):
    """A change that sits only in the -wal (Lightroom open, not checkpointed) must show in the snapshot."""
    conn = lr.connect()
    conn.execute("PRAGMA wal_autocheckpoint=0")
    row = conn.execute("SELECT r.sequence, r.content FROM docs d JOIN revs r ON r.sequence = d.winningRevSequence "
                       "WHERE d.localDocId = ?", (lr.ids["reject"],)).fetchone()
    o = msgpack.unpackb(row[1], raw=False)
    o["reviews"] = {"x": {"date": "2026-12-01T00:00:00Z", "flag": "pick"}}
    conn.execute("UPDATE revs SET content = ? WHERE sequence = ?", (msgpack.packb(o), row[0]))
    assert (lr.dir / "Managed Catalog.mcat-wal").stat().st_size > 0
    lib = Library(lr.data, tmp_path / "home2", tmp_path / "none")
    assert lib.status()["picks"] == 3
    assert lib.status()["lightroom_open"] is True
    snap_dir = lib._snap.folder
    assert not (snap_dir / "catalog.mcat-wal").exists()     # settled into one file
    conn.close()


def test_torn_copy_is_retried(lr, tmp_path, monkeypatch):
    real = snapshot._copy_plain
    calls = {"n": 0}

    def tearing(src, dst):
        real(src, dst)
        calls["n"] += 1
        if calls["n"] == 1:      # Lightroom saves during the first copy
            src.touch()
            with open(src, "ab"):
                pass
            import os, time
            os.utime(src, ns=(time.time_ns(), time.time_ns() + 5_000_000_000))

    monkeypatch.setattr(snapshot, "_copy_plain", tearing)
    monkeypatch.setattr(snapshot, "TRY_PAUSE", 0)
    lib = Library(lr.data, tmp_path / "home", tmp_path / "none")
    assert lib.status()["photos"] == 7
    assert calls["n"] > 2


def test_busy_keeps_the_last_good_copy(lr, tmp_path, monkeypatch):
    lib = Library(lr.data, tmp_path / "home", tmp_path / "none")
    assert lib.status()["photos"] == 7
    good = lib._snap.folder
    monkeypatch.setattr(snapshot, "REUSE_SECONDS", 0)
    monkeypatch.setattr(snapshot, "TRY_PAUSE", 0)
    monkeypatch.setattr(snapshot, "sigs", lambda db, _n=iter(range(10**6)): {"": [next(_n), 0], "-wal": None,
                                                                              "-journal": None})
    assert lib.status()["photos"] == 7          # changed but busy: the older good copy answers
    assert lib._snap.folder == good
    with pytest.raises(LightroomBusy):
        lib.status(refresh=True)                # an asked-for refresh says Lightroom is busy
    assert good.exists()


def test_new_format_stops_and_keeps_old_copy(lr, tmp_path, monkeypatch):
    lib = Library(lr.data, tmp_path / "home", tmp_path / "none")
    lib.status()
    good = lib._snap.folder
    conn = lr.connect()
    conn.execute("UPDATE schemaVersion SET currentVersion = '1.3'")
    conn.close()
    with pytest.raises(FormatChanged, match="1.3"):
        lib.status(refresh=True)
    assert good.exists()
    assert not [d for d in (tmp_path / "home" / "snapshots").iterdir() if d.name.endswith(".partial")]


def test_reuses_a_fresh_copy_and_recopies_after_a_save(lr, tmp_path, monkeypatch):
    copies = []
    real = snapshot.copy_consistent
    monkeypatch.setattr(snapshot, "copy_consistent", lambda *a, **k: copies.append(a[0].name) or real(*a, **k))
    lib = Library(lr.data, tmp_path / "home", tmp_path / "none")
    lib.status()
    lib.status()
    assert len(copies) == 2                       # catalog and previews.db, once
    monkeypatch.setattr(snapshot, "REUSE_SECONDS", 0)
    lib.status()
    assert len(copies) == 2                       # nothing changed: no copy
    conn = lr.connect()
    conn.execute("INSERT INTO localDocs VALUES ('lightroom-saved', x'00')")
    conn.close()
    first = lib._snap.folder
    lib.status()
    assert len(copies) == 4
    assert not first.exists()                     # the old copy is removed after the swap


def test_two_catalog_folders_stop(lr, tmp_path):
    other = lr.data / ("9" * 32)
    other.mkdir()
    (other / "Managed Catalog.mcat").write_bytes(b"")
    lib = Library(lr.data, tmp_path / "home", tmp_path / "none")
    with pytest.raises(SnapshotError, match="more than one"):
        lib.status()


def test_no_lightroom_folder(tmp_path):
    lib = Library(tmp_path / "missing", tmp_path / "home", tmp_path / "none")
    with pytest.raises(SnapshotError):
        lib.status()


def test_change_log_written_during_copy_is_fine(lr, tmp_path, monkeypatch):
    """Lightroom writes the -wal every minute or so while open; only a change to the catalog itself forces a retry."""
    conn = lr.connect()
    conn.execute("PRAGMA wal_autocheckpoint=0")
    conn.execute("INSERT INTO localDocs VALUES ('open', x'00')")
    real = snapshot._copy_plain
    calls = []

    def busy_wal(src, dst):
        real(src, dst)
        calls.append(src.name)
        if src.name.endswith("-wal"):
            conn.execute("INSERT INTO localDocs VALUES (?, x'00')", (f"w{len(calls)}",))

    monkeypatch.setattr(snapshot, "_copy_plain", busy_wal)
    lib = Library(lr.data, tmp_path / "home", tmp_path / "none")
    assert lib.status()["photos"] == 7
    assert calls.count("Managed Catalog.mcat") == 1
    conn.close()


def test_preview_list_while_lightroom_is_open(lr, tmp_path, monkeypatch):
    """previews.db is gone while Lightroom is open: the last copy is carried over; with none, Show photo says why."""
    lib = Library(lr.data, tmp_path / "home", tmp_path / "none")
    assert lib.status()["preview_list"] == "current"
    saved = lr.previews_db.read_bytes()
    lr.previews_db.unlink()                                   # Lightroom opened
    lib.status(refresh=True)
    assert lib.status()["preview_list"] == "from the last time Lightroom closed"
    info, data = lib.show([lr.ids["pick5"]])[0]
    assert data and info["size"] == "640 × 427"
    fresh = Library(lr.data, tmp_path / "home-new", tmp_path / "none")
    assert fresh.status()["preview_list"] == "missing"
    info, data = fresh.show([lr.ids["pick5"]])[0]
    assert data is None and "close Lightroom once" in info["error"]
    lr.previews_db.write_bytes(saved)


def test_parallel_calls_during_refresh(lr, tmp_path, monkeypatch):
    """Claude calls tools in parallel; a snapshot swap must not close the previews list under another call."""
    import threading
    import time
    monkeypatch.setattr(snapshot, "REUSE_SECONDS", 0)
    lib = Library(lr.data, tmp_path / "home", tmp_path / "none")
    lib.status()
    errors = []
    real_conn = Library._preview_conn

    class Slow:                       # widen the window between taking the connection and using it
        def __init__(self, conn):
            self.conn = conn

        def execute(self, *a):
            time.sleep(0.02)
            return self.conn.execute(*a)

    monkeypatch.setattr(Library, "_preview_conn", lambda self: (lambda c: c and Slow(c))(real_conn(self)))

    def saver():
        for i in range(15):
            conn = lr.connect()
            conn.execute("INSERT INTO localDocs VALUES (?, x'00')", (f"s{i}",))
            conn.close()
            try:
                lib.status()
            except Exception as e:  # noqa: BLE001
                errors.append(e)

    def viewer():
        for _ in range(40):
            try:
                for info, data in lib.show([lr.ids["pick5"], lr.ids["pick"]]):
                    assert data, info
            except Exception as e:  # noqa: BLE001
                errors.append(e)

    threads = [threading.Thread(target=saver)] + [threading.Thread(target=viewer) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors, errors[:3]
