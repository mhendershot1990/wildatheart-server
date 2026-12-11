"""Pure SMPTE timecode maths: frame rates, timecode <-> frame counts, retiming between rates.

Frame counts are "frames since 00:00:00:00" at a rate. Drop-frame (29.97 / 59.94 DF) skips
frame labels 0-1 (0-3 at 59.94) at the start of every minute except each tenth minute.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from fractions import Fraction

FRAMES_PER_DAY_SECONDS = 24 * 3600
_TC = re.compile(r"^(\d{1,2}):(\d{2}):(\d{2})[:;.,](\d{2,3})$")
_RATE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(DF|NDF)?\s*$", re.IGNORECASE)


class TimecodeError(ValueError):
    """A timecode or frame rate that can't be used."""


@dataclass(frozen=True)
class FrameRate:
    fps: Fraction
    drop_frame: bool = False

    @property
    def nominal(self) -> int:
        """Frames per timecode second (24 for 23.976, 30 for 29.97)."""
        return round(self.fps)

    @property
    def dropped_per_minute(self) -> int:
        return 2 * self.nominal // 30 if self.drop_frame else 0

    def __str__(self) -> str:
        text = f"{float(self.fps):.3f}".rstrip("0").rstrip(".")
        return f"{text} DF" if self.drop_frame else text


@dataclass(frozen=True)
class Timecode:
    hours: int
    minutes: int
    seconds: int
    frames: int


def parse_rate(text: str | float) -> FrameRate:
    """Parse "23.976", "25", "29.97 DF", "59.94DF" (as Resolve's timelineFrameRate writes it)."""
    match = _RATE.match(str(text))
    if not match:
        raise TimecodeError(f"not a frame rate: {text!r}")
    value = Fraction(match.group(1))
    drop = (match.group(2) or "").upper() == "DF"
    nominal = round(value)
    if nominal <= 0:
        raise TimecodeError(f"not a frame rate: {text!r}")
    fps = Fraction(nominal * 1000, 1001) if _is_pulldown(value, nominal) else value
    if drop and (nominal not in {30, 60} or fps == nominal):
        raise TimecodeError(f"drop-frame only exists at 29.97 and 59.94, not {text!r}")
    return FrameRate(fps, drop)


def _is_pulldown(value: Fraction, nominal: int) -> bool:
    return value != nominal and abs(value - Fraction(nominal * 1000, 1001)) < Fraction(1, 100)


def parse_timecode(text: str) -> Timecode:
    match = _TC.match(text.strip())
    if not match:
        raise TimecodeError(f"not a timecode: {text!r}")
    h, m, s, f = (int(part) for part in match.groups())
    return Timecode(h, m, s, f)


def label_to_frames(tc: Timecode, rate: FrameRate) -> int:
    """Frame count of a timecode label at `rate`."""
    _check_label(tc, rate)
    total_minutes = 60 * tc.hours + tc.minutes
    plain = (3600 * tc.hours + 60 * tc.minutes + tc.seconds) * rate.nominal + tc.frames
    return plain - rate.dropped_per_minute * (total_minutes - total_minutes // 10)


def _check_label(tc: Timecode, rate: FrameRate) -> None:
    if tc.minutes >= 60 or tc.seconds >= 60 or tc.frames >= rate.nominal:
        raise TimecodeError(f"timecode {format_label(tc, rate)} is out of range at {rate}")
    if _is_dropped_label(tc, rate):
        raise TimecodeError(f"timecode {format_label(tc, rate)} doesn't exist in drop-frame")


def _is_dropped_label(tc: Timecode, rate: FrameRate) -> bool:
    drop = rate.dropped_per_minute
    return drop > 0 and tc.seconds == 0 and tc.frames < drop and tc.minutes % 10 != 0


def tc_to_frames(text: str, rate: FrameRate) -> int:
    """Frame count of a timecode string at `rate`."""
    return label_to_frames(parse_timecode(text), rate)


def frames_to_label(frames: int, rate: FrameRate) -> Timecode:
    """Timecode label of a frame count at `rate` (wraps at 24 hours)."""
    nominal = rate.nominal
    frames %= _frames_per_day(rate)
    drop = rate.dropped_per_minute
    if drop:
        per_ten = nominal * 600 - drop * 9
        per_minute = nominal * 60 - drop
        tens, rest = divmod(frames, per_ten)
        frames += drop * 9 * tens + (drop * ((rest - drop) // per_minute) if rest > drop else 0)
    seconds, f = divmod(frames, nominal)
    minutes, s = divmod(seconds, 60)
    h, m = divmod(minutes, 60)
    return Timecode(h, m, s, f)


def _frames_per_day(rate: FrameRate) -> int:
    return label_to_frames(Timecode(24, 0, 0, 0), rate)


def format_label(tc: Timecode, rate: FrameRate) -> str:
    sep = ";" if rate.drop_frame else ":"
    return f"{tc.hours:02d}:{tc.minutes:02d}:{tc.seconds:02d}{sep}{tc.frames:02d}"


def frames_to_tc(frames: int, rate: FrameRate) -> str:
    return format_label(frames_to_label(frames, rate), rate)


def retime(frames: int, src: FrameRate, dst: FrameRate) -> int:
    """Frame count at `dst` whose timecode label matches `frames` at `src`.

    Jam-synced timecode generators agree by label, not by elapsed real time, so clips are
    aligned by label: the seconds carry over and the frame part scales to the nearest frame
    (halves round up).
    """
    if src == dst:
        return frames
    label = frames_to_label(frames, src)
    scaled = math.floor(Fraction(label.frames * dst.nominal, src.nominal) + Fraction(1, 2))
    whole = 3600 * label.hours + 60 * label.minutes + label.seconds
    if scaled >= dst.nominal:
        whole, scaled = whole + 1, 0
    h, rest = divmod(whole, 3600)
    target = Timecode(h % 24, rest // 60, rest % 60, scaled)
    if _is_dropped_label(target, dst):
        target = Timecode(target.hours, target.minutes, 0, dst.dropped_per_minute)
    return label_to_frames(target, dst)


def duration_at(frames: int, src: FrameRate, dst: FrameRate) -> int:
    """How many `dst` frames a clip of `frames` at `src` lasts when played in real time."""
    if src.fps == dst.fps:
        return frames
    return math.ceil(frames * dst.fps / src.fps)


def label_seconds(frames: int, rate: FrameRate) -> Fraction:
    """Timecode-label time in seconds; comparable across rates (used for audio matching)."""
    label = frames_to_label(frames, rate)
    whole = 3600 * label.hours + 60 * label.minutes + label.seconds
    return whole + Fraction(label.frames, rate.nominal)
