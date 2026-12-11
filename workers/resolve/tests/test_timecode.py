from __future__ import annotations

from fractions import Fraction

import pytest

from wah_resolve.timecode import (
    FrameRate,
    TimecodeError,
    duration_at,
    frames_to_tc,
    label_seconds,
    parse_rate,
    parse_timecode,
    retime,
    tc_to_frames,
)

R24, R25, R30, R50 = (parse_rate(r) for r in ("24", "25", "30", "50"))
R2398, R2997, DF30, DF60 = (parse_rate(r) for r in ("23.976", "29.97", "29.97 DF", "59.94 DF"))


@pytest.mark.parametrize(
    ("text", "fps", "drop"),
    [
        ("23.976", Fraction(24000, 1001), False),
        ("23.98", Fraction(24000, 1001), False),
        ("24", Fraction(24), False),
        ("25", Fraction(25), False),
        ("29.97", Fraction(30000, 1001), False),
        ("29.97 DF", Fraction(30000, 1001), True),
        ("29.97DF", Fraction(30000, 1001), True),
        ("29.97 df", Fraction(30000, 1001), True),
        ("59.94 DF", Fraction(60000, 1001), True),
        ("50", Fraction(50), False),
        ("23.976 NDF", Fraction(24000, 1001), False),
        (25, Fraction(25), False),
    ],
)
def test_parse_rate(text: str, fps: Fraction, drop: bool) -> None:
    assert parse_rate(text) == FrameRate(fps, drop)


@pytest.mark.parametrize("text", ["", "abc", "0", "30 DF", "25 DF", "23.976 DF", "-24"])
def test_parse_rate_rejects(text: str) -> None:
    with pytest.raises(TimecodeError):
        parse_rate(text)


def test_rate_properties() -> None:
    assert (R2398.nominal, DF30.nominal, DF60.nominal) == (24, 30, 60)
    assert (DF30.dropped_per_minute, DF60.dropped_per_minute, R2997.dropped_per_minute) == (2, 4, 0)
    assert (str(DF30), str(R2398), str(R25)) == ("29.97 DF", "23.976", "25")


@pytest.mark.parametrize("text", ["1:2:3", "01:00:00", "aa:bb:cc:dd", "01:00:00:00:00"])
def test_parse_timecode_rejects(text: str) -> None:
    with pytest.raises(TimecodeError):
        parse_timecode(text)


@pytest.mark.parametrize(
    ("tc", "rate", "frames"),
    [
        ("00:00:00:00", R24, 0),
        ("01:00:00:00", R24, 86400),
        ("01:00:00:00", R2398, 86400),  # 23.976 NDF counts like 24
        ("01:00:00:00", R25, 90000),
        ("10:00:05:00", R25, 900125),
        ("00:00:01:29", R2997, 59),
        ("00:01:00;02", DF30, 1800),
        ("00:00:59;29", DF30, 1799),
        ("00:10:00;00", DF30, 17982),
        ("00:09:59;29", DF30, 17981),
        ("01:00:00;00", DF30, 107892),
        ("01:09:00;02", DF30, 124076),
        ("23:59:59;29", DF30, 2589407),
        ("00:01:00;04", DF60, 3600),
        ("01:00:00;00", DF60, 215784),
        ("01:00:00.00", DF30, 107892),  # some tools write '.' before frames
    ],
)
def test_tc_to_frames(tc: str, rate: FrameRate, frames: int) -> None:
    assert tc_to_frames(tc, rate) == frames


@pytest.mark.parametrize(
    ("tc", "rate"),
    [
        ("00:01:00;00", DF30),  # dropped label
        ("00:01:00;01", DF30),
        ("00:02:00;03", DF60),
        ("00:00:00:25", R25),
        ("00:60:00:00", R25),
        ("00:00:60:00", R25),
    ],
)
def test_tc_to_frames_rejects_labels_that_dont_exist(tc: str, rate: FrameRate) -> None:
    with pytest.raises(TimecodeError):
        tc_to_frames(tc, rate)


