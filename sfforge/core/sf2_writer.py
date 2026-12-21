"""SF2 writer.

Writes a ``Bank`` as a SoundFont 2.01 file (2.04 with an sm24 chunk when 24-bit samples
are kept). Sample data is streamed sample by sample, so very large merged banks can be
written without holding all PCM in memory. The file is written to a temporary name
and moved into place at the end, so a failed export never destroys an existing file.
"""
from __future__ import annotations

import gc
import os
import struct
from dataclasses import dataclass

import numpy as np

from .generators import G, GEN_INFO, SampleType
from .model import ArraySampleData, Bank, Preset, Sf2SampleData, Zone, ProgressFn, no_progress

PAD_FRAMES = 46          # zero frames required after every sample
WORD_MAX = 0xFFFF
RIFF_MAX = 0xFFFFFFFF


class Sf2WriteError(Exception):
    pass


@dataclass
class Sf2Limits:
    samples: int
    instruments: int
    presets: int
    ibag: int
    igen: int
    imod: int
    pbag: int
    pgen: int
    pmod: int
    frames: int
    file_bytes: int

    def problems(self) -> list[str]:
        out = []
        for name, v in (("samples", self.samples), ("instruments", self.instruments),
                        ("presets", self.presets), ("instrument zones", self.ibag),
                        ("instrument generators", self.igen), ("instrument modulators", self.imod),
                        ("preset zones", self.pbag), ("preset generators", self.pgen),
                        ("preset modulators", self.pmod)):
            if v > WORD_MAX:
                out.append(f"too many {name}: {v} (SF2 limit {WORD_MAX})")
        if self.file_bytes > RIFF_MAX:
            out.append(f"file too large: {self.file_bytes / 2**30:.2f} GiB (SF2 limit 4 GiB)")
        return out


def _name20(s: str) -> bytes:
    b = s.encode("latin-1", errors="replace")[:20]
    return b + b"\x00" * (20 - len(b))


def _zone_gens(z: Zone, terminal: tuple[int, int] | None, preset_level: bool) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    if G.keyRange in z.gens:
        out.append((G.keyRange, z.gens[G.keyRange] & 0xFFFF))
    if G.velRange in z.gens:
        out.append((G.velRange, z.gens[G.velRange] & 0xFFFF))
    for g in sorted(z.gens):
        if g in (G.keyRange, G.velRange, G.instrument, G.sampleID):
            continue
        info = GEN_INFO.get(G(g)) if g < G.endOper else None
        if info is None:
            continue
        if preset_level and not info.preset_ok:
            continue
        out.append((g, int(z.gens[g])))
    if terminal is not None:
        out.append(terminal)
    return out


def _zone_list(owner_global: Zone, zones: list[Zone], term_gen: G, index_of) -> list[tuple[list, list]]:
    """[(gens, mods)] for the global zone (if any) followed by each zone."""
    res = []
    preset_level = term_gen == G.instrument
    if owner_global.gens or owner_global.mods:
        res.append((_zone_gens(owner_global, None, preset_level), owner_global.mods))
    for z in zones:
        target = z.instrument if preset_level else z.sample
        idx = index_of(target)
        if idx is None:
            continue
        res.append((_zone_gens(z, (term_gen, idx), preset_level), z.mods))
    return res


def plan_sf2(bank: Bank, presets: list[Preset] | None = None, bits: int = 16):
    """Compute what would be written: lists of samples/instruments/presets + limit counts."""
    presets = bank.presets if presets is None else presets
    instruments = bank.used_instruments(presets) if presets is not bank.presets else list(bank.instruments)
    for inst in bank.used_instruments(presets):
        if inst not in instruments:
            instruments.append(inst)
    if presets is bank.presets:
        samples = list(bank.samples)
    else:
        samples = []
    seen = {id(s) for s in samples}
    for inst in instruments:
        for z in inst.zones:
            for s in (z.sample, z.sample.link if z.sample is not None else None):
                if s is not None and id(s) not in seen:
                    seen.add(id(s))
                    samples.append(s)
    s_idx = {id(s): i for i, s in enumerate(samples)}
    i_idx = {id(x): i for i, x in enumerate(instruments)}
    inst_zones = [_zone_list(i.global_zone, i.zones, G.sampleID, lambda s: s_idx.get(id(s)))
                  for i in instruments]
    pre_zones = [_zone_list(p.global_zone, p.zones, G.instrument, lambda i: i_idx.get(id(i)))
                 for p in presets]
    frames = sum(s.frames + PAD_FRAMES for s in samples)
    ibag = sum(len(z) for z in inst_zones)
    igen = sum(len(g) for zl in inst_zones for g, _ in zl)
    imod = sum(len(m) for zl in inst_zones for _, m in zl)
    pbag = sum(len(z) for z in pre_zones)
    pgen = sum(len(g) for zl in pre_zones for g, _ in zl)
    pmod = sum(len(m) for zl in pre_zones for _, m in zl)
    sdta = 2 * frames + ((frames + (frames & 1)) if bits == 24 else 0)
    pdta = 38 * (len(presets) + 1) + 4 * (pbag + 1) + 10 * (pmod + 1) + 4 * (pgen + 1) + \
        22 * (len(instruments) + 1) + 4 * (ibag + 1) + 10 * (imod + 1) + 4 * (igen + 1) + 46 * (len(samples) + 1)
    total = 12 + 1024 + 12 + 16 + sdta + 12 + 72 + pdta
    limits = Sf2Limits(len(samples), len(instruments), len(presets), ibag, igen, imod, pbag, pgen, pmod,
                       frames, total)
    return samples, instruments, presets, inst_zones, pre_zones, limits


