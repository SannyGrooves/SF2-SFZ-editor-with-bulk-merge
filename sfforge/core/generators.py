"""SoundFont 2.04 generator table.

Every generator the SF2 specification defines, with its default value, legal range,
display name and the unit used to show it to people. The rest of the code refers to
generators by the ``G`` constants defined here.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum


class G(IntEnum):
    startAddrsOffset = 0
    endAddrsOffset = 1
    startloopAddrsOffset = 2
    endloopAddrsOffset = 3
    startAddrsCoarseOffset = 4
    modLfoToPitch = 5
    vibLfoToPitch = 6
    modEnvToPitch = 7
    initialFilterFc = 8
    initialFilterQ = 9
    modLfoToFilterFc = 10
    modEnvToFilterFc = 11
    endAddrsCoarseOffset = 12
    modLfoToVolume = 13
    unused1 = 14
    chorusEffectsSend = 15
    reverbEffectsSend = 16
    pan = 17
    unused2 = 18
    unused3 = 19
    unused4 = 20
    delayModLFO = 21
    freqModLFO = 22
    delayVibLFO = 23
    freqVibLFO = 24
    delayModEnv = 25
    attackModEnv = 26
    holdModEnv = 27
    decayModEnv = 28
    sustainModEnv = 29
    releaseModEnv = 30
    keynumToModEnvHold = 31
    keynumToModEnvDecay = 32
    delayVolEnv = 33
    attackVolEnv = 34
    holdVolEnv = 35
    decayVolEnv = 36
    sustainVolEnv = 37
    releaseVolEnv = 38
    keynumToVolEnvHold = 39
    keynumToVolEnvDecay = 40
    instrument = 41
    reserved1 = 42
    keyRange = 43
    velRange = 44
    startloopAddrsCoarseOffset = 45
    keynum = 46
    velocity = 47
    initialAttenuation = 48
    reserved2 = 49
    endloopAddrsCoarseOffset = 50
    coarseTune = 51
    fineTune = 52
    sampleID = 53
    sampleModes = 54
    reserved3 = 55
    scaleTuning = 56
    exclusiveClass = 57
    overridingRootKey = 58
    unused5 = 59
    endOper = 60


@dataclass(frozen=True)
class GenInfo:
    gen: G
    label: str
    unit: str            # 'smpl', 'cent', 'abscent', 'tc' (timecents), 'cB', '0.1%', 'semi', 'key', 'vel', 'range', 'idx', 'flags', 'int'
    default: int
    lo: int
    hi: int
    preset_ok: bool = True   # allowed at preset level (SF2 spec 8.5)
    additive: bool = True    # preset values are added to instrument values


def _i(g, label, unit, default, lo, hi, preset_ok=True, additive=True):
    return GenInfo(g, label, unit, default, lo, hi, preset_ok, additive)


GEN_INFO: dict[G, GenInfo] = {i.gen: i for i in [
    _i(G.startAddrsOffset, "Sample start offset", "smpl", 0, -(1 << 15), (1 << 15) - 1, preset_ok=False),
    _i(G.endAddrsOffset, "Sample end offset", "smpl", 0, -(1 << 15), (1 << 15) - 1, preset_ok=False),
    _i(G.startloopAddrsOffset, "Loop start offset", "smpl", 0, -(1 << 15), (1 << 15) - 1, preset_ok=False),
    _i(G.endloopAddrsOffset, "Loop end offset", "smpl", 0, -(1 << 15), (1 << 15) - 1, preset_ok=False),
    _i(G.startAddrsCoarseOffset, "Sample start offset (x32768)", "smpl", 0, -(1 << 15), (1 << 15) - 1, preset_ok=False),
    _i(G.modLfoToPitch, "Mod LFO -> pitch", "cent", 0, -12000, 12000),
    _i(G.vibLfoToPitch, "Vib LFO -> pitch", "cent", 0, -12000, 12000),
    _i(G.modEnvToPitch, "Mod env -> pitch", "cent", 0, -12000, 12000),
    _i(G.initialFilterFc, "Filter cutoff", "abscent", 13500, 1500, 13500),
    _i(G.initialFilterQ, "Filter resonance", "cB", 0, 0, 960),
    _i(G.modLfoToFilterFc, "Mod LFO -> filter", "cent", 0, -12000, 12000),
    _i(G.modEnvToFilterFc, "Mod env -> filter", "cent", 0, -12000, 12000),
    _i(G.endAddrsCoarseOffset, "Sample end offset (x32768)", "smpl", 0, -(1 << 15), (1 << 15) - 1, preset_ok=False),
    _i(G.modLfoToVolume, "Mod LFO -> volume", "cB", 0, -960, 960),
    _i(G.chorusEffectsSend, "Chorus send", "0.1%", 0, 0, 1000),
    _i(G.reverbEffectsSend, "Reverb send", "0.1%", 0, 0, 1000),
    _i(G.pan, "Pan", "0.1%", 0, -500, 500),
    _i(G.delayModLFO, "Mod LFO delay", "tc", -12000, -12000, 5000),
    _i(G.freqModLFO, "Mod LFO frequency", "abscent", 0, -16000, 4500),
    _i(G.delayVibLFO, "Vib LFO delay", "tc", -12000, -12000, 5000),
    _i(G.freqVibLFO, "Vib LFO frequency", "abscent", 0, -16000, 4500),
    _i(G.delayModEnv, "Mod env delay", "tc", -12000, -12000, 5000),
    _i(G.attackModEnv, "Mod env attack", "tc", -12000, -12000, 8000),
    _i(G.holdModEnv, "Mod env hold", "tc", -12000, -12000, 5000),
    _i(G.decayModEnv, "Mod env decay", "tc", -12000, -12000, 8000),
    _i(G.sustainModEnv, "Mod env sustain (level)", "0.1%", 0, 0, 1000),
    _i(G.releaseModEnv, "Mod env release", "tc", -12000, -12000, 8000),
    _i(G.keynumToModEnvHold, "Key -> mod env hold", "cent", 0, -1200, 1200),
    _i(G.keynumToModEnvDecay, "Key -> mod env decay", "cent", 0, -1200, 1200),
    _i(G.delayVolEnv, "Vol env delay", "tc", -12000, -12000, 5000),
    _i(G.attackVolEnv, "Vol env attack", "tc", -12000, -12000, 8000),
    _i(G.holdVolEnv, "Vol env hold", "tc", -12000, -12000, 5000),
    _i(G.decayVolEnv, "Vol env decay", "tc", -12000, -12000, 8000),
    _i(G.sustainVolEnv, "Vol env sustain (dB down)", "cB", 0, 0, 1440),
    _i(G.releaseVolEnv, "Vol env release", "tc", -12000, -12000, 8000),
    _i(G.keynumToVolEnvHold, "Key -> vol env hold", "cent", 0, -1200, 1200),
    _i(G.keynumToVolEnvDecay, "Key -> vol env decay", "cent", 0, -1200, 1200),
    _i(G.instrument, "Instrument", "idx", 0, 0, 65535, additive=False),
    _i(G.keyRange, "Key range", "range", 0x7F00, 0, 127, additive=False),
    _i(G.velRange, "Velocity range", "range", 0x7F00, 0, 127, additive=False),
    _i(G.startloopAddrsCoarseOffset, "Loop start offset (x32768)", "smpl", 0, -(1 << 15), (1 << 15) - 1, preset_ok=False),
    _i(G.keynum, "Fixed key", "key", -1, -1, 127, preset_ok=False),
    _i(G.velocity, "Fixed velocity", "vel", -1, -1, 127, preset_ok=False),
    _i(G.initialAttenuation, "Attenuation", "cB", 0, 0, 1440),
    _i(G.endloopAddrsCoarseOffset, "Loop end offset (x32768)", "smpl", 0, -(1 << 15), (1 << 15) - 1, preset_ok=False),
    _i(G.coarseTune, "Tuning (semitones)", "semi", 0, -120, 120),
    _i(G.fineTune, "Tuning (cents)", "cent", 0, -99, 99),
    _i(G.sampleID, "Sample", "idx", 0, 0, 65535, preset_ok=False, additive=False),
    _i(G.sampleModes, "Loop mode", "flags", 0, 0, 3, preset_ok=False),
    _i(G.scaleTuning, "Scale tuning", "cent", 100, 0, 1200),
    _i(G.exclusiveClass, "Exclusive class", "int", 0, 0, 127, preset_ok=False),
    _i(G.overridingRootKey, "Root key", "key", -1, -1, 127, preset_ok=False),
]}

# Generators shown in the zone editors, in the order Polyphone shows them.
EDITABLE_GENS: list[G] = [
    G.keyRange, G.velRange, G.initialAttenuation, G.pan, G.sampleModes, G.overridingRootKey,
    G.coarseTune, G.fineTune, G.scaleTuning, G.initialFilterFc, G.initialFilterQ,
    G.delayVolEnv, G.attackVolEnv, G.holdVolEnv, G.decayVolEnv, G.sustainVolEnv, G.releaseVolEnv,
    G.keynumToVolEnvHold, G.keynumToVolEnvDecay,
    G.delayModEnv, G.attackModEnv, G.holdModEnv, G.decayModEnv, G.sustainModEnv, G.releaseModEnv,
    G.modEnvToPitch, G.modEnvToFilterFc, G.keynumToModEnvHold, G.keynumToModEnvDecay,
    G.delayModLFO, G.freqModLFO, G.modLfoToPitch, G.modLfoToFilterFc, G.modLfoToVolume,
    G.delayVibLFO, G.freqVibLFO, G.vibLfoToPitch,
    G.exclusiveClass, G.chorusEffectsSend, G.reverbEffectsSend, G.keynum, G.velocity,
    G.startAddrsOffset, G.startAddrsCoarseOffset, G.endAddrsOffset, G.endAddrsCoarseOffset,
    G.startloopAddrsOffset, G.startloopAddrsCoarseOffset, G.endloopAddrsOffset, G.endloopAddrsCoarseOffset,
]

PRESET_GENS: list[G] = [g for g in EDITABLE_GENS if GEN_INFO[g].preset_ok]

RANGE_GENS = (G.keyRange, G.velRange)
FULL_RANGE = (0, 127)


def default(g: G) -> int:
    info = GEN_INFO.get(g)
    return info.default if info else 0


def clamp(g: G, value: int) -> int:
    info = GEN_INFO.get(g)
    if info is None or info.unit in ("range", "idx", "smpl"):
        return value
    return max(info.lo, min(info.hi, value))


def range_pack(lo: int, hi: int) -> int:
    return (hi & 0xFF) << 8 | (lo & 0xFF)


def range_unpack(v: int) -> tuple[int, int]:
    return v & 0xFF, (v >> 8) & 0xFF


class SampleType(IntEnum):
    MONO = 1
    RIGHT = 2
    LEFT = 4
    LINKED = 8
    OGG = 0x10  # SF3 compressed flag
    ROM = 0x8000
