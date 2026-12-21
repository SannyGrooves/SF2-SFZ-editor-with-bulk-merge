"""SF2 / SF3 reader.

Parses the RIFF 'sfbk' structure (INFO, sdta with smpl/sm24, pdta hydra) into the
``Bank`` model. Sample PCM stays on disk and is memory-mapped on demand. SF3 banks
(Ogg Vorbis compressed samples) are decoded through ``soundfile`` when installed.
The reader is lenient with the small mistakes found in real-world banks (missing
terminal records, odd chunk sizes, out-of-range sample pointers).
"""
from __future__ import annotations

import os
import struct

from .generators import G, SampleType
from .model import (Bank, Instrument, Modulator, OggSampleData, Preset, Sample, Sf2SampleData,
                    Zone, ProgressFn, no_progress)


class Sf2Error(Exception):
    pass


def _cstr(b: bytes) -> str:
    b = b.split(b"\x00", 1)[0]
    try:
        return b.decode("utf-8").strip()
    except UnicodeDecodeError:
        return b.decode("latin-1").strip()


def _chunks(buf: memoryview, start: int, end: int):
    pos = start
    while pos + 8 <= end:
        cid = bytes(buf[pos:pos + 4])
        size = struct.unpack_from("<I", buf, pos + 4)[0]
        body = pos + 8
        size = min(size, end - body)
        yield cid, body, size
        pos = body + size + (size & 1)


