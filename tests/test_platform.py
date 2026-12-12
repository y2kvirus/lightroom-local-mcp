"""Where the server looks on Windows and on a Mac, and filenames that a Mac writes differently."""

import unicodedata
from pathlib import Path

import pytest

from lrmcp import library
from lrmcp.exports import ExportIndex, export_state, stem_key
from lrmcp.library import Library, default_data_root, default_home, find_catalog_dir


@pytest.fixture
def clean_env(monkeypatch, tmp_path):
    for k in ("LRMCP_DATA_DIR", "LRMCP_HOME", "LOCALAPPDATA", "XDG_DATA_HOME"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "me"))
    return tmp_path / "me"


def test_mac_paths(clean_env):
    assert default_data_root("darwin") == clean_env / "Pictures" / "Lightroom Library.lrlibrary"
    assert default_home("darwin") == clean_env / "Library" / "Application Support" / "lightroom-local-mcp"


def test_windows_paths(clean_env, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(clean_env / "AppData" / "Local"))
    assert default_data_root("win32") == clean_env / "AppData" / "Local" / "Adobe" / "Lightroom CC" / "Data"
    assert default_home("win32") == clean_env / "AppData" / "Local" / "lightroom-local-mcp"


def test_settings_win_everywhere(clean_env, monkeypatch, tmp_path):
    monkeypatch.setenv("LRMCP_DATA_DIR", str(tmp_path / "moved"))
    monkeypatch.setenv("LRMCP_HOME", str(tmp_path / "mine"))
    for platform in ("darwin", "win32", "linux"):
        assert default_data_root(platform) == tmp_path / "moved"
        assert default_home(platform) == tmp_path / "mine"


def test_finds_the_catalog_and_only_the_catalog(lr):
    """A Mac library also holds profiles/<id>.mcat and user/; only <catalog id>/Managed Catalog.mcat counts."""
    assert find_catalog_dir(lr.data) == lr.dir


def test_previews_from_either_computer(lr, lib):
    """previews.db paths are rebuilt under this library, whichever computer wrote them."""
    lib.status()
    got = dict(lib.renditions(lr.ids["pick5"]))
    assert got[640] == lr.dir / "previews" / "aa" / "aa640"
    assert lib.renditions(lr.ids["zero"]) == []      # a path that climbs out of previews is refused


@pytest.mark.parametrize("recorded", [
    "/Users/a/Pictures/Lightroom Library.lrlibrary/x/previews/ab/abc",
    "C:\\Users\\a\\AppData\\Local\\Adobe\\Lightroom CC\\Data\\x\\previews\\ab\\abc",
    "/Volumes/Photos/Lightroom Library.lrlibrary/x/previews/ab/abc",
])
def test_local_preview_paths(lr, lib, recorded):
    lib.status()
    assert lib._local_preview(recorded) == lr.dir / "previews" / "ab" / "abc"


def test_accented_names_match_however_they_are_spelled(tmp_path):
    composed = "Café_0001.jpg"
    decomposed = unicodedata.normalize("NFD", composed)
    assert composed != decomposed
    assert stem_key(composed) == stem_key(decomposed) == stem_key("CAFÉ_0001-2.JPG")
    d = tmp_path / "Export"
    d.mkdir()
    (d / decomposed).write_bytes(b"")
    idx = ExportIndex(d).by_key()
    assert export_state(stem_key(composed), None, idx) == "yes"


def test_missing_library_says_how_to_point_to_it(tmp_path):
    lib = Library(tmp_path / "nowhere", tmp_path / "home")
    with pytest.raises(library.SnapshotError, match="LRMCP_DATA_DIR"):
        lib.status()


def test_empty_change_log_after_quitting_is_not_open(lr, tmp_path):
    """A Mac leaves an empty -wal beside the catalog after Lightroom quits, and previews.db is back."""
    (lr.dir / "Managed Catalog.mcat-wal").write_bytes(b"")
    lib = Library(lr.data, tmp_path / "home2")
    assert lib.status()["lightroom_open"] is False
    lr.previews_db.unlink()                          # previews.db gone: Lightroom is running
    assert lib.status(refresh=True)["lightroom_open"] is True
