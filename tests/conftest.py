import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from fakelr import FakeLightroom  # noqa: E402


@pytest.fixture(params=["windows", "mac"])
def lr(request, tmp_path):
    """Every test runs against both layouts: Windows' Data folder and a Mac's Lightroom Library.lrlibrary."""
    return FakeLightroom(tmp_path / "lightroom", request.param)


@pytest.fixture
def export_dir(tmp_path):
    d = tmp_path / "Export"
    d.mkdir()
    return d


@pytest.fixture
def lib(lr, tmp_path, export_dir):
    from lrmcp.library import Library
    return Library(lr.data, tmp_path / "home", export_dir)