def read_sf2(path: str, progress: ProgressFn = no_progress) -> Bank:
    progress(0.0, f"Reading {os.path.basename(path)}")
    with open(path, "rb") as f:
        head = f.read(12)
        if len(head) < 12 or head[:4] != b"RIFF" or head[8:12] != b"sfbk":
            raise Sf2Error(f"not a SoundFont 2 file: {path}")
        f.seek(0, os.SEEK_END)
        file_size = f.tell()
        # Read everything except the sample data into memory: walk the top-level lists.
        f.seek(12)
        lists: dict[bytes, tuple[int, int]] = {}
        pos = 12
        while pos + 12 <= file_size:
            f.seek(pos)
            hdr = f.read(12)
            cid, size = hdr[:4], struct.unpack("<I", hdr[4:8])[0]
            if cid == b"LIST":
                lists[hdr[8:12]] = (pos + 12, min(pos + 8 + size, file_size))
            pos += 8 + size + (size & 1)
        if b"pdta" not in lists:
            raise Sf2Error("missing pdta list (preset data)")
        f.seek(lists[b"pdta"][0])
        pdta = f.read(lists[b"pdta"][1] - lists[b"pdta"][0])
        info_raw = b""
        if b"INFO" in lists:
            f.seek(lists[b"INFO"][0])
            info_raw = f.read(lists[b"INFO"][1] - lists[b"INFO"][0])
        smpl_off = smpl_size = sm24_off = None
        sm24_size = 0
        if b"sdta" in lists:
            s0, s1 = lists[b"sdta"]
            p = s0
            while p + 8 <= s1:
                f.seek(p)
                h = f.read(8)
                cid, size = h[:4], struct.unpack("<I", h[4:])[0]
                size = min(size, s1 - p - 8)
                if cid == b"smpl":
                    smpl_off, smpl_size = p + 8, size
                elif cid == b"sm24":
                    sm24_off, sm24_size = p + 8, size
                p += 8 + size + (size & 1)

    bank = Bank(info={}, path=path)
    mv = memoryview(info_raw)
    for cid, body, size in _chunks(mv, 0, len(info_raw)):
        if cid == b"ifil" and size >= 4:
            bank.version = struct.unpack_from("<HH", mv, body)
        elif cid == b"iver":
            continue
        else:
            bank.info[cid.decode("latin-1")] = _cstr(bytes(mv[body:body + size]))
    if not bank.info.get("INAM"):
        bank.info["INAM"] = os.path.splitext(os.path.basename(path))[0]

    # ---- hydra -----------------------------------------------------------------------
    pv = memoryview(pdta)
    sub: dict[bytes, bytes] = {}
    for cid, body, size in _chunks(pv, 0, len(pdta)):
        sub[cid] = bytes(pv[body:body + size])
    for need in (b"phdr", b"pbag", b"pgen", b"inst", b"ibag", b"igen", b"shdr"):
        if need not in sub:
            raise Sf2Error(f"missing {need.decode()} chunk")

    def records(cid: bytes, size: int, fmt: str):
        data = sub.get(cid, b"")
        n = len(data) // size
        return [struct.unpack_from(fmt, data, i * size) for i in range(n)]

    phdr = records(b"phdr", 38, "<20sHHHIII")
    pbag = records(b"pbag", 4, "<HH")
    pmod = records(b"pmod", 10, "<HHhHH")
    pgen = records(b"pgen", 4, "<Hh")
    inst = records(b"inst", 22, "<20sH")
    ibag = records(b"ibag", 4, "<HH")
    imod = records(b"imod", 10, "<HHhHH")
    igen = records(b"igen", 4, "<Hh")
    shdr = records(b"shdr", 46, "<20sIIIIIBbHH")
    progress(0.2, "Reading samples")

    # ---- samples ---------------------------------------------------------------------
    is_sf3 = bank.version[0] >= 3
    smpl_frames = (smpl_size or 0) // 2
    use24 = sm24_off is not None and bank.version >= (2, 4) and sm24_size >= smpl_frames // 2
    samples: list[Sample] = []
    links: list[int] = []
    sample_records = shdr[:-1] if shdr and _cstr(shdr[-1][0]).upper().startswith("EOS") else shdr
    for (name, start, end, ls, le, rate, pitch, corr, link, stype) in sample_records:
        nm = _cstr(name) or "sample"
        start_rel = start
        if stype & SampleType.ROM:
            data = Sf2SampleData(path, smpl_off or 0, 0, 0, 0)
            bank.warnings.append(f"ROM sample '{nm}' has no data (silent)")
        elif (stype & SampleType.OGG) or (is_sf3 and stype & 0x10):
            if smpl_off is None:
                raise Sf2Error("SF3 file without sample data")
            with open(path, "rb") as f:
                f.seek(smpl_off + start)
                blob = f.read(max(0, end - start))
            data = OggSampleData(blob)
        else:
            data = Sf2SampleData(path, smpl_off or 0, smpl_frames, start, end,
                                 sm24_off if use24 else None)
        if stype & SampleType.OGG or (is_sf3 and stype & 0x10):
            # SF3: loop points are already relative to the sample start
            loop_s, loop_e = ls, le
        else:
            loop_s, loop_e = ls - start_rel, le - start_rel
        base_type = stype & 0x0F
        if base_type not in (SampleType.MONO, SampleType.LEFT, SampleType.RIGHT, SampleType.LINKED):
            base_type = SampleType.MONO
        s = Sample(nm, data, rate or 44100, pitch if pitch <= 127 else 60, corr, max(0, loop_s),
                   max(0, loop_e), base_type, None, os.path.basename(path))
        if s.loop_end > s.frames:
            s.loop_end = s.frames
        if s.loop_start > s.loop_end:
            s.loop_start = s.loop_end
        samples.append(s)
        links.append(link)
    for s, link in zip(samples, links):
        if s.stype in (SampleType.LEFT, SampleType.RIGHT) and 0 <= link < len(samples) and samples[link] is not s:
            s.link = samples[link]
        elif s.stype in (SampleType.LEFT, SampleType.RIGHT):
            s.stype = SampleType.MONO
    bank.samples = samples
    progress(0.5, "Reading instruments")

    # ---- zones -----------------------------------------------------------------------
    def build_zones(bag_start, bag_end, bags, gens, mods, target_gen, targets, is_preset):
        zones: list[Zone] = []
        glob = Zone()
        for b in range(bag_start, min(bag_end, len(bags) - 1 if len(bags) > 1 else len(bags))):
            g0, m0 = bags[b]
            g1, m1 = bags[b + 1] if b + 1 < len(bags) else (len(gens), len(mods))
            z = Zone()
            ref = None
            for gi in range(g0, min(g1, len(gens))):
                oper, amount = gens[gi]
                if oper == target_gen:
                    ref = amount & 0xFFFF
                    break  # spec: instrument/sampleID is the last generator of a zone
                if oper >= G.endOper or oper in (G.unused1, G.unused2, G.unused3, G.unused4,
                                                 G.reserved1, G.reserved2, G.reserved3, G.unused5):
                    continue
                if oper in (G.keyRange, G.velRange):
                    z.gens[oper] = amount & 0xFFFF
                else:
                    z.gens[oper] = amount
            for mi in range(m0, min(m1, len(mods))):
                src, dest, amt, asrc, trans = mods[mi]
                z.mods.append(Modulator(src, dest, amt, asrc, trans))
            if ref is not None:
                if ref < len(targets):
                    if is_preset:
                        z.instrument = targets[ref]
                    else:
                        z.sample = targets[ref]
                    zones.append(z)
                continue
            if b == bag_start and not zones:
                glob = z  # first zone without instrument/sample = global zone
        return glob, zones

    instruments: list[Instrument] = []
    inst_records = inst[:-1]  # last record is the EOI terminal
    for i, (name, bag) in enumerate(inst_records):
        nxt = inst[i + 1][1]
        glob, zones = build_zones(bag, nxt, ibag, igen, imod, G.sampleID, samples, False)
        instruments.append(Instrument(_cstr(name) or f"Instrument {i}", glob, zones,
                                      os.path.basename(path)))
    bank.instruments = instruments
    progress(0.8, "Reading presets")

    presets: list[Preset] = []
    for i, (name, prog, bnk, bag, lib, genre, morph) in enumerate(phdr[:-1]):
        nxt = phdr[i + 1][3]
        glob, zones = build_zones(bag, nxt, pbag, pgen, pmod, G.instrument, instruments, True)
        presets.append(Preset(_cstr(name) or f"Preset {i}", bnk, prog, glob, zones, lib, genre, morph,
                              os.path.basename(path)))
    bank.presets = presets
    progress(1.0, "Done")
    return bank
