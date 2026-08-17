"""
MixConsole — A professional audio mixing console environment.

The agent acts as a mixing engineer who must discover hidden audio issues
(phase cancellation, gain staging, bus compressor pumping, frequency masking,
plugin chain ordering) through systematic probing with meters, soloing, and
A/B comparisons, in order to achieve a target mix quality score of 85/100.
"""

import math

from pydantic import BaseModel, Field
from typing import Dict, List, Optional

from src.utils.decorator import tool


# =============================================================================
# Constants
# =============================================================================

TRACK_DEFINITIONS = {
    "kick_in":       {"name": "Kick In",       "category": "drum",  "pan": 0,   "output_bus": "drums_bus"},
    "kick_out":      {"name": "Kick Out",      "category": "drum",  "pan": 0,   "output_bus": "drums_bus"},
    "snare_top":     {"name": "Snare Top",     "category": "drum",  "pan": 0,   "output_bus": "drums_bus"},
    "snare_bottom":  {"name": "Snare Bottom",  "category": "drum",  "pan": 0,   "output_bus": "drums_bus"},
    "oh_l":          {"name": "OH Left",       "category": "drum",  "pan": -50, "output_bus": "drums_bus"},
    "oh_r":          {"name": "OH Right",      "category": "drum",  "pan": 50,  "output_bus": "drums_bus"},
    "room_l":        {"name": "Room Left",     "category": "drum",  "pan": -100,"output_bus": "drums_bus"},
    "room_r":        {"name": "Room Right",    "category": "drum",  "pan": 100, "output_bus": "drums_bus"},
    "bass_di":       {"name": "Bass DI",       "category": "bass",  "pan": 0,   "output_bus": "bass_bus"},
    "bass_amp":      {"name": "Bass Amp",      "category": "bass",  "pan": 0,   "output_bus": "bass_bus"},
    "guitar_l":      {"name": "Guitar Left",   "category": "guitar","pan": -80, "output_bus": "instruments_bus"},
    "guitar_r":      {"name": "Guitar Right",  "category": "guitar","pan": 80,  "output_bus": "instruments_bus"},
    "keys":          {"name": "Keys",          "category": "keys",  "pan": 0,   "output_bus": "instruments_bus"},
    "vox_lead":      {"name": "Vox Lead",      "category": "vocal", "pan": 0,   "output_bus": "vocals_bus"},
    "vox_bg":        {"name": "Vox BG",        "category": "vocal", "pan": 0,   "output_bus": "vocals_bus"},
}

BUS_DEFINITIONS = {
    "drums_bus":        {"name": "Drums Bus",        "bus_type": "group", "fader": -3.0, "output": "master"},
    "bass_bus":         {"name": "Bass Bus",         "bus_type": "group", "fader": -3.0, "output": "master"},
    "instruments_bus":  {"name": "Instruments Bus",  "bus_type": "group", "fader": -3.0, "output": "master"},
    "vocals_bus":       {"name": "Vocals Bus",       "bus_type": "group", "fader": -3.0, "output": "master"},
    "reverb_send":      {"name": "Reverb Send",      "bus_type": "aux",   "fader": -6.0, "output": "master"},
    "delay_send":       {"name": "Delay Send",       "bus_type": "aux",   "fader": float("-inf"), "output": "master"},
    "master":           {"name": "Master Bus",       "bus_type": "master","fader": 0.0,  "output": ""},
}

ALL_TRACK_IDS = list(TRACK_DEFINITIONS.keys())
ALL_BUS_IDS = list(BUS_DEFINITIONS.keys())

# Category-to-bus routing restrictions
CATEGORY_BUS_MAP = {
    "drum":  {"drums_bus", "master"},
    "bass":  {"bass_bus", "master"},
    "guitar": {"instruments_bus", "master"},
    "keys":  {"instruments_bus", "master"},
    "vocal": {"vocals_bus", "master"},
}

# Plugin parameter schemas with ranges
PLUGIN_PARAM_RANGES = {
    "eq": {
        "low_gain":     {"min": -18.0, "max": 18.0},
        "low_freq":     {"min": 20.0, "max": 500.0},
        "mid_gain":     {"min": -18.0, "max": 18.0},
        "mid_freq":     {"min": 200.0, "max": 8000.0},
        "mid_q":        {"min": 0.3, "max": 10.0},
        "high_gain":    {"min": -18.0, "max": 18.0},
        "high_freq":    {"min": 1000.0, "max": 20000.0},
    },
    "compressor": {
        "threshold":        {"min": -60.0, "max": 0.0},
        "ratio":            {"min": 1.0, "max": 20.0},
        "attack_ms":        {"min": 0.1, "max": 100.0},
        "release_ms":       {"min": 10.0, "max": 1000.0},
        "makeup_gain":      {"min": 0.0, "max": 24.0},
        "sidechain_filter_hz": {"min": 20.0, "max": 500.0, "nullable": True},
    },
    "saturator": {
        "drive":  {"min": 0.0, "max": 24.0},
        "output": {"min": -24.0, "max": 0.0},
        "model":  {"type": "enum", "values": ["tape", "tube", "transistor"]},
    },
    "gate": {
        "threshold":  {"min": -80.0, "max": 0.0},
        "attack_ms":  {"min": 0.1, "max": 10.0},
        "release_ms": {"min": 10.0, "max": 1000.0},
    },
    "limiter": {
        "threshold": {"min": -20.0, "max": 0.0},
        "release_ms": {"min": 10.0, "max": 500.0},
    },
    "reverb": {
        "decay_s":    {"min": 0.5, "max": 10.0},
        "mix":        {"min": 0.0, "max": 100.0},
        "predelay_ms":{"min": 0.0, "max": 200.0},
    },
    "delay": {
        "time_ms":   {"min": 20.0, "max": 2000.0},
        "feedback":  {"min": 0.0, "max": 95.0},
        "mix":       {"min": 0.0, "max": 100.0},
    },
}

# Spectrum band definitions
SPECTRUM_BANDS = [
    "sub_20-60",
    "low_60-250",
    "low_mid_250-2000",
    "high_mid_2000-6000",
    "high_6000-20000",
]

# Issue definitions
ISSUE_DEFINITIONS = {
    "phase_snare": {
        "issue_type": "phase",
        "severity": "critical",
        "description": "Snare bottom mic polarity is inverted relative to the top mic, causing phase cancellation and a thin, hollow snare sound.",
    },
    "phase_kick": {
        "issue_type": "phase",
        "severity": "moderate",
        "description": "Kick out mic polarity is inverted relative to the kick in mic, reducing low-end thump.",
    },
    "phase_oh": {
        "issue_type": "phase",
        "severity": "minor",
        "description": "Room mics are slightly out of polarity with the overheads, reducing stereo width and depth.",
    },
    "gain_staging_kick": {
        "issue_type": "gain_staging",
        "severity": "critical",
        "description": "Kick and snare tracks are hitting plugins too hot (~-6 dBFS), causing analog-modeled compressors and saturators to overdrive and distort.",
    },
    "gain_staging_bass": {
        "issue_type": "gain_staging",
        "severity": "moderate",
        "description": "Bass DI track is hitting its compressor too hot (~-8 dBFS), causing excessive gain reduction and a murky, over-compressed sound.",
    },
    "bus_pumping": {
        "issue_type": "bus_interaction",
        "severity": "critical",
        "description": "The drums bus compressor (fast attack/release) and master bus compressor interact, causing the entire mix to pump audibly with every kick hit.",
    },
    "masking_kick_bass": {
        "issue_type": "masking",
        "severity": "critical",
        "description": "The kick drum and bass guitar both occupy the 60 Hz fundamental frequency, causing muddiness and lack of definition in the low end.",
    },
    "masking_guitar_keys": {
        "issue_type": "masking",
        "severity": "moderate",
        "description": "The guitars and keyboard clash in the 2-4 kHz range, causing a congested and harsh midrange.",
    },
    "send_prefader_vox": {
        "issue_type": "routing",
        "severity": "moderate",
        "description": "The vocal reverb send is set to pre-fader mode, so the reverb level does not change when the vocal fader is adjusted, creating a disconnected sound.",
    },
    "eq_before_comp": {
        "issue_type": "chain_order",
        "severity": "minor",
        "description": "The bass DI track has the compressor before the EQ in the insert chain, which amplifies compression artifacts when the EQ boosts frequencies.",
    },
}


# =============================================================================
# Pydantic Models
# =============================================================================

class Plugin(BaseModel):
    """A signal processor inserted on a track or bus insert chain."""
    plugin_id: str = Field(..., description="Unique plugin identifier.")
    plugin_type: str = Field(..., description="Plugin type: eq, compressor, saturator, gate, limiter, reverb, delay.")
    name: str = Field(..., description="Display name of the plugin.")
    slot_index: int = Field(..., ge=0, le=5, description="Position in the insert chain (0-based).")
    is_bypassed: bool = Field(default=False, description="When true, the plugin is inactive in the chain.")
    parameters: Dict[str, float] = Field(default={}, description="Plugin-specific parameter values.")
    input_meter_dbfs: float = Field(default=0.0, description="Read-only: signal level entering the plugin in dBFS.")
    output_meter_dbfs: float = Field(default=0.0, description="Read-only: signal level leaving the plugin in dBFS.")
    gain_reduction_db: float = Field(default=0.0, description="Read-only: current gain reduction in dB (for compressors).")


