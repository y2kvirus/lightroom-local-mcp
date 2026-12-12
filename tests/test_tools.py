"""The eight tools' answers, against the made-up library."""

import io
import json

from PIL import Image

from fakelr import SECRETS
from lrmcp import develop, images
from lrmcp.exports import ExportIndex, export_state, name_keys, stem_key


def test_counts_leave_out_versions_deleted_people_and_zero_stars(lib):
    s = lib.status()
    assert s["photos"] == 7 and s["videos"] == 1
    assert s["picks"] == 2
    assert s["rated"] == 1                   # 0 stars isn't rated
    assert s["edited"] == 2                  # fromDefaults false, or missing with an edit time
    assert s["export_folder"] == "found"


def test_albums_and_smart_albums(lib):
    al = {a["name"]: a for a in lib.albums()}
    assert al["Best of 2026"]["photos"] == 2          # the deleted link doesn't count
    assert al["D750"]["photos"] == 5 and al["D750"]["folder"] == "Cameras"
    assert al["Five stars"]["photos"] == 1
    assert al["Portrait"]["photos"] == 1
    assert al["Picked"]["photos"] == 2
    assert "photos" not in al["Keywords"] and "isn't one the server knows" in al["Keywords"]["note"]
    assert "Cameras" not in al                          # folders aren't albums


def test_find_filters_and_sorts(lib, lr):
    r = lib.find(flag="pick", sort="score")
    assert [p["id"] for p in r["photos"]] == [lr.ids["pick5"], lr.ids["pick"]]
    assert lib.find(min_stars=5)["total"] == 1
    assert lib.find(edited=True)["total"] == 2
    assert lib.find(day_from="2026-11-03", day_to="2026-11-03")["total"] == 2
    assert lib.find(camera="D7200")["total"] == 2
    assert lib.find(album="Best of 2026")["total"] == 2
    assert lib.find(album="Picked")["total"] == 2
    assert "error" in lib.find(album="Nope")
    recent = lib.find(sort="recent")["photos"][0]["id"]
    assert recent == lr.ids["nomark_edit"]
    r = lib.find(limit=2)
    assert r["showing"] == 2 and "offset 2" in r["more"]
    assert lib.find(limit=500)["showing"] == 7


def test_shoot_days(lib):
    r = lib.shoot_days()
    assert r["total_days"] == 3
    top = r["days"][0]
    assert top["day"] == "2026-11-03" and top["photos"] == 2 and top["picks"] == 2 and top["five_stars"] == 1


def test_details_and_copies(lib, lr):
    d = lib.details(lr.ids["old_twin"])
    assert d["camera"] == "NIKON D7200"
    assert [c["id"] for c in d["lightroom_copies"]] == [lr.ids["copy"]]
    d = lib.details(lr.ids["pick5"])
    assert d["exposure"] == {"shutter": "1/200 s", "aperture": "f/8", "iso": 400, "focal_length": "50 mm"}
    assert d["albums"] == ["Best of 2026"] and d["orientation"] == "horizontal"
    assert d["in_export"] == "no"
    assert "error" in lib.details(123456)


def test_edit_settings_in_plain_words(lib, lr):
    e = lib.edit_settings(lr.ids["pick5"])
    assert e["profile"] == "Adobe Standard"
    assert e["white_balance"] == "Custom, 4800 K, tint +6"
    assert e["light"] == {"Exposure": "-0.70", "Highlights": "-72", "Shadows": "+34"}
    assert e["tone_curve"] == "Custom" and e["masks"] == 2
    assert e["crop"]["kept"] == "80% wide, 100% tall"
    d = lib.edit_settings(lr.ids["pick"])
    assert d["profile"] == "Adobe Color"         # the Look's name, as Lightroom shows it
    assert "light" not in d and "tone_curve" not in d and "Lightroom's defaults" in d["note"]


def test_show_photo_falls_back_across_sizes(lib, lr):
    got = {info["id"]: (info, data) for info, data in lib.show([lr.ids["pick5"], lr.ids["pick"], lr.ids["reject"],
                                                                   lr.ids["nomark_edit"], lr.ids["zero"], 999])}
    assert got[lr.ids["pick5"]][0]["size"] == "640 × 427"
    info, data = got[lr.ids["pick"]]
    assert info["size"] == "427 × 640" and "2048-pixel preview, scaled down" in info["from"]
    assert Image.open(io.BytesIO(data)).size == (427, 640)
    assert got[lr.ids["reject"]][0]["size"] == "320 × 214"
    assert "No preview" in got[lr.ids["nomark_edit"]][0]["error"]
    assert "No preview" in got[lr.ids["zero"]][0]["error"]     # a path leading outside previews is refused
    assert "error" in got[999][0]
    big = lib.show([lr.ids["pick5"], lr.ids["pick"]], large=True)
    assert len(big) == 1 and big[0][0]["size"] == "2048 × 1367"
    assert len(lib.show(list(range(20)))) == 6


def test_preview_choice_order():
    c = images.choose([(320, "a"), (2048, "c"), (8192, "d")])
    assert [x[0] for x in c] == [2048, 8192, 320]
    assert images.choose([]) == []


def _export(path, taken):
    im = Image.new("RGB", (40, 30))
    exif = Image.Exif()
    exif.get_ifd(0x8769)[0x9003] = taken
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path, "JPEG", exif=exif)


