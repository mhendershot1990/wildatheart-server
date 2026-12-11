"""Grouping card files into clips (dev-docs/03 Grouping files into clips)."""

from wah_server.models import CardFormat, FileRole
from wah_server.services.clip_grouping import detect_format, group_files


def _clips(paths: list[str]) -> dict[str, list[tuple[str, FileRole]]]:
    return {clip.name: sorted(clip.members) for clip in group_files(paths).clips}


def test_red_clip_spans_its_rdc_folder() -> None:
    paths = [
        "A001_C001_0101XX.RDC/A001_C001_0101XX_001.R3D",
        "A001_C001_0101XX.RDC/A001_C001_0101XX_002.R3D",
        "A001_C001_0101XX.RDC/A001_C001_0101XX.RMD",
        ".DS_Store",
        "._A001_C001_0101XX.RDC",
    ]
    grouping = group_files(paths)
    assert grouping.card_format == "red"
    assert _clips(paths) == {
        "A001_C001_0101XX": [
            ("A001_C001_0101XX.RDC/A001_C001_0101XX.RMD", FileRole.SIDECAR),
            ("A001_C001_0101XX.RDC/A001_C001_0101XX_001.R3D", FileRole.ESSENCE),
            ("A001_C001_0101XX.RDC/A001_C001_0101XX_002.R3D", FileRole.ESSENCE),
        ]
    }
    assert grouping.loose == {
        ".DS_Store": FileRole.SYSTEM,
        "._A001_C001_0101XX.RDC": FileRole.SYSTEM,
    }


def test_sony_xavc_clips_sidecars_and_system_files() -> None:
    paths = [
        "PRIVATE/M4ROOT/CLIP/C0001.MP4",
        "PRIVATE/M4ROOT/CLIP/C0001M01.XML",
        "PRIVATE/M4ROOT/THMBNL/C0001T01.JPG",
        "PRIVATE/M4ROOT/MEDIAPRO.XML",
    ]
    grouping = group_files(paths)
    assert grouping.card_format == "sony_xavc"
    assert _clips(paths) == {
        "C0001": [
            ("PRIVATE/M4ROOT/CLIP/C0001.MP4", FileRole.ESSENCE),
            ("PRIVATE/M4ROOT/CLIP/C0001M01.XML", FileRole.SIDECAR),
        ]
    }
    assert grouping.loose == {
        "PRIVATE/M4ROOT/THMBNL/C0001T01.JPG": FileRole.SYSTEM,
        "PRIVATE/M4ROOT/MEDIAPRO.XML": FileRole.SYSTEM,
    }


def test_braw_canon_and_xocn() -> None:
    assert _clips(["A001_0101.braw", "A001_0101.sidecar"]) == {
        "A001_0101": [("A001_0101.braw", FileRole.ESSENCE), ("A001_0101.sidecar", FileRole.SIDECAR)]
    }
    assert detect_format(["CONTENTS/CLIPS001/AA0001.MXF"]) is CardFormat.CANON
    assert detect_format(["DCIM/100CANON/A001C001.CRM"]) is CardFormat.CANON
    assert detect_format(["XDROOT/Clip/A001C001.mxf"]) is CardFormat.SONY_XOCN
    assert detect_format(["clip.mov"]) is CardFormat.GENERIC


def test_other_formats_fall_through_to_generic() -> None:
    paths = [
        "A001_C001_0101XX.RDC/A001_C001_0101XX_001.R3D",
        "SOUND/T001.WAV",
        "DCIM/IMG_0001.JPG",
        "notes.txt",
    ]
    grouping = group_files(paths)
    clips = _clips(paths)
    assert grouping.card_format == "red"
    assert clips["T001"] == [("SOUND/T001.WAV", FileRole.AUDIO)]
    assert clips["IMG_0001"] == [("DCIM/IMG_0001.JPG", FileRole.STILL)]
    assert grouping.loose == {"notes.txt": FileRole.OTHER}


def test_same_named_files_get_unique_clip_names() -> None:
    clips = _clips(["A/take1.mov", "B/take1.mov"])
    assert sorted(clips) == ["A/take1", "B/take1"]