class Track(BaseModel):
    """An individual audio channel in the session."""
    track_id: str = Field(..., description="Unique track identifier.")
    name: str = Field(..., description="Display name.")
    category: str = Field(..., description="Category: drum, bass, guitar, keys, vocal.")
    fader_level: float = Field(default=0.0, description="Channel fader level in dB (-inf to +12). 0.0 = unity.")
    pan: int = Field(default=0, ge=-100, le=100, description="Pan position: -100 (hard left) to +100 (hard right).")
    is_muted: bool = Field(default=False, description="When true, track produces no signal.")
    is_soloed: bool = Field(default=False, description="When true, only soloed tracks are heard.")
    polarity_inverted: bool = Field(default=False, description="When true, the audio signal's polarity is flipped 180°.")
    output_bus: str = Field(default="master", description="The bus this track routes to.")
    clip_gain: float = Field(default=0.0, ge=-24.0, le=24.0, description="Pre-plugin gain trim in dB.")
    insert_chain: List[Plugin] = Field(default=[], description="Ordered list of Plugin objects. Max 6.")
    send_levels: Dict[str, float] = Field(default={}, description="Maps aux_send_id to send level in dB (-inf to 0).")
    send_prefader: Dict[str, bool] = Field(default={}, description="Maps aux_send_id to bool (True=pre-fader).")
    peak_meter_dbfs: float = Field(default=float("-inf"), description="Read-only: current peak level in dBFS.")
    rms_meter_dbfs: float = Field(default=float("-inf"), description="Read-only: current RMS level in dBFS.")
    has_clip_history: bool = Field(default=False, description="True if the track has clipped since last reset.")


class Bus(BaseModel):
    """A group, auxiliary, or master bus that sums multiple tracks."""
    bus_id: str = Field(..., description="Unique bus identifier.")
    name: str = Field(..., description="Display name.")
    bus_type: str = Field(..., description="group, aux, or master.")
    fader_level: float = Field(default=0.0, description="Bus fader level in dB (-inf to +12).")
    insert_chain: List[Plugin] = Field(default=[], description="Ordered list of Plugin objects. Max 6.")
    output: str = Field(default="master", description="Where this bus routes to.")
    receives_from: List[str] = Field(default=[], description="For aux buses: list of bus_ids that send to this bus.")
    peak_meter_dbfs: float = Field(default=float("-inf"), description="Read-only: current peak level in dBFS.")
    rms_meter_dbfs: float = Field(default=float("-inf"), description="Read-only: current RMS level in dBFS.")
    gain_reduction_db: float = Field(default=0.0, description="Read-only: current gain reduction in dB from compressors.")


class Meter(BaseModel):
    """Analysis tools for the master bus."""
    meter_id: str = Field(default="master_meter", description="Meter identifier.")
    phase_correlation: float = Field(default=0.0, ge=-1.0, le=1.0, description="Phase correlation: -1 to +1.")
    spectrum_bands: Dict[str, float] = Field(
        default={},
        description="Mapping from frequency band label to dBFS level.",
    )
    lufs_integrated: float = Field(default=0.0, description="Integrated loudness in LUFS.")
    lufs_short_term: float = Field(default=0.0, description="Short-term loudness in LUFS.")
    true_peak_dbfs: float = Field(default=float("-inf"), description="True peak level in dBFS.")


class AuxSend(BaseModel):
    """An auxiliary send/return bus for effects."""
    send_id: str = Field(..., description="Send identifier: reverb_send or delay_send.")
    bus_id: str = Field(..., description="The aux bus this send routes to.")
    return_plugin: Optional[Plugin] = Field(default=None, description="The reverb or delay plugin on the return bus.")
    return_fader: float = Field(default=0.0, description="Return level in dB (-inf to +12).")


class MixIssue(BaseModel):
    """A hidden issue that degrades mix quality."""
    issue_id: str = Field(..., description="Unique issue identifier.")
    issue_type: str = Field(..., description="Issue type: phase, gain_staging, bus_interaction, masking, routing, chain_order.")
    is_resolved: bool = Field(default=False, description="True when the agent applies the correct corrective action.")
    severity: str = Field(default="moderate", description="minor, moderate, or critical.")
    description: str = Field(default="", description="Human-readable description of what's wrong.")


class MixScenario(BaseModel):
    """Top-level scenario model holding the full mixing console state."""
    session_id: str = Field(default="mix_session_001", description="Unique session identifier.")
    phase: str = Field(default="mixing", description='Current phase: "mixing" or "complete".')
    is_active: bool = Field(default=True, description="True until win, loss, or call limit reached.")
    total_calls: int = Field(default=0, ge=0, description="Monotonically increasing tool call counter.")
    mix_quality_score: Optional[float] = Field(default=None, description="Composite score 0-100, computed on declare_mix_complete.")
    call_limit: int = Field(default=250, ge=1, description="Maximum tool calls before episode loss.")
    meter: Meter = Field(default_factory=lambda: Meter(
        spectrum_bands={b: -20.0 for b in SPECTRUM_BANDS},
        lufs_integrated=-14.0,
        lufs_short_term=-12.0,
        true_peak_dbfs=-2.0,
    ), description="Master bus meter.")
    tracks: Dict[str, Track] = Field(default_factory=lambda: _build_default_tracks(), description="Tracks keyed by track_id.")
    buses: Dict[str, Bus] = Field(default_factory=lambda: _build_default_buses(), description="Buses keyed by bus_id.")
    aux_sends: Dict[str, AuxSend] = Field(default_factory=lambda: _build_default_aux_sends(), description="Aux sends keyed by send_id.")
    issues: Dict[str, MixIssue] = Field(default_factory=lambda: _build_default_issues(), description="All possible issues keyed by issue_id.")
    active_issue_ids: List[str] = Field(
        default_factory=lambda: [
            "phase_snare", "phase_kick", "phase_oh",
            "gain_staging_kick", "gain_staging_bass",
            "bus_pumping", "masking_kick_bass", "masking_guitar_keys",
            "send_prefader_vox", "eq_before_comp",
        ],
        description="List of issue IDs that are active in this episode.",
    )


# =============================================================================
# Default State Factory Functions
# =============================================================================

def _build_default_plugins_for_track(track_id: str) -> List[Dict]:
    """Return list of plugin config dicts for a given track."""
    configs = []
    if track_id == "kick_in":
        configs = [
            {"plugin_type": "compressor", "name": "SSL Channel Comp", "parameters": {
                "threshold": -18.0, "ratio": 6.0, "attack_ms": 2.0, "release_ms": 30.0,
                "makeup_gain": 6.0, "sidechain_filter_hz": -1.0,
            }},
            {"plugin_type": "saturator", "name": "Studer A800", "parameters": {
                "drive": 0.0, "output": 0.0, "model": 0.0,  # 0=tape
            }},
            {"plugin_type": "eq", "name": "API 550 EQ", "parameters": {
                "low_gain": 0.0, "low_freq": 60.0, "mid_gain": 0.0, "mid_freq": 800.0,
                "mid_q": 0.7, "high_gain": 0.0, "high_freq": 10000.0,
            }},
        ]
    elif track_id == "snare_top":
        configs = [
            {"plugin_type": "compressor", "name": "1176 FET", "parameters": {
                "threshold": -20.0, "ratio": 4.0, "attack_ms": 1.0, "release_ms": 40.0,
                "makeup_gain": 4.0, "sidechain_filter_hz": -1.0,
            }},
            {"plugin_type": "eq", "name": "API 550 EQ", "parameters": {
                "low_gain": 0.0, "low_freq": 200.0, "mid_gain": 0.0, "mid_freq": 1000.0,
                "mid_q": 0.7, "high_gain": 0.0, "high_freq": 10000.0,
            }},
        ]
    elif track_id == "bass_di":
        configs = [
            {"plugin_type": "compressor", "name": "LA-2A", "parameters": {
                "threshold": -20.0, "ratio": 5.0, "attack_ms": 3.0, "release_ms": 60.0,
                "makeup_gain": 5.0, "sidechain_filter_hz": -1.0,
            }},
            {"plugin_type": "eq", "name": "Pultec EQP-1A", "parameters": {
                "low_gain": 0.0, "low_freq": 60.0, "mid_gain": 0.0, "mid_freq": 800.0,
                "mid_q": 0.7, "high_gain": 0.0, "high_freq": 10000.0,
            }},
        ]
    elif track_id in ("guitar_l", "guitar_r"):
        configs = [
            {"plugin_type": "eq", "name": "API 550 EQ", "parameters": {
                "low_gain": 0.0, "low_freq": 200.0, "mid_gain": 0.0, "mid_freq": 2500.0,
                "mid_q": 0.7, "high_gain": 0.0, "high_freq": 10000.0,
            }},
        ]
    elif track_id == "vox_lead":
        configs = [
            {"plugin_type": "compressor", "name": "LA-2A", "parameters": {
                "threshold": -15.0, "ratio": 3.0, "attack_ms": 5.0, "release_ms": 50.0,
                "makeup_gain": 3.0, "sidechain_filter_hz": -1.0,
            }},
            {"plugin_type": "eq", "name": "SSL E-Channel", "parameters": {
                "low_gain": 0.0, "low_freq": 200.0, "mid_gain": 0.0, "mid_freq": 3000.0,
                "mid_q": 0.7, "high_gain": 0.0, "high_freq": 10000.0,
            }},
            {"plugin_type": "compressor", "name": "De-esser", "parameters": {
                "threshold": -25.0, "ratio": 8.0, "attack_ms": 0.5, "release_ms": 20.0,
                "makeup_gain": 0.0, "sidechain_filter_hz": 7000.0,
            }},
        ]
    return configs


