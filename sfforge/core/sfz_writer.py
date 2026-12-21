"""SFZ exporter.

Flattens the SF2 hierarchy (preset zone + preset global, added to instrument zone +
instrument global, as the SF2 spec defines) into SFZ regions, and writes the samples as
WAV files (with smpl loop chunks). Linked stereo pairs that share all their settings are
written as one stereo WAV + one region, like Polyphone does.

Layouts
-------
``folder``            one .sfz per preset + a shared ``samples/`` folder (most compatible)
``single-programs``   ONE .sfz; each preset is a ``<master>`` selected by MIDI program
                      change (``loprog``/``hiprog``: sfizz, LinuxSampler, ARIA/Sforzando)
``single-keyswitch``  ONE .sfz; each preset is a ``<master>`` selected by a keyswitch
                      (``sw_last``), with ``sw_label`` names
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

from .audio import write_wav
from .generators import G, GEN_INFO, SampleType, clamp, default, range_unpack
from .model import Bank, Instrument, Preset, Sample, Zone, ProgressFn, no_progress
from .units import abscent_to_hz, atten_cb_to_db, key_name, sustain_cb_to_percent, tc_to_seconds

LAYOUTS = ("folder", "single-programs", "single-keyswitch")


@dataclass
class SfzExportOptions:
    layout: str = "folder"
    bits: int | None = None            # None keeps each sample's resolution (16 or 24 bit)
    merge_stereo: bool = True
    keyswitch_start: int = 0           # first keyswitch key for single-keyswitch
    sample_dir: str = "samples"
    file_name: str = ""                # single-file layouts: name of the .sfz (default: bank name)


@dataclass
class _ResolvedZone:
    gens: dict[int, int]
    sample: Sample
    key: tuple[int, int]
    vel: tuple[int, int]
    veltrack: float | None
    partner: "Sample | None" = None    # right channel when merged as stereo
    pan_pair: tuple[int, int] | None = None


@dataclass
class _Export:
    out_dir: str
    opts: SfzExportOptions
    wav_names: dict[tuple, str] = field(default_factory=dict)
    used_names: set[str] = field(default_factory=set)
    warnings: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)


def _intersect(a, b):
    lo, hi = max(a[0], b[0]), min(a[1], b[1])
    return (lo, hi) if lo <= hi else None


def _rng(z: Zone, g: G, fallback):
    return range_unpack(z.gens[g]) if g in z.gens else fallback


VEL_MOD_KEY = (0x0502, G.initialAttenuation, 0, 0)


def resolve_preset(preset: Preset) -> list[tuple[Zone, Instrument, list[_ResolvedZone]]]:
    """Resolve every (preset zone, instrument zone) pair into absolute generator values."""
    out = []
    pg = preset.global_zone
    for pz in preset.zones:
        inst = pz.instrument
        if inst is None:
            continue
        pkey = _rng(pz, G.keyRange, _rng(pg, G.keyRange, (0, 127)))
        pvel = _rng(pz, G.velRange, _rng(pg, G.velRange, (0, 127)))
        ig = inst.global_zone
        zones = []
        for iz in inst.zones:
            if iz.sample is None:
                continue
            key = _intersect(pkey, _rng(iz, G.keyRange, _rng(ig, G.keyRange, (0, 127))))
            vel = _intersect(pvel, _rng(iz, G.velRange, _rng(ig, G.velRange, (0, 127))))
            if key is None or vel is None:
                continue
            gens: dict[int, int] = {}
            for g, info in GEN_INFO.items():
                if g in (G.keyRange, G.velRange, G.instrument, G.sampleID):
                    continue
                v = iz.gens.get(g, ig.gens.get(g, info.default))
                if info.preset_ok and info.additive:
                    v += pz.gens.get(g, pg.gens.get(g, 0))
                gens[g] = clamp(g, v)
            vt = None
            mods = {m.key(): m for m in ig.mods}
            mods.update({m.key(): m for m in iz.mods})
            if VEL_MOD_KEY in mods:
                vt = mods[VEL_MOD_KEY].amount / 9.6
            zones.append(_ResolvedZone(gens, iz.sample, key, vel, vt))
        out.append((pz, inst, zones))
    return out


def _pair_stereo(zones: list[_ResolvedZone]) -> list[_ResolvedZone]:
    """Merge LEFT/RIGHT zones with identical settings (except pan) into stereo zones."""
    used: set[int] = set()
    res = []
    for i, z in enumerate(zones):
        if i in used:
            continue
        s = z.sample
        if s.link is not None and s.stype in (SampleType.LEFT, SampleType.RIGHT):
            for j in range(i + 1, len(zones)):
                o = zones[j]
                if j in used or o.sample is not s.link:
                    continue
                if o.key != z.key or o.vel != z.vel or o.veltrack != z.veltrack:
                    continue
                a = {k: v for k, v in z.gens.items() if k != G.pan}
                b = {k: v for k, v in o.gens.items() if k != G.pan}
                if a != b:
                    continue
                ls, rs = (s, o.sample) if s.stype == SampleType.LEFT else (o.sample, s)
                if (ls.frames != rs.frames or ls.rate != rs.rate or ls.loop_start != rs.loop_start
                        or ls.loop_end != rs.loop_end or ls.root_key != rs.root_key
                        or ls.correction != rs.correction):
                    continue
                lz, rz = (z, o) if s.stype == SampleType.LEFT else (o, z)
                merged = _ResolvedZone(dict(lz.gens), ls, z.key, z.vel, z.veltrack, partner=rs,
                                       pan_pair=(lz.gens.get(G.pan, 0), rz.gens.get(G.pan, 0)))
                used.add(j)
                res.append(merged)
                break
            else:
                res.append(z)
        else:
            res.append(z)
    return res


_SAFE_RE = re.compile(r"[^A-Za-z0-9 _\-.()#+]")


def _safe(name: str, fallback: str = "untitled") -> str:
    s = _SAFE_RE.sub("_", name).strip(" .")
    return s or fallback


def _wav_for(ex: _Export, z: _ResolvedZone) -> str:
    key = (id(z.sample), id(z.partner) if z.partner else None)
    if key in ex.wav_names:
        return ex.wav_names[key]
    s = z.sample
    stem = s.name
    if z.partner is not None:
        stem = re.sub(r"[\s_\-(]*[Ll]\)?$", "", stem) or stem
    base = _safe(stem, "sample")
    name = base + ".wav"
    i = 2
    while name.lower() in ex.used_names:
        name = f"{base}_{i}.wav"
        i += 1
    ex.used_names.add(name.lower())
    bits = ex.opts.bits or (24 if (s.data.bits == 24 or (z.partner and z.partner.data.bits == 24)) else 16)
    chans = [s.data.as24() if bits == 24 else s.data.as16()]
    if z.partner is not None:
        chans.append(z.partner.data.as24() if bits == 24 else z.partner.data.as16())
    loop = (s.loop_start, s.loop_end) if s.has_loop() else None
    # Tuning goes in the region's tune opcode; the WAV only carries root key + loop.
    write_wav(os.path.join(ex.out_dir, ex.opts.sample_dir, name), chans, int(s.rate), bits, loop,
              s.root_key, 0)
    ex.wav_names[key] = name
    return name


def _fmt(x: float) -> str:
    if abs(x - round(x)) < 1e-6:
        return str(int(round(x)))
    return f"{x:.4f}".rstrip("0").rstrip(".")


def _region_opcodes(ex: _Export, z: _ResolvedZone) -> list[tuple[str, str]]:
    g = z.gens
    s = z.sample
    ops: list[tuple[str, str]] = [("sample", _wav_for(ex, z))]
    if z.key != (0, 127):
        ops += [("lokey", str(z.key[0])), ("hikey", str(z.key[1]))]
    if z.vel != (0, 127):
        ops += [("lovel", str(z.vel[0])), ("hivel", str(z.vel[1]))]
    root = g[G.overridingRootKey] if g[G.overridingRootKey] >= 0 else s.root_key
    ops.append(("pitch_keycenter", str(root)))
    cents = g[G.coarseTune] * 100 + g[G.fineTune] + s.correction
    if g[G.keynum] >= 0:
        ops.append(("pitch_keytrack", "0"))
        cents += (g[G.keynum] - root) * g[G.scaleTuning]
    elif g[G.scaleTuning] != 100:
        ops.append(("pitch_keytrack", str(g[G.scaleTuning])))
    if cents:
        tr = int(cents / 100)
        tune = cents - 100 * tr
        if tr:
            ops.append(("transpose", str(tr)))
        if tune:
            ops.append(("tune", str(tune)))
    if g[G.initialAttenuation]:
        ops.append(("volume", _fmt(-atten_cb_to_db(g[G.initialAttenuation]))))
    if z.partner is not None and z.pan_pair is not None:
        lp, rp = z.pan_pair
        center, width = (lp + rp) / 10.0, (rp - lp) / 10.0
        if abs(center) > 0.05:
            ops.append(("pan", _fmt(center)))
        if abs(width - 100) > 0.05:
            ops.append(("width", _fmt(width)))
    elif g[G.pan]:
        ops.append(("pan", _fmt(g[G.pan] / 5.0)))
    if z.veltrack is not None and abs(z.veltrack - 100) > 0.05:
        ops.append(("amp_veltrack", _fmt(z.veltrack)))

    # sample offsets and loop
    n = s.frames
    start = g[G.startAddrsOffset] + 32768 * g[G.startAddrsCoarseOffset]
    end = n + g[G.endAddrsOffset] + 32768 * g[G.endAddrsCoarseOffset]
    if start > 0:
        ops.append(("offset", str(min(start, n - 1))))
    if end < n:
        ops.append(("end", str(max(0, end - 1))))
    mode = g[G.sampleModes]
    if s.has_loop() or mode in (1, 3):
        ls = s.loop_start + g[G.startloopAddrsOffset] + 32768 * g[G.startloopAddrsCoarseOffset]
        le = s.loop_end + g[G.endloopAddrsOffset] + 32768 * g[G.endloopAddrsCoarseOffset]
        if mode in (1, 3) and le > ls:
            ops.append(("loop_mode", "loop_continuous" if mode == 1 else "loop_sustain"))
            ops += [("loop_start", str(max(0, ls))), ("loop_end", str(max(0, min(n, le) - 1)))]
        else:
            ops.append(("loop_mode", "no_loop" if g[G.releaseVolEnv] < 7900 else "one_shot"))
    elif g[G.releaseVolEnv] >= 7900:
        ops.append(("loop_mode", "one_shot"))

    mid_key = (z.key[0] + z.key[1]) // 2
    one_shot = ("loop_mode", "one_shot") in ops

    def env(prefix, dly, att, hold, dec, sus_pct, rel, kn_hold=None, kn_dec=None):
        res = []
        for nm, gg, extra in (("delay", dly, None), ("attack", att, None), ("hold", hold, kn_hold),
                              ("decay", dec, kn_dec), ("release", rel, None)):
            if nm == "release" and prefix == "ampeg" and one_shot:
                continue
            v = g[gg] + (g[extra] * (60 - mid_key) if extra is not None else 0)
            if g[gg] != default(gg) or (extra is not None and g[extra]):
                res.append((f"{prefix}_{nm}", _fmt(round(tc_to_seconds(v), 4))))
        if sus_pct is not None and sus_pct < 99.95:
            res.append((f"{prefix}_sustain", _fmt(round(sus_pct, 2))))
        return res

    ops += env("ampeg", G.delayVolEnv, G.attackVolEnv, G.holdVolEnv, G.decayVolEnv,
               sustain_cb_to_percent(g[G.sustainVolEnv]), G.releaseVolEnv, G.keynumToVolEnvHold,
               G.keynumToVolEnvDecay)
    mod_sus = 100.0 - g[G.sustainModEnv] / 10.0
    if g[G.modEnvToFilterFc]:
        ops += env("fileg", G.delayModEnv, G.attackModEnv, G.holdModEnv, G.decayModEnv, mod_sus,
                   G.releaseModEnv, G.keynumToModEnvHold, G.keynumToModEnvDecay)
        ops.append(("fileg_depth", str(g[G.modEnvToFilterFc])))
    if g[G.modEnvToPitch]:
        ops += env("pitcheg", G.delayModEnv, G.attackModEnv, G.holdModEnv, G.decayModEnv, mod_sus,
                   G.releaseModEnv, G.keynumToModEnvHold, G.keynumToModEnvDecay)
        ops.append(("pitcheg_depth", str(g[G.modEnvToPitch])))

    def lfo(prefix, dly, freq, depth_op, depth_val):
        res = [(f"{prefix}_freq", _fmt(round(abscent_to_hz(g[freq]), 3)))]
        if g[dly] > -12000:
            res.append((f"{prefix}_delay", _fmt(round(tc_to_seconds(g[dly]), 4))))
        res.append((depth_op, depth_val))
        return res

    if g[G.modLfoToVolume]:
        ops += lfo("amplfo", G.delayModLFO, G.freqModLFO, "amplfo_depth", _fmt(g[G.modLfoToVolume] / 10.0))
    if g[G.modLfoToFilterFc]:
        ops += lfo("fillfo", G.delayModLFO, G.freqModLFO, "fillfo_depth", str(g[G.modLfoToFilterFc]))
    if g[G.vibLfoToPitch]:
        ops += lfo("pitchlfo", G.delayVibLFO, G.freqVibLFO, "pitchlfo_depth", str(g[G.vibLfoToPitch]))
    elif g[G.modLfoToPitch]:
        ops += lfo("pitchlfo", G.delayModLFO, G.freqModLFO, "pitchlfo_depth", str(g[G.modLfoToPitch]))

    if g[G.initialFilterFc] < 13500 or g[G.modEnvToFilterFc] or g[G.modLfoToFilterFc]:
        ops += [("fil_type", "lpf_2p"), ("cutoff", _fmt(round(abscent_to_hz(g[G.initialFilterFc]), 2)))]
        if g[G.initialFilterQ]:
            ops.append(("resonance", _fmt(g[G.initialFilterQ] / 10.0)))
    if g[G.reverbEffectsSend]:
        ops.append(("effect1", _fmt(g[G.reverbEffectsSend] / 10.0)))
    if g[G.chorusEffectsSend]:
        ops.append(("effect2", _fmt(g[G.chorusEffectsSend] / 10.0)))
    if g[G.exclusiveClass]:
        ops += [("group", str(g[G.exclusiveClass])), ("off_by", str(g[G.exclusiveClass]))]
    return ops


def _preset_body(ex: _Export, preset: Preset, warn_prefix: str = "") -> str:
    lines: list[str] = []
    for pz, inst, zones in resolve_preset(preset):
        if ex.opts.merge_stereo:
            zones = _pair_stereo(zones)
        if not zones:
            continue
        regions = [_region_opcodes(ex, z) for z in zones]
        # factor opcodes shared by every region into the <group>
        common = [kv for kv in regions[0] if kv[0] != "sample" and all(kv in r for r in regions[1:])]
        if len(regions) == 1:
            common = []
        lines.append(f"\n// Instrument: {inst.name}")
        lines.append("<group>" + ("" if not common else " " + " ".join(f"{k}={v}" for k, v in common)))
        cset = set(common)
        for r in regions:
            lines.append("<region> " + " ".join(f"{k}={v}" for k, v in r if (k, v) not in cset))
        for pzm in pz.mods + inst.global_zone.mods:
            if pzm.key() != VEL_MOD_KEY:
                ex.warnings.append(f"{warn_prefix}{preset.name}: modulators other than velocity->volume are not exported")
                break
    return "\n".join(lines) + "\n"


def _header(bank: Bank, title: str) -> str:
    out = [f"// {title}", "// Exported by SF Forge"]
    for k in ("IENG", "ICOP"):
        if bank.info.get(k):
            out.append(f"// {k}: {bank.info[k]}")
    return "\n".join(out) + "\n"


def write_sfz(bank: Bank, out_dir: str, presets: list[Preset] | None = None,
              options: SfzExportOptions | None = None, progress: ProgressFn = no_progress) -> list[str]:
    """Export presets of ``bank`` as SFZ into ``out_dir``. Returns the written .sfz paths."""
    opts = options or SfzExportOptions()
    if opts.layout not in LAYOUTS:
        raise ValueError(f"unknown SFZ layout {opts.layout!r}; choose one of {', '.join(LAYOUTS)}")
    presets = list(bank.presets if presets is None else presets)
    presets.sort(key=lambda p: (p.bank, p.program))
    os.makedirs(os.path.join(out_dir, opts.sample_dir), exist_ok=True)
    ex = _Export(out_dir, opts)
    n = max(1, len(presets))
    sdir = opts.sample_dir.replace("\\", "/").rstrip("/") + "/"

    if opts.layout == "folder":
        multi_bank = len({p.bank for p in presets}) > 1
        used: set[str] = set()
        for i, p in enumerate(presets):
            progress(i / n, f"Exporting {p.name}")
            stem = (f"{p.bank:03d}-{p.program:03d} " if multi_bank else f"{p.program:03d} ") + _safe(p.name, "preset")
            fname = stem + ".sfz"
            k = 2
            while fname.lower() in used:
                fname = f"{stem}_{k}.sfz"
                k += 1
            used.add(fname.lower())
            text = _header(bank, f"{p.name} (bank {p.bank}, program {p.program})")
            text += f"<control>\ndefault_path={sdir}\n" + _preset_body(ex, p)
            path = os.path.join(out_dir, fname)
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
            ex.files.append(path)
    else:
        title = opts.file_name or bank.name or "bank"
        path = os.path.join(out_dir, _safe(os.path.splitext(title)[0], "bank") + ".sfz")
        text = _header(bank, bank.name)
        if opts.layout == "single-programs":
            programs = [p.program for p in presets]
            if len(set(programs)) != len(programs):
                if len(presets) > 128:
                    raise ValueError(f"{len(presets)} presets do not fit in 128 MIDI programs; "
                                     "use the 'folder' or 'single-keyswitch' layout or fewer presets")
                ex.warnings.append("program numbers collided (several banks); presets renumbered 0..N")
                programs = list(range(len(presets)))
            text += "// Select an instrument with MIDI program change:\n"
            text += "".join(f"//   {pg:3d}  {p.name}\n" for pg, p in zip(programs, presets))
            text += f"<control>\ndefault_path={sdir}\n"
            for i, (pg, p) in enumerate(zip(programs, presets)):
                progress(i / n, f"Exporting {p.name}")
                text += f"\n<master> loprog={pg} hiprog={pg} master_label={_safe(p.name)}\n" + _preset_body(ex, p)
        else:
            start = opts.keyswitch_start
            if start + len(presets) - 1 > 127:
                raise ValueError(f"{len(presets)} keyswitches starting at key {start} go past key 127")
            ks_lo, ks_hi = start, start + len(presets) - 1
            text += f"// Select an instrument with keyswitches {key_name(ks_lo)}..{key_name(ks_hi)}:\n"
            text += "".join(f"//   {key_name(start + i):>4}  {p.name}\n" for i, p in enumerate(presets))
            text += f"<control>\ndefault_path={sdir}\n<global> sw_lokey={ks_lo} sw_hikey={ks_hi} sw_default={ks_lo}\n"
            for i, p in enumerate(presets):
                progress(i / n, f"Exporting {p.name}")
                text += (f"\n<master> sw_last={start + i} sw_label={_safe(p.name)}\n" + _preset_body(ex, p))
            overlap = any(lo <= ks_hi and hi >= ks_lo for p in presets for _, _, zs in resolve_preset(p)
                          for (lo, hi) in (z.key for z in zs))
            if overlap:
                ex.warnings.append(f"keyswitch range {key_name(ks_lo)}-{key_name(ks_hi)} overlaps playable notes")
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        ex.files.append(path)
    progress(1.0, "Done")
    bank.warnings.extend(w for w in dict.fromkeys(ex.warnings))
    return ex.files
