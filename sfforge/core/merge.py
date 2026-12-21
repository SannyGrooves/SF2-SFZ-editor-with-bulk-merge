"""Combine many banks (SF2 and SFZ imports) into one big bank.

Each source contributes the presets selected in it, with only the instruments and
samples those presets use. Identical samples and instruments are stored once
(content hashing), and preset numbers are reassigned so no two presets share the same
bank/program slot.

Numbering strategies
--------------------
``keep``           keep each preset's bank/program; collisions move to the next free slot
``per-file-bank``  every source file (each of its banks) gets its own bank number
``sequential``     all melodic presets numbered 0..127, then the next bank, and so on
Drum kits (bank 128) stay in bank 128 when ``keep_drums`` is on.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

from .generators import G, SampleType
from .model import Bank, Instrument, Preset, Sample, Zone, ProgressFn, no_progress
from .sf2_writer import PAD_FRAMES, RIFF_MAX, WORD_MAX

NUMBERING = ("keep", "per-file-bank", "sequential")
DRUM_BANK = 128


@dataclass
class MergeSource:
    bank: Bank
    presets: list[Preset] | None = None     # None = all presets of the bank
    label: str = ""

    def chosen(self) -> list[Preset]:
        return list(self.bank.presets if self.presets is None else self.presets)


@dataclass
class MergeOptions:
    numbering: str = "per-file-bank"
    start_bank: int = 0
    keep_drums: bool = True
    dedupe_samples: bool = True
    dedupe_instruments: bool = True
    prefix_names: bool = False
    bank_name: str = "Merged bank"
    optimize: bool = True          # lossless generator clean-up (fewer SF2 parts)


@dataclass
class MergeResult:
    bank: Bank
    moves: list[tuple[str, str, tuple[int, int], tuple[int, int]]] = field(default_factory=list)
    report: list[str] = field(default_factory=list)


def _sample_prekey(s: Sample):
    return (s.frames, s.rate, s.root_key, s.correction, s.loop_start, s.loop_end)


class _Pool:
    """Deduplicating store of samples and instruments for the merged bank."""

    def __init__(self, out: Bank, opts: MergeOptions):
        self.out = out
        self.opts = opts
        self.by_prekey: dict[tuple, list[Sample]] = {}
        self.inst_keys: dict[tuple, Instrument] = {}
        self.saved_samples = 0
        self.saved_insts = 0

    def _find_same(self, s: Sample) -> Sample | None:
        for cand in self.by_prekey.get(_sample_prekey(s), []):
            if cand.data is s.data or cand.data.digest() == s.data.digest():
                return cand
        return None

    def _new(self, s: Sample) -> Sample:
        n = Sample(s.name, s.data, s.rate, s.root_key, s.correction, s.loop_start, s.loop_end,
                   SampleType.MONO, None, s.origin)
        self.out.samples.append(n)
        self.by_prekey.setdefault(_sample_prekey(n), []).append(n)
        return n

    def add_sample(self, s: Sample, smap: dict[int, Sample]) -> Sample:
        if id(s) in smap:
            return smap[id(s)]
        partner = s.link if s.link is not None and s.stype in (SampleType.LEFT, SampleType.RIGHT) else None
        if partner is None:
            hit = self._find_same(s) if self.opts.dedupe_samples else None
            if hit is not None and hit.link is None:
                self.saved_samples += 1
                smap[id(s)] = hit
                return hit
            n = self._new(s)
            smap[id(s)] = n
            return n
        # stereo pair: deduplicate both channels together, or neither
        if self.opts.dedupe_samples:
            a, b = self._find_same(s), self._find_same(partner)
            if a is not None and b is not None and a.link is b and b.link is a and a.stype == s.stype:
                self.saved_samples += 2
                smap[id(s)], smap[id(partner)] = a, b
                return a
        a, b = self._new(s), self._new(partner)
        a.stype, b.stype = s.stype, partner.stype
        a.link, b.link = b, a
        smap[id(s)], smap[id(partner)] = a, b
        return a

    def add_instrument(self, inst: Instrument, smap: dict[int, Sample], imap: dict[int, Instrument]) -> Instrument:
        if id(inst) in imap:
            return imap[id(inst)]
        zones = []
        for z in inst.zones:
            if z.sample is None:
                continue
            ns = self.add_sample(z.sample, smap)
            zones.append(Zone(dict(z.gens), [m.copy() for m in z.mods], sample=ns))
        glob = Zone(dict(inst.global_zone.gens), [m.copy() for m in inst.global_zone.mods])
        key = None
        if self.opts.dedupe_instruments:
            key = (_zone_key(glob, None),
                   tuple(_zone_key(z, id(z.sample)) for z in zones))
            hit = self.inst_keys.get(key)
            if hit is not None:
                self.saved_insts += 1
                imap[id(inst)] = hit
                return hit
        n = Instrument(inst.name, glob, zones, inst.origin)
        self.out.instruments.append(n)
        if key is not None:
            self.inst_keys[key] = n
        imap[id(inst)] = n
        return n


def _zone_key(z: Zone, ref) -> tuple:
    return (tuple(sorted(z.gens.items())), tuple((m.key(), m.amount) for m in z.mods), ref)


class _Slots:
    def __init__(self):
        self.taken: set[tuple[int, int]] = set()

    def free(self, bank: int, program: int, drum: bool) -> tuple[int, int]:
        b, p = bank, program
        for _ in range(128 * 129):
            if (b, p) not in self.taken and 0 <= p <= 127:
                self.taken.add((b, p))
                return b, p
            p += 1
            if p > 127:
                p = 0
                if drum:
                    # drum kits overflow into bank 127 (XG drum bank), then downwards
                    b = 127 if b == DRUM_BANK else b - 1
                    if b < 0:
                        raise ValueError("no free preset slots left for drum kits")
                else:
                    b += 1
                    if b == DRUM_BANK:
                        b += 1
                    if b > 16383:
                        raise ValueError("no free preset slots left")
        raise ValueError("no free preset slots left")


def merge_banks(sources: list[MergeSource], options: MergeOptions | None = None,
                progress: ProgressFn = no_progress) -> MergeResult:
    opts = options or MergeOptions()
    if opts.numbering not in NUMBERING:
        raise ValueError(f"unknown numbering {opts.numbering!r}; choose one of {', '.join(NUMBERING)}")
    out = Bank(info={"INAM": opts.bank_name or "Merged bank", "isng": "EMU8000"})
    res = MergeResult(out)
    pool = _Pool(out, opts)
    slots = _Slots()
    n_total = max(1, sum(len(s.chosen()) for s in sources))
    done = 0
    next_bank = opts.start_bank
    seq_melodic = [opts.start_bank, 0]   # bank, program
    seq_drum = 0
    used_names: list[str] = []

    for src in sources:
        label = src.label or src.bank.name
        chosen = sorted(src.chosen(), key=lambda p: (p.bank, p.program))
        smap: dict[int, Sample] = {}
        imap: dict[int, Instrument] = {}
        # per-file-bank: map each original melodic bank of this file to a new bank number
        bank_map: dict[int, int] = {}
        if opts.numbering == "per-file-bank":
            for ob in sorted({p.bank for p in chosen if not (opts.keep_drums and p.bank == DRUM_BANK)}):
                if next_bank == DRUM_BANK:
                    next_bank += 1
                bank_map[ob] = next_bank
                next_bank += 1
        for p in chosen:
            done += 1
            if done % 8 == 0:
                progress(done / n_total, f"Merging {label}: {p.name}")
            drum = opts.keep_drums and p.bank == DRUM_BANK
            pzones = []
            for z in p.zones:
                if z.instrument is None:
                    continue
                ni = pool.add_instrument(z.instrument, smap, imap)
                pzones.append(Zone(dict(z.gens), [m.copy() for m in z.mods], instrument=ni))
            if not pzones:
                res.report.append(f"{label}: preset '{p.name}' has no instruments, skipped")
                continue
            if opts.numbering == "keep":
                want = (p.bank, p.program)
            elif opts.numbering == "per-file-bank":
                want = (DRUM_BANK, p.program) if drum else (bank_map[p.bank], p.program)
            else:  # sequential
                if drum:
                    want = (DRUM_BANK, seq_drum)
                    seq_drum += 1
                else:
                    want = (seq_melodic[0], seq_melodic[1])
            nb, np_ = slots.free(want[0], want[1], drum)
            if opts.numbering == "sequential" and not drum:
                seq_melodic = [nb, np_ + 1] if np_ < 127 else [nb + 1 + (nb + 1 == DRUM_BANK), 0]
            name = p.name
            if opts.prefix_names:
                tag = os.path.splitext(label)[0][:6].strip()
                name = f"{tag} {name}"
            np_obj = Preset(name, nb, np_, Zone(dict(p.global_zone.gens),
                                                [m.copy() for m in p.global_zone.mods]),
                            pzones, p.library, p.genre, p.morphology, label)
            out.presets.append(np_obj)
            used_names.append(name)
            if (nb, np_) != (p.bank, p.program):
                res.moves.append((label, p.name, (p.bank, p.program), (nb, np_)))
    out.sort_presets()
    saved_gens = 0
    if opts.optimize:
        progress(0.99, "Optimizing generators")
        from .optimize import optimize_bank
        saved_gens = optimize_bank(out)
    labels = [s.label or s.bank.name for s in sources]
    out.info["ICMT"] = ("Merged with SF Forge from:\n" + "\n".join(f"- {x}" for x in labels))[:65000]
    authors = sorted({s.bank.info.get("IENG", "") for s in sources} - {""})
    if authors:
        out.info["IENG"] = "; ".join(authors)[:255]
    cps = sorted({s.bank.info.get("ICOP", "") for s in sources} - {""})
    if cps:
        out.info["ICOP"] = "; ".join(cps)[:255]
    res.report.insert(0, f"{len(out.presets)} presets, {len(out.instruments)} instruments, "
                         f"{len(out.samples)} samples from {len(sources)} source(s)")
    if pool.saved_samples or pool.saved_insts:
        res.report.append(f"deduplicated {pool.saved_samples} sample(s) and {pool.saved_insts} instrument(s)")
    if saved_gens:
        res.report.append(f"optimized away {saved_gens} redundant generator record(s) (lossless)")
    if res.moves:
        res.report.append(f"{len(res.moves)} preset(s) renumbered to avoid bank/program collisions")
    progress(1.0, "Merged")
    return res


# ----------------------------------------------------------------------------- SF2 limits


@dataclass
class _Cost:
    insts: int = 0
    ibag: int = 0
    igen: int = 0
    imod: int = 0
    samples: int = 0
    frames: int = 0


def _gen_count(z: Zone, terminal: bool, preset: bool) -> int:
    n = sum(1 for g in z.gens if g not in (G.instrument, G.sampleID))
    return n + (1 if terminal else 0)


def split_for_sf2(bank: Bank, presets: list[Preset] | None = None, safety: float = 0.98) -> list[list[Preset]]:
    """Group presets into parts that each fit the SF2 format limits (65535 records, 4 GiB)."""
    presets = list(bank.presets if presets is None else presets)
    parts: list[list[Preset]] = []
    cur: list[Preset] = []
    seen_i: set[int] = set()
    seen_s: set[int] = set()
    tot = dict(pbag=0, pgen=0, pmod=0, ibag=0, igen=0, imod=0, insts=0, samples=0, bytes=0)
    word = int(WORD_MAX * safety)
    max_bytes = int(RIFF_MAX * safety) - 1024 * 1024

    def preset_cost(p: Preset):
        c = dict(pbag=0, pgen=0, pmod=0, ibag=0, igen=0, imod=0, insts=0, samples=0, bytes=38)
        zones = ([p.global_zone] if p.global_zone.gens or p.global_zone.mods else []) + p.zones
        c["pbag"] += len(zones)
        c["pgen"] += sum(_gen_count(z, z.instrument is not None, True) for z in zones)
        c["pmod"] += sum(len(z.mods) for z in zones)
        new_i, new_s = [], []
        for z in p.zones:
            inst = z.instrument
            if inst is None or id(inst) in seen_i or inst in new_i:
                continue
            new_i.append(inst)
            iz = ([inst.global_zone] if inst.global_zone.gens or inst.global_zone.mods else []) + inst.zones
            c["insts"] += 1
            c["ibag"] += len(iz)
            c["igen"] += sum(_gen_count(z2, z2.sample is not None, False) for z2 in iz)
            c["imod"] += sum(len(z2.mods) for z2 in iz)
            for z2 in inst.zones:
                for s in (z2.sample, z2.sample.link if z2.sample is not None else None):
                    if s is not None and id(s) not in seen_s and s not in new_s:
                        new_s.append(s)
                        c["samples"] += 1
                        c["bytes"] += 3 * (s.frames + PAD_FRAMES) + 46
        c["bytes"] += 4 * (c["pbag"] + c["pgen"] + c["ibag"] + c["igen"]) + 10 * (c["pmod"] + c["imod"]) + 22 * c["insts"]
        return c, new_i, new_s

    for p in presets:
        c, ni, ns = preset_cost(p)
        over = any(tot[k] + c[k] > word for k in ("pbag", "pgen", "pmod", "ibag", "igen", "imod", "insts", "samples")) \
            or tot["bytes"] + c["bytes"] > max_bytes
        if over and cur:
            parts.append(cur)
            cur = []
            seen_i.clear()
            seen_s.clear()
            tot = dict.fromkeys(tot, 0)
            c, ni, ns = preset_cost(p)
        cur.append(p)
        for k in tot:
            tot[k] += c[k]
        seen_i.update(id(i) for i in ni)
        seen_s.update(id(s) for s in ns)
    if cur:
        parts.append(cur)
    return parts
