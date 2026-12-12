"""Read Lightroom's catalog from our settled snapshot copy.

Format (Managed Catalog.mcat, schemaVersion 1.2): a CouchDB-like store. `docs` has one row per record (type,
subtype, deleted, winningRevSequence); `revs.content` holds the record as MessagePack. Records used here:
- asset/image and asset/video: the photos and videos. asset/person (people) is never read.
- album/collection (albums with photos), album/collection_set (folders), album/smart (rules only).
- album_asset: one link between an album and a photo.
- version/edit (saved edit versions) and deleted records are never counted as photos.

Privacy: flags and stars are stored under the Adobe account id; only the values
are read, never the key. Face regions (xmp mwg-rs), camera serial numbers, people, the album's story author and
the device names are never copied into a Photo.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

import msgpack

from .exports import parse_time, stem_key

CATALOG_VERSION = "1.2"
PREVIEWS_VERSION = "1.04"
SUBSCORES = ("lighting", "harmony", "balancing", "symmetry", "dof", "emphasis", "content", "vivid", "repetition", "rot")
SUBSCORE_NAMES = {
    "lighting": "lighting", "harmony": "color harmony", "balancing": "balance", "symmetry": "symmetry",
    "dof": "depth of field", "emphasis": "emphasis", "content": "content", "vivid": "vivid color",
    "repetition": "repetition", "rot": "rule of thirds",
}


def schema_version(conn: sqlite3.Connection) -> str | None:
    try:
        row = conn.execute("SELECT currentVersion FROM schemaVersion").fetchone()
    except sqlite3.DatabaseError:
        return None
    return str(row[0]) if row else None


def _ratio(v) -> float | None:
    if isinstance(v, (list, tuple)) and len(v) == 2 and v[1]:
        return v[0] / v[1]
    if isinstance(v, (int, float)):
        return float(v)
    return None


def _latest(entries: dict | None, key: str):
    """The newest value among per-account entries ({account: {date, key}}), without ever using the account."""
    if not isinstance(entries, dict):
        return None, None
    best = None
    for v in entries.values():
        if isinstance(v, dict) and key in v and (best is None or str(v.get("date", "")) > str(best.get("date", ""))):
            best = v
    return (best.get(key), best.get("date")) if best else (None, None)


def camera_name(make: str | None, model: str | None) -> str | None:
    """Lightroom's camera name: 'NIKON D750', 'Apple iPhone 12 Pro Max'."""
    if not model:
        return make or None
    if make and not model.upper().startswith(make.split()[0].upper()):
        return f"{make} {model}"
    return model


@dataclass
class Photo:
    id: int                       # the catalog's local record number (docs.localDocId)
    kind: str                     # image or video
    file_name: str
    stem: str
    taken: str | None             # YYYY-MM-DDTHH:MM:SS, the camera's own time
    day: str | None
    camera: str | None
    lens: str | None
    exposure: dict
    flag: str | None              # pick, reject or None
    stars: int | None             # 1 to 5, or None
    edited: bool
    score: int | None
    subscores: dict
    changed: str | None           # last time it was edited, flagged or rated (UTC)
    copy_group: str | None
    settings_sha: str | None
    width: int | None
    height: int | None
    extension: str
    albums: list = field(default_factory=list)

    @property
    def orientation(self) -> str | None:
        if not self.width or not self.height:
            return None
        if self.width == self.height:
            return "square"
        return "horizontal" if self.width > self.height else "vertical"


def is_edited(develop: dict) -> bool:
    """Design rule: edited when Lightroom marks it changed from defaults, or the mark is missing and it has an
    edit time (develop.userUpdated)."""
    f = develop.get("fromDefaults")
    if f is None:
        return "userUpdated" in develop
    return f is False


