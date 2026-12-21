"""In-memory soundfont model (Polyphone's sf2 hierarchy).

    Bank
     +- samples      : mono PCM samples (stereo = LEFT + RIGHT linked pair)
     +- instruments  : global zone + zones, each zone points to a Sample
     +- presets      : global zone + zones, each zone points to an Instrument

Zones hold generator values in raw SF2 units (see generators.py). Elements refer to
each other by object, not by index, so banks can be merged and edited freely;
indices are only assigned when a bank is written to disk.

Sample data is lazy: a ``SampleData`` knows how to load its PCM when needed (from a
memory-mapped SF2 file, a WAV/FLAC file, or an array), so bulk imports of large
libraries stay fast and light on memory.
"""
from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field
from typing import Callable, Iterable

import numpy as np

from .generators import G, SampleType, default, range_pack, range_unpack

# ----------------------------------------------------------------------------- sample data


class SampleData:
    """Lazy mono PCM data. ``load()`` returns int16 (16-bit) or int32 (24-bit) frames."""

    bits: int = 16
    frames: int = 0

    def load(self) -> np.ndarray:  # pragma: no cover - interface
        raise NotImplementedError

    _digest: str | None = None

    def digest(self) -> str:
        if self._digest is None:
            a = self.load()
            h = hashlib.blake2b(digest_size=16)
            h.update(str(a.dtype).encode())
            h.update(np.ascontiguousarray(a).tobytes())
            self._digest = h.hexdigest()
        return self._digest

    def as16(self) -> np.ndarray:
        a = self.load()
        if a.dtype == np.int16:
            return a
        return (a >> 8).astype(np.int16)

    def as24(self) -> np.ndarray:
        a = self.load()
        if a.dtype == np.int16:
            return a.astype(np.int32) << 8
        return a.astype(np.int32)

    def as_float(self) -> np.ndarray:
        a = self.load()
        if a.dtype == np.int16:
            return a.astype(np.float32) / 32768.0
        return a.astype(np.float32) / 8388608.0


class ArraySampleData(SampleData):
    def __init__(self, arr: np.ndarray):
        if arr.dtype == np.int16:
            self.bits = 16
        else:
            arr = arr.astype(np.int32)
            self.bits = 24
        self._arr = np.ascontiguousarray(arr)
        self.frames = len(arr)

    def load(self) -> np.ndarray:
        return self._arr


class SliceSampleData(SampleData):
    """A trimmed view of another SampleData (used when SFZ regions use offset/end)."""

    def __init__(self, base: SampleData, start: int, end: int):
        self.base, self.start, self.end = base, max(0, start), max(start, end)
        self.bits = base.bits
        self.frames = self.end - self.start

    def load(self) -> np.ndarray:
        return self.base.load()[self.start:self.end]


class Sf2SampleData(SampleData):
    """PCM stored in an SF2 file's smpl (+ optional sm24) chunk, read through a memmap."""

    _maps: dict[str, np.memmap] = {}

    def __init__(self, path: str, smpl_offset: int, smpl_frames_total: int, start: int, end: int,
                 sm24_offset: int | None = None):
        self.path = path
        self.smpl_offset = smpl_offset
        self.total = smpl_frames_total
        self.start, self.end = start, end
        self.sm24_offset = sm24_offset
        self.frames = max(0, end - start)
        self.bits = 24 if sm24_offset is not None else 16

    def _map(self) -> np.memmap:
        key = os.path.abspath(self.path)
        m = Sf2SampleData._maps.get(key)
        if m is None:
            m = np.memmap(self.path, dtype=np.uint8, mode="r")
            Sf2SampleData._maps[key] = m
        return m

    def load(self) -> np.ndarray:
        m = self._map()
        s = max(0, min(self.start, self.total))
        e = max(s, min(self.end, self.total))
        hi = np.frombuffer(m, dtype="<i2", count=e - s, offset=self.smpl_offset + 2 * s)
        if self.sm24_offset is None:
            return hi.astype(np.int16)
        lo = np.frombuffer(m, dtype=np.uint8, count=e - s, offset=self.sm24_offset + s)
        return (hi.astype(np.int32) << 8) | lo.astype(np.int32)

    @classmethod
    def release_all(cls):
        cls._maps.clear()


class FileSampleData(SampleData):
    """One channel of an audio file (WAV / FLAC / OGG / AIFF), loaded on demand."""

    def __init__(self, path: str, channel: int, frames: int, bits: int):
        self.path, self.channel, self.frames = path, channel, frames
        self.bits = 24 if bits > 16 else 16

    def load(self) -> np.ndarray:
        from .audio import read_audio
        a = read_audio(self.path)
        ch = a.data[:, min(self.channel, a.data.shape[1] - 1)]
        if self.bits == 16:
            return np.clip(np.round(ch * 32768.0), -32768, 32767).astype(np.int16)
        return np.clip(np.round(ch * 8388608.0), -8388608, 8388607).astype(np.int32)


