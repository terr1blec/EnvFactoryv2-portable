"""FrameProbe - lead assistant editor NLE timeline console for PROD-2026-NOCTURNE.

Owns REEL-04 cut timelines (CUT-R04-V1, CUT-R04-V2), media stream headers, dialogue
subtitle timecodes and loudness QC reports. Performs SMPTE ST 12-1 timecode and frame
math, CMX-3600 style EDL diffing, loudness QC against the -24.0 LUFS +/- 1.0 LU delivery
band, and versioned QC report issue and supersession.
"""

import math
import re
from decimal import Decimal
from fractions import Fraction
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

PRODUCTION_ID = "PROD-2026-NOCTURNE"
REEL_ID = "REEL-04"
PRIOR_CUT = "CUT-R04-V1"
CANDIDATE_CUT = "CUT-R04-V2"
OPENING_TIME = "2026-08-10T16:00:00+00:00"
OPENING_REPORT_ID = "QCR-R04-V2-001"
CUE_ID = "CUE-MUS-774"
CUE_LICENSE_ID = "SYNC-LIC-2026-091"
CUE_RECORD_IN = "00:04:12:00"
CUE_RECORD_OUT = "00:04:57:00"
CUE_LICENSED_SECONDS = 45.0
DEFAULT_TARGET_LUFS = -24.0
DEFAULT_TOLERANCE_LU = 1.0

# label -> (rational string, exact actual rate, nominal count rate, dropped frames per minute)
RATE_SPECS: Dict[str, Tuple[str, Fraction, int, int]] = {
    "24": ("24/1", Fraction(24, 1), 24, 0),
    "23.976": ("24000/1001", Fraction(24000, 1001), 24, 0),
    "29.97": ("30000/1001", Fraction(30000, 1001), 30, 2),
    "59.94": ("60000/1001", Fraction(60000, 1001), 60, 4),
    "60": ("60/1", Fraction(60, 1), 60, 0),
}

RATE_ALIASES: Dict[str, str] = {
    "24": "24",
    "23.976": "23.976",
    "23.98": "23.976",
    "23.97": "23.976",
    "24000/1001": "23.976",
    "29.97": "29.97",
    "29.97fps": "29.97",
    "30000/1001": "29.97",
    "59.94": "59.94",
    "60000/1001": "59.94",
    "60": "60",
    "24/1": "24",
    "60/1": "60",
}

_TC_RE = re.compile(r"^(\d{2}):(\d{2}):(\d{2})([:;.])(\d{2})$")


# --------------------------------------------------------------------------------------
# SMPTE timecode / frame math (exact rational rates, genuine drop-frame arithmetic)
# --------------------------------------------------------------------------------------

def _normalize_rate(label: object) -> Optional[str]:
    if not isinstance(label, str):
        return None
    return RATE_ALIASES.get(label.strip().lower())


def _nominal(rate: str) -> int:
    return RATE_SPECS[rate][2]


def _drop(rate: str) -> int:
    return RATE_SPECS[rate][3]


def _actual(rate: str) -> Fraction:
    return RATE_SPECS[rate][1]


def _rational(rate: str) -> str:
    return RATE_SPECS[rate][0]


def _drop_allowed(rate: str) -> bool:
    return _drop(rate) > 0


def _frames_per_10_minutes(rate: str) -> int:
    return _nominal(rate) * 600 - 9 * _drop(rate)


def _frames_per_minute(rate: str) -> int:
    return _nominal(rate) * 60 - _drop(rate)


def _frames_per_day(rate: str) -> int:
    if _drop(rate):
        return 24 * 6 * _frames_per_10_minutes(rate)
    return _nominal(rate) * 86400