def photo_from(local_id: int, kind: str, o: dict) -> Photo:
    xmp = o.get("xmp") or {}
    tiff, exif, aux = xmp.get("tiff") or {}, xmp.get("exif") or {}, xmp.get("aux") or {}
    dev = o.get("develop") or {}
    imp = o.get("importSource") or {}
    name = imp.get("fileName") or ""
    taken = parse_time(o.get("captureDate") or exif.get("DateTimeOriginal"))
    flag, flag_at = _latest(o.get("reviews"), "flag")
    stars, stars_at = _latest(o.get("ratings"), "rating")
    aes = o.get("aesthetics") or {}
    changed = max((t for t in (dev.get("userUpdated"), flag_at, stars_at, o.get("changedAtTime")) if t),
                  default=None)
    exposure = {}
    t = _ratio(exif.get("ExposureTime"))
    if t:
        exposure["shutter"] = f"1/{round(1 / t)} s" if t < 1 else f"{t:g} s"
    fn = _ratio(exif.get("FNumber"))
    if fn:
        exposure["aperture"] = f"f/{fn:g}"
    iso = exif.get("ISOSpeedRatings")
    if isinstance(iso, list):
        iso = iso[0] if iso else None
    if iso:
        exposure["iso"] = int(iso)
    fl = _ratio(exif.get("FocalLength"))
    if fl:
        exposure["focal_length"] = f"{fl:g} mm"
    # Both sizes are already turned the way the photo shows (checked against previews).
    w, h = dev.get("croppedWidth") or imp.get("originalWidth"), dev.get("croppedHeight") or imp.get("originalHeight")
    return Photo(
        id=int(local_id), kind=kind, file_name=name, stem=stem_key(name), taken=taken,
        day=taken[:10] if taken else None,
        camera=camera_name(tiff.get("Make"), tiff.get("Model")), lens=aux.get("Lens"),
        exposure=exposure,
        flag=flag if flag in ("pick", "reject") else None,
        stars=int(stars) if isinstance(stars, (int, float)) and stars >= 1 else None,
        edited=is_edited(dev) if kind == "image" else False,
        score=aes.get("score"), subscores={SUBSCORE_NAMES[k]: aes[k] for k in SUBSCORES if k in aes},
        changed=changed, copy_group=(o.get("copy") or {}).get("copy_id"),
        settings_sha=((dev.get("xmpCameraRaw") or {}).get("sha256")),
        width=w, height=h, extension=(name.rsplit(".", 1)[-1].lower() if "." in name else ""),
    )


@dataclass
class Album:
    id: int
    doc_id: str
    name: str
    kind: str                     # album, folder or smart
    parent: str | None            # doc id of the folder it's in
    hidden: bool
    rules: dict | None = None
    photo_ids: list = field(default_factory=list)