def _build_default_plugins_for_bus(bus_id: str) -> List[Dict]:
    """Return list of plugin config dicts for a given bus."""
    configs = []
    if bus_id == "drums_bus":
        configs = [
            {"plugin_type": "compressor", "name": "SSL G-Bus Comp", "parameters": {
                "threshold": -15.0, "ratio": 4.0, "attack_ms": 5.0, "release_ms": 50.0,
                "makeup_gain": 3.0, "sidechain_filter_hz": -1.0,
            }},
        ]
    elif bus_id == "vocals_bus":
        configs = [
            {"plugin_type": "compressor", "name": "SSL G-Bus Comp", "parameters": {
                "threshold": -12.0, "ratio": 2.0, "attack_ms": 10.0, "release_ms": 80.0,
                "makeup_gain": 2.0, "sidechain_filter_hz": -1.0,
            }},
            {"plugin_type": "eq", "name": "API 550 EQ", "parameters": {
                "low_gain": 0.0, "low_freq": 200.0, "mid_gain": 0.0, "mid_freq": 3000.0,
                "mid_q": 0.7, "high_gain": 0.0, "high_freq": 10000.0,
            }},
        ]
    elif bus_id == "master":
        configs = [
            {"plugin_type": "compressor", "name": "Master Bus Comp", "parameters": {
                "threshold": -8.0, "ratio": 2.0, "attack_ms": 10.0, "release_ms": 100.0,
                "makeup_gain": 2.0, "sidechain_filter_hz": -1.0,
            }},
        ]
    elif bus_id == "reverb_send":
        configs = [
            {"plugin_type": "reverb", "name": "Lexicon 480L", "parameters": {
                "decay_s": 2.5, "mix": 100.0, "predelay_ms": 30.0,
            }},
        ]
    elif bus_id == "delay_send":
        configs = [
            {"plugin_type": "delay", "name": "Echo Boy", "parameters": {
                "time_ms": 400.0, "feedback": 30.0, "mix": 100.0,
            }},
        ]
    return configs


def _build_default_tracks() -> Dict[str, Track]:
    """Build the default 15 tracks with their initial plugin chains."""
    tracks = {}
    counter = [0]  # mutable counter for plugin IDs

    for tid, tdef in TRACK_DEFINITIONS.items():
        plugin_configs = _build_default_plugins_for_track(tid)
        plugins = []
        for i, pcfg in enumerate(plugin_configs):
            counter[0] += 1
            pid = f"plugin_{tid}_{i}"
            params = {}
            for k, v in pcfg["parameters"].items():
                params[k] = v
            plugins.append(Plugin(
                plugin_id=pid,
                plugin_type=pcfg["plugin_type"],
                name=pcfg["name"],
                slot_index=i,
                parameters=params,
                is_bypassed=False,
            ))

        # Determine initial send levels
        send_levels = {}
        send_prefader = {}
        if tid == "vox_lead":
            send_levels["reverb_send"] = -6.0
            send_prefader["reverb_send"] = True  # Pre-fader (the bug!)
        else:
            send_levels["reverb_send"] = float("-inf")
            send_levels["delay_send"] = float("-inf")
            send_prefader["reverb_send"] = False
            send_prefader["delay_send"] = False

        tracks[tid] = Track(
            track_id=tid,
            name=tdef["name"],
            category=tdef["category"],
            fader_level=0.0,
            pan=tdef["pan"],
            is_muted=False,
            is_soloed=False,
            polarity_inverted=False,
            output_bus=tdef["output_bus"],
            clip_gain=0.0,
            insert_chain=plugins,
            send_levels=send_levels,
            send_prefader=send_prefader,
        )

    return tracks


def _build_default_buses() -> Dict[str, Bus]:
    """Build the default 7 buses with their initial plugin chains."""
    buses = {}
    counter = [0]

    for bid, bdef in BUS_DEFINITIONS.items():
        plugin_configs = _build_default_plugins_for_bus(bid)
        plugins = []
        for i, pcfg in enumerate(plugin_configs):
            counter[0] += 1
            pid = f"plugin_{bid}_{i}"
            params = {}
            for k, v in pcfg["parameters"].items():
                params[k] = v
            plugins.append(Plugin(
                plugin_id=pid,
                plugin_type=pcfg["plugin_type"],
                name=pcfg["name"],
                slot_index=i,
                parameters=params,
                is_bypassed=False,
            ))

        receives_from = []
        if bid == "reverb_send":
            receives_from = ["drums_bus", "bass_bus", "instruments_bus", "vocals_bus"]
        elif bid == "delay_send":
            receives_from = ["drums_bus", "vocals_bus"]

        buses[bid] = Bus(
            bus_id=bid,
            name=bdef["name"],
            bus_type=bdef["bus_type"],
            fader_level=bdef["fader"],
            insert_chain=plugins,
            output=bdef["output"],
            receives_from=receives_from,
        )

    return buses


def _build_default_aux_sends() -> Dict[str, AuxSend]:
    """Build default aux sends referencing the aux buses."""
    reverb_bus = None  # We'll look them up from the built buses
    delay_bus = None
    # We create placeholder AuxSend objects; the actual buses are in the buses dict
    return {
        "reverb_send": AuxSend(
            send_id="reverb_send",
            bus_id="reverb_send",
            return_fader=-6.0,
        ),
        "delay_send": AuxSend(
            send_id="delay_send",
            bus_id="delay_send",
            return_fader=float("-inf"),
        ),
    }


def _build_default_issues() -> Dict[str, MixIssue]:
    """Build all 10 possible issues."""
    issues = {}
    for iid, idef in ISSUE_DEFINITIONS.items():
        issues[iid] = MixIssue(
            issue_id=iid,
            issue_type=idef["issue_type"],
            severity=idef["severity"],
            description=idef["description"],
            is_resolved=False,
        )
    return issues


# =============================================================================
# Helper Functions
# =============================================================================

def _db_to_linear(db: float) -> float:
    """Convert dB to linear gain. -inf dB returns 0."""
    if db == float("-inf") or db < -100.0:
        return 0.0
    return 10.0 ** (db / 20.0)


def _linear_to_db(linear: float) -> float:
    """Convert linear gain to dB. 0 returns -inf."""
    if linear <= 0.0:
        return float("-inf")
    return 20.0 * math.log10(linear)


def _compute_track_output_level(track: Track, state: 'MixScenario') -> float:
    """Compute the approximate output level of a track in dBFS after all processing."""
    if track.is_muted:
        return float("-inf")

    # Start with the input level (around -6 dBFS for critical tracks, -12 for others)
    input_db = -6.0 if track.track_id in ("kick_in", "snare_top", "bass_di") else -12.0
    if track.track_id in ("kick_out", "snare_bottom", "bass_amp", "vox_bg"):
        input_db = -18.0
    if track.track_id.startswith("oh_") or track.track_id.startswith("room_"):
        input_db = -15.0
    if track.track_id in ("guitar_l", "guitar_r", "keys"):
        input_db = -14.0
    if track.track_id == "vox_lead":
        input_db = -10.0

    # Apply clip gain
    level = input_db + track.clip_gain

    # Process through plugins (simplified)
    for plugin in track.insert_chain:
        if plugin.is_bypassed:
            continue
        plugin.input_meter_dbfs = level
        if plugin.plugin_type == "compressor":
            threshold = plugin.parameters.get("threshold", -20.0)
            ratio = plugin.parameters.get("ratio", 4.0)
            makeup = plugin.parameters.get("makeup_gain", 0.0)
            # Simulate gain reduction
            if level > threshold:
                over = level - threshold
                gr = over * (1.0 - 1.0 / ratio)
                plugin.gain_reduction_db = min(gr, 20.0)
                level -= plugin.gain_reduction_db
            else:
                plugin.gain_reduction_db = 0.0
            level += makeup
        elif plugin.plugin_type == "saturator":
            drive = plugin.parameters.get("drive", 0.0)
            output = plugin.parameters.get("output", 0.0)
            level += drive + output
            # Saturation reduces peak slightly
            level -= 0.5
        elif plugin.plugin_type == "eq":
            # EQ adds/subtracts gain
            low_gain = plugin.parameters.get("low_gain", 0.0)
            mid_gain = plugin.parameters.get("mid_gain", 0.0)
            high_gain = plugin.parameters.get("high_gain", 0.0)
            # Average EQ effect
            level += (low_gain + mid_gain + high_gain) * 0.3
        plugin.output_meter_dbfs = level

    # Apply fader
    level += track.fader_level

    return level


