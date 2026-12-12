"""A small made-up Lightroom library in the same shape as the real one (never anyone's real data).

It plants private values (an account id, a serial number, a face name, a person, a story author, a device name)
so tests can check that no tool ever returns them.
"""

from __future__ import annotations

import io
import sqlite3
from pathlib import Path

import msgpack
from PIL import Image

ACCOUNT = "acct0fake0account0id0000000000ff"
SECRETS = [ACCOUNT, "SERIAL-998877", "Face Person Name", "Person Record Name", "Story Author Name", "FakePC {device}"]
CAT_ID = "0123456789abcdef0123456789abcdef"

SETTINGS_DEFAULT = """<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
<rdf:Description rdf:about="" xmlns:crs="http://ns.adobe.com/camera-raw-settings/1.0/"
 crs:CameraProfile="Adobe Standard" crs:WhiteBalance="As Shot" crs:Exposure2012="0.00" crs:Contrast2012="0"
 crs:Sharpness="40" crs:ColorNoiseReduction="25" crs:HasCrop="False">
<crs:ToneCurvePV2012><rdf:Seq><rdf:li>0, 0</rdf:li><rdf:li>255, 255</rdf:li></rdf:Seq></crs:ToneCurvePV2012>
<crs:Look><rdf:Description crs:Name="Adobe Color"><crs:Parameters><rdf:Description crs:Contrast2012="+33"/>
</crs:Parameters></rdf:Description></crs:Look>
</rdf:Description></rdf:RDF></x:xmpmeta>"""

SETTINGS_EDITED = """<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
<rdf:Description rdf:about="" xmlns:crs="http://ns.adobe.com/camera-raw-settings/1.0/"
 crs:CameraProfile="Adobe Standard" crs:WhiteBalance="Custom" crs:Temperature="4800" crs:Tint="+6"
 crs:Exposure2012="-0.70" crs:Highlights2012="-72" crs:Shadows2012="+34" crs:Texture="-25" crs:Vibrance="+14"
 crs:HueAdjustmentOrange="+7" crs:SaturationAdjustmentGreen="-13" crs:ColorGradeMidtoneHue="15"
 crs:ColorGradeMidtoneSat="41" crs:PostCropVignetteAmount="-12" crs:Sharpness="40" crs:HasCrop="True"
 crs:CropLeft="0.1" crs:CropTop="0" crs:CropRight="0.9" crs:CropBottom="1" crs:CropAngle="1.5"
 crs:CameraModelRestriction="SERIAL-998877">
<crs:ToneCurvePV2012><rdf:Seq><rdf:li>0, 12</rdf:li><rdf:li>255, 245</rdf:li></rdf:Seq></crs:ToneCurvePV2012>
<crs:MaskGroupBasedCorrections><rdf:Seq><rdf:li><rdf:Description crs:CorrectionName="Face Person Name"/></rdf:li>
<rdf:li><rdf:Description crs:CorrectionName="Sky"/></rdf:li></rdf:Seq></crs:MaskGroupBasedCorrections>
</rdf:Description></rdf:RDF></x:xmpmeta>"""

SHA_DEFAULT = "a" * 64
SHA_EDITED = "b" * 64


def jpeg(w: int, h: int, color=(120, 130, 140)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, "JPEG")
    return buf.getvalue()


def image(name, taken, *, flag=None, stars=None, from_defaults=True, user_updated=None, score=60, model="NIKON D750",
          size=(6016, 4016), sha=SHA_DEFAULT, copy_id=None, faces=False):
    o = {
        "type": "asset", "subtype": "image", "captureDate": taken, "userCreated": "2026-01-01T00:00:00Z",
        "userUpdated": "2026-01-01T00:00:00Z",
        "develop": {"croppedWidth": size[0], "croppedHeight": size[1], "userOrientation": 1,
                    "device": SECRETS[5], "xmpCameraRaw": {"sha256": sha}},
        "importSource": {"fileName": name, "originalWidth": size[0], "originalHeight": size[1],
                         "importedOnDevice": SECRETS[5]},
        "aesthetics": {"score": score, "lighting": 10, "harmony": 20, "dof": -3},
        "xmp": {"tiff": {"Make": "NIKON CORPORATION", "Model": model},
                "exif": {"DateTimeOriginal": taken, "ExposureTime": [1, 200], "FNumber": [8, 1],
                         "ISOSpeedRatings": 400, "FocalLength": [50, 1]},
                "aux": {"Lens": "50mm f/1.8", "SerialNumber": SECRETS[1]}},
    }
    if from_defaults is not None:
        o["develop"]["fromDefaults"] = from_defaults
    if user_updated:
        o["develop"]["userUpdated"] = user_updated
    if flag:
        o["reviews"] = {ACCOUNT: {"date": "2026-02-01T00:00:00Z", "flag": flag}}
    if stars is not None:
        o["ratings"] = {ACCOUNT: {"date": "2026-02-02T00:00:00Z", "rating": stars}}
    if copy_id:
        o["copy"] = {"copy_id": copy_id}
    if faces:
        o["xmp"]["mwg-rs"] = {"Regions": {"RegionList": [{"Name": SECRETS[2]}]}}
    return o