class Catalog:
    """Everything the tools need, read once per snapshot. Holds no connection after loading."""

    def __init__(self, catalog_path: Path):
        conn = sqlite3.connect(Path(catalog_path).resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
        try:
            self._load(conn)
        finally:
            conn.close()

    def _rows(self, conn, where: str, args=()):
        q = ("SELECT d.localDocId, d.fullDocId, d.type, d.subtype, CAST(r.content AS BLOB) FROM docs d "
             "JOIN revs r ON r.sequence = d.winningRevSequence WHERE d.deleted = 0 AND " + where)
        for local_id, doc_id, typ, sub, blob in conn.execute(q, args):
            try:
                yield local_id, doc_id, typ, sub, msgpack.unpackb(blob, raw=False, strict_map_key=False)
            except Exception:
                continue

    def _load(self, conn) -> None:
        self.photos: dict[int, Photo] = {}
        by_doc: dict[str, int] = {}
        for local_id, doc_id, _t, sub, o in self._rows(conn, "d.type = 'asset' AND d.subtype IN ('image', 'video')"):
            p = photo_from(local_id, sub, o)
            self.photos[p.id] = p
            by_doc[doc_id] = p.id
        self.albums: dict[str, Album] = {}
        for local_id, doc_id, _t, sub, o in self._rows(conn, "d.type = 'album'"):
            kind = {"collection": "album", "collection_set": "folder", "smart": "smart"}.get(sub)
            if not kind:
                continue
            self.albums[doc_id] = Album(
                id=int(local_id), doc_id=doc_id, name=str(o.get("name") or "Untitled"), kind=kind,
                parent=(o.get("parent") or {}).get("id"), hidden=bool(o.get("hideInOrganize")),
                rules=o.get("predicates") if kind == "smart" else None)
        for _l, _d, _t, _s, o in self._rows(conn, "d.type = 'album_asset'"):
            a = self.albums.get((o.get("album") or {}).get("id"))
            pid = by_doc.get((o.get("asset") or {}).get("id"))
            if a and pid is not None and a.kind == "album":
                a.photo_ids.append(pid)
                self.photos[pid].albums.append(a.name)
        self.copies: dict[str, list[int]] = {}
        for p in self.photos.values():
            if p.copy_group:
                self.copies.setdefault(p.copy_group, []).append(p.id)

    # --- helpers for tools ---------------------------------------------------------------------------------------

    def images(self) -> list[Photo]:
        return [p for p in self.photos.values() if p.kind == "image"]

    def album_by_name(self, name: str) -> Album | None:
        want = name.strip().lower()
        for a in self.albums.values():
            if a.name.lower() == want and a.kind != "folder":
                return a
        return None

    def other_copies(self, p: Photo) -> list[Photo]:
        if not p.copy_group:
            return []
        return [self.photos[i] for i in self.copies.get(p.copy_group, []) if i != p.id]


# --- smart albums ---------------------------------------------------------------------------------------------

class UnknownRule(Exception):
    pass


def _match_term(p: Photo, cls: str, term: dict) -> bool:
    op, value = term.get("op"), term.get("value")
    if cls == "camera":
        got = (p.camera or "").lower()
        want = str(value).lower()
        if op == "is":
            return got == want
        if op == "is_not":
            return got != want
        if op == "contains":
            return want in got
    elif cls == "extension":
        if op == "is":
            return p.extension == str(value).lower() or (str(value).lower() == "jpg" and p.extension == "jpeg")
        if op == "is_not":
            return p.extension != str(value).lower()
    elif cls == "orientation":
        if op == "is":
            return p.orientation == value
        if op == "is_not":
            return p.orientation != value
    elif cls == "edited":
        if op == "is":
            return p.edited == bool(value)
    elif cls == "rating":
        s = p.stars or 0
        ops = {"is": s == value, "is_not": s != value, "is_greater_equal": s >= value,
               "is_less_equal": s <= value, "is_greater": s > value, "is_less": s < value}
        if op in ops and isinstance(value, (int, float)):
            return ops[op]
    elif cls == "flag":
        flag = {"pick": "picked", "reject": "rejected", None: "unflagged"}[p.flag]
        if op == "is":
            return flag == value
        if op == "is_not":
            return flag != value
    raise UnknownRule(f"{cls} {op}")


def matches(p: Photo, rule: dict) -> bool:
    """Evaluate a smart album rule. Raises UnknownRule for anything this server doesn't know."""
    if not isinstance(rule, dict):
        raise UnknownRule("rule")
    cls = rule.get("class")
    terms = rule.get("terms")
    if cls in ("and", "or"):
        if not isinstance(terms, list):
            raise UnknownRule(cls)
        results = (matches(p, t) for t in terms)
        return all(results) if cls == "and" else any(results)
    if isinstance(terms, dict):
        return _match_term(p, cls, terms)
    raise UnknownRule(str(cls))


def describe_rule(rule: dict) -> str:
    """A smart album rule in plain words, for when it can't be worked out."""
    if not isinstance(rule, dict):
        return "an unknown rule"
    cls, terms = rule.get("class"), rule.get("terms")
    if cls in ("and", "or") and isinstance(terms, list):
        return f" {cls} ".join(describe_rule(t) for t in terms)
    if isinstance(terms, dict):
        shown = terms.get("display_name", terms.get("value"))
        return f"{cls} {str(terms.get('op', '')).replace('_', ' ')} {shown}"
    return str(cls)


def smart_members(cat: Catalog, album: Album) -> list[Photo]:
    return [p for p in cat.images() if matches(p, album.rules or {})]