def _compute_bus_output_level(bus: Bus, state: 'MixScenario') -> float:
    """Compute the approximate output level of a bus in dBFS."""
    # Sum inputs from all tracks routed to this bus
    input_levels = []
    for track in state.tracks.values():
        if track.output_bus == bus.bus_id and not track.is_muted:
            # Check if track is soloed — if any track is soloed, only soloed tracks count
            any_soloed = any(t.is_soloed for t in state.tracks.values())
            if any_soloed and not track.is_soloed:
                continue
            tl = _compute_track_output_level(track, state)
            if tl != float("-inf"):
                input_levels.append(tl)

    if not input_levels:
        return float("-inf")

    # Sum in linear domain
    linear_sum = sum(_db_to_linear(l) for l in input_levels)
    level = _linear_to_db(linear_sum)

    # Process through bus plugins
    for plugin in bus.insert_chain:
        if plugin.is_bypassed:
            continue
        plugin.input_meter_dbfs = level
        if plugin.plugin_type == "compressor":
            threshold = plugin.parameters.get("threshold", -15.0)
            ratio = plugin.parameters.get("ratio", 4.0)
            makeup = plugin.parameters.get("makeup_gain", 0.0)
            if level > threshold:
                over = level - threshold
                gr = over * (1.0 - 1.0 / ratio)
                plugin.gain_reduction_db = min(gr, 20.0)
                level -= plugin.gain_reduction_db
            else:
                plugin.gain_reduction_db = 0.0
            level += makeup
        elif plugin.plugin_type == "eq":
            low_gain = plugin.parameters.get("low_gain", 0.0)
            mid_gain = plugin.parameters.get("mid_gain", 0.0)
            high_gain = plugin.parameters.get("high_gain", 0.0)
            level += (low_gain + mid_gain + high_gain) * 0.3
        plugin.output_meter_dbfs = level

    # Apply bus fader
    level += bus.fader_level

    return level


def _update_meters(state: 'MixScenario') -> None:
    """Update all meter readings based on current state."""
    # Compute master bus level
    master = state.buses["master"]

    # Sum all bus outputs feeding into master
    input_levels = []
    for bus in state.buses.values():
        if bus.output == "master" and bus.bus_id != "master":
            bl = _compute_bus_output_level(bus, state)
            if bl != float("-inf"):
                input_levels.append(bl)

    # Also tracks directly routed to master
    for track in state.tracks.values():
        if track.output_bus == "master" and not track.is_muted:
            any_soloed = any(t.is_soloed for t in state.tracks.values())
            if any_soloed and not track.is_soloed:
                continue
            tl = _compute_track_output_level(track, state)
            if tl != float("-inf"):
                input_levels.append(tl)

    if input_levels:
        linear_sum = sum(_db_to_linear(l) for l in input_levels)
        master_input = _linear_to_db(linear_sum)
    else:
        master_input = float("-inf")

    # Process master bus plugins
    level = master_input
    for plugin in master.insert_chain:
        if plugin.is_bypassed:
            continue
        plugin.input_meter_dbfs = level
        if plugin.plugin_type == "compressor":
            threshold = plugin.parameters.get("threshold", -8.0)
            ratio = plugin.parameters.get("ratio", 2.0)
            makeup = plugin.parameters.get("makeup_gain", 2.0)
            attack = plugin.parameters.get("attack_ms", 10.0)
            release = plugin.parameters.get("release_ms", 100.0)

            # Simulate gain reduction
            if level > threshold and level != float("-inf"):
                over = level - threshold
                gr = over * (1.0 - 1.0 / ratio)
                # Pumping: if drums_bus compressor is pumping, master reacts more
                drums_bus = state.buses.get("drums_bus")
                if drums_bus:
                    for dp in drums_bus.insert_chain:
                        if dp.plugin_type == "compressor" and not dp.is_bypassed:
                            if dp.gain_reduction_db > 3.0 and release < 100:
                                # Pumping effect: master reacts more
                                gr *= 1.5
                            break
                plugin.gain_reduction_db = min(gr, 20.0)
                level -= plugin.gain_reduction_db
            else:
                plugin.gain_reduction_db = 0.0
            level += makeup
        elif plugin.plugin_type == "eq":
            low_gain = plugin.parameters.get("low_gain", 0.0)
            mid_gain = plugin.parameters.get("mid_gain", 0.0)
            high_gain = plugin.parameters.get("high_gain", 0.0)
            level += (low_gain + mid_gain + high_gain) * 0.3
        plugin.output_meter_dbfs = level

    if level != float("-inf"):
        level += master.fader_level

    master.peak_meter_dbfs = level
    master.rms_meter_dbfs = level - 3.0  # Approximate RMS

    # Update master bus gain reduction
    for plugin in master.insert_chain:
        if plugin.plugin_type == "compressor" and not plugin.is_bypassed:
            master.gain_reduction_db = plugin.gain_reduction_db
            break

    # Update track meters
    for track in state.tracks.values():
        tl = _compute_track_output_level(track, state)
        track.peak_meter_dbfs = tl
        track.rms_meter_dbfs = tl - 3.0 if tl != float("-inf") else float("-inf")
        # Check for clipping
        if tl > -0.1:
            track.has_clip_history = True

    # Update bus meters
    for bus in state.buses.values():
        bl = _compute_bus_output_level(bus, state)
        bus.peak_meter_dbfs = bl
        bus.rms_meter_dbfs = bl - 3.0 if bl != float("-inf") else float("-inf")

    # Update meter
    m = state.meter
    m.true_peak_dbfs = level if level != float("-inf") else float("-inf")
    m.lufs_integrated = (level - 4.0) if level != float("-inf") else -70.0
    m.lufs_short_term = (level - 2.0) if level != float("-inf") else -70.0

    # Phase correlation — affected by polarity issues
    phase_score = 0.8
    for iid in state.active_issue_ids:
        issue = state.issues[iid]
        if issue.issue_type == "phase" and not issue.is_resolved:
            if issue.severity == "critical":
                phase_score -= 0.25
            elif issue.severity == "moderate":
                phase_score -= 0.15
            else:
                phase_score -= 0.08
    # Check if specific tracks have polarity inverted that fixes phase
    # If snare_bottom polarity is inverted (the fix for phase_snare), correlation improves
    snare_issue = state.issues.get("phase_snare")
    if snare_issue and snare_issue.is_resolved:
        phase_score += 0.15
    kick_issue = state.issues.get("phase_kick")
    if kick_issue and kick_issue.is_resolved:
        phase_score += 0.1
    oh_issue = state.issues.get("phase_oh")
    if oh_issue and oh_issue.is_resolved:
        phase_score += 0.05

    m.phase_correlation = max(-1.0, min(1.0, phase_score))

    # Spectrum bands — affected by EQ settings and masking
    bands = {}
    for band in SPECTRUM_BANDS:
        bands[band] = -20.0 + (level if level != float("-inf") else -20.0) * 0.5

    # Adjust spectrum based on issues
    masking_kb = state.issues.get("masking_kick_bass")
    if masking_kb and masking_kb.is_resolved:
        bands["sub_20-60"] = -18.0
        bands["low_60-250"] = -15.0
    elif masking_kb and "masking_kick_bass" in state.active_issue_ids:
        bands["sub_20-60"] = -10.0
        bands["low_60-250"] = -8.0

    masking_gk = state.issues.get("masking_guitar_keys")
    if masking_gk and masking_gk.is_resolved:
        bands["low_mid_250-2000"] = -18.0
        bands["high_mid_2000-6000"] = -20.0
    elif masking_gk and "masking_guitar_keys" in state.active_issue_ids:
        bands["low_mid_250-2000"] = -8.0
        bands["high_mid_2000-6000"] = -6.0

    m.spectrum_bands = bands


