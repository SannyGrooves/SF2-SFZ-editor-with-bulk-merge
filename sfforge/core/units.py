"""Unit conversions between SF2 integer generator units and human / SFZ units.

Conventions follow Polyphone and FluidSynth:
* SF2 attenuation is in centibels, scaled by the EMU 0.4 factor (``ATTEN_FACTOR``),
  so 1 dB of SFZ ``volume`` equals 25 SF2 centibels.
* Time is in timecents: seconds = 2 ** (tc / 1200).
* Frequencies are absolute cents relative to 8.176 Hz.
"""
from __future__ import annotations

import math
import re

from .generators import G, GEN_INFO, range_unpack

ATTEN_FACTOR = 0.4
ABS_CENT_REF_HZ = 8.176


def tc_to_seconds(tc: int) -> float:
    if tc <= -12000:
        return 0.0
    return 2.0 ** (tc / 1200.0)


def seconds_to_tc(sec: float) -> int:
    if sec <= 0.001:
        return -12000 if sec <= 0 else int(round(1200 * math.log2(sec)))
    return int(round(1200 * math.log2(sec)))


def abscent_to_hz(c: int) -> float:
    return ABS_CENT_REF_HZ * 2.0 ** (c / 1200.0)


def hz_to_abscent(hz: float) -> int:
    if hz <= 0:
        return -16000
    return int(round(1200 * math.log2(hz / ABS_CENT_REF_HZ)))


def atten_cb_to_db(cb: int) -> float:
    """SF2 attenuation (cB) -> real dB of gain reduction."""
    return cb / 10.0 * ATTEN_FACTOR


def db_to_atten_cb(db: float) -> int:
    return int(round(db / ATTEN_FACTOR * 10.0))


def sustain_cb_to_percent(cb: int) -> float:
    if cb >= 1440:
        return 0.0
    return 100.0 * 10.0 ** (-cb / 200.0)


def percent_to_sustain_cb(pct: float) -> int:
    if pct < 0.1:
        return 1440
    return max(0, min(1440, int(round(-200.0 * math.log10(min(pct, 100.0) / 100.0)))))


NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
_NOTE_OFFSETS = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}
_NOTE_RE = re.compile(r"^([a-gA-G])([#b]?)(-?\d+)$")


def key_name(key: int) -> str:
    """60 -> 'C4' (C4 = middle C, the SFZ / Polyphone convention)."""
    if key < 0 or key > 127:
        return str(key)
    return f"{NOTE_NAMES[key % 12]}{key // 12 - 1}"


def parse_key(text: str) -> int | None:
    """Parse '60', 'c4', 'C#4', 'db3', 'c-1'. Returns None if not a key."""
    t = text.strip()
    if not t:
        return None
    try:
        return int(float(t))
    except ValueError:
        pass
    m = _NOTE_RE.match(t)
    if not m:
        return None
    base = _NOTE_OFFSETS[m.group(1).lower()]
    acc = m.group(2)
    if acc == "#":
        base += 1
    elif acc == "b":
        base -= 1
    return (int(m.group(3)) + 1) * 12 + base


def format_gen(g: G, v: int) -> str:
    """Human readable value of a generator for the editor tables."""
    info = GEN_INFO.get(g)
    if info is None:
        return str(v)
    u = info.unit
    if u == "range":
        lo, hi = range_unpack(v)
        if g == G.keyRange:
            return f"{key_name(lo)}-{key_name(hi)}"
        return f"{lo}-{hi}"
    if u == "tc":
        s = tc_to_seconds(v)
        return f"{s:.3f} s"
    if u == "abscent":
        return f"{abscent_to_hz(v):.1f} Hz"
    if g == G.initialAttenuation:
        return f"{atten_cb_to_db(v):.1f} dB"
    if g in (G.initialFilterQ, G.modLfoToVolume, G.sustainVolEnv):
        return f"{v / 10:.1f} dB"
    if g == G.sustainModEnv:
        return f"{100 - v / 10:.1f} %"
    if u == "0.1%":
        return f"{v / 10:.1f} %"
    if u == "key":
        return "-" if v < 0 else f"{key_name(v)} ({v})"
    if u == "vel":
        return "-" if v < 0 else str(v)
    if g == G.sampleModes:
        return {0: "no loop", 1: "loop", 2: "no loop", 3: "loop + release"}.get(v, str(v))
    return str(v)


def parse_gen(g: G, text: str) -> int:
    """Inverse of format_gen; accepts either the display form or a raw integer."""
    info = GEN_INFO[g]
    t = text.strip()
    u = info.unit
    if u == "range":
        parts = re.split(r"\s*[-\u2013:]\s*(?=[A-Ga-g0-9])", t, maxsplit=1)
        if len(parts) == 1:
            parts = [parts[0], parts[0]]
        if g == G.keyRange:
            lo, hi = parse_key(parts[0]), parse_key(parts[1])
        else:
            lo, hi = int(float(parts[0])), int(float(parts[1]))
        if lo is None or hi is None:
            raise ValueError(f"bad range: {text}")
        lo, hi = sorted((max(0, min(127, lo)), max(0, min(127, hi))))
        return (hi << 8) | lo
    num_m = re.match(r"^\s*(-?[\d.]+)", t)
    if u == "key":
        if t in ("-", ""):
            return -1
        k = parse_key(t.split("(")[0].strip())
        if k is None:
            raise ValueError(f"bad key: {text}")
        return k
    if g == G.sampleModes:
        tl = t.lower()
        if "release" in tl:
            return 3
        if tl.startswith("loop"):
            return 1
        if tl.startswith("no"):
            return 0
    if not num_m:
        raise ValueError(f"bad value: {text}")
    x = float(num_m.group(1))
    has_unit = bool(re.search(r"[a-zA-Z%]", t))
    if not has_unit:
        return int(round(x))
    if u == "tc":
        return seconds_to_tc(x)
    if u == "abscent":
        return hz_to_abscent(x)
    if g == G.initialAttenuation:
        return db_to_atten_cb(x)
    if g in (G.initialFilterQ, G.modLfoToVolume):
        return int(round(x * 10))
    if g == G.sustainVolEnv:
        return int(round(abs(x) * 10))
    if g == G.sustainModEnv:
        return max(0, min(1000, int(round(1000 - x * 10))))
    if u == "0.1%":
        return int(round(x * 10))
    return int(round(x))
