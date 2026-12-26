"""ARRIRAW cards and image sequences (dev-docs/03 Grouping files into clips).

Names and members must match wah-copyd's ClipDetector, whose metadata records carry a
sequence's first frame and `sequence`.
"""

import time
from collections.abc import Iterable

from wah_server.models import CardFormat, FileRole
from wah_server.services.clip_grouping import detect_formats, group_files

ARRI = "C004R25P/C004C008_250110_R25P"


def _clips(paths: list[str]) -> dict[str, list[tuple[str, FileRole]]]:
    return {clip.name: sorted(clip.members) for clip in group_files(paths).clips}


def _frames(pattern: str, numbers: Iterable[int]) -> list[str]:
    return [pattern.format(n) for n in numbers]


def test_arri_card_is_one_clip_per_frame_sequence_with_its_xml() -> None:
    frames = _frames(ARRI + "/C004C008_250110_R25P.{}.arx", range(1360857, 1360861))
    paths = [*frames, f"{ARRI}/C004C008_250110_R25P.xml", ".DS_Store"]
    grouping = group_files(paths)
    assert grouping.card_format == "arri"
    assert detect_formats(paths) == [CardFormat.ARRI]
    (clip,) = grouping.clips
    assert (clip.name, clip.rule, clip.role) == ("C004C008_250110_R25P", "arri", FileRole.ESSENCE)
    assert [p for p, _ in clip.members[:4]] == frames
    assert clip.members[4] == (f"{ARRI}/C004C008_250110_R25P.xml", FileRole.SIDECAR)
    assert grouping.loose == {".DS_Store": FileRole.SYSTEM}


def test_two_arri_clips_in_one_folder_take_only_their_own_sidecars() -> None:
    paths = [
        *_frames("CARD/A_0001.{:04}.ari", range(1, 4)),
        *_frames("CARD/B_0002.{:04}.ari", range(1, 4)),
        "CARD/A_0001.xml",
        "CARD/B_0002.xml",
        "CARD/notes.txt",
    ]
    clips = _clips(paths)
    assert ("CARD/A_0001.xml", FileRole.SIDECAR) in clips["A_0001"]
    assert ("CARD/B_0002.xml", FileRole.SIDECAR) in clips["B_0002"]
    assert clips["notes.txt"] == [("CARD/notes.txt", FileRole.OTHER)]


def test_frame_naming_patterns() -> None:
    paths = [
        *_frames("EXR/dots.{:04}.exr", range(1, 4)),
        *_frames("DPX/under_{:04}.dpx", range(1, 4)),
        *_frames("R/C003C002_250110_R25P.[1183404-1183918]{:08}.exr", range(1183405, 1183408)),
        *_frames("T/grab-{}.tiff", range(19262, 19265)),
    ]
    clips = group_files(paths).clips
    assert sorted((c.name, c.rule, len(c.members)) for c in clips) == [
        ("C003C002_250110_R25P", "sequence", 3),
        ("dots", "sequence", 3),
        ("grab", "sequence", 3),
        ("under", "sequence", 3),
    ]


def test_same_name_in_two_folders_stays_two_clips() -> None:
    paths = [
        *_frames("EXR/name.{:04}.exr", range(1, 4)),
        *_frames("DPX/name_{:04}.dpx", range(1, 4)),
    ]
    assert sorted(_clips(paths)) == ["DPX/name_0001", "EXR/name.0001"]


def test_frames_are_essence_in_frame_order() -> None:
    (clip,) = group_files(["S/shot.12.exr", "S/shot.10.exr", "S/shot.11.exr"]).clips
    assert clip.members == [(f"S/shot.{n}.exr", FileRole.ESSENCE) for n in (10, 11, 12)]


def test_separator_is_part_of_the_key() -> None:
    paths = [*_frames("S/shot.{:04}.exr", range(1, 4)), *_frames("S/shot]{:04}.exr", range(1, 4))]
    clips = group_files(paths).clips
    assert len(clips) == 2
    assert {len(c.members) for c in clips} == {3}


def test_frame_number_width_splits_sequences() -> None:
    paths = [*_frames("S/grab-{}.tif", [7001, 7002, 7003]), *_frames("S/grab-{}.tif", [19262])]
    clips = _clips(paths)
    assert len(clips["grab"]) == 3
    assert clips["grab-19262"] == [("S/grab-19262.tif", FileRole.STILL)]


def test_fewer_than_three_frames_stay_single_stills() -> None:
    clips = _clips(["S/shot.0001.exr", "S/shot.0002.exr", "S/single.exr"])
    assert clips == {
        "shot.0001": [("S/shot.0001.exr", FileRole.STILL)],
        "shot.0002": [("S/shot.0002.exr", FileRole.STILL)],
        "single": [("S/single.exr", FileRole.STILL)],
    }


def test_video_audio_and_photo_counters_are_not_sequences() -> None:
    paths = [
        *_frames("PRIVATE/M4ROOT/CLIP/C{:04}.MP4", range(1, 4)),
        *_frames("DCIM/100MSDCF/DSC{:05}.JPG", range(1234, 1237)),
        *_frames("DCIM/IMG_{:04}.JPG", range(1, 4)),
        *_frames("SOUND/T{:03}.WAV", range(1, 4)),
    ]
    grouping = group_files(paths)
    assert len(grouping.clips) == 12
    assert {c.rule for c in grouping.clips} == {"sony_xavc", "generic"}


def test_mixed_folder_keeps_sequences_singles_and_other_files_apart() -> None:
    paths = [
        *_frames("MIX/plate.{:04}.dpx", range(1, 5)),
        "MIX/reference.jpg",
        "MIX/take1.mov",
        "MIX/notes.txt",
        "MIX/still.tif",
    ]
    grouping = group_files(paths)
    assert grouping.card_format == "generic"
    rules = {c.name: (c.rule, c.role) for c in grouping.clips}
    assert rules == {
        "plate": ("sequence", FileRole.ESSENCE),
        "reference": ("generic", FileRole.STILL),
        "take1": ("generic", FileRole.ESSENCE),
        "still": ("generic", FileRole.STILL),
        "notes.txt": ("file", FileRole.OTHER),
    }
    assert grouping.loose == {}


def test_other_formats_are_unaffected_by_sequences() -> None:
    paths = [
        "A001_C001_0101XX.RDC/A001_C001_0101XX_001.R3D",
        "A001_C001_0101XX.RDC/A001_C001_0101XX_002.R3D",
        "A001_C001_0101XX.RDC/A001_C001_0101XX_003.R3D",
        *_frames("VFX/plate.{:04}.exr", range(1, 4)),
    ]
    grouping = group_files(paths)
    assert grouping.card_format == "red"
    assert {c.name: c.rule for c in grouping.clips} == {
        "A001_C001_0101XX": "red",
        "plate": "sequence",
    }


def test_ten_thousand_frame_card_groups_fast() -> None:
    paths = [f"{ARRI}/C004C008_250110_R25P.{n}.arx" for n in range(1_000_000, 1_010_000)]
    paths.append(f"{ARRI}/C004C008_250110_R25P.xml")
    started = time.perf_counter()
    grouping = group_files(paths)
    assert time.perf_counter() - started < 2
    assert [len(c.members) for c in grouping.clips] == [10_001]