def _check_issue_resolutions(state: 'MixScenario') -> None:
    """Check and update the resolution status of all active issues."""
    tracks = state.tracks
    buses = state.buses

    # Phase issues
    phase_snare = state.issues.get("phase_snare")
    if phase_snare and "phase_snare" in state.active_issue_ids:
        # Resolved when snare_bottom polarity is inverted
        if tracks["snare_bottom"].polarity_inverted:
            phase_snare.is_resolved = True

    phase_kick = state.issues.get("phase_kick")
    if phase_kick and "phase_kick" in state.active_issue_ids:
        if tracks["kick_out"].polarity_inverted:
            phase_kick.is_resolved = True

    phase_oh = state.issues.get("phase_oh")
    if phase_oh and "phase_oh" in state.active_issue_ids:
        if tracks["room_l"].polarity_inverted and tracks["room_r"].polarity_inverted:
            phase_oh.is_resolved = True

    # Gain staging issues
    gs_kick = state.issues.get("gain_staging_kick")
    if gs_kick and "gain_staging_kick" in state.active_issue_ids:
        # Resolved when clip_gain on kick_in and snare_top is <= -10
        if tracks["kick_in"].clip_gain <= -10.0 and tracks["snare_top"].clip_gain <= -10.0:
            gs_kick.is_resolved = True

    gs_bass = state.issues.get("gain_staging_bass")
    if gs_bass and "gain_staging_bass" in state.active_issue_ids:
        if tracks["bass_di"].clip_gain <= -10.0:
            gs_bass.is_resolved = True

    # Bus pumping
    bp = state.issues.get("bus_pumping")
    if bp and "bus_pumping" in state.active_issue_ids:
        # Check if drums_bus compressor release has been slowed
        drums_bus = buses.get("drums_bus")
        master_bus = buses.get("master")
        resolved = False
        if drums_bus:
            for plugin in drums_bus.insert_chain:
                if plugin.plugin_type == "compressor" and not plugin.is_bypassed:
                    release = plugin.parameters.get("release_ms", 50.0)
                    if release >= 150.0:
                        resolved = True
                    break
        if not resolved and master_bus:
            for plugin in master_bus.insert_chain:
                if plugin.plugin_type == "compressor" and not plugin.is_bypassed:
                    sc = plugin.parameters.get("sidechain_filter_hz", -1.0)
                    ratio = plugin.parameters.get("ratio", 2.0)
                    if sc > 0 or ratio <= 1.8:
                        resolved = True
                    break
        bp.is_resolved = resolved

    # Masking issues
    mkb = state.issues.get("masking_kick_bass")
    if mkb and "masking_kick_bass" in state.active_issue_ids:
        # Resolved when kick_in EQ has been adjusted to cut low or boost punch,
        # OR bass_di EQ has been adjusted to separate frequencies
        resolved = False
        # Check kick_in EQ (slot 2)
        kick_plugins = tracks["kick_in"].insert_chain
        for p in kick_plugins:
            if p.plugin_type == "eq" and not p.is_bypassed:
                low_gain = p.parameters.get("low_gain", 0.0)
                mid_gain = p.parameters.get("mid_gain", 0.0)
                mid_freq = p.parameters.get("mid_freq", 800.0)
                if low_gain < -2.0 or (mid_gain > 3.0 and 80.0 <= mid_freq <= 120.0) or mid_gain < -3.0:
                    resolved = True
                break
        # Check bass_di EQ
        if not resolved:
            for p in tracks["bass_di"].insert_chain:
                if p.plugin_type == "eq" and not p.is_bypassed:
                    low_gain = p.parameters.get("low_gain", 0.0)
                    mid_gain = p.parameters.get("mid_gain", 0.0)
                    mid_freq = p.parameters.get("mid_freq", 800.0)
                    if low_gain < -2.0 or mid_gain > 3.0 or mid_gain < -3.0:
                        resolved = True
                    break
        # Check sidechain on bass_di compressor
        if not resolved:
            for p in tracks["bass_di"].insert_chain:
                if p.plugin_type == "compressor" and not p.is_bypassed:
                    sc = p.parameters.get("sidechain_filter_hz", -1.0)
                    if sc > 0:
                        resolved = True
                    break
        mkb.is_resolved = resolved

    mgk = state.issues.get("masking_guitar_keys")
    if mgk and "masking_guitar_keys" in state.active_issue_ids:
        # Resolved when guitar EQ or keys EQ has been adjusted
        resolved = False
        for gid in ("guitar_l", "guitar_r"):
            for p in tracks[gid].insert_chain:
                if p.plugin_type == "eq" and not p.is_bypassed:
                    mid_gain = p.parameters.get("mid_gain", 0.0)
                    mid_freq = p.parameters.get("mid_freq", 2500.0)
                    if abs(mid_gain) > 2.0 or mid_freq < 2000.0 or mid_freq > 4000.0:
                        resolved = True
                    break
        mgk.is_resolved = resolved

    # Send prefader issue
    spv = state.issues.get("send_prefader_vox")
    if spv and "send_prefader_vox" in state.active_issue_ids:
        if tracks["vox_lead"].send_prefader.get("reverb_send", True) is False:
            spv.is_resolved = True

    # Plugin order issue
    ebc = state.issues.get("eq_before_comp")
    if ebc and "eq_before_comp" in state.active_issue_ids:
        # Check if the bass_di insert chain has EQ before compressor
        chain = tracks["bass_di"].insert_chain
        eq_slot = None
        comp_slot = None
        for i, p in enumerate(chain):
            if p.plugin_type == "eq":
                eq_slot = i
            elif p.plugin_type == "compressor":
                comp_slot = i
        if eq_slot is not None and comp_slot is not None and eq_slot < comp_slot:
            ebc.is_resolved = True


def _generate_listen_description(state: 'MixScenario') -> str:
    """Generate a qualitative description of the current mix."""
    _check_issue_resolutions(state)
    _update_meters(state)

    any_soloed = any(t.is_soloed for t in state.tracks.values())
    soloed_tracks = [t.track_id for t in state.tracks.values() if t.is_soloed]

    # Determine which issues are active and unresolved
    active_unresolved = []
    active_resolved = []
    for iid in state.active_issue_ids:
        issue = state.issues[iid]
        if issue.is_resolved:
            active_resolved.append(iid)
        else:
            active_unresolved.append(iid)

    parts = []

    if any_soloed:
        solo_names = [state.tracks[tid].name for tid in soloed_tracks]
        parts.append(f"Soloed: {', '.join(solo_names)}.")

        # Check for specific solo combinations
        if "snare_top" in soloed_tracks and "snare_bottom" in soloed_tracks:
            if "phase_snare" in active_unresolved:
                parts.append("The snare sounds thin and hollow — there's body missing in the low-mids, as if the two mics are fighting each other.")
            elif "phase_snare" in active_resolved:
                parts.append("The snare now sounds full and punchy — the two mics are working together with solid low-end body.")

        if "kick_in" in soloed_tracks and "kick_out" in soloed_tracks:
            if "phase_kick" in active_unresolved:
                parts.append("The kick lacks low-end thump and sounds phasey — the two mics may be out of polarity.")
            elif "phase_kick" in active_resolved:
                parts.append("The kick has solid low-end thump — the mics are now in phase.")

        if "kick_in" in soloed_tracks and "bass_di" in soloed_tracks:
            if "masking_kick_bass" in active_unresolved:
                parts.append("The low end is muddy and indistinct — the kick and bass seem to be occupying the same space, making it hard to hear either clearly.")
            elif "masking_kick_bass" in active_resolved:
                parts.append("The low end is clear and well-defined — the kick and bass are now separated nicely with each having its own space.")

        if "guitar_l" in soloed_tracks and "guitar_r" in soloed_tracks and "keys" in soloed_tracks:
            if "masking_guitar_keys" in active_unresolved:
                parts.append("The midrange is congested — the guitars and keys seem to clash in the same frequency range.")
            elif "masking_guitar_keys" in active_resolved:
                parts.append("The midrange is clear — the guitars and keys are now well separated.")

        parts.append("The soloed tracks sound isolated from the rest of the mix.")
        return " ".join(parts)

    # Full mix description
    clarity = "clear"
    balance = "balanced"
    low_end = "solid"
    width = "wide"
    pumping = ""
    phase_issues = ""
    harshness = ""

    if "gain_staging_kick" in active_unresolved or "gain_staging_bass" in active_unresolved:
        clarity = "muddy and lacking transient detail"
        parts.append(f"The mix sounds {clarity} — the drums and bass sound over-compressed and distorted.")
    elif "gain_staging_kick" in active_resolved and "gain_staging_bass" in active_resolved:
        parts.append("The mix is cleaner with better transient attack — the gain staging is well-calibrated now.")

    if "masking_kick_bass" in active_unresolved:
        low_end = "muddy and indistinct"
        parts.append(f"The low end is {low_end} — the kick and bass are competing for the same frequencies.")
    elif "masking_kick_bass" in active_resolved:
        parts.append("The low end is tight and well-defined with good separation between kick and bass.")

    if "masking_guitar_keys" in active_unresolved:
        harshness = "congested and harsh"
        parts.append(f"The midrange sounds {harshness} — the guitars and keys are clashing.")
    elif "masking_guitar_keys" in active_resolved:
        parts.append("The midrange is clear and well-separated between guitars and keys.")

    if "bus_pumping" in active_unresolved:
        pumping = "The whole mix seems to pump with every kick hit — the bus compression is fighting itself."
        parts.append(pumping)
    elif "bus_pumping" in active_resolved:
        parts.append("The mix is stable and well-controlled — the bus compression is working cohesively.")

    if "phase_snare" in active_unresolved or "phase_kick" in active_unresolved or "phase_oh" in active_unresolved:
        phase_issues = "There are phase issues in the drum kit — the drums lack impact and coherence."
        parts.append(phase_issues)
    elif "phase_snare" in active_resolved and "phase_kick" in active_resolved and "phase_oh" in active_resolved:
        parts.append("The drums are punchy and well-defined with solid phase coherence.")

    if "send_prefader_vox" in active_unresolved:
        parts.append("The vocals sound disconnected from the reverb — the reverb level doesn't seem to follow the vocal fader.")
    elif "send_prefader_vox" in active_resolved:
        parts.append("The vocal reverb is natural and cohesive — it follows the vocal level well.")

    if "eq_before_comp" in active_unresolved:
        parts.append("The bass sounds a bit noisy and uncontrolled — the compression artifacts are noticeable.")
    elif "eq_before_comp" in active_resolved:
        parts.append("The bass is clean and well-controlled.")

    # Check master clipping
    if state.meter.true_peak_dbfs > -0.5:
        parts.append("The mix sounds harsh and distorted — there's digital clipping on the master bus.")

    if not parts:
        parts.append("The mix sounds reasonably balanced. There's still room for improvement in clarity and separation.")

    return " ".join(parts)


