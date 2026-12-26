"""Matching a day's audio to its video for sync_audio (dev-docs/10 Audio matching)."""

import re
from dataclasses import dataclass
from fractions import Fraction

from sqlalchemy.orm import Session

from wah_server.errors import AppError
from wah_server.models import Asset, AudioMatch, AudioSources, Project, ProjectDay
from wah_server.services.resolve_clips import ClipInfo, day_clips

TIMECODE = re.compile(r"^(\d{2}):(\d{2}):(\d{2})[:;.](\d{2,3})$")
NO_AUDIO_MATCH = "no_audio_match"
NO_TIMECODE = "no_timecode"


@dataclass(frozen=True)
class AudioRequest:
    """The recipe's sync_audio options and the sender's choices."""

    asset_type: str
    match: AudioMatch
    sources: AudioSources
    primary: str | None


@dataclass
class DayAudio:
    clips: list[ClipInfo]
    primary: str | None  # the recorder synced against, with `primary`


def is_audio(info: ClipInfo, asset_type: str) -> bool:
    return asset_type in info.asset_types


def match_day(
    db: Session, where: tuple[Project, ProjectDay], picked: list[ClipInfo], request: AudioRequest
) -> DayAudio:
    """The audio to sync one day's video with; 422 when there is none or no primary."""
    _, day = where
    candidates = _candidates(db, where, picked, request)
    usable = [info for info in candidates if info.renderable]
    if not usable:
        raise AppError(
            422,
            "no_audio_for_sync",
            f"No {request.asset_type} clips to sync with on day {day.day_number}.",
            {"shoot_day": day.uuid, "day_number": day.day_number, "match": request.match},
        )
    if request.sources is AudioSources.ALL:
        return DayAudio(usable, None)
    primary = _primary(day, sorted({info.recorder for info in usable}), request.primary)
    return DayAudio([info for info in usable if info.recorder == primary], primary)


def video_flags(video: Asset, audio: list[ClipInfo]) -> list[str]:
    """`no_timecode` for video without usable timecode; `no_audio_match` when every audio
    clip's timecode range is known and none overlaps the video's."""
    span = timecode_span(video)
    if span is None:
        return [NO_TIMECODE]
    spans = [timecode_span(info.clip) for info in audio]
    if any(other is None for other in spans):
        return []  # can't tell; the worker reports what Resolve finds
    overlaps = [other for other in spans if other and other[0] < span[1] and span[0] < other[1]]
    return [] if overlaps else [NO_AUDIO_MATCH]


def timecode_span(clip: Asset) -> tuple[Fraction, Fraction] | None:
    """Start and end in seconds from the clip's timecode, frame rate and length."""
    match = TIMECODE.match(clip.start_tc or "")
    rate = _rate(clip.fps)
    if match is None or rate is None or not clip.duration_frames:
        return None
    hours, minutes, seconds, frames = (int(part) for part in match.groups())
    nominal = round(rate)  # timecode counts whole frames per second
    start = Fraction(hours * 3600 + minutes * 60 + seconds) + Fraction(frames, nominal)
    return start, start + Fraction(clip.duration_frames) / rate


def _rate(fps: str | None) -> Fraction | None:
    try:
        rate = Fraction(fps or "")
    except ValueError, ZeroDivisionError:
        return None
    return rate if rate > 0 else None


def _candidates(
    db: Session, where: tuple[Project, ProjectDay], picked: list[ClipInfo], request: AudioRequest
) -> list[ClipInfo]:
    picked_audio = [info for info in picked if is_audio(info, request.asset_type)]
    if request.match is AudioMatch.SELECTION:
        return picked_audio
    everything = day_clips(db, *where, request.asset_type)
    if request.match is AudioMatch.SAME_DAY:
        return everything
    cards = {info.clip.offload_id for info in picked}
    return [info for info in everything if info.clip.offload_id in cards]


def _primary(day: ProjectDay, recorders: list[str], chosen: str | None) -> str:
    if chosen is None and len(recorders) == 1:
        return recorders[0]
    if chosen is None:
        raise AppError(
            422,
            "primary_recorder_required",
            f"Day {day.day_number} has several recorders; choose the primary one.",
            {"shoot_day": day.uuid, "recorders": recorders},
        )
    if chosen not in recorders:
        raise AppError(
            422,
            "unknown_recorder",
            f"No recorder '{chosen}' on day {day.day_number}.",
            {"shoot_day": day.uuid, "recorders": recorders},
        )
    return chosen
