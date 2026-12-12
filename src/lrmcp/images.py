"""Choose and read a preview JPEG for Show photo.

previews.db (our snapshot copy) lists each preview file with its photo and long side. The JPEGs themselves are
plain files in Lightroom's previews folder and are read in place, read only. A path that would lead outside the
catalog folder is refused.

Sizes are uneven: in a real library, nearly every photo has 320, under half have 640, fewer have 2048.
Normal: 640 if there is one, else a larger one scaled down to 640, else 320. Large: 2048, else a larger one scaled
down, else the largest there is. The answer says which size came back.
"""

from __future__ import annotations

import io
from pathlib import Path

NORMAL = 640
LARGE = 2048


def choose(renditions: list[tuple[int, Path]], large: bool = False) -> list[tuple[int, Path, int]]:
    """Previews to try, best first: (source long side, path, size to return). Empty when there's none."""
    have = sorted({(int(ls), p) for ls, p in renditions if ls})
    want = LARGE if large else NORMAL
    exact = [(ls, p, want) for ls, p in have if ls == want]
    bigger = [(ls, p, want) for ls, p in have if ls > want]            # smallest larger one first
    smaller = [(ls, p, ls) for ls, p in reversed(have) if ls < want]   # then the largest smaller one
    return exact + bigger + smaller


def inside(path: Path, root: Path) -> bool:
    try:
        Path(path).resolve().relative_to(Path(root).resolve())
        return True
    except ValueError:
        return False


def render(path: Path, size: int, quality: int = 85) -> tuple[bytes, tuple[int, int]]:
    """The JPEG at `path`, scaled so its long side is at most `size`. Returns bytes and (width, height).

    Always re-encoded, so no metadata inside Lightroom's preview (EXIF, XMP) leaves with the picture.
    """
    from PIL import Image
    with open(path, "rb") as f:
        data = f.read()
    with Image.open(io.BytesIO(data)) as im:
        icc = im.info.get("icc_profile")      # the color profile stays, so colors look as they do in Lightroom
        im = im.convert("RGB")
        if max(im.size) > size:
            im.thumbnail((size, size), Image.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=quality, **({"icc_profile": icc} if icc else {}))
        return buf.getvalue(), im.size