class OggSampleData(SampleData):
    """SF3 compressed sample (Ogg Vorbis), decoded with libsndfile on demand."""

    def __init__(self, blob: bytes, frames_hint: int = 0):
        self.blob = blob
        self.frames = frames_hint
        self.bits = 16
        self._cache: np.ndarray | None = None

    def load(self) -> np.ndarray:
        if self._cache is None:
            import io
            try:
                import soundfile as sf
            except ImportError as e:  # pragma: no cover
                raise RuntimeError("SF3 files need the 'soundfile' package") from e
            data, _ = sf.read(io.BytesIO(self.blob), dtype="int16", always_2d=True)
            self._cache = np.ascontiguousarray(data[:, 0])
            self.frames = len(self._cache)
        return self._cache


# ----------------------------------------------------------------------------- elements


@dataclass
class Modulator:
    src: int
    dest: int
    amount: int
    amt_src: int = 0
    trans: int = 0

    def key(self):
        return (self.src, self.dest, self.amt_src, self.trans)

    def copy(self) -> "Modulator":
        return Modulator(self.src, self.dest, self.amount, self.amt_src, self.trans)


@dataclass(eq=False)
class Sample:
    name: str
    data: SampleData
    rate: int = 44100
    root_key: int = 60
    correction: int = 0          # pitch correction in cents
    loop_start: int = 0          # frames, relative to sample start
    loop_end: int = 0
    stype: int = SampleType.MONO
    link: "Sample | None" = None
    origin: str = ""             # file the sample came from (for reports / naming)

    @property
    def frames(self) -> int:
        return self.data.frames

    @property
    def is_stereo_part(self) -> bool:
        return self.stype & (SampleType.LEFT | SampleType.RIGHT) != 0 and self.link is not None

    def has_loop(self) -> bool:
        return self.loop_end > self.loop_start


@dataclass(eq=False)
class Zone:
    gens: dict[int, int] = field(default_factory=dict)
    mods: list[Modulator] = field(default_factory=list)
    sample: Sample | None = None              # instrument zones
    instrument: "Instrument | None" = None    # preset zones

    def get(self, g: G, fallback: int | None = None) -> int:
        if g in self.gens:
            return self.gens[g]
        return default(g) if fallback is None else fallback

    def set(self, g: G, value: int | None):
        if value is None:
            self.gens.pop(g, None)
        else:
            self.gens[g] = int(value)

    @property
    def key_range(self) -> tuple[int, int]:
        return range_unpack(self.gens.get(G.keyRange, range_pack(0, 127)))

    @key_range.setter
    def key_range(self, r: tuple[int, int]):
        self.gens[G.keyRange] = range_pack(*r)

    @property
    def vel_range(self) -> tuple[int, int]:
        return range_unpack(self.gens.get(G.velRange, range_pack(0, 127)))

    @vel_range.setter
    def vel_range(self, r: tuple[int, int]):
        self.gens[G.velRange] = range_pack(*r)


@dataclass(eq=False)
class Instrument:
    name: str
    global_zone: Zone = field(default_factory=Zone)
    zones: list[Zone] = field(default_factory=list)
    origin: str = ""


@dataclass(eq=False)
class Preset:
    name: str
    bank: int = 0
    program: int = 0
    global_zone: Zone = field(default_factory=Zone)
    zones: list[Zone] = field(default_factory=list)
    library: int = 0
    genre: int = 0
    morphology: int = 0
    origin: str = ""

    @property
    def is_drum(self) -> bool:
        return self.bank == 128


INFO_FIELDS = [
    ("INAM", "Name"), ("IENG", "Author / engineer"), ("ICOP", "Copyright"), ("ICRD", "Creation date"),
    ("IPRD", "Product"), ("ICMT", "Comment"), ("ISFT", "Software"), ("isng", "Sound engine"),
    ("irom", "ROM name"),
]