def test_ten_minute_labels_are_not_dropped() -> None:
    assert tc_to_frames("00:10:00;00", DF30) == tc_to_frames("00:09:59;29", DF30) + 1
    assert tc_to_frames("00:20:00;00", DF60) == tc_to_frames("00:19:59;59", DF60) + 1


@pytest.mark.parametrize(
    ("frames", "rate", "tc"),
    [
        (0, R25, "00:00:00:00"),
        (900125, R25, "10:00:05:00"),
        (1799, DF30, "00:00:59;29"),
        (1800, DF30, "00:01:00;02"),
        (17982, DF30, "00:10:00;00"),
        (107892, DF30, "01:00:00;00"),
        (3600, DF60, "00:01:00;04"),
        (2589408, DF30, "00:00:00;00"),  # wraps at 24 h
        (24 * 3600 * 25 + 1, R25, "00:00:00:01"),
    ],
)
def test_frames_to_tc(frames: int, rate: FrameRate, tc: str) -> None:
    assert frames_to_tc(frames, rate) == tc


@pytest.mark.parametrize("rate", [R24, R25, R2997, DF30, DF60, R2398])
def test_round_trip_over_a_day(rate: FrameRate) -> None:
    day = tc_to_frames("23:59:59;00", rate) if rate.drop_frame else 24 * 3600 * rate.nominal
    for frames in range(0, day, 997):
        assert tc_to_frames(frames_to_tc(frames, rate), rate) == frames


def test_round_trip_around_every_drop_in_the_first_hour() -> None:
    for minute in range(1, 61):
        start = tc_to_frames(f"00:{minute - 1:02d}:59;29", DF30)
        for frames in range(start - 2, start + 4):
            assert tc_to_frames(frames_to_tc(frames, DF30), DF30) == frames


@pytest.mark.parametrize(
    ("tc", "src", "dst", "expected_tc"),
    [
        ("10:00:00:12", R25, R24, "10:00:00:12"),  # 12/25 * 24 = 11.52 -> 12
        ("10:00:00:24", R25, R24, "10:00:00:23"),
        ("10:00:00:23", R24, R25, "10:00:00:24"),
        ("10:00:00:00", R2398, R25, "10:00:00:00"),  # labels align, not real time
        ("00:10:00;00", DF30, R2997, "00:10:00:00"),
        ("00:01:00:00", R30, DF30, "00:01:00;02"),  # dropped label -> first frame of minute
        ("01:00:00:29", R30, R24, "01:00:00:23"),  # 29/30 * 24 = 23.2 -> 23
        ("01:00:59;59", DF60, R30, "01:01:00:00"),  # 59/60 * 30 = 29.5 rounds up, carries
        ("01:00:00:01", R50, R25, "01:00:00:01"),  # 0.5 rounds half up, not to even
    ],
)
def test_retime_aligns_labels(tc: str, src: FrameRate, dst: FrameRate, expected_tc: str) -> None:
    out = retime(tc_to_frames(tc, src), src, dst)
    assert frames_to_tc(out, dst) == expected_tc


def test_retime_same_rate_is_identity() -> None:
    assert retime(123456, DF30, DF30) == 123456


@pytest.mark.parametrize(
    ("frames", "src", "dst", "expected"),
    [
        (250, R25, R25, 250),
        (24, R2398, R25, 26),  # 1.001 s at 25 fps = 25.025 -> 26 frames
        (250, R25, R24, 240),
        (30, DF30, R2997, 30),
        (100, R25, R2997, 120),
    ],
)
def test_duration_at(frames: int, src: FrameRate, dst: FrameRate, expected: int) -> None:
    assert duration_at(frames, src, dst) == expected


def test_label_seconds_compare_across_rates() -> None:
    assert label_seconds(tc_to_frames("10:00:00:12", R24), R24) == 36000 + Fraction(1, 2)
    assert label_seconds(tc_to_frames("10:00:00:15", DF30), DF30) == 36000 + Fraction(1, 2)
