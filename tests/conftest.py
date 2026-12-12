import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from fakelr import FakeLightroom  # noqa: E402


@pytest.fixture
def lr(tmp_path):
    return FakeLightroom(tmp_path / "lightroom")


@pytest.fixture
def export_dir(tmp_path):
    d = tmp_path / "Export"
    d.mkdir()
    return d


@pytest.fixture
def lib(lr, tmp_path, export_dir):
    from lrmcp.library import Library
    return Library(lr.data, tmp_path / "home", export_dir)