def test_export_state_and_match(lib, lr, export_dir):
    _export(export_dir / "2026-11-03" / "DSC_0001-2.jpg", "2026:11:03 17:04:12")
    _export(export_dir / "Misc" / "DSC_0003.jpg", "2025:01:01 00:00:00")      # same name, another day
    _export(export_dir / "Misc" / "trip_DSC_0002.jpg", "2026:11:03 17:05:00")
    lib.exports._files = None
    assert lib.find(in_export=True)["total"] == 2
    assert {p["id"] for p in lib.find(in_export=False)["photos"]} >= {lr.ids["reject"], lr.ids["old_twin"]}
    m = lib.match_export("DSC_0001-2.jpg", "2026-11-03")
    assert m["match"]["id"] == lr.ids["pick5"] and m["export_taken"] == "2026-11-03T17:04:12"
    m = lib.match_export("DSC_0003.jpg")
    assert m["match"] is None and "other times" in m["note"]
    m = lib.match_export("DSC_0001.jpg")        # not in Export: by name only, three photos share it
    assert m["match"] is None and len(m["possible_matches"]) == 3


def test_export_unreachable_is_unknown(lib, lr, export_dir):
    export_dir.rmdir()
    assert lib.status()["export_folder"] == "can't be reached"
    assert lib.details(lr.ids["pick5"])["in_export"] == "unknown"
    assert "can't be reached" in lib.find(in_export=False)["error"]
    assert "can't be reached" in lib.match_export("DSC_0001.jpg")["note"]


def test_name_keys():
    assert stem_key("DSC_1234-2.jpg") == "dsc_1234"
    assert "dsc_5678" in name_keys("trip_DSC_5678.jpg")
    assert export_state("x", "2026-01-01T00:00:00", None) == "unknown"


def test_no_private_data_in_any_answer(lib, lr, export_dir):
    _export(export_dir / "a" / "DSC_0001.jpg", "2026:11:03 17:04:12")
    ids = list(lr.ids.values())
    out = [lib.status(), lib.albums(), lib.find(limit=50), lib.find(in_export=True), lib.shoot_days(),
           lib.match_export("DSC_0001.jpg")]
    out += [lib.details(i) for i in ids] + [lib.edit_settings(i) for i in ids]
    out += [info for info, _ in lib.show(ids[:6])]
    text = json.dumps(out)
    for s in SECRETS:
        assert s not in text, s
    for word in ("mwg", "Serial", "person", "author", "device"):
        assert word.lower() not in text.lower(), word
    for info, data in lib.show(ids[:6]):
        if data:
            im = Image.open(io.BytesIO(data))
            assert not im.info.get("exif") and "xmp" not in im.info


def test_develop_ignores_look_internals():
    s = develop.parse(open(__file__.replace("test_tools.py", "fakelr.py")).read().split('SETTINGS_DEFAULT = """')[1]
                      .split('"""')[0])
    assert s["Contrast2012"] == "0" and s["_look"] == "Adobe Color"


def test_partial_export_listing_is_unknown(lib, lr, export_dir, monkeypatch):
    """If the export folder drops partway through a listing, the short listing must not say "not in Export"."""
    import os
    _export(export_dir / "a" / "DSC_0001.jpg", "2026:11:03 17:04:12")
    real_walk = os.walk

    def dropping_walk(top, onerror=None, **k):
        assert onerror is not None
        onerror(OSError("network name no longer available"))
        yield from real_walk(top, **k)

    monkeypatch.setattr("lrmcp.exports.os.walk", dropping_walk)
    lib.exports._files = None
    assert lib.details(lr.ids["pick5"])["in_export"] == "unknown"
    monkeypatch.setattr("lrmcp.exports.os.walk", real_walk)
    real_stat = type(export_dir).stat

    def failing_stat(self, *a, **k):
        if self.suffix == ".jpg":
            raise OSError("gone")
        return real_stat(self, *a, **k)

    monkeypatch.setattr(type(export_dir), "stat", failing_stat)
    lib.exports._files = None
    assert lib.details(lr.ids["pick5"])["in_export"] == "unknown"
    monkeypatch.setattr(type(export_dir), "stat", real_stat)
    lib.exports._files = None
    assert lib.details(lr.ids["pick5"])["in_export"] == "yes"


def test_carried_preview_list_explains_a_missing_row(lib, lr):
    lib.status()
    lr.previews_db.unlink()
    lib.status(refresh=True)
    info, data = lib.show([lr.ids["nomark_edit"]])[0]
    assert data is None and "last time it closed" in info["error"]


def test_no_export_folder_set(lr, tmp_path, monkeypatch):
    """Without LRMCP_EXPORT_DIR the export features are off and say so; everything else works."""
    from lrmcp.library import Library
    monkeypatch.delenv("LRMCP_EXPORT_DIR", raising=False)
    lib = Library(lr.data, tmp_path / "home2")
    s = lib.status()
    assert s["export_folder"] == "not set" and "LRMCP_EXPORT_DIR" in s["note"]
    assert "in_export" not in lib.details(lr.ids["pick5"])
    assert "LRMCP_EXPORT_DIR" in lib.find(in_export=True)["error"]
    assert "LRMCP_EXPORT_DIR" in lib.match_export("DSC_0001.jpg")["error"]
    assert lib.find()["total"] == s["photos"]
