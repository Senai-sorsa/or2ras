"""Input robustness from the 11-29 audit: archives and top-level stage tags."""

import gzip
import io
import xml.etree.ElementTree as ET
import zipfile

import pytest

from or2ras.issues import IssueLog
from or2ras.ork import OrkError, parse, read_xml_bytes

from .conftest import doc, nose, stage, tube

XML = doc(stage(nose() + tube())).encode()


def _zip(tmp_path, entries):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in entries:
            z.writestr(name, data)
    p = tmp_path / "x.ork"
    p.write_bytes(buf.getvalue())
    return p


def test_zip_prefers_rocket_ork_over_other_ork_entries(tmp_path):
    p = _zip(tmp_path, [("decals/old.ork", b"<bad/>"), ("rocket.ork", XML)])
    assert read_xml_bytes(p) == XML


def test_openrocket_26_11_archive_reads(tmp_path):
    # OpenRocket 26.11 (GeneralRocketSaver) writes rocket.ork first, then preview / thumbnail images and the
    # embedded thrust curves; the design is still file format 1.11, so nothing is warned
    xml = XML.replace(b'version="1.10"', b'version="1.11"')
    p = _zip(tmp_path, [("rocket.ork", xml), ("preview.png", b"\x89PNG"), ("thumbnail.png", b"\x89PNG"),
                        ("thrustcurves/AeroTech-H128W.rse", b"<engine-database/>")])
    assert read_xml_bytes(p) == xml
    log = IssueLog(echo=False)
    parse(ET.fromstring(xml), log)
    assert not [i for i in log.issues if i.component == "file"]


@pytest.mark.parametrize("data", [b"PK\x03\x04garbage", gzip.compress(XML)[:20]])
def test_damaged_archive_is_an_ork_error(tmp_path, data):
    p = tmp_path / "bad.ork"
    p.write_bytes(data)
    with pytest.raises(OrkError, match="damaged"):
        read_xml_bytes(p)


# Not a rocket at all: each is one clean OrkError (the command line prints it and exits 1), never a traceback;
# a UTF-8 byte-order mark in front of good XML still reads
@pytest.mark.parametrize("data, msg", [
    (b"", "not valid OpenRocket XML"),
    (b"hello world", "not valid OpenRocket XML"),
    (XML[: len(XML) // 2], "not valid OpenRocket XML"),
    (b"<foo><bar/></foo>", "expected <openrocket>"),
    (b'<openrocket version="1.10"></openrocket>', "no <rocket> element"),
    ("zip", "no rocket.ork inside"),
    # trust boundary: expat (2.4+) refuses an entity bomb and never fetches an external entity; pins that guard
    (b'<!DOCTYPE o [<!ENTITY a "aaaaaaaaaa">' + b"".join(b'<!ENTITY %c "%s">' % (98 + i, b"&%c;" % (97 + i) * 10)
                                                           for i in range(8)) + b"]><openrocket>&i;</openrocket>",
     "not valid OpenRocket XML"),
    (b'<!DOCTYPE o [<!ENTITY x SYSTEM "file:///C:/Windows/win.ini">]><openrocket>&x;</openrocket>',
     "not valid OpenRocket XML"),
], ids=["empty", "text", "truncated", "wrong-root", "no-rocket", "zip-without-ork", "entity-bomb", "external-entity"])
def test_not_a_rocket_is_an_ork_error(tmp_path, data, msg):
    from or2ras.convert import convert_file
    from or2ras.decisions import Resolver

    p = _zip(tmp_path, [("notes.txt", b"x")]) if data == "zip" else tmp_path / "bad.ork"
    if data != "zip":
        p.write_bytes(data)
    with pytest.raises(OrkError, match=msg):
        convert_file(p, Resolver("recommended", {}), IssueLog(echo=False))


def test_byte_order_mark_reads(tmp_path):
    from or2ras.convert import convert_file
    from or2ras.decisions import Resolver

    for d, data in (("bom", b"\xef\xbb\xbf" + XML), ("plain", XML)):  # one file name: it is in the header
        (tmp_path / d).mkdir()
        (tmp_path / d / "x.ork").write_bytes(data)
    run = lambda d: convert_file(tmp_path / d / "x.ork", Resolver("recommended", {}), IssueLog(echo=False)).xml
    assert run("bom") == run("plain")


def test_gzip_and_plain_still_read(tmp_path):
    (tmp_path / "g.ork").write_bytes(gzip.compress(XML))
    (tmp_path / "p.ork").write_bytes(XML)
    assert read_xml_bytes(tmp_path / "g.ork") == XML == read_xml_bytes(tmp_path / "p.ork")


def test_top_level_podset_is_not_stacked_as_a_stage():
    xml = doc(stage(nose() + tube()), "<podset><name>P</name><subcomponents>" + tube() + "</subcomponents></podset>")
    log = IssueLog(echo=False)
    rk = parse(ET.fromstring(xml), log)
    assert len(rk.stages) == 1 and any("not stacked" in i.message for i in log.issues)


def test_auto_radius_follows_neighbour_not_stale_cache():
    """OpenRocket stores 'auto 0.025' with a cached value that can be stale; OpenRocket itself re-derives the radius
    from the neighbouring part (Dual parachute deployment: cache 0.025, OpenRocket 0.028321). The cache is only the
    last resort when no neighbour gives a radius."""
    xml = doc(stage(nose(R=0.03) + tube(R="auto 0.025")))
    rk = parse(ET.fromstring(xml), IssueLog(echo=False))
    body = rk.stages[0].body
    assert body[1].fore_r == body[1].aft_r == 0.03
    lone = parse(ET.fromstring(doc(stage(tube(R="auto 0.025")))), IssueLog(echo=False))
    assert lone.stages[0].body[0].fore_r == 0.025