def _compute_mix_quality_score(state: 'MixScenario') -> dict:
    """Compute the composite mix quality score and return breakdown."""
    _check_issue_resolutions(state)
    _update_meters(state)

    base_score = 50.0
    breakdown = {
        "base_score": base_score,
        "resolved_bonus": 0.0,
        "unresolved_penalty": 0.0,
        "headroom_penalty": 0.0,
        "track_clip_penalty": 0.0,
        "phase_penalty": 0.0,
        "pumping_penalty": 0.0,
    }

    # Resolved issues bonus
    resolved_bonus = 0.0
    unresolved_penalty = 0.0
    for iid in state.active_issue_ids:
        issue = state.issues[iid]
        sev = issue.severity
        if issue.is_resolved:
            if sev == "critical":
                resolved_bonus += 20.0
            elif sev == "moderate":
                resolved_bonus += 10.0
            else:
                resolved_bonus += 5.0
        else:
            if sev == "critical":
                unresolved_penalty += 15.0
            elif sev == "moderate":
                unresolved_penalty += 8.0
            else:
                unresolved_penalty += 3.0

    breakdown["resolved_bonus"] = resolved_bonus
    breakdown["unresolved_penalty"] = unresolved_penalty

    # Headroom penalty
    headroom_penalty = 0.0
    if state.meter.true_peak_dbfs > -1.0:
        headroom_penalty += 10.0

    # Track clipping penalty
    track_clip_penalty = 0.0
    clipped_count = 0
    for track in state.tracks.values():
        if track.has_clip_history:
            clipped_count += 1
    if clipped_count >= 5:
        track_clip_penalty += 8.0
    # Per-track clip penalty
    track_clip_penalty += clipped_count * 3.0

    # Pumping penalty
    pumping_penalty = 0.0
    master = state.buses.get("master")
    if master and master.gain_reduction_db > 6.0:
        pumping_penalty += 5.0

    # Phase correlation penalty
    phase_penalty = 0.0
    if state.meter.phase_correlation < 0.3:
        phase_penalty += 5.0

    breakdown["headroom_penalty"] = headroom_penalty
    breakdown["track_clip_penalty"] = min(track_clip_penalty, 15.0)
    breakdown["pumping_penalty"] = pumping_penalty
    breakdown["phase_penalty"] = phase_penalty

    total = base_score + resolved_bonus - unresolved_penalty - headroom_penalty - min(track_clip_penalty, 15.0) - pumping_penalty - phase_penalty
    total = max(0.0, min(100.0, total))

    return {"score": total, "breakdown": breakdown}


def _get_issue_hints(state: 'MixScenario', target: Optional[str] = None) -> List[str]:
    """Generate qualitative hints about issues. Never reveals exact corrective action."""
    _check_issue_resolutions(state)
    hints = []
    active_unresolved = [iid for iid in state.active_issue_ids if not state.issues[iid].is_resolved]

    for iid in active_unresolved:
        if iid == "phase_snare":
            hints.append("Phase correlation is low — the snare and/or kick mics may be out of polarity.")
        elif iid == "phase_kick":
            hints.append("The kick drum lacks low-end weight — check the polarity relationship between the kick mics.")
        elif iid == "phase_oh":
            hints.append("The stereo image feels slightly unstable — the room mics may have polarity issues relative to the overheads.")
        elif iid == "gain_staging_kick":
            hints.append("The kick and snare tracks are hitting plugins very hot — input levels around -6 dBFS. Analog-modeled plugins may be overdriven.")
        elif iid == "gain_staging_bass":
            hints.append("The bass DI track is hitting its compressor hot — the compressor shows excessive gain reduction.")
        elif iid == "bus_pumping":
            hints.append("The master bus gain reduction jumps noticeably with every kick hit — the mix is pumping. Check the drum bus compressor attack/release settings, or consider a sidechain filter on the master bus compressor.")
        elif iid == "masking_kick_bass":
            hints.append("Significant energy in the 60-80 Hz range from multiple sources — the kick and bass may be competing for the same frequencies.")
        elif iid == "masking_guitar_keys":
            hints.append("There's congestion in the 2-4 kHz range — the guitars and keys may be clashing in the midrange.")
        elif iid == "send_prefader_vox":
            hints.append("The reverb send on the vocal track appears to be pre-fader — the reverb level doesn't follow vocal fader changes.")
        elif iid == "eq_before_comp":
            hints.append("The plugin order on the bass track may be suboptimal — the EQ is after the compressor, which can amplify compression artifacts.")

    return hints


# =============================================================================
# Environment Class
# =============================================================================