class FakeLightroom:
    """Builds a library folder with a WAL-mode catalog, previews.db, settings and preview files, laid out as on
    Windows (Data\\<catalog id>\\) or on a Mac (Lightroom Library.lrlibrary/<catalog id>/, beside the profiles and
    user folders a Mac library also has)."""

    def __init__(self, root: Path, style: str = "windows"):
        self.style = style
        self.data = root / ("Lightroom Library.lrlibrary" if style == "mac" else "Data")
        self.dir = self.data / CAT_ID
        (self.dir / "settings").mkdir(parents=True)
        (self.dir / "previews").mkdir()
        if style == "mac":
            # Other databases a Mac library keeps beside the catalog folder; none is the catalog.
            (self.data / "profiles").mkdir()
            (self.data / "profiles" / ("f" * 32 + ".mcat")).write_bytes(b"not the catalog")
            (self.data / "user").mkdir()
            (self.data / "user" / "FileManagementSettings.lrpref").write_bytes(b"not read")
        self.catalog = self.dir / "Managed Catalog.mcat"
        self.previews_db = self.dir / "previews.db"
        self._seq = 0
        self.ids: dict[str, int] = {}
        self._build()

    # catalog -----------------------------------------------------------------------------------------------------

    def connect(self) -> sqlite3.Connection:
        """Fake Lightroom's own connection (only the fake writer uses SQLite on these files)."""
        return sqlite3.connect(str(self.catalog), isolation_level=None)

    def add(self, conn, doc_id, typ, sub, content, deleted=0, local_id=None):
        cur = conn.execute("INSERT INTO docs(localDocId, fullDocId, deleted, type, subtype) VALUES (?,?,?,?,?)",
                           (local_id, doc_id, deleted, typ, sub))
        lid = cur.lastrowid
        r = conn.execute("INSERT INTO revs(localDocId, revId, current, content) VALUES (?,?,1,?)",
                         (lid, "1-x", msgpack.packb(content)))
        conn.execute("UPDATE docs SET winningRevSequence=?, mostRecentRevSequence=? WHERE localDocId=?",
                     (r.lastrowid, r.lastrowid, lid))
        return lid

    def _build(self):
        conn = self.connect()
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript("""
            CREATE TABLE docs(localDocId INTEGER PRIMARY KEY, fullDocId TEXT UNIQUE NOT NULL, winningRevSequence INTEGER,
              mostRecentRevSequence INTEGER, deleted BOOLEAN DEFAULT 0, hasConflicts BOOLEAN DEFAULT 0, annotation BLOB,
              spaceId TEXT, type TEXT, subtype TEXT);
            CREATE TABLE revs(sequence INTEGER PRIMARY KEY AUTOINCREMENT, localDocId INTEGER NOT NULL, revId TEXT NOT NULL,
              parentRevSequence INTEGER, current BOOLEAN, deleted BOOLEAN DEFAULT 0, content BLOB);
            CREATE TABLE localDocs(name TEXT UNIQUE NOT NULL, content BLOB);
            CREATE TABLE labels(localDocId INTEGER, revSequence INTEGER, name STRING);
            CREATE TABLE schemaVersion(currentVersion, backwardCompatibleToVersion);
            INSERT INTO schemaVersion VALUES ('1.2', '1.2');
        """)
        A = self.add
        ids = self.ids
        ids["pick5"] = A(conn, "p" * 31 + "1", "asset", "image",
                         image("DSC_0001.NEF", "2026-11-03T17:04:12.34", flag="pick", stars=5, from_defaults=False,
                               user_updated="2026-11-04T00:00:00Z", score=91, sha=SHA_EDITED, faces=True))
        ids["pick"] = A(conn, "p" * 31 + "2", "asset", "image",
                        image("DSC_0002.NEF", "2026-11-03T17:05:00", flag="pick", score=70, size=(4016, 6016)))
        ids["reject"] = A(conn, "p" * 31 + "3", "asset", "image",
                          image("DSC_0003.NEF", "2026-11-02T10:00:00", flag="reject", score=30))
        ids["zero"] = A(conn, "p" * 31 + "4", "asset", "image",
                        image("DSC_0004.NEF", "2026-11-02T10:01:00", stars=0, from_defaults=None, score=50))
        ids["nomark_edit"] = A(conn, "p" * 31 + "5", "asset", "image",
                               image("DSC_0005.NEF", "2026-11-02T10:02:00", from_defaults=None,
                                     user_updated="2026-11-05T00:00:00Z", score=55))
        # Same file name as pick5, taken years earlier (camera counter wrapped), and a Lightroom copy of it.
        ids["old_twin"] = A(conn, "p" * 31 + "6", "asset", "image",
                            image("DSC_0001.NEF", "2023-05-01T09:00:00", score=40, model="NIKON D7200",
                                  copy_id="c" * 32))
        ids["copy"] = A(conn, "p" * 31 + "7", "asset", "image",
                        image("DSC_0001.NEF", "2023-05-01T09:00:00", score=40, model="NIKON D7200",
                              copy_id="c" * 32))
        A(conn, "d" * 32, "asset", "image", image("DSC_9999.NEF", "2026-11-03T00:00:00"), deleted=1)
        A(conn, "v" * 32, "version", "edit", {"type": "version", "asset": {"id": "p" * 31 + "1"}})
        A(conn, "e" * 32, "asset", "person", {"type": "asset", "subtype": "person", "name": SECRETS[3]})
        A(conn, "m" * 32, "asset", "video", {"type": "asset", "subtype": "video", "captureDate": "2026-11-03T12:00:00",
                                              "importSource": {"fileName": "IMG_0001.MOV"}, "xmp": {}})
        folder = "f" * 32
        A(conn, folder, "album", "collection_set", {"type": "album", "subtype": "collection_set", "name": "Cameras"})
        album = "a" * 32
        A(conn, album, "album", "collection", {"type": "album", "subtype": "collection", "name": "Best of 2026",
                                                "story": {"author": SECRETS[4]}})
        for i, key in enumerate(("pick5", "pick")):
            A(conn, f"l{i}" + "0" * 30, "album_asset", None,
              {"type": "album_asset", "album": {"id": album}, "asset": {"id": "p" * 31 + str(i + 1)}})
        A(conn, "l9" + "0" * 30, "album_asset", None,
          {"type": "album_asset", "album": {"id": album}, "asset": {"id": "p" * 31 + "3"}}, deleted=1)
        smart = lambda name, cls, op, value: {"type": "album", "subtype": "smart", "name": name,
                                              "parent": {"id": folder},
                                              "predicates": {"class": "and", "terms": [
                                                  {"class": cls, "terms": {"op": op, "value": value}}]}}
        A(conn, "s1" + "0" * 30, "album", "smart", smart("D750", "camera", "is", "NIKON D750"))
        A(conn, "s2" + "0" * 30, "album", "smart", smart("Five stars", "rating", "is_greater_equal", 5))
        A(conn, "s3" + "0" * 30, "album", "smart", smart("Portrait", "orientation", "is", "vertical"))
        A(conn, "s4" + "0" * 30, "album", "smart", smart("Picked", "flag", "is", "picked"))
        A(conn, "s5" + "0" * 30, "album", "smart", smart("Keywords", "keyword", "contains", "sea"))
        conn.close()
        self._previews()
        (self.dir / "settings" / SHA_DEFAULT).write_text(SETTINGS_DEFAULT, "utf-8")
        (self.dir / "settings" / SHA_EDITED).write_text(SETTINGS_EDITED, "utf-8")
        (self.dir / "cullingScores.db").write_bytes(b"not read")

    def _previews(self):
        conn = sqlite3.connect(str(self.previews_db))
        conn.executescript("""
            CREATE TABLE RenditionPath(localAssetId NOT NULL, longSide NOT NULL, path NOT NULL);
            CREATE TABLE schemaVersion(currentVersion, backwardCompatibleToVersion);
            INSERT INTO schemaVersion VALUES ('1.04', '1.04');
        """)
        # previews.db records full paths from the computer that wrote it, never this test's folder.
        if self.style == "mac":
            base, sep = "/Users/someone/Pictures/Lightroom Library.lrlibrary/" + CAT_ID + "/previews/", "/"
            outside = "/Users/someone/previews/../../secret.jpg"
        else:
            base, sep = "C:\\Users\\someone\\AppData\\Local\\Adobe\\Lightroom CC\\Data\\" + CAT_ID + "\\previews\\", "\\"
            outside = "C:\\Windows\\previews\\..\\..\\secret.jpg"

        def put(key, side, name, w, h):
            sub = self.dir / "previews" / name[:2]
            sub.mkdir(exist_ok=True)
            (sub / name).write_bytes(jpeg(w, h))
            conn.execute("INSERT INTO RenditionPath VALUES (?,?,?)", (float(self.ids[key]), float(side),
                                                                      base + name[:2] + sep + name))
        put("pick5", 320, "aa320", 320, 214)
        put("pick5", 640, "aa640", 640, 427)
        put("pick5", 2048, "aa2048", 2048, 1367)
        put("pick", 320, "bb320", 214, 320)
        put("pick", 2048, "bb2048", 1367, 2048)        # no 640: falls back to 2048 scaled down
        put("reject", 320, "cc320", 320, 214)          # only 320
        conn.execute("INSERT INTO RenditionPath VALUES (?,?,?)",
                     (float(self.ids["zero"]), 640.0, outside))
        conn.commit()
        conn.close()

    def snapshot_of_files(self) -> dict:
        return {str(p.relative_to(self.data)): p.read_bytes() for p in self.data.rglob("*") if p.is_file()}