def _info_chunk(bank: Bank, version: tuple[int, int]) -> bytes:
    def sub(cid: str, text: str, limit: int = 256) -> bytes:
        b = text.encode("latin-1", errors="replace")[: limit - 1] + b"\x00"
        if len(b) & 1:
            b += b"\x00"
        return cid.encode("latin-1") + struct.pack("<I", len(b)) + b

    out = b"ifil" + struct.pack("<IHH", 4, *version)
    info = dict(bank.info)
    out += sub("isng", info.pop("isng", "") or "EMU8000")
    out += sub("INAM", info.pop("INAM", "") or bank.name or "Untitled")
    rom = info.pop("irom", "")
    if rom:
        out += sub("irom", rom)
    info.setdefault("ISFT", "SF Forge")
    for key in ("ICRD", "IENG", "IPRD", "ICOP", "ICMT", "ISFT"):
        v = info.pop(key, "")
        if v:
            out += sub(key, v, 65536 if key == "ICMT" else 256)
    return b"LIST" + struct.pack("<I", 4 + len(out)) + b"INFO" + out


def write_sf2(bank: Bank, path: str, presets: list[Preset] | None = None, bits: int | None = None,
              progress: ProgressFn = no_progress, retarget: bool | None = None) -> Sf2Limits:
    """Write ``bank`` (or only ``presets`` of it and what they use) to ``path``.

    bits: 16, 24 or None (24 if any sample carries 24-bit data, else 16).
    """
    if presets is None:
        all_samples = bank.samples
    else:
        all_samples = bank.used_samples(presets)
    if bits is None:
        bits = 24 if any(s.data.bits == 24 for s in all_samples) else 16
    samples, instruments, presets, inst_zones, pre_zones, limits = plan_sf2(bank, presets, bits)
    probs = limits.problems()
    if probs:
        raise Sf2WriteError("; ".join(probs))
    version = (2, 4) if bits == 24 else (2, 1)

    s_idx = {id(s): i for i, s in enumerate(samples)}
    # ---- sample headers / positions
    shdr = bytearray()
    positions = []
    pos = 0
    for s in samples:
        n = s.frames
        start, end = pos, pos + n
        ls = start + max(0, min(s.loop_start, n))
        le = start + max(0, min(s.loop_end, n))
        if le < ls:
            le = ls
        stype = s.stype & 0x0F
        link = 0
        if stype in (SampleType.LEFT, SampleType.RIGHT) and s.link is not None and id(s.link) in s_idx:
            link = s_idx[id(s.link)]
        else:
            stype = SampleType.MONO
        shdr += struct.pack("<20sIIIIIBbHH", _name20(s.name), start, end, ls, le, int(s.rate),
                            max(0, min(127, int(s.root_key))) if 0 <= s.root_key <= 127 else 60,
                            max(-128, min(127, int(s.correction))), link, stype)
        positions.append(start)
        pos = end + PAD_FRAMES
    shdr += struct.pack("<20sIIIIIBbHH", _name20("EOS"), 0, 0, 0, 0, 0, 0, 0, 0, 0)
    total_frames = pos

    # ---- hydra
    def hydra(owners, zone_lists, is_preset):
        hdr = bytearray()
        bag = bytearray()
        gen = bytearray()
        mod = bytearray()
        nb = ng = nm = 0
        for owner, zl in zip(owners, zone_lists):
            if is_preset:
                hdr += struct.pack("<20sHHHIII", _name20(owner.name), owner.program & 0xFFFF,
                                   owner.bank & 0xFFFF, nb, owner.library, owner.genre, owner.morphology)
            else:
                hdr += struct.pack("<20sH", _name20(owner.name), nb)
            for gens, mods in zl:
                bag += struct.pack("<HH", ng, nm)
                nb += 1
                for oper, amount in gens:
                    if oper in (G.keyRange, G.velRange, G.instrument, G.sampleID):
                        gen += struct.pack("<HH", oper, amount & 0xFFFF)
                    else:
                        gen += struct.pack("<Hh", oper, max(-32768, min(32767, amount)))
                    ng += 1
                for m in mods:
                    mod += struct.pack("<HHhHH", m.src & 0xFFFF, m.dest & 0xFFFF,
                                       max(-32768, min(32767, m.amount)), m.amt_src & 0xFFFF, m.trans & 0xFFFF)
                    nm += 1
        if is_preset:
            hdr += struct.pack("<20sHHHIII", _name20("EOP"), 0, 0, nb, 0, 0, 0)
        else:
            hdr += struct.pack("<20sH", _name20("EOI"), nb)
        bag += struct.pack("<HH", ng, nm)
        gen += struct.pack("<HH", 0, 0)
        mod += struct.pack("<HHhHH", 0, 0, 0, 0, 0)
        return bytes(hdr), bytes(bag), bytes(mod), bytes(gen)

    phdr, pbag, pmod, pgen = hydra(presets, pre_zones, True)
    ihdr, ibag, imod, igen = hydra(instruments, inst_zones, False)

    def ck(cid: bytes, body: bytes) -> bytes:
        return cid + struct.pack("<I", len(body)) + body + (b"\x00" if len(body) & 1 else b"")

    pdta_body = b"pdta" + ck(b"phdr", phdr) + ck(b"pbag", pbag) + ck(b"pmod", pmod) + ck(b"pgen", pgen) + \
        ck(b"inst", ihdr) + ck(b"ibag", ibag) + ck(b"imod", imod) + ck(b"igen", igen) + ck(b"shdr", bytes(shdr))
    pdta = b"LIST" + struct.pack("<I", len(pdta_body)) + pdta_body
    info = _info_chunk(bank, version)

    smpl_bytes = 2 * total_frames
    sm24_bytes = total_frames if bits == 24 else 0
    sdta_size = 4 + 8 + smpl_bytes + (8 + sm24_bytes + (sm24_bytes & 1) if bits == 24 else 0)
    riff_size = 4 + len(info) + 8 + sdta_size + len(pdta)
    if riff_size + 8 > RIFF_MAX:
        raise Sf2WriteError(f"file too large: {riff_size / 2**30:.2f} GiB (SF2 limit 4 GiB)")

    tmp = path + ".part"
    try:
        with open(tmp, "wb") as f:
            f.write(b"RIFF" + struct.pack("<I", riff_size) + b"sfbk")
            f.write(info)
            f.write(b"LIST" + struct.pack("<I", sdta_size) + b"sdta")
            f.write(b"smpl" + struct.pack("<I", smpl_bytes))
            smpl_base = f.tell()
            sm24_base = smpl_base + smpl_bytes + 8
            if bits == 24:
                f.seek(smpl_base + smpl_bytes)
                f.write(b"sm24" + struct.pack("<I", sm24_bytes))
            zeros16 = np.zeros(PAD_FRAMES, dtype="<i2").tobytes()
            zeros8 = bytes(PAD_FRAMES)
            nsamp = max(1, len(samples))
            for i, (s, start) in enumerate(zip(samples, positions)):
                if i % 16 == 0:
                    progress(i / nsamp, f"Writing sample {i + 1}/{len(samples)}")
                try:
                    if bits == 24:
                        a = s.data.as24()
                    else:
                        a = s.data.as16()
                except Exception as e:  # noqa: BLE001 - report which sample failed
                    raise Sf2WriteError(f"cannot load sample '{s.name}' ({s.origin}): {e}") from e
                if len(a) != s.frames:
                    a = np.resize(a, s.frames) if len(a) else np.zeros(s.frames, a.dtype)
                f.seek(smpl_base + 2 * start)
                if bits == 24:
                    f.write((a >> 8).astype("<i2").tobytes())
                    f.write(zeros16)
                    f.seek(sm24_base + start)
                    f.write((a & 0xFF).astype(np.uint8).tobytes())
                    f.write(zeros8)
                else:
                    f.write(a.astype("<i2").tobytes())
                    f.write(zeros16)
            f.seek(smpl_base + smpl_bytes + ((8 + sm24_bytes) if bits == 24 else 0))
            if bits == 24 and sm24_bytes & 1:
                f.write(b"\x00")
            f.write(pdta)
        progress(1.0, "Finishing")
        target = os.path.abspath(path)
        if target in Sf2SampleData._maps:
            # We're overwriting a file that is memory-mapped as a sample source: samples of
            # this bank that live in it but were not written must be pulled into memory.
            written = {id(s) for s in samples}
            for s in bank.samples:
                d = s.data
                if id(s) not in written and isinstance(d, Sf2SampleData) and os.path.abspath(d.path) == target:
                    s.data = ArraySampleData(d.load())
            del Sf2SampleData._maps[target]
            gc.collect()
            retarget = True if retarget is None else retarget
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    if retarget:
        smpl_total = total_frames
        for s, start in zip(samples, positions):
            s.data = Sf2SampleData(path, smpl_base, smpl_total, start, start + s.frames,
                                   sm24_base if bits == 24 else None)
    return limits