@dataclass(eq=False)
class Bank:
    info: dict[str, str] = field(default_factory=lambda: {"INAM": "Untitled", "isng": "EMU8000"})
    samples: list[Sample] = field(default_factory=list)
    instruments: list[Instrument] = field(default_factory=list)
    presets: list[Preset] = field(default_factory=list)
    path: str = ""              # file it was loaded from / last saved to
    version: tuple[int, int] = (2, 1)
    warnings: list[str] = field(default_factory=list)

    @property
    def name(self) -> str:
        return self.info.get("INAM") or os.path.splitext(os.path.basename(self.path))[0] or "Untitled"

    @name.setter
    def name(self, v: str):
        self.info["INAM"] = v

    # ---- queries -----------------------------------------------------------------------
    def used_samples(self, presets: Iterable[Preset] | None = None) -> list[Sample]:
        seen: dict[int, Sample] = {}
        for inst in self.used_instruments(presets) if presets is not None else self.instruments:
            for z in inst.zones:
                s = z.sample
                if s is not None:
                    seen[id(s)] = s
                    if s.link is not None:
                        seen[id(s.link)] = s.link
        return [s for s in self.samples if id(s) in seen] + [
            s for s in seen.values() if s not in self.samples]

    def used_instruments(self, presets: Iterable[Preset] | None = None) -> list[Instrument]:
        presets = self.presets if presets is None else list(presets)
        seen: dict[int, Instrument] = {}
        for p in presets:
            for z in p.zones:
                if z.instrument is not None:
                    seen[id(z.instrument)] = z.instrument
        ordered = [i for i in self.instruments if id(i) in seen]
        return ordered + [i for i in seen.values() if i not in ordered]

    def remove_unused(self) -> tuple[int, int]:
        """Drop instruments not used by any preset and samples not used by any instrument."""
        used_i = set(map(id, self.used_instruments()))
        n_i = len(self.instruments)
        self.instruments = [i for i in self.instruments if id(i) in used_i]
        used_s = set()
        for inst in self.instruments:
            for z in inst.zones:
                if z.sample is not None:
                    used_s.add(id(z.sample))
                    if z.sample.link is not None:
                        used_s.add(id(z.sample.link))
        n_s = len(self.samples)
        self.samples = [s for s in self.samples if id(s) in used_s]
        return n_i - len(self.instruments), n_s - len(self.samples)

    def delete_sample(self, s: Sample):
        for inst in self.instruments:
            inst.zones = [z for z in inst.zones if z.sample is not s]
        for o in self.samples:
            if o.link is s:
                o.link = None
                o.stype = SampleType.MONO
        if s in self.samples:
            self.samples.remove(s)

    def delete_instrument(self, inst: Instrument):
        for p in self.presets:
            p.zones = [z for z in p.zones if z.instrument is not inst]
        if inst in self.instruments:
            self.instruments.remove(inst)

    def delete_preset(self, p: Preset):
        if p in self.presets:
            self.presets.remove(p)

    def preset_slots(self) -> set[tuple[int, int]]:
        return {(p.bank, p.program) for p in self.presets}

    def sort_presets(self):
        self.presets.sort(key=lambda p: (p.bank, p.program, p.name.lower()))

    # ---- copying (used by undo snapshots and merges) -----------------------------------
    def clone(self) -> "Bank":
        """Structural deep copy; sample PCM data objects are shared, not copied."""
        smap: dict[int, Sample] = {}
        for s in self.samples:
            smap[id(s)] = Sample(s.name, s.data, s.rate, s.root_key, s.correction, s.loop_start,
                                 s.loop_end, s.stype, None, s.origin)
        for s in self.samples:
            if s.link is not None and id(s.link) in smap:
                smap[id(s)].link = smap[id(s.link)]
        imap: dict[int, Instrument] = {}
        for inst in self.instruments:
            imap[id(inst)] = Instrument(inst.name, _clone_zone(inst.global_zone),
                                        [_clone_zone(z, smap=smap) for z in inst.zones], inst.origin)
        presets = [Preset(p.name, p.bank, p.program, _clone_zone(p.global_zone),
                          [_clone_zone(z, imap=imap) for z in p.zones], p.library, p.genre,
                          p.morphology, p.origin) for p in self.presets]
        return Bank(dict(self.info), [smap[id(s)] for s in self.samples],
                    [imap[id(i)] for i in self.instruments], presets, self.path, self.version,
                    list(self.warnings))

    def stats(self) -> dict[str, int]:
        return {
            "presets": len(self.presets),
            "instruments": len(self.instruments),
            "samples": len(self.samples),
            "sample_frames": sum(s.frames for s in self.samples),
        }


def _clone_zone(z: Zone, smap: dict | None = None, imap: dict | None = None) -> Zone:
    nz = Zone(dict(z.gens), [m.copy() for m in z.mods])
    if z.sample is not None:
        nz.sample = smap.get(id(z.sample), z.sample) if smap else z.sample
    if z.instrument is not None:
        nz.instrument = imap.get(id(z.instrument), z.instrument) if imap else z.instrument
    return nz


ProgressFn = Callable[[float, str], None]


def no_progress(_f: float, _msg: str) -> None:
    return None