class MixConsole:
    """A professional audio mixing console environment.

    The agent acts as a mixing engineer who must discover hidden audio issues
    through systematic probing with meters, soloing, and A/B comparisons.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = MixScenario(**config)
        # Initialize meters
        _update_meters(self.config)

    # -------------------------------------------------------------------------
    # Internal helpers
    # -------------------------------------------------------------------------

    def _increment_calls(self):
        """Increment the call counter and check for call limit."""
        self.config.total_calls += 1
        if self.config.total_calls >= self.config.call_limit:
            self.config.is_active = False

    def _get_track(self, track_id: str) -> Optional[Track]:
        """Get a track by ID, or None."""
        return self.config.tracks.get(track_id)

    def _get_bus(self, bus_id: str) -> Optional[Bus]:
        """Get a bus by ID, or None."""
        return self.config.buses.get(bus_id)

    # -------------------------------------------------------------------------
    # Tools
    # -------------------------------------------------------------------------

    @tool
    def listen(self) -> dict:
        """Returns a qualitative description of what the current mix sounds like.

        If any tracks are soloed, only those tracks are heard. Otherwise, the
        full mix is heard. The description changes as the agent adjusts faders,
        toggles polarity, tweaks plugins, etc.

        Returns:
            Dictionary with description, master peak/rms, gain reduction, and phase correlation.
        """
        self._increment_calls()
        desc = _generate_listen_description(self.config)
        master = self.config.buses["master"]
        return {
            "description": desc,
            "master_peak": master.peak_meter_dbfs,
            "master_rms": master.rms_meter_dbfs,
            "master_gain_reduction": master.gain_reduction_db,
            "phase_correlation": self.config.meter.phase_correlation,
        }

    @tool
    def solo_track(self, track_id: str) -> dict:
        """Solo a track. When any track is soloed, only soloed tracks are audible.

        Args:
            track_id: The track to solo.

        Returns:
            Dictionary with track_id, is_soloed status, and list of soloed tracks.

        Raises:
            Returns error message if track not found.
        """
        self._increment_calls()
        track = self._get_track(track_id)
        if track is None:
            return "Unknown track."
        track.is_soloed = True
        soloed = [t.track_id for t in self.config.tracks.values() if t.is_soloed]
        soloed.sort()
        return {"track_id": track_id, "is_soloed": True, "soloed_tracks": soloed}

    @tool
    def unsolo_track(self, track_id: str) -> dict:
        """Unsolo a track.

        Args:
            track_id: The track to unsolo.

        Returns:
            Dictionary with track_id, is_soloed status, and list of soloed tracks.

        Raises:
            Returns error message if track not found.
        """
        self._increment_calls()
        track = self._get_track(track_id)
        if track is None:
            return "Unknown track."
        track.is_soloed = False
        soloed = [t.track_id for t in self.config.tracks.values() if t.is_soloed]
        soloed.sort()
        return {"track_id": track_id, "is_soloed": False, "soloed_tracks": soloed}

    @tool
    def adjust_fader(self, target_id: str, level_db: float) -> dict:
        """Set a track or bus fader to the specified level in dB.

        Args:
            target_id: Track ID or bus ID.
            level_db: Fader level in dB, range -inf to +12.

        Returns:
            Dictionary with target_id, level_db, peak_meter, and rms_meter.

        Raises:
            Returns error message if target not found or level out of range.
        """
        self._increment_calls()
        if level_db != float("-inf") and (level_db < -100.0 or level_db > 12.0):
            return "Level must be between -inf and +12 dB."

        track = self._get_track(target_id)
        if track is not None:
            track.fader_level = level_db
            _update_meters(self.config)
            return {
                "target_id": target_id,
                "level_db": level_db,
                "peak_meter": track.peak_meter_dbfs,
                "rms_meter": track.rms_meter_dbfs,
            }

        bus = self._get_bus(target_id)
        if bus is not None:
            bus.fader_level = level_db
            _update_meters(self.config)
            return {
                "target_id": target_id,
                "level_db": level_db,
                "peak_meter": bus.peak_meter_dbfs,
                "rms_meter": bus.rms_meter_dbfs,
            }

        return "Unknown target."

    @tool
    def toggle_polarity(self, track_id: str) -> dict:
        """Flip the polarity of a track (inverts the waveform).

        Args:
            track_id: The track whose polarity to flip.

        Returns:
            Dictionary with track_id and new polarity_inverted status.

        Raises:
            Returns error message if track not found.
        """
        self._increment_calls()
        track = self._get_track(track_id)
        if track is None:
            return "Unknown track."
        track.polarity_inverted = not track.polarity_inverted
        return {"track_id": track_id, "polarity_inverted": track.polarity_inverted}

    @tool
    def set_pan(self, track_id: str, pan: int) -> dict:
        """Set the pan position of a track.

        Args:
            track_id: The track to pan.
            pan: Pan value, -100 to +100.

        Returns:
            Dictionary with track_id and new pan value.

        Raises:
            Returns error message if track not found or pan out of range.
        """
        self._increment_calls()
        track = self._get_track(track_id)
        if track is None:
            return "Unknown track."
        if pan < -100 or pan > 100:
            return "Pan must be between -100 and +100."
        track.pan = pan
        return {"track_id": track_id, "pan": pan}

    @tool
    def mute_track(self, track_id: str) -> dict:
        """Mute a track.

        Args:
            track_id: The track to mute.

        Returns:
            Dictionary with track_id and is_muted status.

        Raises:
            Returns error message if track not found.
        """
        self._increment_calls()
        track = self._get_track(track_id)
        if track is None:
            return "Unknown track."
        track.is_muted = True
        return {"track_id": track_id, "is_muted": True}

    @tool
    def unmute_track(self, track_id: str) -> dict:
        """Unmute a track.

        Args:
            track_id: The track to unmute.

        Returns:
            Dictionary with track_id and is_muted status.

        Raises:
            Returns error message if track not found.
        """
        self._increment_calls()
        track = self._get_track(track_id)
        if track is None:
            return "Unknown track."
        track.is_muted = False
        return {"track_id": track_id, "is_muted": False}

    @tool
    def set_clip_gain(self, track_id: str, gain_db: float) -> dict:
        """Adjust the pre-plugin gain trim on a track.

        This is the gain before any plugins process the signal.

        Args:
            track_id: The track to adjust.
            gain_db: Gain trim in dB, range -24 to +24.

        Returns:
            Dictionary with track_id, clip_gain_db, and input_meter.

        Raises:
            Returns error message if track not found or gain out of range.
        """
        self._increment_calls()
        track = self._get_track(track_id)
        if track is None:
            return "Unknown track."
        if gain_db < -24.0 or gain_db > 24.0:
            return "Gain must be between -24 and +24 dB."
        track.clip_gain = gain_db
        return {"track_id": track_id, "clip_gain_db": gain_db, "input_meter": -6.0 + gain_db}

    @tool
    def adjust_plugin_parameter(self, plugin_id: str, parameter_name: str, value: float) -> dict:
        """Set a specific parameter on a plugin.

        Args:
            plugin_id: The plugin to adjust.
            parameter_name: The parameter name to set.
            value: The new value for the parameter.

        Returns:
            Dictionary with plugin_id, plugin_type, parameter_name, new_value,
            input_meter, output_meter, and gain_reduction_db (if compressor).

        Raises:
            Returns error message if plugin not found, parameter unknown, or value out of range.
        """
        self._increment_calls()

        # Find the plugin
        found_plugin = None
        found_container = None  # "track" or "bus"
        found_parent_id = None

        for tid, track in self.config.tracks.items():
            for plugin in track.insert_chain:
                if plugin.plugin_id == plugin_id:
                    found_plugin = plugin
                    found_container = "track"
                    found_parent_id = tid
                    break
            if found_plugin:
                break

        if not found_plugin:
            for bid, bus in self.config.buses.items():
                for plugin in bus.insert_chain:
                    if plugin.plugin_id == plugin_id:
                        found_plugin = plugin
                        found_container = "bus"
                        found_parent_id = bid
                        break
                if found_plugin:
                    break

        if found_plugin is None:
            return "Unknown plugin."

        # Validate parameter
        plugin_type = found_plugin.plugin_type
        param_ranges = PLUGIN_PARAM_RANGES.get(plugin_type, {})
        if parameter_name not in param_ranges:
            return f"Unknown parameter {parameter_name} for plugin type {plugin_type}."

        param_spec = param_ranges[parameter_name]

        # Handle special cases
        if param_spec.get("type") == "enum":
            # Model parameter: stored as float (0=tape, 1=tube, 2=transistor)
            if value < 0 or value > 2:
                return "Value out of range."
            if int(value) != value:
                return "Value out of range."
            value = float(int(value))
        elif param_spec.get("nullable"):
            # Nullable parameter (e.g., sidechain_filter_hz)
            if value < 0:
                # -1 means null/disabled
                value = -1.0
            else:
                vmin = param_spec["min"]
                vmax = param_spec["max"]
                if value < vmin or value > vmax:
                    return "Value out of range."
        else:
            vmin = param_spec["min"]
            vmax = param_spec["max"]
            if value < vmin or value > vmax:
                return "Value out of range."

        found_plugin.parameters[parameter_name] = value

        # Update meters
        _update_meters(self.config)

        result = {
            "plugin_id": plugin_id,
            "plugin_type": plugin_type,
            "parameter_name": parameter_name,
            "new_value": value,
            "input_meter": found_plugin.input_meter_dbfs,
            "output_meter": found_plugin.output_meter_dbfs,
        }
        if plugin_type == "compressor":
            result["gain_reduction_db"] = found_plugin.gain_reduction_db

        return result

    @tool
    def bypass_plugin(self, plugin_id: str) -> dict:
        """Bypass a plugin in the insert chain.

        Args:
            plugin_id: The plugin to bypass.

        Returns:
            Dictionary with plugin_id and is_bypassed status.

        Raises:
            Returns error message if plugin not found.
        """
        self._increment_calls()
        found = False
        for track in self.config.tracks.values():
            for plugin in track.insert_chain:
                if plugin.plugin_id == plugin_id:
                    plugin.is_bypassed = True
                    found = True
                    break
            if found:
                break
        if not found:
            for bus in self.config.buses.values():
                for plugin in bus.insert_chain:
                    if plugin.plugin_id == plugin_id:
                        plugin.is_bypassed = True
                        found = True
                        break
                if found:
                    break
        if not found:
            return "Unknown plugin."
        return {"plugin_id": plugin_id, "is_bypassed": True}

    @tool
    def unbypass_plugin(self, plugin_id: str) -> dict:
        """Unbypass a plugin in the insert chain.

        Args:
            plugin_id: The plugin to unbypass.

        Returns:
            Dictionary with plugin_id and is_bypassed status.

        Raises:
            Returns error message if plugin not found.
        """
        self._increment_calls()
        found = False
        for track in self.config.tracks.values():
            for plugin in track.insert_chain:
                if plugin.plugin_id == plugin_id:
                    plugin.is_bypassed = False
                    found = True
                    break
            if found:
                break
        if not found:
            for bus in self.config.buses.values():
                for plugin in bus.insert_chain:
                    if plugin.plugin_id == plugin_id:
                        plugin.is_bypassed = False
                        found = True
                        break
                if found:
                    break
        if not found:
            return "Unknown plugin."
        return {"plugin_id": plugin_id, "is_bypassed": False}

    @tool
    def move_plugin(self, plugin_id: str, new_slot_index: int) -> dict:
        """Move a plugin to a different slot position in the insert chain.

        This changes the processing order.

        Args:
            plugin_id: The plugin to move.
            new_slot_index: New slot position (0-based), range 0-5.

        Returns:
            Dictionary with plugin_id, old_slot, new_slot, and chain.

        Raises:
            Returns error message if plugin not found or slot out of range.
        """
        self._increment_calls()
        if new_slot_index < 0 or new_slot_index > 5:
            return "Slot index out of range (0-5)."

        # Find the plugin and its container chain
        found_plugin = None
        found_chain = None
        found_parent = None

        for track in self.config.tracks.values():
            for i, plugin in enumerate(track.insert_chain):
                if plugin.plugin_id == plugin_id:
                    found_plugin = plugin
                    found_chain = track.insert_chain
                    found_parent = ("track", track.track_id)
                    break
            if found_plugin:
                break

        if not found_plugin:
            for bus in self.config.buses.values():
                for i, plugin in enumerate(bus.insert_chain):
                    if plugin.plugin_id == plugin_id:
                        found_plugin = plugin
                        found_chain = bus.insert_chain
                        found_parent = ("bus", bus.bus_id)
                        break
                if found_plugin:
                    break

        if found_plugin is None:
            return "Unknown plugin."

        old_slot = found_plugin.slot_index
        if new_slot_index >= len(found_chain):
            # Extend chain if needed (up to max 6)
            if new_slot_index >= 6:
                return "Slot index out of range (0-5)."
            # Add empty slots
            while len(found_chain) <= new_slot_index:
                found_chain.append(None)
            found_chain[new_slot_index] = found_plugin
            found_chain[old_slot] = None
            # Compact the chain
            found_chain[:] = [p for p in found_chain if p is not None]
        else:
            # Swap positions
            target_plugin = found_chain[new_slot_index]
            if target_plugin is not None and target_plugin.plugin_id != plugin_id:
                # Swap the two plugins
                found_chain[old_slot], found_chain[new_slot_index] = found_chain[new_slot_index], found_chain[old_slot]
                found_chain[old_slot].slot_index = old_slot
                found_chain[new_slot_index].slot_index = new_slot_index
            else:
                # Move to empty slot
                found_chain[old_slot] = None
                found_chain[new_slot_index] = found_plugin
                found_chain[:] = [p for p in found_chain if p is not None]

        # Update slot indices
        for i, p in enumerate(found_chain):
            p.slot_index = i

        chain_ids = [p.plugin_id for p in found_chain]
        return {"plugin_id": plugin_id, "old_slot": old_slot, "new_slot": new_slot_index, "chain": chain_ids}

    @tool
    def set_send(self, track_id: str, send_id: str, level_db: float) -> dict:
        """Set the send level from a track to an aux bus.

        Args:
            track_id: The track sending.
            send_id: The aux send ID: "reverb_send" or "delay_send".
            level_db: Send level in dB, range -inf to 0.

        Returns:
            Dictionary with track_id, send_id, and level_db.

        Raises:
            Returns error message if track, send, or combination not found.
        """
        self._increment_calls()
        track = self._get_track(track_id)
        if track is None:
            return "Unknown track, send, or combination."
        if send_id not in ("reverb_send", "delay_send"):
            return "Unknown track, send, or combination."
        if send_id not in self.config.aux_sends:
            return "Unknown track, send, or combination."
        track.send_levels[send_id] = level_db
        return {"track_id": track_id, "send_id": send_id, "level_db": level_db}

    @tool
    def set_send_mode(self, track_id: str, send_id: str, prefader: bool) -> dict:
        """Set whether a send is pre-fader or post-fader.

        Args:
            track_id: The track sending.
            send_id: The aux send ID.
            prefader: True for pre-fader, False for post-fader.

        Returns:
            Dictionary with track_id, send_id, and prefader status.

        Raises:
            Returns error message if track, send, or combination not found.
        """
        self._increment_calls()
        track = self._get_track(track_id)
        if track is None:
            return "Unknown track, send, or combination."
        if send_id not in ("reverb_send", "delay_send"):
            return "Unknown track, send, or combination."
        if send_id not in self.config.aux_sends:
            return "Unknown track, send, or combination."
        track.send_prefader[send_id] = prefader
        return {"track_id": track_id, "send_id": send_id, "prefader": prefader}

    @tool
    def route_track(self, track_id: str, bus_id: str) -> dict:
        """Change which bus a track outputs to.

        Args:
            track_id: The track to reroute.
            bus_id: The target bus ID.

        Returns:
            Dictionary with track_id and new_bus.

        Raises:
            Returns error message if track or bus not found, or routing not allowed.
        """
        self._increment_calls()
        track = self._get_track(track_id)
        if track is None:
            return "Unknown track or bus."
        bus = self._get_bus(bus_id)
        if bus is None:
            return "Unknown track or bus."

        # Check routing restrictions
        allowed_buses = CATEGORY_BUS_MAP.get(track.category, set())
        if bus_id not in allowed_buses:
            return f"Track category {track.category} cannot be routed to bus {bus_id}."

        track.output_bus = bus_id
        return {"track_id": track_id, "new_bus": bus_id}

    @tool
    def run_analysis(self, target: Optional[str] = None) -> dict:
        """Run comprehensive analysis on the current mix state.

        Returns spectrum analysis, phase correlation, loudness metrics, per-track/bus
        meters, and a list of qualitative issue hints. If target is specified, limits
        analysis to that specific track, bus, or master.

        Args:
            target: Optional. One of "master", a bus_id, or a track_id. If omitted,
                   runs full session analysis.

        Returns:
            Dictionary with analysis results including spectrum, phase correlation,
            loudness, issues detected, and meters.
        """
        self._increment_calls()
        _check_issue_resolutions(self.config)
        _update_meters(self.config)

        hints = _get_issue_hints(self.config, target)

        result = {
            "target": target or "full_session",
            "spectrum": dict(self.config.meter.spectrum_bands),
            "phase_correlation": self.config.meter.phase_correlation,
            "lufs_integrated": self.config.meter.lufs_integrated,
            "lufs_short_term": self.config.meter.lufs_short_term,
            "true_peak": self.config.meter.true_peak_dbfs,
            "issues_detected": hints,
        }

        if target is None:
            # Full session analysis
            track_meters = []
            track_ids = sorted(self.config.tracks.keys())
            for tid in track_ids:
                t = self.config.tracks[tid]
                track_meters.append({
                    "track_id": tid,
                    "peak": t.peak_meter_dbfs,
                    "rms": t.rms_meter_dbfs,
                    "clipped": t.has_clip_history,
                })
            bus_meters = []
            bus_ids = sorted(self.config.buses.keys())
            for bid in bus_ids:
                b = self.config.buses[bid]
                bus_meters.append({
                    "bus_id": bid,
                    "peak": b.peak_meter_dbfs,
                    "rms": b.rms_meter_dbfs,
                    "gain_reduction": b.gain_reduction_db,
                })
            result["track_meters"] = track_meters
            result["bus_meters"] = bus_meters
        elif target in self.config.tracks:
            t = self.config.tracks[target]
            result["track_meters"] = [{
                "track_id": target,
                "peak": t.peak_meter_dbfs,
                "rms": t.rms_meter_dbfs,
                "clipped": t.has_clip_history,
            }]
        elif target in self.config.buses:
            b = self.config.buses[target]
            result["bus_meters"] = [{
                "bus_id": target,
                "peak": b.peak_meter_dbfs,
                "rms": b.rms_meter_dbfs,
                "gain_reduction": b.gain_reduction_db,
            }]

        return result

    @tool
    def inspect_chain(self, target_id: str) -> dict:
        """Return the full plugin insert chain for a track or bus.

        Shows each plugin's type, name, slot, bypass state, parameters, and meters.

        Args:
            target_id: Track ID or bus ID.

        Returns:
            Dictionary with target_id and list of plugin details.

        Raises:
            Returns error message if target not found.
        """
        self._increment_calls()
        track = self._get_track(target_id)
        if track is not None:
            plugins = []
            for p in track.insert_chain:
                plugins.append({
                    "plugin_id": p.plugin_id,
                    "plugin_type": p.plugin_type,
                    "name": p.name,
                    "slot": p.slot_index,
                    "is_bypassed": p.is_bypassed,
                    "parameters": dict(p.parameters),
                    "input_meter": p.input_meter_dbfs,
                    "output_meter": p.output_meter_dbfs,
                    "gain_reduction_db": p.gain_reduction_db,
                })
            return {"target_id": target_id, "plugins": plugins}

        bus = self._get_bus(target_id)
        if bus is not None:
            plugins = []
            for p in bus.insert_chain:
                plugins.append({
                    "plugin_id": p.plugin_id,
                    "plugin_type": p.plugin_type,
                    "name": p.name,
                    "slot": p.slot_index,
                    "is_bypassed": p.is_bypassed,
                    "parameters": dict(p.parameters),
                    "input_meter": p.input_meter_dbfs,
                    "output_meter": p.output_meter_dbfs,
                    "gain_reduction_db": p.gain_reduction_db,
                })
            return {"target_id": target_id, "plugins": plugins}

        return "Unknown target."

    @tool
    def inspect_session(self) -> dict:
        """Return a high-level overview of the session.

        Returns list of tracks (with fader, pan, mute, solo, polarity, output_bus,
        clip_gain), list of buses (with fader, insert count), and aux sends.

        Returns:
            Dictionary with session overview.
        """
        self._increment_calls()
        tracks = []
        track_ids = sorted(self.config.tracks.keys())
        for tid in track_ids:
            t = self.config.tracks[tid]
            tracks.append({
                "track_id": tid,
                "name": t.name,
                "category": t.category,
                "fader_level": t.fader_level,
                "pan": t.pan,
                "is_muted": t.is_muted,
                "is_soloed": t.is_soloed,
                "polarity_inverted": t.polarity_inverted,
                "output_bus": t.output_bus,
                "clip_gain": t.clip_gain,
                "plugin_count": len(t.insert_chain),
                "send_levels": dict(t.send_levels),
            })

        buses = []
        bus_ids = sorted(self.config.buses.keys())
        for bid in bus_ids:
            b = self.config.buses[bid]
            buses.append({
                "bus_id": bid,
                "name": b.name,
                "bus_type": b.bus_type,
                "fader_level": b.fader_level,
                "plugin_count": len(b.insert_chain),
                "output": b.output,
            })

        aux_sends = sorted(self.config.aux_sends.keys())

        return {
            "session_id": self.config.session_id,
            "phase": self.config.phase,
            "tracks": tracks,
            "buses": buses,
            "aux_sends": aux_sends,
            "master_meter": {
                "peak": self.config.buses["master"].peak_meter_dbfs,
                "rms": self.config.buses["master"].rms_meter_dbfs,
                "gain_reduction": self.config.buses["master"].gain_reduction_db,
                "phase_correlation": self.config.meter.phase_correlation,
                "true_peak": self.config.meter.true_peak_dbfs,
            },
        }

    @tool
    def declare_mix_complete(self, notes: Optional[str] = None) -> dict:
        """Finalize the mix and compute the composite Mix Quality Score.

        The score is computed from resolved/unresolved issues and penalties for
        headroom, clipping, pumping, and phase correlation issues.

        Args:
            notes: Optional free-text mix notes.

        Returns:
            Dictionary with success status, mix_quality_score, breakdown, and message.

        Raises:
            Returns error if phase is already "complete".
        """
        if self.config.phase == "complete":
            return "Phase is already complete."

        self._increment_calls()
        self.config.phase = "complete"

        result = _compute_mix_quality_score(self.config)
        score = result["score"]
        breakdown = result["breakdown"]

        self.config.mix_quality_score = score

        success = score >= 85.0
        if success:
            self.config.is_active = False
            message = (
                f"Mix complete! Score: {score:.1f}/100. "
                "The mix sounds professional and well-balanced. "
                "All critical issues have been addressed."
            )
        else:
            message = (
                f"Mix quality score: {score:.1f}/100. "
                "The mix needs more work to reach the 85/100 target."
            )

        return {
            "success": success,
            "mix_quality_score": score,
            "breakdown": breakdown,
            "message": message,
        }


DATABASE_SCHEMA = [Plugin, Track, Bus, Meter, AuxSend, MixIssue, MixScenario]
TOOL_CLASS = MixConsole