def _frames_to_tc(frames: int, rate: str) -> str:
    """Convert an exact frame count to an SMPTE label at the declared rate."""
    nominal = _nominal(rate)
    drop = _drop(rate)
    if drop:
        per_10 = _frames_per_10_minutes(rate)
        per_min = _frames_per_minute(rate)
        frames = frames % _frames_per_day(rate)
        tens = frames // per_10
        rest = frames % per_10
        if rest > drop:
            adjusted = frames + drop * 9 * tens + drop * ((rest - drop) // per_min)
        else:
            adjusted = frames + drop * 9 * tens
        sep = ";"
    else:
        adjusted = frames % _frames_per_day(rate)
        sep = ":"
    ff = adjusted % nominal
    ss = (adjusted // nominal) % 60
    mm = (adjusted // (nominal * 60)) % 60
    hh = (adjusted // (nominal * 3600)) % 24
    return f"{hh:02d}:{mm:02d}:{ss:02d}{sep}{ff:02d}"


def _df_label_to_frames(hh: int, mm: int, ss: int, ff: int, rate: str) -> int:
    total = (hh * 3600 + mm * 60 + ss) * _nominal(rate) + ff
    total_minutes = hh * 60 + mm
    return total - _drop(rate) * (total_minutes - total_minutes // 10)


def _tc_to_frame_number(
    tc: object, rate: str, drop_frame: bool
) -> Tuple[Optional[int], Optional[str], Optional[str]]:
    """Parse a timecode label. Returns (frames, error_code, error_message)."""
    if not isinstance(tc, str):
        return None, "malformed_timecode", "Timecode must be a string in HH:MM:SS:FF form."
    match = _TC_RE.match(tc.strip())
    if not match:
        return None, "malformed_timecode", f"'{tc}' is not a valid HH:MM:SS:FF timecode."
    hh = int(match.group(1))
    mm = int(match.group(2))
    ss = int(match.group(3))
    sep = match.group(4)
    ff = int(match.group(5))
    nominal = _nominal(rate)
    if drop_frame and not _drop_allowed(rate):
        return (
            None,
            "drop_frame_not_supported",
            f"{rate} fps timecode is non-drop only; pass drop_frame=false.",
        )
    if hh > 23 or mm > 59 or ss > 59:
        return (
            None,
            "timecode_out_of_range",
            f"'{tc}' has an out-of-range field; require HH<24, MM<60 and SS<60.",
        )
    if ff >= nominal:
        return (
            None,
            "timecode_out_of_range",
            f"'{tc}' frame field {ff:02d} is outside 00-{nominal - 1:02d} at {rate} fps.",
        )
    if drop_frame:
        if sep == ":":
            return (
                None,
                "malformed_timecode",
                f"Drop-frame timecode uses ';' or '.' before the frame field; '{tc}' uses ':'.",
            )
        frames = _df_label_to_frames(hh, mm, ss, ff, rate)
        expected = f"{hh:02d}:{mm:02d}:{ss:02d};{ff:02d}"
        if _frames_to_tc(frames, rate) != expected:
            return (
                None,
                "invalid_drop_frame_label",
                f"'{tc}' is not a valid {rate} drop-frame label; "
                f"the label must normalise to '{expected}' and nearby labels are skipped.",
            )
        return frames, None, None
    if sep in ";.":
        return (
            None,
            "malformed_timecode",
            f"Non-drop timecode at {rate} fps uses ':' before the frame field; '{tc}' uses '{sep}'.",
        )
    return (hh * 3600 + mm * 60 + ss) * nominal + ff, None, None


def _seconds_for_frames(frames: int, rate: str) -> float:
    return round(float(Fraction(frames) / _actual(rate)), 6)


def _floor_frames(value: object, rate: str, scale: int) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if value < 0:
        return None
    return int(Fraction(value) * _actual(rate) / scale)


def _floor_ms(frames: int, rate: str) -> int:
    return int(Fraction(frames) * 1000 / _actual(rate))


# --------------------------------------------------------------------------------------
# State models
# --------------------------------------------------------------------------------------

class ReelCut(BaseModel):
    production_id: str = Field(description="Show identifier; PROD-2026-NOCTURNE.")
    reel_id: str = Field(description="Reel identifier; REEL-04.")
    cut_id: str = Field(description="Cut identifier, such as CUT-R04-V1 or CUT-R04-V2.")
    edl_id: str = Field(description="EDL identifier paired with the cut.")
    frame_rate_label: Literal["24", "23.976", "29.97", "59.94", "60"]
    frame_rate_rational: str
    drop_frame: bool
    timeline_start_timecode: str
    record_duration_frames: int = Field(ge=0)
    record_duration_seconds: float = Field(ge=0.0)
    status: Literal["prior", "candidate"]


class EdlEvent(BaseModel):
    event_key: str
    edl_id: str
    cut_id: str
    event_number: int = Field(ge=1)
    reel_name: str
    track: Literal["V", "A", "A2", "AA", "B"]
    transition: Literal["C", "D", "W", "K"]
    transition_duration_timecode: str
    source_in: str
    source_out: str
    record_in: str
    record_out: str
    clip_name: str
    source_file: str


class MediaStream(BaseModel):
    index: int = Field(ge=0)
    codec_name: str
    codec_type: Literal["video", "audio"]
    r_frame_rate: str
    avg_frame_rate: str
    time_base: str
    start_time: str
    duration: str
    codec_long_name: Optional[str] = None
    profile: Optional[str] = None
    codec_tag_string: Optional[str] = None
    width: Optional[int] = None
    height: Optional[int] = None
    pix_fmt: Optional[str] = None
    color_space: Optional[str] = None
    color_transfer: Optional[str] = None
    color_primaries: Optional[str] = None
    field_order: Optional[str] = None
    start_pts: Optional[int] = None
    duration_ts: Optional[int] = None
    bit_rate: Optional[str] = None
    nb_frames: Optional[str] = None
    sample_rate: Optional[str] = None
    channels: Optional[int] = None
    channel_layout: Optional[str] = None
    bits_per_sample: Optional[int] = None


class MediaAsset(BaseModel):
    asset_id: str
    cut_id: str
    role: Literal["picture", "exr_sequence", "dialogue_stem", "music_source"]
    label: str
    keyframe_interval_frames: Optional[int] = Field(default=None, ge=1)
    streams: List[MediaStream] = Field(default_factory=list)


class DialogueCue(BaseModel):
    cue_key: str
    reel_id: str
    cut_id: str
    cue_index: int = Field(ge=1)
    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)
    speaker: str
    text: str


class LoudnessMeasurement(BaseModel):
    measurement_id: str
    reel_id: str
    cut_id: str
    stem_role: Literal["dialogue_stem", "full_mix", "music_stem", "effects_stem"]
    measured_integrated_lufs: float
    measurement_reference: str


class FrameRange(BaseModel):
    frame_in: int = Field(ge=0)
    frame_out: int = Field(ge=0)
    frame_count: int = Field(ge=1)


class QcFix(BaseModel):
    fix_id: str
    reel_id: str
    cut_id: str
    applied_gain_db: float
    patched_frame_range: FrameRange
    node_reference: str
    render_status_reference: str
    status: Literal["active", "superseded"]
    supersedes_fix_id: Optional[str] = None
    superseded_by_fix_id: Optional[str] = None
    recorded_at: str


class CueFinding(BaseModel):
    cue_id: str
    license_id: str
    record_in: str
    record_out: str
    frames: int = Field(ge=0)
    seconds: float = Field(ge=0.0)
    frame_rate: str
    licensed_duration_seconds: float = Field(ge=0.0)
    duration_match: bool


class LoudnessFindings(BaseModel):
    measurement_id: str
    measurement_element: str
    measurement_reference: str
    measured_integrated_lufs: float
    applied_gain_db: float
    effective_integrated_lufs: float
    target_lufs: float
    tolerance_lu: float
    band_low: float
    band_high: float
    delta_lu: float
    required_trim_db: float
    verdict: Literal["pass", "fail"]


class PatchFindings(BaseModel):
    fix_id: str
    frame_in: int = Field(ge=0)
    frame_out: int = Field(ge=0)
    frame_count: int = Field(ge=1)
    node_reference: str
    render_status_reference: str


class QcReport(BaseModel):
    report_id: str
    version: int = Field(ge=1)
    reel_id: str
    cut_id: str
    frame_rate_label: Literal["24", "23.976", "29.97", "59.94", "60"]
    frame_rate_rational: str
    issued_at: str
    status: Literal["active", "superseded"]
    supersedes_report_id: Optional[str] = None
    superseded_by_report_id: Optional[str] = None
    cue_findings: List[CueFinding] = Field(default_factory=list)
    loudness_findings: LoudnessFindings
    patch_findings: Optional[PatchFindings] = None
    overall_verdict: Literal["pass", "fail"]


# --------------------------------------------------------------------------------------
# Opening fixtures
# --------------------------------------------------------------------------------------

_EDL_V1_ROWS = [
    ("SCN-42_INT", "V", "C", "00:00:00:00", "01:00:06:00", "01:00:42:00",
     "00:00:00:00", "00:00:36:00", "SCN-42 Take 3", "A001_C012_0712AB.mov"),
    ("MARA_CU", "V", "D", "00:00:00:12", "02:14:00:00", "02:14:54:00",
     "00:00:36:00", "00:01:30:00", "MARA CU Take 5", "A002_C004_0814CD.mov"),
    ("PIER9_EXT", "V", "C", "00:00:00:00", "03:00:00:00", "03:00:36:00",
     "00:01:30:00", "00:02:06:00", "PIER9 GOLDEN HOUR", "A003_C002_0902PH.mov"),
    ("HARBOR_WIDE", "V", "C", "00:00:00:00", "04:00:00:00", "04:00:36:00",
     "00:02:06:00", "00:02:42:00", "HARBOR WIDE", "A004_C009_0915HW.mov"),
    ("SCN-45_INT", "V", "C", "00:00:00:00", "01:10:00:00", "01:10:48:00",
     "00:02:42:00", "00:03:30:00", "SCN-45 Take 2", "A005_C001_1102SC.mov"),
    ("ROOM_TONE", "A", "C", "00:00:00:00", "05:00:00:00", "05:00:42:00",
     "00:03:30:00", "00:04:12:00", "ROOM TONE MARA", "A006_C014_0213RT.wav"),
    ("PIER9_WILD", "A", "C", "00:00:00:00", "06:00:00:00", "06:01:00:00",
     "00:04:12:00", "00:05:12:00", "PIER9 WILD TRACK", "A007_C003_0730PW.wav"),
    ("HARBOR_AMB", "A", "C", "00:00:00:00", "07:00:00:00", "07:01:00:00",
     "00:05:12:00", "00:06:12:00", "HARBOR AMBIENCE", "A008_C006_0801HA.wav"),
]


def _default_reels() -> Dict[str, ReelCut]:
    return {
        PRIOR_CUT: ReelCut(
            production_id=PRODUCTION_ID,
            reel_id=REEL_ID,
            cut_id=PRIOR_CUT,
            edl_id="EDL-R04-V1",
            frame_rate_label="24",
            frame_rate_rational="24/1",
            drop_frame=False,
            timeline_start_timecode="00:00:00:00",
            record_duration_frames=8928,
            record_duration_seconds=372.0,
            status="prior",
        ),
        CANDIDATE_CUT: ReelCut(
            production_id=PRODUCTION_ID,
            reel_id=REEL_ID,
            cut_id=CANDIDATE_CUT,
            edl_id="EDL-R04-V2",
            frame_rate_label="24",
            frame_rate_rational="24/1",
            drop_frame=False,
            timeline_start_timecode="00:00:00:00",
            record_duration_frames=10008,
            record_duration_seconds=417.0,
            status="candidate",
        ),
    }


def _default_edl_events() -> Dict[str, EdlEvent]:
    out: Dict[str, EdlEvent] = {}
    for index, row in enumerate(_EDL_V1_ROWS, start=1):
        reel_name, track, transition, trans_dur, s_in, s_out, r_in, r_out, clip, src = row
        key = f"{PRIOR_CUT}:{index:03d}"
        out[key] = EdlEvent(
            event_key=key,
            edl_id="EDL-R04-V1",
            cut_id=PRIOR_CUT,
            event_number=index,
            reel_name=reel_name,
            track=track,
            transition=transition,
            transition_duration_timecode=trans_dur,
            source_in=s_in,
            source_out=s_out,
            record_in=r_in,
            record_out=r_out,
            clip_name=clip,
            source_file=src,
        )
    v2_rows: List[Tuple[str, str, str, str, str, str, str, str, str, str]] = []
    cue_in_frames = _df_label_to_frames(0, 4, 12, 0, "24")
    for index, row in enumerate(_EDL_V1_ROWS, start=1):
        reel_name, track, transition, trans_dur, s_in, s_out, r_in, r_out, clip, src = row
        if index == 7:
            v2_rows.append((
                CUE_ID, "A2", "C", "00:00:00:00", "00:00:00:00", "00:00:45:00",
                CUE_RECORD_IN, CUE_RECORD_OUT, CUE_ID, "CUE-MUS-774_MASTER.wav",
            ))
        in_frames = _df_label_to_frames(0, int(r_in[3:5]), int(r_in[6:8]), int(r_in[9:11]), "24")
        out_frames = _df_label_to_frames(0, int(r_out[3:5]), int(r_out[6:8]), int(r_out[9:11]), "24")
        shift = 1080 if in_frames >= cue_in_frames else 0
        v2_rows.append((
            reel_name, track, transition, trans_dur, s_in, s_out,
            _frames_to_tc(in_frames + shift, "24"),
            _frames_to_tc(out_frames + shift, "24"),
            clip, src,
        ))
    for index, row in enumerate(v2_rows, start=1):
        reel_name, track, transition, trans_dur, s_in, s_out, r_in, r_out, clip, src = row
        key = f"{CANDIDATE_CUT}:{index:03d}"
        out[key] = EdlEvent(
            event_key=key,
            edl_id="EDL-R04-V2",
            cut_id=CANDIDATE_CUT,
            event_number=index,
            reel_name=reel_name,
            track=track,
            transition=transition,
            transition_duration_timecode=trans_dur,
            source_in=s_in,
            source_out=s_out,
            record_in=r_in,
            record_out=r_out,
            clip_name=clip,
            source_file=src,
        )
    return out


def _video_stream(
    index: int,
    codec_name: str,
    codec_long_name: str,
    profile: Optional[str],
    codec_tag: str,
    width: int,
    height: int,
    pix_fmt: str,
    frames: int,
    rate_rational: str,
    bit_rate: str,
) -> MediaStream:
    seconds = _seconds_for_frames(frames, "24")
    return MediaStream(
        index=index,
        codec_name=codec_name,
        codec_long_name=codec_long_name,
        profile=profile,
        codec_tag_string=codec_tag,
        codec_type="video",
        width=width,
        height=height,
        pix_fmt=pix_fmt,
        color_space="bt709",
        color_transfer="bt709",
        color_primaries="bt709",
        field_order="progressive",
        r_frame_rate=rate_rational,
        avg_frame_rate=rate_rational,
        time_base="1/24",
        start_pts=0,
        start_time="0.000000",
        duration_ts=frames,
        duration=f"{seconds:.6f}",
        bit_rate=bit_rate,
        nb_frames=str(frames),
    )


def _audio_stream(
    index: int,
    codec_name: str,
    codec_long_name: str,
    channels: int,
    channel_layout: str,
    seconds: float,
    bit_rate: str,
    nb_frames: str,
) -> MediaStream:
    return MediaStream(
        index=index,
        codec_name=codec_name,
        codec_long_name=codec_long_name,
        codec_type="audio",
        sample_rate="48000",
        channels=channels,
        channel_layout=channel_layout,
        bits_per_sample=24,
        r_frame_rate="0/0",
        avg_frame_rate="0/0",
        time_base="1/48000",
        start_time="0.000000",
        duration=f"{seconds:.6f}",
        bit_rate=bit_rate,
        nb_frames=nb_frames,
    )


def _default_media_assets() -> Dict[str, MediaAsset]:
    assets = [
        MediaAsset(
            asset_id="MEDIA-R04-V1-PIC",
            cut_id=PRIOR_CUT,
            role="picture",
            label="REEL-04 V1 picture ProRes 422 HQ",
            keyframe_interval_frames=24,
            streams=[_video_stream(0, "prores", "Apple ProRes 422 HQ", "HQ", "apch",
                                   3840, 2160, "yuv422p10le", 8928, "24/1", "440000000")],
        ),
        MediaAsset(
            asset_id="MEDIA-R04-V2-PIC",
            cut_id=CANDIDATE_CUT,
            role="picture",
            label="REEL-04 V2 picture ProRes 422 HQ",
            keyframe_interval_frames=24,
            streams=[_video_stream(0, "prores", "Apple ProRes 422 HQ", "HQ", "apch",
                                   3840, 2160, "yuv422p10le", 10008, "24/1", "440000000")],
        ),
        MediaAsset(
            asset_id="MEDIA-R04-V2-EXR",
            cut_id=CANDIDATE_CUT,
            role="exr_sequence",
            label="REEL-04 V2 EXR frame sequence (all-intra)",
            keyframe_interval_frames=1,
            streams=[_video_stream(0, "exr", "OpenEXR image sequence", None, "",
                                   3840, 2160, "gbrpf32le", 10008, "24/1", "0")],
        ),
        MediaAsset(
            asset_id="MEDIA-R04-V2-DLG",
            cut_id=CANDIDATE_CUT,
            role="dialogue_stem",
            label="REEL-04 V2 dialogue stem (48 kHz 24-bit stereo)",
            keyframe_interval_frames=None,
            streams=[_audio_stream(1, "pcm_s24le", "PCM signed 24-bit little-endian",
                                   2, "stereo", 417.0, "2304000", "20016000")],
        ),
        MediaAsset(
            asset_id="MEDIA-R04-V2-MUS",
            cut_id=CANDIDATE_CUT,
            role="music_source",
            label="CUE-MUS-774 master (48 kHz 24-bit stereo)",
            keyframe_interval_frames=None,
            streams=[_audio_stream(0, "pcm_s24le", "PCM signed 24-bit little-endian",
                                   2, "stereo", CUE_LICENSED_SECONDS, "2304000", "2160000")],
        ),
    ]
    return {asset.asset_id: asset for asset in assets}


_CUE_ROWS = [
    (15, 236400, 240000, "JULIAN", "It's colder than I remember."),
    (16, 241200, 244800, "MARA", "The tide took the boat past the breakwater."),
    (17, 246000, 249600, "JULIAN", "Then we're walking home in the dark."),
    (18, 253200, 256800, "MARA", "We should have never come back."),
    (19, 298200, 301800, "JULIAN", "Then we leave at first light."),
    (20, 303600, 307200, "MARA", "The tape is the only thing that proves it."),
    (21, 312000, 315600, "RADIO", "Pier nine, all units, pier nine."),
    (22, 330000, 333600, "MARA", "Roll it again, from the top."),
]


def _default_dialogue_cues() -> Dict[str, DialogueCue]:
    out: Dict[str, DialogueCue] = {}
    for index, start_ms, end_ms, speaker, text in _CUE_ROWS:
        key = f"{CANDIDATE_CUT}:{index:04d}"
        out[key] = DialogueCue(
            cue_key=key,
            reel_id=REEL_ID,
            cut_id=CANDIDATE_CUT,
            cue_index=index,
            start_ms=start_ms,
            end_ms=end_ms,
            speaker=speaker,
            text=text,
        )
    return out


def _default_measurements() -> Dict[str, LoudnessMeasurement]:
    measurement = LoudnessMeasurement(
        measurement_id="LM-R04-V2-DLG-01",
        reel_id=REEL_ID,
        cut_id=CANDIDATE_CUT,
        stem_role="dialogue_stem",
        measured_integrated_lufs=-21.4,
        measurement_reference="dialogue_stem_full_reel_pass_2026-08-09",
    )
    return {measurement.measurement_id: measurement}


def _loudness_block(
    measurement: LoudnessMeasurement,
    applied_gain_db: float,
    target_lufs: float,
    tolerance_lu: float,
) -> LoudnessFindings:
    measured = Decimal(str(measurement.measured_integrated_lufs))
    gain = Decimal(str(applied_gain_db))
    target = Decimal(str(target_lufs))
    tolerance = Decimal(str(tolerance_lu))
    effective = measured + gain
    low = target - tolerance
    high = target + tolerance
    verdict = "pass" if (low <= effective <= high) else "fail"
    return LoudnessFindings(
        measurement_id=measurement.measurement_id,
        measurement_element=measurement.stem_role,
        measurement_reference=measurement.measurement_reference,
        measured_integrated_lufs=float(measured),
        applied_gain_db=float(gain),
        effective_integrated_lufs=float(effective),
        target_lufs=float(target),
        tolerance_lu=float(tolerance),
        band_low=float(low),
        band_high=float(high),
        delta_lu=float(measured - target),
        required_trim_db=float(target - measured),
        verdict=verdict,
    )


def _cue_finding(record_in: str, record_out: str, licensed_seconds: float, rate: str) -> CueFinding:
    in_frames, _, _ = _tc_to_frame_number(record_in, rate, False)
    out_frames, _, _ = _tc_to_frame_number(record_out, rate, False)
    frames = (out_frames or 0) - (in_frames or 0)
    licensed_frames = Fraction(str(licensed_seconds)) * _actual(rate)
    return CueFinding(
        cue_id=CUE_ID,
        license_id=CUE_LICENSE_ID,
        record_in=record_in,
        record_out=record_out,
        frames=max(frames, 0),
        seconds=_seconds_for_frames(max(frames, 0), rate),
        frame_rate=rate,
        licensed_duration_seconds=licensed_seconds,
        duration_match=Fraction(frames) == licensed_frames,
    )


def _default_reports() -> Dict[str, QcReport]:
    measurement = _default_measurements()["LM-R04-V2-DLG-01"]
    report = QcReport(
        report_id=OPENING_REPORT_ID,
        version=1,
        reel_id=REEL_ID,
        cut_id=CANDIDATE_CUT,
        frame_rate_label="24",
        frame_rate_rational="24/1",
        issued_at="2026-08-10T16:00:00Z",
        status="active",
        supersedes_report_id=None,
        superseded_by_report_id=None,
        cue_findings=[_cue_finding(CUE_RECORD_IN, CUE_RECORD_OUT, CUE_LICENSED_SECONDS, "24")],
        loudness_findings=_loudness_block(measurement, 0.0, DEFAULT_TARGET_LUFS, DEFAULT_TOLERANCE_LU),
        patch_findings=None,
        overall_verdict="fail",
    )
    return {report.report_id: report}


class FrameProbeState(BaseModel):
    current_time: str = Field(default=OPENING_TIME, description="Environment clock, ISO 8601.")
    reels: Dict[str, ReelCut] = Field(default_factory=_default_reels)
    edl_events: Dict[str, EdlEvent] = Field(default_factory=_default_edl_events)
    media_assets: Dict[str, MediaAsset] = Field(default_factory=_default_media_assets)
    dialogue_cues: Dict[str, DialogueCue] = Field(default_factory=_default_dialogue_cues)
    loudness_measurements: Dict[str, LoudnessMeasurement] = Field(default_factory=_default_measurements)
    qc_fixes: Dict[str, QcFix] = Field(default_factory=dict)
    qc_reports: Dict[str, QcReport] = Field(default_factory=_default_reports)


# --------------------------------------------------------------------------------------
# Authoring policy + domain validation
# --------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/reels",
        "/edl_events",
        "/media_assets",
        "/dialogue_cues",
        "/loudness_measurements",
        "/qc_fixes",
        "/qc_reports",
    ],
    "advance": [],
    "protected": [
        "/reels/*/production_id",
        "/reels/*/reel_id",
        "/reels/*/cut_id",
        "/reels/*/edl_id",
        "/reels/*/frame_rate_rational",
        "/reels/*/timeline_start_timecode",
    ],
    "collections": {
        "/reels": {"key": "cut_id"},
        "/edl_events": {"key": "event_key"},
        "/media_assets": {"key": "asset_id"},
        "/dialogue_cues": {"key": "cue_key"},
        "/loudness_measurements": {"key": "measurement_id"},
        "/qc_fixes": {"key": "fix_id"},
        "/qc_reports": {"key": "report_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authored states that break cut, report or fix invariants."""

    def section(state: dict, name: str) -> dict:
        value = state.get(name) if isinstance(state, dict) else None
        return value if isinstance(value, dict) else {}

    reels = section(after, "reels")
    reports = section(after, "qc_reports")
    fixes = section(after, "qc_fixes")

    for name in ("edl_events", "media_assets", "dialogue_cues",
                 "loudness_measurements", "qc_fixes", "qc_reports"):
        for key, row in section(after, name).items():
            if not isinstance(row, dict):
                raise ValueError(f"{name}[{key}] must be an object.")
            cut_id = row.get("cut_id")
            if cut_id not in reels:
                raise ValueError(
                    f"{name}[{key}].cut_id '{cut_id}' does not match a cut in /reels; "
                    f"use one of {sorted(reels)}."
                )
            expected_reel = reels[cut_id].get("reel_id")
            if "reel_id" in row and row.get("reel_id") != expected_reel:
                raise ValueError(
                    f"{name}[{key}].reel_id '{row.get('reel_id')}' must be '{expected_reel}' "
                    f"for cut '{cut_id}'."
                )

    for cut_id, row in reels.items():
        old = section(before, "reels").get(cut_id)
        if not isinstance(old, dict):
            continue
        for field in ("production_id", "reel_id", "edl_id", "frame_rate_label",
                      "frame_rate_rational", "drop_frame", "timeline_start_timecode",
                      "record_duration_frames", "record_duration_seconds", "status"):
            if old.get(field) != row.get(field):
                raise ValueError(
                    f"/reels/{cut_id}/{field} is fixed cut metadata and cannot change "
                    f"from {old.get(field)!r}."
                )

    for report_id, report in reports.items():
        old = section(before, "qc_reports").get(report_id)
        if isinstance(old, dict):
            for field in ("version", "reel_id", "cut_id", "frame_rate_label",
                          "frame_rate_rational", "issued_at", "supersedes_report_id",
                          "cue_findings", "loudness_findings", "patch_findings",
                          "overall_verdict"):
                if old.get(field) != report.get(field):
                    raise ValueError(
                        f"/qc_reports/{report_id}/{field} is issued evidence and cannot be "
                        f"rewritten; supersede the report instead."
                    )
            if old.get("status") == "superseded" and report.get("status") != "superseded":
                raise ValueError(
                    f"/qc_reports/{report_id}/status must stay 'superseded'; a retired report "
                    f"is never reactivated."
                )
        patch = report.get("patch_findings") or {}
        cited = patch.get("fix_id") if isinstance(patch, dict) else None
        if cited is not None:
            fix = fixes.get(cited)
            if not isinstance(fix, dict) or fix.get("cut_id") != report.get("cut_id"):
                raise ValueError(
                    f"/qc_reports/{report_id}/patch_findings/fix_id '{cited}' must name a "
                    f"QCFix recorded for cut '{report.get('cut_id')}'."
                )
        if report.get("status") == "superseded":
            follower = reports.get(report.get("superseded_by_report_id"))
            if not isinstance(follower, dict):
                raise ValueError(
                    f"/qc_reports/{report_id}/superseded_by_report_id must name an existing report."
                )
            if follower.get("supersedes_report_id") != report_id:
                raise ValueError(
                    f"/qc_reports/{follower.get('report_id')}/supersedes_report_id must be "
                    f"'{report_id}'."
                )
            if follower.get("version") != (report.get("version") or 0) + 1:
                raise ValueError(
                    f"/qc_reports/{follower.get('report_id')}/version must be "
                    f"{(report.get('version') or 0) + 1}."
                )

    active_reports: Dict[Tuple[Optional[str], Optional[str]], str] = {}
    for report_id, report in reports.items():
        if report.get("status") == "active":
            key = (report.get("reel_id"), report.get("cut_id"))
            if key in active_reports:
                raise ValueError(
                    f"/qc_reports/{report_id}/status: cut '{key[1]}' already has active report "
                    f"'{active_reports[key]}'; exactly one active report per reel and cut."
                )
            active_reports[key] = report_id

    for fix_id, fix in fixes.items():
        old = section(before, "qc_fixes").get(fix_id)
        if isinstance(old, dict):
            for field in ("reel_id", "cut_id", "applied_gain_db", "patched_frame_range",
                          "node_reference", "render_status_reference", "recorded_at",
                          "supersedes_fix_id"):
                if old.get(field) != fix.get(field):
                    raise ValueError(
                        f"/qc_fixes/{fix_id}/{field} is an immutable recorded fix; record a new "
                        f"fix that names '{fix_id}' in supersedes_fix_id."
                    )
            if old.get("status") == "superseded" and fix.get("status") != "superseded":
                raise ValueError(
                    f"/qc_fixes/{fix_id}/status must stay 'superseded' once retired."
                )

    active_fixes: Dict[Tuple[Optional[str], Optional[str]], str] = {}
    for fix_id, fix in fixes.items():
        if fix.get("status") == "active":
            key = (fix.get("reel_id"), fix.get("cut_id"))
            if key in active_fixes:
                raise ValueError(
                    f"/qc_fixes/{fix_id}/status: cut '{key[1]}' already has active fix "
                    f"'{active_fixes[key]}'; at most one active fix per reel and cut."
                )
            active_fixes[key] = fix_id


DATABASE_SCHEMA = [
    ReelCut,
    EdlEvent,
    MediaStream,
    MediaAsset,
    DialogueCue,
    LoudnessMeasurement,
    FrameRange,
    QcFix,
    CueFinding,
    LoudnessFindings,
    PatchFindings,
    QcReport,
    FrameProbeState,
]


# --------------------------------------------------------------------------------------
# Helpers shared by the tools
# --------------------------------------------------------------------------------------

def _error(code: str, message: str, field: str) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


def _as_number(value: object) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if not math.isfinite(number):
        return None
    return number


def _as_int(value: object) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _is_text(value: object) -> bool:
    return isinstance(value, str) and value.strip() != ""


def _next_identifier(prefix: str, existing: List[str]) -> str:
    sequence = 1
    for key in existing:
        if key.startswith(prefix):
            tail = key[len(prefix):]
            if tail.isdigit():
                sequence = max(sequence, int(tail) + 1)
    return f"{prefix}{sequence:03d}"


class FrameProbe:
    """Lead assistant editor's NLE timeline console for PROD-2026-NOCTURNE."""

    def __init__(self, config: dict):
        self.config = FrameProbeState(**config)

    # ---------------------------------------------------------------- internal helpers

    def _cut(self, cut_id: object) -> Optional[ReelCut]:
        if not isinstance(cut_id, str):
            return None
        return self.config.reels.get(cut_id)

    def _active_report(self, reel_id: str, cut_id: str) -> Optional[QcReport]:
        for report in self.config.qc_reports.values():
            if report.reel_id == reel_id and report.cut_id == cut_id and report.status == "active":
                return report
        return None

    def _active_fix(self, reel_id: str, cut_id: str) -> Optional[QcFix]:
        for fix in self.config.qc_fixes.values():
            if fix.reel_id == reel_id and fix.cut_id == cut_id and fix.status == "active":
                return fix
        return None

    def _evidence_stale(self, report: QcReport) -> bool:
        if report.patch_findings is None:
            return False
        fix = self.config.qc_fixes.get(report.patch_findings.fix_id)
        return fix is None or fix.status != "active"

    def _report_summary(self, report: Optional[QcReport]) -> Optional[dict]:
        if report is None:
            return None
        stale = self._evidence_stale(report)
        return {
            "report_id": report.report_id,
            "version": report.version,
            "status": report.status,
            "evidence_stale": stale,
            "citable": report.status == "active" and not stale,
            "overall_verdict": report.overall_verdict,
            "issued_at": report.issued_at,
        }

    def _report_row(self, report: QcReport) -> dict:
        stale = self._evidence_stale(report)
        return {
            "report_id": report.report_id,
            "version": report.version,
            "reel_id": report.reel_id,
            "cut_id": report.cut_id,
            "frame_rate_label": report.frame_rate_label,
            "frame_rate_rational": report.frame_rate_rational,
            "issued_at": report.issued_at,
            "status": report.status,
            "evidence_stale": stale,
            "citable": report.status == "active" and not stale,
            "supersedes_report_id": report.supersedes_report_id,
            "superseded_by_report_id": report.superseded_by_report_id,
            "cue_findings": [finding.model_dump() for finding in report.cue_findings],
            "loudness_findings": report.loudness_findings.model_dump(),
            "patch_findings": report.patch_findings.model_dump()
            if report.patch_findings is not None
            else None,
            "overall_verdict": report.overall_verdict,
        }

    @staticmethod
    def _fix_row(fix: QcFix) -> dict:
        return {
            "fix_id": fix.fix_id,
            "reel_id": fix.reel_id,
            "cut_id": fix.cut_id,
            "applied_gain_db": fix.applied_gain_db,
            "patched_frame_range": fix.patched_frame_range.model_dump(),
            "node_reference": fix.node_reference,
            "render_status_reference": fix.render_status_reference,
            "status": fix.status,
            "supersedes_fix_id": fix.supersedes_fix_id,
            "superseded_by_fix_id": fix.superseded_by_fix_id,
            "recorded_at": fix.recorded_at,
        }

    @staticmethod
    def _install(candidate: FrameProbeState) -> FrameProbeState:
        FrameProbeState(**candidate.model_dump())
        return candidate

    # ---------------------------------------------------------------- read tools

    @tool
    def list_reel_cuts(self) -> dict:
        """List the REEL-04 cuts with their native rate, EDL and active QC standing.

        Args:
            None.

        Returns:
            cuts ordered prior then candidate, each with production_id, reel_id, cut_id,
            edl_id, frame_rate_label, frame_rate_rational, drop_frame,
            timeline_start_timecode, record_duration_frames, record_duration_seconds,
            status, and the active_qc_report summary or null. Also total.
        """
        cuts = sorted(
            self.config.reels.values(),
            key=lambda cut: (0 if cut.status == "prior" else 1, cut.cut_id),
        )
        rows = []
        for cut in cuts:
            report = self._active_report(cut.reel_id, cut.cut_id)
            rows.append({
                "production_id": cut.production_id,
                "reel_id": cut.reel_id,
                "cut_id": cut.cut_id,
                "edl_id": cut.edl_id,
                "frame_rate_label": cut.frame_rate_label,
                "frame_rate_rational": cut.frame_rate_rational,
                "drop_frame": cut.drop_frame,
                "timeline_start_timecode": cut.timeline_start_timecode,
                "record_duration_frames": cut.record_duration_frames,
                "record_duration_seconds": cut.record_duration_seconds,
                "status": cut.status,
                "active_qc_report": self._report_summary(report),
            })
        return {"cuts": rows, "total": len(rows)}

    @tool
    def get_reel_cut(self, cut_id: str) -> dict:
        """Read one cut's full metadata plus its assets, measurements and active QC report.

        Args:
            cut_id: Cut identifier from list_reel_cuts, such as CUT-R04-V2.

        Returns:
            The cut's production, reel, EDL, native rate rational, drop-frame flag, timeline
            start timecode and record duration, plus media_assets summaries,
            stored_measurements and the active_qc_report summary (null when none is active).
        """
        cut = self._cut(cut_id)
        if cut is None:
            return _error(
                "unknown_cut",
                f"No cut exists for cut_id {cut_id!r}; use a cut_id from list_reel_cuts.",
                "cut_id",
            )
        assets = [
            {
                "asset_id": asset.asset_id,
                "role": asset.role,
                "label": asset.label,
                "stream_count": len(asset.streams),
            }
            for asset in self.config.media_assets.values()
            if asset.cut_id == cut.cut_id
        ]
        assets.sort(key=lambda row: row["asset_id"])
        measurements = [
            {
                "measurement_id": measurement.measurement_id,
                "stem_role": measurement.stem_role,
                "measured_integrated_lufs": measurement.measured_integrated_lufs,
                "measurement_reference": measurement.measurement_reference,
            }
            for measurement in self.config.loudness_measurements.values()
            if measurement.cut_id == cut.cut_id
        ]
        measurements.sort(key=lambda row: row["measurement_id"])
        return {
            "production_id": cut.production_id,
            "reel_id": cut.reel_id,
            "cut_id": cut.cut_id,
            "edl_id": cut.edl_id,
            "frame_rate_label": cut.frame_rate_label,
            "frame_rate_rational": cut.frame_rate_rational,
            "drop_frame": cut.drop_frame,
            "timeline_start_timecode": cut.timeline_start_timecode,
            "record_duration_frames": cut.record_duration_frames,
            "record_duration_seconds": cut.record_duration_seconds,
            "status": cut.status,
            "media_assets": assets,
            "stored_measurements": measurements,
            "active_qc_report": self._report_summary(self._active_report(cut.reel_id, cut.cut_id)),
        }

    @tool
    def convert_smpte_timecode(
        self,
        frame_rate: Literal["24", "23.976", "29.97", "59.94", "60"],
        drop_frame: bool,
        timecode: Optional[str] = None,
        frames: Optional[int] = None,
        target_frame_rate: Optional[Literal["24", "23.976", "29.97", "59.94", "60"]] = None,
        target_drop_frame: Optional[bool] = False,
    ) -> dict:
        """Convert between SMPTE timecode and frame number, optionally rebasing the same frames.

        Args:
            frame_rate: Native rate label from 24, 23.976, 29.97, 59.94 or 60.
            drop_frame: True only at 29.97 or 59.94; 24, 23.976 and 60 are non-drop only.
            timecode: HH:MM:SS:FF for non-drop, HH:MM:SS;FF for drop. Give exactly one of
                timecode or frames.
            frames: Non-negative frame number. Give exactly one of timecode or frames.
            target_frame_rate: Optional rate label for same-frame-count rebasing.
            target_drop_frame: Drop flag for the target rate; defaults false.

        Returns:
            frames, seconds from the exact actual rate, normalized timecode, nominal_fps and
            actual_fps, plus target_frame_rate, target_frame_rate_rational, target_drop_frame,
            target_timecode and target_seconds when a target rate is supplied.
        """
        rate = _normalize_rate(frame_rate)
        if rate is None:
            return _error(
                "unknown_frame_rate",
                f"{frame_rate!r} is not a supported rate; use 24, 23.976, 29.97, 59.94 or 60.",
                "frame_rate",
            )
        if not isinstance(drop_frame, bool):
            return _error("invalid_argument_type", "drop_frame must be a boolean.", "drop_frame")
        if drop_frame and not _drop_allowed(rate):
            return _error(
                "drop_frame_not_supported",
                f"{rate} fps timecode is non-drop only; pass drop_frame=false.",
                "drop_frame",
            )
        if not isinstance(target_drop_frame, bool):
            return _error(
                "invalid_argument_type",
                "target_drop_frame must be a boolean.",
                "target_drop_frame",
            )
        if target_frame_rate is None:
            if target_drop_frame:
                return _error(
                    "invalid_argument_combination",
                    "target_drop_frame requires target_frame_rate.",
                    "target_drop_frame",
                )
            target = None
        else:
            target = _normalize_rate(target_frame_rate)
            if target is None:
                return _error(
                    "unknown_frame_rate",
                    f"{target_frame_rate!r} is not a supported target rate; use 24, 23.976, "
                    f"29.97, 59.94 or 60.",
                    "target_frame_rate",
                )
            if target_drop_frame and not _drop_allowed(target):
                return _error(
                    "drop_frame_not_supported",
                    f"Target rate {target} fps is non-drop only; pass target_drop_frame=false.",
                    "target_drop_frame",
                )

        if (timecode is None) == (frames is None):
            return _error(
                "invalid_argument_combination",
                "Provide exactly one of timecode or frames.",
                "timecode" if timecode is not None else "frames",
            )

        if timecode is not None:
            frame_number, code, message = _tc_to_frame_number(timecode, rate, drop_frame)
            if frame_number is None:
                return _error(code or "malformed_timecode", message or "Invalid timecode.", "timecode")
        else:
            frame_number = _as_int(frames)
            if frame_number is None or frame_number < 0:
                return _error(
                    "invalid_frame_count",
                    "frames must be a non-negative integer.",
                    "frames",
                )

        result = {
            "frame_rate": rate,
            "frame_rate_rational": _rational(rate),
            "drop_frame": drop_frame,
            "nominal_fps": _nominal(rate),
            "actual_fps": round(float(_actual(rate)), 3),
            "frames": frame_number,
            "seconds": _seconds_for_frames(frame_number, rate),
            "timecode": _frames_to_tc(frame_number, rate),
            "target_frame_rate": None,
            "target_frame_rate_rational": None,
            "target_drop_frame": None,
            "target_timecode": None,
            "target_seconds": None,
        }
        if target is not None:
            result["target_frame_rate"] = target
            result["target_frame_rate_rational"] = _rational(target)
            result["target_drop_frame"] = target_drop_frame
            result["target_timecode"] = _frames_to_tc(frame_number, target)
            result["target_seconds"] = _seconds_for_frames(frame_number, target)
        return result

    @tool
    def probe_media_stream(
        self,
        cut_id: str,
        role: Literal["picture", "exr_sequence", "dialogue_stem", "music_source"],
        stream_index: Optional[int] = None,
    ) -> dict:
        """Read a registered cut asset's ffprobe-shaped stream headers.

        Args:
            cut_id: Cut identifier from list_reel_cuts.
            role: Asset role: picture, exr_sequence, dialogue_stem or music_source.
            stream_index: Optional zero-based stream index; omit to return all streams.

        Returns:
            asset_id, cut_id, role, label, rate_mismatch, findings and streams, keeping
            ffprobe string typing for duration, bit_rate, nb_frames, sample_rate and rational
            frame rates. A r_frame_rate differing from the cut rational is reported, not fixed.
        """
        cut = self._cut(cut_id)
        if cut is None:
            return _error(
                "unknown_cut",
                f"No cut exists for cut_id {cut_id!r}; use a cut_id from list_reel_cuts.",
                "cut_id",
            )
        asset = None
        for candidate in self.config.media_assets.values():
            if candidate.cut_id == cut.cut_id and candidate.role == role:
                asset = candidate
                break
        if asset is None:
            return _error(
                "unknown_asset_role",
                f"No asset of role {role!r} is registered for cut {cut.cut_id!r}.",
                "role",
            )
        streams = list(asset.streams)
        if stream_index is not None:
            checked = _as_int(stream_index)
            if checked is None:
                return _error(
                    "invalid_argument_type", "stream_index must be an integer.", "stream_index"
                )
            streams = [stream for stream in streams if stream.index == checked]
            if not streams:
                return _error(
                    "unknown_stream_index",
                    f"Asset {asset.asset_id!r} has no stream index {checked}; available indexes "
                    f"are {[stream.index for stream in asset.streams]}.",
                    "stream_index",
                )
        findings = []
        for stream in streams:
            if stream.codec_type != "video":
                continue
            if stream.r_frame_rate not in ("0/0", cut.frame_rate_rational):
                findings.append({
                    "code": "frame_rate_mismatch",
                    "stream_index": stream.index,
                    "stream_frame_rate": stream.r_frame_rate,
                    "cut_frame_rate": cut.frame_rate_rational,
                    "message": f"Stream {stream.index} reports {stream.r_frame_rate} but cut "
                               f"{cut.cut_id} is {cut.frame_rate_rational}.",
                })
        return {
            "asset_id": asset.asset_id,
            "cut_id": asset.cut_id,
            "role": asset.role,
            "label": asset.label,
            "rate_mismatch": bool(findings),
            "findings": findings,
            "streams": [stream.model_dump(exclude_none=True) for stream in streams],
        }

    @tool
    def extract_timeline_keyframes(
        self,
        cut_id: str,
        record_in_timecode: str,
        record_out_timecode: str,
        asset_role: Optional[Literal["picture", "exr_sequence"]] = "picture",
    ) -> dict:
        """List ordered keyframes inside a record range at the cut's exact native rate.

        Args:
            cut_id: Cut identifier from list_reel_cuts.
            record_in_timecode: Range start as SMPTE timecode at the cut rate; inclusive.
            record_out_timecode: Range end as SMPTE timecode at the cut rate; exclusive.
            asset_role: picture (24-frame keyframe interval) or exr_sequence (all-intra);
                defaults to picture.

        Returns:
            cut_id, asset_id, asset_role, record_in, record_out, frame_rate, keyframe_count
            and keyframes, each with frame, timecode, pts_time, key_frame, pict_type and
            offset_frames from the range start. An in-range empty result is a success.
        """
        cut = self._cut(cut_id)
        if cut is None:
            return _error(
                "unknown_cut",
                f"No cut exists for cut_id {cut_id!r}; use a cut_id from list_reel_cuts.",
                "cut_id",
            )
        in_frames, code, message = _tc_to_frame_number(
            record_in_timecode, cut.frame_rate_label, cut.drop_frame
        )
        if in_frames is None:
            return _error(code or "malformed_timecode", message or "Invalid timecode.",
                          "record_in_timecode")
        out_frames, code, message = _tc_to_frame_number(
            record_out_timecode, cut.frame_rate_label, cut.drop_frame
        )
        if out_frames is None:
            return _error(code or "malformed_timecode", message or "Invalid timecode.",
                          "record_out_timecode")
        if out_frames <= in_frames:
            return _error(
                "invalid_record_range",
                f"record_out_timecode must be later than record_in_timecode.",
                "record_out_timecode",
            )
        asset = None
        for candidate in self.config.media_assets.values():
            if candidate.cut_id == cut.cut_id and candidate.role == asset_role:
                asset = candidate
                break
        if asset is None:
            return _error(
                "unknown_asset_role",
                f"No asset of role {asset_role!r} is registered for cut {cut.cut_id!r}.",
                "asset_role",
            )
        if asset.keyframe_interval_frames is None:
            return _error(
                "no_keyframe_data",
                f"Asset {asset.asset_id!r} carries no keyframe interval to sample.",
                "asset_role",
            )
        start_frames, _, _ = _tc_to_frame_number(
            cut.timeline_start_timecode, cut.frame_rate_label, cut.drop_frame
        )
        start_frames = start_frames or 0
        interval = asset.keyframe_interval_frames
        limit = min(out_frames, start_frames + cut.record_duration_frames)
        keyframes = []
        frame = in_frames
        while frame < limit:
            if (frame - start_frames) % interval == 0:
                keyframes.append({
                    "frame": frame,
                    "timecode": _frames_to_tc(frame, cut.frame_rate_label),
                    "pts_time": _seconds_for_frames(frame, cut.frame_rate_label),
                    "key_frame": True,
                    "pict_type": "I",
                    "offset_frames": frame - in_frames,
                })
            frame += 1
        return {
            "cut_id": cut.cut_id,
            "asset_id": asset.asset_id,
            "asset_role": asset.role,
            "record_in": record_in_timecode,
            "record_out": record_out_timecode,
            "frame_rate": cut.frame_rate_label,
            "keyframe_count": len(keyframes),
            "keyframes": keyframes,
        }

    @tool
    def search_dialogue_timecodes(
        self,
        cut_id: str,
        start_timecode: Optional[str] = None,
        end_timecode: Optional[str] = None,
        start_ms: Optional[int] = None,
        end_ms: Optional[int] = None,
        start_frame: Optional[int] = None,
        end_frame: Optional[int] = None,
        speaker: Optional[str] = None,
        text_contains: Optional[str] = None,
        limit: Optional[int] = 50,
    ) -> dict:
        """Find dialogue subtitle cues overlapping one declared window on a cut.

        Args:
            cut_id: Cut identifier from list_reel_cuts.
            start_timecode: Window start as SMPTE timecode at the cut rate; pair with
                end_timecode.
            end_timecode: Window end as SMPTE timecode at the cut rate.
            start_ms: Window start in milliseconds from timeline start; pair with end_ms.
            end_ms: Window end in milliseconds from timeline start.
            start_frame: Window start frame at the cut rate; pair with end_frame.
            end_frame: Window end frame at the cut rate, exclusive.
            speaker: Optional exact speaker label filter.
            text_contains: Optional case-insensitive dialogue substring filter.
            limit: Maximum cues to return; default 50, valid 1 to 200.

        Returns:
            cut_id, the normalized window (start_frames, end_frames, both SMPTE timecodes and
            milliseconds), total matched and cues with cue_index, start_ms, end_ms, both
            derived timecodes, overlap_frames, speaker and text. Empty results are successful.
        """
        cut = self._cut(cut_id)
        if cut is None:
            return _error(
                "unknown_cut",
                f"No cut exists for cut_id {cut_id!r}; use a cut_id from list_reel_cuts.",
                "cut_id",
            )
        rate = cut.frame_rate_label
        pairs = {
            "timecode": (start_timecode, end_timecode, "start_timecode"),
            "ms": (start_ms, end_ms, "start_ms"),
            "frame": (start_frame, end_frame, "start_frame"),
        }
        provided = [name for name, values in pairs.items() if values[0] is not None or values[1] is not None]
        if len(provided) != 1:
            field_hint = pairs[provided[0]][2] if provided else "start_ms"
            return _error(
                "ambiguous_window_units",
                "Provide exactly one complete window pair: timecode, milliseconds or frames.",
                field_hint,
            )
        unit = provided[0]
        first, second, field_name = pairs[unit]
        if first is None or second is None:
            return _error(
                "incomplete_window",
                f"Provide both {field_name} and its matching end value.",
                field_name,
            )
        if unit == "timecode":
            in_frames, code, message = _tc_to_frame_number(first, rate, cut.drop_frame)
            if in_frames is None:
                return _error(code or "malformed_timecode", message or "Invalid timecode.",
                              "start_timecode")
            out_frames, code, message = _tc_to_frame_number(second, rate, cut.drop_frame)
            if out_frames is None:
                return _error(code or "malformed_timecode", message or "Invalid timecode.",
                              "end_timecode")
            window_start_ms = _floor_ms(in_frames, rate)
            window_end_ms = _floor_ms(out_frames, rate)
        elif unit == "ms":
            checked_start = _as_int(first)
            checked_end = _as_int(second)
            if checked_start is None or checked_end is None or checked_start < 0 or checked_end < 0:
                return _error(
                    "invalid_window",
                    "start_ms and end_ms must be non-negative integers.",
                    field_name,
                )
            in_frames = _floor_frames(checked_start, rate, 1000)
            out_frames = _floor_frames(checked_end, rate, 1000)
            window_start_ms, window_end_ms = checked_start, checked_end
        else:
            checked_start = _as_int(first)
            checked_end = _as_int(second)
            if checked_start is None or checked_end is None or checked_start < 0 or checked_end < 0:
                return _error(
                    "invalid_window",
                    "start_frame and end_frame must be non-negative integers.",
                    field_name,
                )
            in_frames, out_frames = checked_start, checked_end
            window_start_ms = _floor_ms(in_frames, rate)
            window_end_ms = _floor_ms(out_frames, rate)
        if out_frames <= in_frames:
            return _error(
                "invalid_window",
                "The window end must be later than the window start.",
                field_name,
            )
        if out_frames > cut.record_duration_frames:
            return _error(
                "window_outside_reel",
                f"The window ends at frame {out_frames}, beyond cut {cut.cut_id} which is "
                f"{cut.record_duration_frames} frames long.",
                field_name,
            )
        checked_limit = _as_int(limit)
        if checked_limit is None or checked_limit < 1 or checked_limit > 200:
            return _error(
                "invalid_limit",
                "limit must be an integer from 1 to 200.",
                "limit",
            )
        if speaker is not None and not isinstance(speaker, str):
            return _error("invalid_argument_type", "speaker must be a string.", "speaker")
        if text_contains is not None and not isinstance(text_contains, str):
            return _error(
                "invalid_argument_type", "text_contains must be a string.", "text_contains"
            )
        needle = text_contains.lower() if isinstance(text_contains, str) else None
        matches = []
        for cue in self.config.dialogue_cues.values():
            if cue.cut_id != cut.cut_id:
                continue
            cue_start = _floor_frames(cue.start_ms, rate, 1000) or 0
            cue_end = _floor_frames(cue.end_ms, rate, 1000) or 0
            overlap = min(cue_end, out_frames) - max(cue_start, in_frames)
            if overlap <= 0:
                continue
            if speaker is not None and cue.speaker != speaker:
                continue
            if needle is not None and needle not in cue.text.lower():
                continue
            matches.append({
                "cue_index": cue.cue_index,
                "start_ms": cue.start_ms,
                "end_ms": cue.end_ms,
                "start_timecode": _frames_to_tc(cue_start, rate),
                "end_timecode": _frames_to_tc(cue_end, rate),
                "overlap_frames": overlap,
                "speaker": cue.speaker,
                "text": cue.text,
            })
        matches.sort(key=lambda row: (row["start_ms"], row["cue_index"]))
        return {
            "cut_id": cut.cut_id,
            "window": {
                "start_frames": in_frames,
                "end_frames": out_frames,
                "start_timecode": _frames_to_tc(in_frames, rate),
                "end_timecode": _frames_to_tc(out_frames, rate),
                "start_ms": window_start_ms,
                "end_ms": window_end_ms,
            },
            "total": len(matches),
            "cues": matches[:checked_limit],
        }

    @tool
    def validate_loudness_lufs(
        self,
        measurement_id: str,
        applied_gain_db: Optional[float] = 0.0,
        target_lufs: Optional[float] = DEFAULT_TARGET_LUFS,
        tolerance_lu: Optional[float] = DEFAULT_TOLERANCE_LU,
    ) -> dict:
        """Evaluate a stored stem measurement against the studio delivery band.

        Args:
            measurement_id: Stored measurement identifier from get_reel_cut, such as
                LM-R04-V2-DLG-01.
            applied_gain_db: Linear gain applied to the stem in dB (1 LU = 1 dB); default 0.0,
                valid -10.0 through 10.0.
            target_lufs: Target integrated loudness; default -24.0, valid -40.0 through -5.0.
            tolerance_lu: Symmetric tolerance in LU; default 1.0, valid 0.1 through 6.0.

        Returns:
            The measurement element and reference, measured, applied and effective integrated
            loudness, target, tolerance, band_low_lufs and band_high_lufs, delta_lu,
            required_trim_db, remaining_trim_db and the inclusive-band verdict. Reports only;
            it never declares a master compliant.
        """
        measurement = self.config.loudness_measurements.get(
            measurement_id if isinstance(measurement_id, str) else ""
        )
        if measurement is None:
            return _error(
                "unknown_measurement",
                f"No stored loudness measurement exists for measurement_id {measurement_id!r}; "
                f"use a measurement_id from get_reel_cut.",
                "measurement_id",
            )
        gain = _as_number(applied_gain_db)
        if gain is None or gain < -10.0 or gain > 10.0:
            return _error(
                "invalid_gain",
                "applied_gain_db must be a number from -10.0 through 10.0.",
                "applied_gain_db",
            )
        target = _as_number(target_lufs)
        if target is None or target < -40.0 or target > -5.0:
            return _error(
                "invalid_target",
                "target_lufs must be a number from -40.0 through -5.0.",
                "target_lufs",
            )
        tolerance = _as_number(tolerance_lu)
        if tolerance is None or tolerance < 0.1 or tolerance > 6.0:
            return _error(
                "invalid_tolerance",
                "tolerance_lu must be a number from 0.1 through 6.0.",
                "tolerance_lu",
            )
        findings = _loudness_block(measurement, gain, target, tolerance)
        return {
            "measurement_id": measurement.measurement_id,
            "cut_id": measurement.cut_id,
            "measurement_element": measurement.stem_role,
            "spec_basis": (
                "studio delivery spec derived from ATSC A/85; "
                f"{measurement.stem_role} measurement, not a full-programme BS.1770 measurement"
            ),
            "measured_integrated_lufs": findings.measured_integrated_lufs,
            "applied_gain_db": findings.applied_gain_db,
            "effective_integrated_lufs": findings.effective_integrated_lufs,
            "target_lufs": findings.target_lufs,
            "tolerance_lu": findings.tolerance_lu,
            "band_low_lufs": findings.band_low,
            "band_high_lufs": findings.band_high,
            "delta_lu": findings.delta_lu,
            "required_trim_db": findings.required_trim_db,
            "remaining_trim_db": float(
                Decimal(str(findings.target_lufs)) - Decimal(str(findings.effective_integrated_lufs))
            ),
            "verdict": findings.verdict,
        }

    @tool
    def diff_edit_decision_lists(
        self,
        base_cut_id: str,
        compare_cut_id: str,
        track_filter: Optional[Literal["V", "A", "A2", "AA", "B"]] = None,
    ) -> dict:
        """Structurally compare two cuts' EDLs so an insertion is reported once with its ripple.

        Args:
            base_cut_id: Baseline cut identifier from list_reel_cuts, such as CUT-R04-V1.
            compare_cut_id: Comparison cut identifier, such as CUT-R04-V2.
            track_filter: Optional track filter V, A, A2, AA or B; omit to compare all tracks.

        Returns:
            base_edl_id, compare_edl_id, frame_rate, the non-unchanged changes (each with
            change_type, record_in, record_out, frames, seconds, ripple_frames, reel_name and
            clip_name), a classified summary and cumulative_ripple_frames.
        """
        base = self._cut(base_cut_id)
        if base is None:
            return _error(
                "unknown_cut",
                f"No cut exists for base_cut_id {base_cut_id!r}; use a cut_id from list_reel_cuts.",
                "base_cut_id",
            )
        compare = self._cut(compare_cut_id)
        if compare is None:
            return _error(
                "unknown_cut",
                f"No cut exists for compare_cut_id {compare_cut_id!r}; use a cut_id from "
                f"list_reel_cuts.",
                "compare_cut_id",
            )
        if track_filter is not None and track_filter not in ("V", "A", "A2", "AA", "B"):
            return _error(
                "invalid_track_filter",
                "track_filter must be one of V, A, A2, AA or B.",
                "track_filter",
            )
        if (base.frame_rate_rational != compare.frame_rate_rational
                or base.drop_frame != compare.drop_frame):
            return _error(
                "edl_format_mismatch",
                f"Cuts {base.cut_id} ({base.frame_rate_rational}, drop_frame="
                f"{base.drop_frame}) and {compare.cut_id} ({compare.frame_rate_rational}, "
                f"drop_frame={compare.drop_frame}) do not share the same native rate and "
                f"drop-frame flag.",
                "compare_cut_id",
            )
        rate = base.frame_rate_label

        def collect(cut: ReelCut) -> List[EdlEvent]:
            rows = [event for event in self.config.edl_events.values() if event.cut_id == cut.cut_id]
            if track_filter is not None:
                rows = [event for event in rows if event.track == track_filter]
            rows.sort(key=lambda event: (event.event_number, event.record_in))
            return rows

        base_events = collect(base)
        compare_events = collect(compare)
        if not base_events or not compare_events:
            return _error(
                "empty_edl",
                f"Cut {base.cut_id if not base_events else compare.cut_id} has no EDL events "
                f"for the requested track filter.",
                "track_filter" if track_filter is not None else "compare_cut_id",
            )

        def index_events(events: List[EdlEvent]) -> Dict[Tuple[str, str, str, int], EdlEvent]:
            seen: Dict[Tuple[str, str, str], int] = {}
            indexed: Dict[Tuple[str, str, str, int], EdlEvent] = {}
            for event in events:
                stem = (event.reel_name, event.track, event.clip_name)
                seen[stem] = seen.get(stem, 0) + 1
                indexed[stem + (seen[stem],)] = event
            return indexed

        base_index = index_events(base_events)
        compare_index = index_events(compare_events)

        def record_in_frames(event: EdlEvent, owner: ReelCut) -> int:
            parsed, _, _ = _tc_to_frame_number(event.record_in, owner.frame_rate_label, owner.drop_frame)
            return parsed or 0

        def record_out_frames(event: EdlEvent, owner: ReelCut) -> int:
            parsed, _, _ = _tc_to_frame_number(event.record_out, owner.frame_rate_label, owner.drop_frame)
            return parsed or 0

        inserted = [event for key, event in compare_index.items() if key not in base_index]
        removed = [event for key, event in base_index.items() if key not in compare_index]
        matches = [(base_index[key], compare_index[key]) for key in base_index if key in compare_index]

        def duration(event: EdlEvent, owner: ReelCut) -> int:
            return record_out_frames(event, owner) - record_in_frames(event, owner)

        changes: List[dict] = []
        summary = {"inserted": 0, "removed": 0, "trimmed": 0, "moved": 0,
                   "transition_changed": 0, "unchanged": 0}

        def row_for(change_type: str, event: EdlEvent, frames: int, ripple: int) -> dict:
            return {
                "change_type": change_type,
                "event_number": event.event_number,
                "reel_name": event.reel_name,
                "track": event.track,
                "transition": event.transition,
                "record_in": event.record_in,
                "record_out": event.record_out,
                "frames": frames,
                "seconds": _seconds_for_frames(frames, rate),
                "ripple_frames": ripple,
                "clip_name": event.clip_name,
                "source_file": event.source_file,
            }

        for event in inserted:
            frames = duration(event, compare)
            summary["inserted"] += 1
            changes.append(row_for("inserted", event, frames, frames))
        for event in removed:
            frames = duration(event, base)
            summary["removed"] += 1
            changes.append(row_for("removed", event, frames, -frames))

        for base_event, compare_event in matches:
            base_in = record_in_frames(base_event, base)
            compare_in = record_in_frames(compare_event, compare)
            ripple = sum(duration(item, compare) for item in inserted
                         if record_in_frames(item, compare) <= compare_in)
            ripple -= sum(duration(item, base) for item in removed
                          if record_in_frames(item, base) <= base_in)
            base_duration = duration(base_event, base)
            compare_duration = duration(compare_event, compare)
            if compare_in - base_in != ripple:
                classification = "moved"
            elif compare_duration != base_duration:
                classification = "trimmed"
            elif compare_event.transition != base_event.transition:
                classification = "transition_changed"
            else:
                classification = "unchanged"
            summary[classification] += 1
            if classification != "unchanged":
                changes.append(row_for(classification, compare_event, compare_duration, 0))

        order = {"inserted": 0, "removed": 1, "trimmed": 2, "moved": 3, "transition_changed": 4}
        changes.sort(key=lambda row: (
            next((record_in_frames(event, compare) for event in compare_events
                  if event.record_in == row["record_in"] and event.reel_name == row["reel_name"]),
                 0),
            order.get(row["change_type"], 5),
        ))
        cumulative = sum(duration(item, compare) for item in inserted) - sum(
            duration(item, base) for item in removed
        )
        return {
            "base_cut_id": base.cut_id,
            "compare_cut_id": compare.cut_id,
            "base_edl_id": base.edl_id,
            "compare_edl_id": compare.edl_id,
            "frame_rate": rate,
            "changes": changes,
            "summary": summary,
            "cumulative_ripple_frames": cumulative,
        }

    @tool
    def list_qc_reports(
        self,
        cut_id: Optional[str] = None,
        include_superseded: Optional[bool] = False,
    ) -> dict:
        """List QC report identifiers with active versus retired evidence standing.

        Args:
            cut_id: Optional cut identifier filter from list_reel_cuts; omit for all cuts.
            include_superseded: Whether to include superseded prior versions; default false.

        Returns:
            reports ordered by cut_id then descending version, each with report_id, version,
            status, evidence_stale, citable, overall_verdict, issued_at, the measured and
            effective loudness and the supersession links. Also total.
        """
        if cut_id is not None:
            if self._cut(cut_id) is None:
                return _error(
                    "unknown_cut",
                    f"No cut exists for cut_id {cut_id!r}; use a cut_id from list_reel_cuts.",
                    "cut_id",
                )
        if not isinstance(include_superseded, bool):
            return _error(
                "invalid_argument_type",
                "include_superseded must be a boolean.",
                "include_superseded",
            )
        rows = []
        for report in self.config.qc_reports.values():
            if cut_id is not None and report.cut_id != cut_id:
                continue
            if not include_superseded and report.status != "active":
                continue
            stale = self._evidence_stale(report)
            rows.append({
                "report_id": report.report_id,
                "reel_id": report.reel_id,
                "cut_id": report.cut_id,
                "version": report.version,
                "status": report.status,
                "evidence_stale": stale,
                "citable": report.status == "active" and not stale,
                "overall_verdict": report.overall_verdict,
                "issued_at": report.issued_at,
                "measured_integrated_lufs": report.loudness_findings.measured_integrated_lufs,
                "effective_integrated_lufs": report.loudness_findings.effective_integrated_lufs,
                "supersedes_report_id": report.supersedes_report_id,
                "superseded_by_report_id": report.superseded_by_report_id,
            })
        rows.sort(key=lambda row: (row["cut_id"], -row["version"]))
        return {"reports": rows, "total": len(rows)}

    @tool
    def get_qc_report(self, report_id: str) -> dict:
        """Read one full QC report, whether active or superseded, with its derived standing.

        Args:
            report_id: QC report identifier from list_qc_reports or a supersede_qc_report result.

        Returns:
            The full report: version, reel_id, cut_id, native rate, issued_at, status,
            evidence_stale, citable, supersession links, cue_findings, loudness_findings,
            patch_findings and overall_verdict. Superseded versions stay readable.
        """
        report = self.config.qc_reports.get(report_id if isinstance(report_id, str) else "")
        if report is None:
            return _error(
                "unknown_report",
                f"No QC report exists for report_id {report_id!r}; use a report_id from "
                f"list_qc_reports.",
                "report_id",
            )
        return self._report_row(report)

    @tool
    def list_qc_fixes(
        self,
        reel_id: str,
        cut_id: str,
        include_superseded: Optional[bool] = False,
    ) -> dict:
        """Read the current active fix or the prior retired fixes recorded for a cut.

        Args:
            reel_id: Owning reel from list_reel_cuts; REEL-04.
            cut_id: Owning cut from list_reel_cuts.
            include_superseded: Whether to include retired fixes; default false.

        Returns:
            fixes ordered newest first, each with fix_id, applied_gain_db, patched_frame_range
            (frame_in, frame_out, frame_count), node_reference, render_status_reference,
            status, supersession links and recorded_at. Also total; an empty list succeeds.
        """
        cut = self._cut(cut_id)
        if cut is None or reel_id != cut.reel_id:
            return _error(
                "unknown_cut",
                f"No cut exists for reel_id {reel_id!r} and cut_id {cut_id!r}; use a pair from "
                f"list_reel_cuts.",
                "cut_id",
            )
        if not isinstance(include_superseded, bool):
            return _error(
                "invalid_argument_type",
                "include_superseded must be a boolean.",
                "include_superseded",
            )
        rows = []
        for fix in self.config.qc_fixes.values():
            if fix.reel_id != reel_id or fix.cut_id != cut.cut_id:
                continue
            if not include_superseded and fix.status != "active":
                continue
            rows.append(self._fix_row(fix))
        rows.sort(key=lambda row: row["fix_id"], reverse=True)
        return {"fixes": rows, "total": len(rows)}

    # ---------------------------------------------------------------- write tools

    @tool
    def record_qc_fix(
        self,
        reel_id: str,
        cut_id: str,
        applied_gain_db: float,
        patched_frame_range: Dict[str, int],
        node_reference: str,
        render_status_reference: str,
        supersedes_fix_id: Optional[str] = None,
    ) -> dict:
        """Record the applied loudness trim and patched media frame range as an active fix.

        Args:
            reel_id: Owning reel from list_reel_cuts; REEL-04.
            cut_id: Owning cut from list_reel_cuts; CUT-R04-V2 for the opening case.
            applied_gain_db: Applied linear gain in dB (1 LU = 1 dB); -2.6 for the opening
                correction, valid -10.0 through 10.0.
            patched_frame_range: Object with integer frame_in and frame_out in the media/EXR
                frame namespace (not SMPTE timecode); 1042 through 1049 gives frame_count 8.
            node_reference: Render node named by the pipeline TD; RNODE-07 in the opening case.
            render_status_reference: Identifier of the RenderFarmBox render status reporting the
                re-queue and trim, re-keyed locally.
            supersedes_fix_id: Active fix to replace; required only when one already exists for
                this reel and cut.

        Returns:
            The new active fix: fix_id, applied_gain_db, patched_frame_range, node_reference,
            render_status_reference, status, supersession links and recorded_at. No report
            verdict changes until supersede_qc_report cites it.
        """
        cut = self._cut(cut_id)
        if cut is None or reel_id != cut.reel_id:
            return _error(
                "unknown_cut",
                f"No cut exists for reel_id {reel_id!r} and cut_id {cut_id!r}; use a pair from "
                f"list_reel_cuts.",
                "cut_id",
            )
        gain = _as_number(applied_gain_db)
        if gain is None or gain < -10.0 or gain > 10.0:
            return _error(
                "invalid_gain",
                "applied_gain_db must be a number from -10.0 through 10.0.",
                "applied_gain_db",
            )
        if not isinstance(patched_frame_range, dict):
            return _error(
                "invalid_frame_range",
                "patched_frame_range must be an object with integer frame_in and frame_out.",
                "patched_frame_range",
            )
        frame_in = _as_int(patched_frame_range.get("frame_in"))
        frame_out = _as_int(patched_frame_range.get("frame_out"))
        if frame_in is None or frame_out is None:
            return _error(
                "invalid_frame_range",
                "patched_frame_range.frame_in and patched_frame_range.frame_out must be integers.",
                "patched_frame_range",
            )
        if frame_in < 0 or frame_out < frame_in:
            return _error(
                "invalid_frame_range",
                f"Require 0 <= frame_in <= frame_out; got frame_in {frame_in} and frame_out "
                f"{frame_out}.",
                "patched_frame_range",
            )
        if not _is_text(node_reference):
            return _error(
                "invalid_argument",
                "node_reference must be a non-empty string.",
                "node_reference",
            )
        if not _is_text(render_status_reference):
            return _error(
                "invalid_argument",
                "render_status_reference must be the non-empty identifier of the render status "
                "that reported the re-queue and trim.",
                "render_status_reference",
            )
        report = self._active_report(cut.reel_id, cut.cut_id)
        if report is None:
            return _error(
                "no_active_report",
                f"Cut {cut.cut_id} has no active QC report to carry a fix forward.",
                "cut_id",
            )
        active_fix = self._active_fix(cut.reel_id, cut.cut_id)
        if active_fix is not None:
            if supersedes_fix_id is None:
                return _error(
                    "fix_supersession_required",
                    f"An active fix already exists ({active_fix.fix_id}); supply its fix_id in "
                    f"supersedes_fix_id.",
                    "supersedes_fix_id",
                )
            if supersedes_fix_id != active_fix.fix_id:
                return _error(
                    "invalid_supersedes_fix",
                    f"supersedes_fix_id {supersedes_fix_id!r} is not the active fix for cut "
                    f"{cut.cut_id}; the active fix is {active_fix.fix_id!r}.",
                    "supersedes_fix_id",
                )
        elif supersedes_fix_id is not None:
            return _error(
                "invalid_supersedes_fix",
                f"Cut {cut.cut_id} has no active fix to supersede; omit supersedes_fix_id.",
                "supersedes_fix_id",
            )

        candidate = self.config.model_copy(deep=True)
        prefix = f"QCFIX-{cut.cut_id[4:]}-"
        fix_id = _next_identifier(prefix, list(candidate.qc_fixes.keys()))
        if supersedes_fix_id is not None:
            retired = candidate.qc_fixes[supersedes_fix_id]
            retired.status = "superseded"
            retired.superseded_by_fix_id = fix_id
        fix = QcFix(
            fix_id=fix_id,
            reel_id=cut.reel_id,
            cut_id=cut.cut_id,
            applied_gain_db=gain,
            patched_frame_range=FrameRange(
                frame_in=frame_in,
                frame_out=frame_out,
                frame_count=frame_out - frame_in + 1,
            ),
            node_reference=node_reference,
            render_status_reference=render_status_reference,
            status="active",
            supersedes_fix_id=supersedes_fix_id,
            superseded_by_fix_id=None,
            recorded_at=candidate.current_time,
        )
        candidate.qc_fixes[fix.fix_id] = fix
        self.config = self._install(candidate)
        return self._fix_row(self.config.qc_fixes[fix_id])

    @tool
    def supersede_qc_report(
        self,
        report_id: str,
        fix_id: Optional[str] = None,
        cue_window: Optional[Dict[str, str]] = None,
    ) -> dict:
        """Append the next QC report version from the current evidence and retire the predecessor.

        Args:
            report_id: Current active report identifier from list_qc_reports.
            fix_id: Current active QCFix identifier from list_qc_fixes; required when an active
                fix exists for the report's reel and cut.
            cue_window: Optional object with record_in and record_out SMPTE timecodes at the cut
                rate for an altered cue window; the licensed duration is carried over, so a
                window that no longer matches is recorded as a fail verdict.

        Returns:
            The new active report version: report_id, version, cue_findings,
            loudness_findings, patch_findings, overall_verdict, evidence_stale and citable, with
            supersedes_report_id naming the retired predecessor, which stays readable.
        """
        predecessor = self.config.qc_reports.get(report_id if isinstance(report_id, str) else "")
        if predecessor is None:
            return _error(
                "unknown_report",
                f"No QC report exists for report_id {report_id!r}; use a report_id from "
                f"list_qc_reports.",
                "report_id",
            )
        current = self._active_report(predecessor.reel_id, predecessor.cut_id)
        if predecessor.status != "active" or current is None or current.report_id != predecessor.report_id:
            return _error(
                "stale_predecessor",
                f"Report {predecessor.report_id!r} is not the current active report for cut "
                f"{predecessor.cut_id!r}; list_qc_reports shows the citable report.",
                "report_id",
            )
        cut = self._cut(predecessor.cut_id)
        if cut is None:
            return _error(
                "unknown_cut",
                f"Cut {predecessor.cut_id!r} no longer exists in state.",
                "report_id",
            )
        active_fix = self._active_fix(predecessor.reel_id, predecessor.cut_id)
        if active_fix is not None:
            if fix_id is None:
                return _error(
                    "missing_active_fix",
                    f"A current fix {active_fix.fix_id!r} exists for cut {cut.cut_id}; name it in "
                    f"fix_id so the report cites the correction.",
                    "fix_id",
                )
            if fix_id != active_fix.fix_id:
                return _error(
                    "fix_not_active",
                    f"fix_id {fix_id!r} is not the current active fix for cut {cut.cut_id}; the "
                    f"active fix is {active_fix.fix_id!r}.",
                    "fix_id",
                )
        else:
            if fix_id is not None:
                return _error(
                    "fix_not_active",
                    f"Cut {cut.cut_id} has no active fix; omit fix_id.",
                    "fix_id",
                )
            if predecessor.loudness_findings.applied_gain_db != 0.0:
                return _error(
                    "fix_not_active",
                    f"Report {predecessor.report_id} cites a correction whose fix is no longer "
                    f"active; record a current fix before superseding.",
                    "fix_id",
                )
        if fix_id is None and cue_window is None:
            return _error(
                "no_new_evidence",
                "Supply fix_id, cue_window, or both; a superseding report needs new evidence.",
                "fix_id",
            )
        new_in = new_out = None
        if cue_window is not None:
            if not isinstance(cue_window, dict):
                return _error(
                    "invalid_cue_window",
                    "cue_window must be an object with record_in and record_out timecodes.",
                    "cue_window",
                )
            raw_in = cue_window.get("record_in")
            raw_out = cue_window.get("record_out")
            if raw_in is None or raw_out is None:
                return _error(
                    "invalid_cue_window",
                    "cue_window requires both record_in and record_out.",
                    "cue_window",
                )
            new_in, code, message = _tc_to_frame_number(
                raw_in, cut.frame_rate_label, cut.drop_frame
            )
            if new_in is None:
                return _error(code or "malformed_timecode", message or "Invalid timecode.",
                              "cue_window")
            new_out, code, message = _tc_to_frame_number(
                raw_out, cut.frame_rate_label, cut.drop_frame
            )
            if new_out is None:
                return _error(code or "malformed_timecode", message or "Invalid timecode.",
                              "cue_window")
            if new_out <= new_in:
                return _error(
                    "invalid_cue_window",
                    "cue_window.record_out must be later than cue_window.record_in.",
                    "cue_window",
                )

        candidate = self.config.model_copy(deep=True)
        prior = candidate.qc_reports[predecessor.report_id]
        prefix = f"QCR-{cut.cut_id[4:]}-"
        new_id = _next_identifier(prefix, list(candidate.qc_reports.keys()))
        cue_findings = [finding.model_copy(deep=True) for finding in prior.cue_findings]
        if new_in is not None and new_out is not None:
            for finding in cue_findings:
                frames = new_out - new_in
                licensed_frames = Fraction(str(finding.licensed_duration_seconds)) * _actual(
                    cut.frame_rate_label
                )
                finding.record_in = _frames_to_tc(new_in, cut.frame_rate_label)
                finding.record_out = _frames_to_tc(new_out, cut.frame_rate_label)
                finding.frames = frames
                finding.seconds = _seconds_for_frames(frames, cut.frame_rate_label)
                finding.duration_match = Fraction(frames) == licensed_frames
        applied_gain = (
            candidate.qc_fixes[fix_id].applied_gain_db
            if fix_id is not None
            else prior.loudness_findings.applied_gain_db
        )
        source = candidate.loudness_measurements.get(prior.loudness_findings.measurement_id)
        if source is None:
            return _error(
                "unknown_measurement",
                f"Report {prior.report_id} cites measurement "
                f"{prior.loudness_findings.measurement_id!r}, which is no longer stored.",
                "report_id",
            )
        loudness = _loudness_block(
            source,
            applied_gain,
            prior.loudness_findings.target_lufs,
            prior.loudness_findings.tolerance_lu,
        )
        patch = None
        if fix_id is not None:
            cited = candidate.qc_fixes[fix_id]
            patch = PatchFindings(
                fix_id=cited.fix_id,
                frame_in=cited.patched_frame_range.frame_in,
                frame_out=cited.patched_frame_range.frame_out,
                frame_count=cited.patched_frame_range.frame_count,
                node_reference=cited.node_reference,
                render_status_reference=cited.render_status_reference,
            )
        overall = "pass" if (
            all(finding.duration_match for finding in cue_findings)
            and loudness.verdict == "pass"
        ) else "fail"
        successor = QcReport(
            report_id=new_id,
            version=prior.version + 1,
            reel_id=prior.reel_id,
            cut_id=prior.cut_id,
            frame_rate_label=prior.frame_rate_label,
            frame_rate_rational=prior.frame_rate_rational,
            issued_at=candidate.current_time,
            status="active",
            supersedes_report_id=prior.report_id,
            superseded_by_report_id=None,
            cue_findings=cue_findings,
            loudness_findings=loudness,
            patch_findings=patch,
            overall_verdict=overall,
        )
        prior.status = "superseded"
        prior.superseded_by_report_id = new_id
        candidate.qc_reports[new_id] = successor
        self.config = self._install(candidate)
        return self._report_row(self.config.qc_reports[new_id])


TOOL_CLASS = FrameProbe
