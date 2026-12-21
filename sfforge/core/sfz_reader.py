"""SFZ importer.

Reads an .sfz file (with #define, #include, <control>/<global>/<master>/<group>/<region>
inheritance, note names, comments, sample paths containing spaces) and converts it to
the SF2 model, the way Polyphone's SfzReader does:

* every .sfz becomes one instrument and one preset (or one per keyswitch articulation
  when ``split_keyswitches`` is on);
* stereo sample files become a linked LEFT/RIGHT sample pair with two zones;
* region opcodes are converted to SF2 generators (envelopes, LFOs, filter, tuning...);
* things SF2 cannot do (release triggers, round robins, CC conditions) are reduced to
  something playable and reported in ``bank.warnings``.
"""
from __future__ import annotations

import math
import os
import re
from collections import Counter, OrderedDict
from dataclasses import dataclass, field

from .audio import AudioError, probe_audio
from .generators import G, SampleType, range_pack
from .model import (Bank, FileSampleData, Instrument, Modulator, Preset, Sample, Zone, ProgressFn,
                    no_progress)
from .units import ATTEN_FACTOR, hz_to_abscent, parse_key, percent_to_sustain_cb, seconds_to_tc


class SfzError(Exception):
    pass


@dataclass
class SfzImportOptions:
    split_keyswitches: bool = True       # one preset per keyswitch articulation
    include_release_triggers: bool = False
    first_round_robin_only: bool = True  # keep only the first lorand / seq_position layer
    max_include_depth: int = 16


@dataclass
class _Region:
    opcodes: "OrderedDict[str, str]"
    line: int


_HEADER_RE = re.compile(r"<\s*([A-Za-z_]+)\s*>")
_TOKEN_RE = re.compile(r"<\s*([A-Za-z_]+)\s*>|(?<![^\s>])([A-Za-z_][A-Za-z0-9_]*)\s*=")
_DEFINE_RE = re.compile(r"^\s*#define\s+(\$[A-Za-z0-9_]+)\s+(.*?)\s*$")
_INCLUDE_RE = re.compile(r'#include\s+"([^"]+)"')
_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.S)

# Opcodes whose value may contain spaces (everything up to the next opcode is kept)
_FREE_TEXT = {"sample", "defaultpath", "swlabel", "masterlabel", "grouplabel", "regionlabel", "globallabel"}

_KEY_OPCODES = {"key", "lokey", "hikey", "pitchkeycenter", "swlokey", "swhikey", "swlast", "swdefault",
                "swdown", "swup", "swprevious", "swlolast", "swhilast", "filkeycenter"}

_SUPPORTED = {
    "sample", "key", "lokey", "hikey", "lovel", "hivel", "pitchkeycenter", "pitchkeytrack", "transpose",
    "tune", "pitch", "volume", "amplitude", "gain", "pan", "width", "position", "loopmode", "loopstart",
    "loopend", "offset", "end", "trigger", "group", "offby", "effect1", "effect2", "cutoff", "filtype",
    "resonance", "ampveltrack", "ampegdelay", "ampegattack", "ampeghold", "ampegdecay", "ampegsustain",
    "ampegrelease", "filegdelay", "filegattack", "fileghold", "filegdecay", "filegsustain", "filegrelease",
    "filegdepth", "pitchegdelay", "pitchegattack", "pitcheghold", "pitchegdecay", "pitchegsustain",
    "pitchegrelease", "pitchegdepth", "amplfodelay", "amplfofreq", "amplfodepth", "fillfodelay",
    "fillfofreq", "fillfodepth", "pitchlfodelay", "pitchlfofreq", "pitchlfodepth", "lorand", "hirand",
    "seqposition", "seqlength", "swlast", "swlokey", "swhikey", "swdefault", "swlabel", "swdown", "swup",
    "swprevious", "swlolast", "swhilast", "defaultpath", "noteoffset", "octaveoffset", "ampvelcurve1",
    "ampvelcurve127", "polyphony", "notepolyphony", "loopcrossfade", "lochan", "hichan", "regionlabel",
    "grouplabel", "masterlabel", "globallabel", "ampegholdcc133", "ampegdecaycc133", "loprog", "hiprog",
}


def _norm(op: str) -> str:
    return op.lower().replace("_", "")


def _read_text(path: str) -> str:
    with open(path, "rb") as f:
        raw = f.read()
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def _strip_line_comment(line: str) -> str:
    # '//' starts a comment unless it is part of a URL-like 'x://' (rare in sfz)
    i = 0
    while True:
        j = line.find("//", i)
        if j < 0:
            return line
        if j > 0 and line[j - 1] == ":":
            i = j + 2
            continue
        return line[:j]


def resolve_path(base_dir: str, rel: str) -> str | None:
    """Resolve a sample path relative to the .sfz directory, ignoring case if needed."""
    rel = rel.strip().strip('"').replace("\\", "/")
    p = rel if os.path.isabs(rel) else os.path.join(base_dir, rel)
    p = os.path.normpath(p)
    if os.path.exists(p):
        return p
    # Case-insensitive walk (libraries made on Windows used on Linux and vice versa)
    parts = os.path.normpath(rel).replace("\\", "/").split("/")
    cur = base_dir if not os.path.isabs(rel) else os.path.abspath(os.sep)
    for part in parts:
        if part in ("", "."):
            continue
        if part == "..":
            cur = os.path.dirname(cur)
            continue
        cand = os.path.join(cur, part)
        if os.path.exists(cand):
            cur = cand
            continue
        try:
            low = part.lower()
            hit = next((e for e in os.listdir(cur) if e.lower() == low), None)
        except OSError:
            return None
        if hit is None:
            return None
        cur = os.path.join(cur, hit)
    return cur if os.path.isfile(cur) else None


class _Parser:
    def __init__(self, root_path: str, opts: SfzImportOptions):
        self.root_dir = os.path.dirname(os.path.abspath(root_path))
        self.opts = opts
        self.defines: dict[str, str] = {}
        self.control: dict[str, str] = {}
        self.levels: dict[str, OrderedDict] = {"global": OrderedDict(), "master": OrderedDict(),
                                               "group": OrderedDict()}
        self.current: OrderedDict | None = None
        self.current_kind = ""
        self.regions: list[_Region] = []
        self.unknown_headers: Counter = Counter()
        self.unsupported: Counter = Counter()
        self.include_stack: list[str] = []

    # -- tokenizing -------------------------------------------------------------------
    def parse_file(self, path: str, depth: int = 0):
        ap = os.path.abspath(path)
        if ap in self.include_stack:
            raise SfzError(f"#include recursion: {path}")
        if depth > self.opts.max_include_depth:
            raise SfzError("#include nesting too deep")
        self.include_stack.append(ap)
        text = _BLOCK_COMMENT_RE.sub(" ", _read_text(path))
        for lineno, line in enumerate(text.splitlines(), 1):
            line = _strip_line_comment(line)
            if not line.strip():
                continue
            m = _DEFINE_RE.match(line)
            if m:
                self.defines[m.group(1)] = m.group(2).strip()
                continue
            inc = _INCLUDE_RE.search(line)
            if inc:
                before, after = line[:inc.start()], line[inc.end():]
                if before.strip():
                    self.parse_line(before, lineno)
                target = resolve_path(self.root_dir, self.expand(inc.group(1)))
                if target is None:
                    target = resolve_path(os.path.dirname(ap), self.expand(inc.group(1)))
                if target is None:
                    self.unsupported[f"missing #include {inc.group(1)}"] += 1
                else:
                    self.parse_file(target, depth + 1)
                if after.strip():
                    self.parse_line(after, lineno)
                continue
            self.parse_line(line, lineno)
        self.include_stack.pop()

    def expand(self, s: str) -> str:
        if "$" not in s:
            return s
        for k in sorted(self.defines, key=len, reverse=True):
            s = s.replace(k, self.defines[k])
        return s

    def parse_line(self, line: str, lineno: int):
        line = self.expand(line)
        matches = list(_TOKEN_RE.finditer(line))
        for i, m in enumerate(matches):
            if m.group(1):
                self.header(m.group(1).lower(), lineno)
                continue
            op = m.group(2)
            end = matches[i + 1].start() if i + 1 < len(matches) else len(line)
            value = line[m.end():end].strip()
            n = _norm(op)
            if n not in _FREE_TEXT:
                value = value.split()[0] if value.split() else ""
            self.opcode(op, n, value)

    def header(self, name: str, lineno: int):
        self._flush()
        self.current_kind = name
        if name == "region":
            self.current = OrderedDict()
            self.region_line = lineno
        elif name == "group":
            self.levels["group"] = OrderedDict()
            self.current = self.levels["group"]
        elif name == "master":
            self.levels["master"] = OrderedDict()
            self.levels["group"] = OrderedDict()
            self.current = self.levels["master"]
        elif name == "global":
            self.levels["global"] = OrderedDict()
            self.levels["master"] = OrderedDict()
            self.levels["group"] = OrderedDict()
            self.current = self.levels["global"]
        elif name == "control":
            self.current = self.control  # type: ignore[assignment]
        else:
            if name not in ("curve", "effect", "midi", "sample"):
                self.unknown_headers[name] += 1
            self.current = None

    def opcode(self, raw: str, n: str, value: str):
        if self.current is None:
            return
        if self.current is self.control:
            if n == "defaultpath":
                self.control["defaultpath"] = value
            elif n in ("noteoffset", "octaveoffset"):
                try:
                    self.control[n] = str(int(float(value)))
                except ValueError:
                    pass
            return
        if n in _KEY_OPCODES:
            k = parse_key(value)
            if k is not None:
                value = str(k + self.note_shift())
        if n == "sample":
            dp = self.control.get("defaultpath", "")
            value = value.replace("\\", "/")
            if dp and not value.startswith("*"):
                value = dp.replace("\\", "/").rstrip("/") + "/" + value.lstrip("/")
        if n not in _SUPPORTED and not re.match(r"^(lo|hi)cc\d+$|^on(lo|hi)cc\d+$|^xf", n):
            self.unsupported[raw] += 1
        self.current[n] = value

    def note_shift(self) -> int:
        return -(int(self.control.get("noteoffset", "0")) + 12 * int(self.control.get("octaveoffset", "0")))

    def _flush(self):
        if self.current_kind == "region" and self.current is not None:
            merged = OrderedDict()
            for lvl in ("global", "master", "group"):
                merged.update(self.levels[lvl])
            merged.update(self.current)
            self.regions.append(_Region(merged, getattr(self, "region_line", 0)))
        self.current = None
        self.current_kind = ""

    def finish(self):
        self._flush()


# ----------------------------------------------------------------------------- conversion


def _f(ops: dict, key: str, default: float | None = None) -> float | None:
    v = ops.get(key)
    if v is None or v == "":
        return default
    try:
        return float(v)
    except ValueError:
        m = re.match(r"^-?[\d.]+", v)
        return float(m.group(0)) if m else default


def _i(ops: dict, key: str, default: int | None = None) -> int | None:
    v = _f(ops, key, None)
    return default if v is None else int(round(v))


@dataclass
class _SampleRef:
    left: Sample
    right: Sample | None
    file_loop: tuple[int, int] | None
    file_root: int | None


@dataclass
class _Conv:
    zones: list[Zone] = field(default_factory=list)
    warn: Counter = field(default_factory=Counter)


def _region_to_zones(ops: dict, sref: _SampleRef, conv: _Conv, is_first_use: bool) -> list[Zone]:
    z = Zone()
    g = z.gens
    # --- key / velocity mapping
    key = _i(ops, "key")
    lokey = _i(ops, "lokey", key if key is not None else 0)
    hikey = _i(ops, "hikey", key if key is not None else 127)
    lokey, hikey = max(0, min(127, lokey)), max(0, min(127, hikey))
    if lokey > hikey:
        return []
    lovel = max(0, min(127, _i(ops, "lovel", 0)))
    hivel = max(0, min(127, _i(ops, "hivel", 127)))
    if lovel > hivel:
        return []
    if (lokey, hikey) != (0, 127):
        g[G.keyRange] = range_pack(lokey, hikey)
    if (lovel, hivel) != (0, 127) and not (lovel == 1 and hivel == 127):
        g[G.velRange] = range_pack(lovel, hivel)

    # --- pitch
    keycenter_raw = ops.get("pitchkeycenter")
    if keycenter_raw is not None and keycenter_raw.lower() == "sample":
        center = sref.file_root if sref.file_root is not None else 60
    else:
        center = _i(ops, "pitchkeycenter", key if key is not None else 60)
    center = max(0, min(127, center))
    if is_first_use:
        sref.left.root_key = center
        if sref.right is not None:
            sref.right.root_key = center
    if center != sref.left.root_key:
        g[G.overridingRootKey] = center
    kt = _i(ops, "pitchkeytrack")
    if kt is not None and kt != 100:
        g[G.scaleTuning] = max(0, min(1200, kt))
    cents = 100 * (_i(ops, "transpose", 0) or 0) + (_i(ops, "tune", 0) or 0) + (_i(ops, "pitch", 0) or 0)
    if cents:
        coarse = int(cents / 100)
        fine = cents - 100 * coarse
        if coarse:
            g[G.coarseTune] = max(-120, min(120, coarse))
        if fine:
            g[G.fineTune] = fine

    # --- level
    db = (_f(ops, "volume", 0.0) or 0.0) + (_f(ops, "gain", 0.0) or 0.0)
    amp = _f(ops, "amplitude")
    if amp is not None:
        db += 20 * math.log10(max(amp, 0.0001) / 100.0)
    if db:
        cb = int(round(-db / ATTEN_FACTOR * 10))
        if cb < 0:
            conv.warn["positive volume clipped to 0 dB (SF2 cannot amplify)"] += 1
            cb = 0
        if cb:
            g[G.initialAttenuation] = min(1440, cb)
    vt = _f(ops, "ampveltrack")
    if vt is not None and abs(vt - 100) > 0.01:
        z.mods.append(Modulator(0x0502, G.initialAttenuation, int(round(9.6 * vt)), 0, 0))

    # --- sample offsets / loop
    smp = sref.left
    frames = smp.frames
    off = _i(ops, "offset", 0) or 0
    if off > 0:
        g[G.startAddrsOffset] = off % 32768
        if off // 32768:
            g[G.startAddrsCoarseOffset] = off // 32768
    end = _i(ops, "end")
    if end is not None and end > 0 and end + 1 < frames:
        d = (end + 1) - frames  # negative
        coarse = -((-d) // 32768)
        fine = d - coarse * 32768
        g[G.endAddrsOffset] = fine
        if coarse:
            g[G.endAddrsCoarseOffset] = coarse
    ls, le = _i(ops, "loopstart"), _i(ops, "loopend")
    if ls is not None or le is not None:
        if is_first_use and not smp.has_loop():
            nls = ls if ls is not None else 0
            nle = (le + 1) if le is not None else frames
            for s in (sref.left, sref.right):
                if s is not None:
                    s.loop_start, s.loop_end = max(0, min(nls, frames)), max(0, min(nle, frames))
        if ls is not None and ls != smp.loop_start:
            d = ls - smp.loop_start
            g[G.startloopAddrsOffset] = int(math.copysign(abs(d) % 32768, d))
            if abs(d) >= 32768:
                g[G.startloopAddrsCoarseOffset] = int(d / 32768)
        if le is not None and le + 1 != smp.loop_end:
            d = (le + 1) - smp.loop_end
            g[G.endloopAddrsOffset] = int(math.copysign(abs(d) % 32768, d))
            if abs(d) >= 32768:
                g[G.endloopAddrsCoarseOffset] = int(d / 32768)
    mode = (ops.get("loopmode") or "").lower()
    release_tc = None
    if mode in ("loop_continuous", "loopcontinuous"):
        g[G.sampleModes] = 1
    elif mode in ("loop_sustain", "loopsustain"):
        g[G.sampleModes] = 3
    elif mode in ("one_shot", "oneshot"):
        release_tc = 8000
    elif mode == "" and (sref.file_loop is not None or ls is not None or le is not None):
        g[G.sampleModes] = 1
    if (mode in ("loop_continuous", "loopcontinuous", "loop_sustain", "loopsustain")
            and not smp.has_loop() and ls is None and le is None):
        g.pop(G.sampleModes, None)  # nothing to loop

    # --- volume envelope
    def env(prefix: str, gens: tuple):
        dly, att, hold, dec, sus, rel = gens
        v = _f(ops, prefix + "delay")
        if v:
            g[dly] = seconds_to_tc(v)
        v = _f(ops, prefix + "attack")
        if v:
            g[att] = seconds_to_tc(v)
        v = _f(ops, prefix + "hold")
        if v:
            g[hold] = seconds_to_tc(v)
        v = _f(ops, prefix + "decay")
        if v:
            g[dec] = seconds_to_tc(v)
        v = _f(ops, prefix + "release")
        if v:
            g[rel] = seconds_to_tc(v)
        return _f(ops, prefix + "sustain")

    sus = env("ampeg", (G.delayVolEnv, G.attackVolEnv, G.holdVolEnv, G.decayVolEnv, G.sustainVolEnv,
                        G.releaseVolEnv))
    if sus is not None and sus < 100:
        g[G.sustainVolEnv] = percent_to_sustain_cb(sus)
    if release_tc is not None:
        g[G.releaseVolEnv] = max(g.get(G.releaseVolEnv, -12000), release_tc)

    # --- modulation envelope: filter envelope wins over pitch envelope (SF2 has only one)
    fdepth, pdepth = _i(ops, "filegdepth"), _i(ops, "pitchegdepth")
    menv = None
    if fdepth:
        menv = "fileg"
        g[G.modEnvToFilterFc] = max(-12000, min(12000, fdepth))
    if pdepth:
        g[G.modEnvToPitch] = max(-12000, min(12000, pdepth))
        menv = menv or "pitcheg"
        if fdepth and any(k.startswith("pitcheg") and k != "pitchegdepth" for k in ops):
            conv.warn["pitch + filter envelopes merged into one SF2 modulation envelope"] += 1
    if menv:
        msus = env(menv, (G.delayModEnv, G.attackModEnv, G.holdModEnv, G.decayModEnv, G.sustainModEnv,
                          G.releaseModEnv))
        if msus is not None and msus < 100:
            g[G.sustainModEnv] = max(0, min(1000, int(round(1000 - 10 * msus))))

    # --- LFOs
    afreq, adepth = _f(ops, "amplfofreq"), _f(ops, "amplfodepth")
    ffreq, fdep = _f(ops, "fillfofreq"), _i(ops, "fillfodepth")
    if adepth:
        g[G.modLfoToVolume] = max(-960, min(960, int(round(10 * adepth))))
    if fdep:
        g[G.modLfoToFilterFc] = max(-12000, min(12000, fdep))
    mfreq = afreq if adepth else (ffreq if fdep else None)
    mdelay = _f(ops, "amplfodelay") if adepth else (_f(ops, "fillfodelay") if fdep else None)
    if mfreq:
        g[G.freqModLFO] = max(-16000, min(4500, hz_to_abscent(mfreq)))
    if mdelay:
        g[G.delayModLFO] = max(-12000, min(5000, seconds_to_tc(mdelay)))
    pdep = _i(ops, "pitchlfodepth")
    if pdep:
        g[G.vibLfoToPitch] = max(-12000, min(12000, pdep))
        pf = _f(ops, "pitchlfofreq")
        if pf:
            g[G.freqVibLFO] = max(-16000, min(4500, hz_to_abscent(pf)))
        pd = _f(ops, "pitchlfodelay")
        if pd:
            g[G.delayVibLFO] = max(-12000, min(5000, seconds_to_tc(pd)))

    # --- filter
    cutoff = _f(ops, "cutoff")
    if cutoff is not None:
        ftype = (ops.get("filtype") or "lpf_2p").lower()
        if ftype.startswith("lpf"):
            g[G.initialFilterFc] = max(1500, min(13500, hz_to_abscent(cutoff)))
            res = _f(ops, "resonance")
            if res:
                g[G.initialFilterQ] = max(0, min(960, int(round(10 * res))))
        else:
            conv.warn[f"filter type {ftype} not available in SF2 (ignored)"] += 1

    # --- misc
    e1, e2 = _f(ops, "effect1"), _f(ops, "effect2")
    if e1:
        g[G.reverbEffectsSend] = max(0, min(1000, int(round(10 * e1))))
    if e2:
        g[G.chorusEffectsSend] = max(0, min(1000, int(round(10 * e2))))
    grp, offby = _i(ops, "group"), _i(ops, "offby")
    if grp and offby is not None and offby == grp and 0 < grp <= 127:
        g[G.exclusiveClass] = grp
    elif grp and offby is not None and offby != grp:
        conv.warn["group/off_by pairs with different numbers (choke) not representable"] += 1

    # --- stereo split
    pan = (_f(ops, "pan", 0.0) or 0.0) + (_f(ops, "position", 0.0) or 0.0)
    if sref.right is None:
        if pan:
            g[G.pan] = max(-500, min(500, int(round(pan * 5))))
        z.sample = sref.left
        return [z]
    width = _f(ops, "width", 100.0)
    lz = Zone(dict(g), [m.copy() for m in z.mods], sample=sref.left)
    rz = Zone(dict(g), [m.copy() for m in z.mods], sample=sref.right)
    lp = max(-500, min(500, int(round(pan * 5 - width * 5))))
    rp = max(-500, min(500, int(round(pan * 5 + width * 5))))
    if lp:
        lz.gens[G.pan] = lp
    if rp:
        rz.gens[G.pan] = rp
    return [lz, rz]


def _factor_globals(inst: Instrument):
    """Move generators equal in every zone into the instrument's global zone."""
    if len(inst.zones) < 2:
        return
    skip = {G.keyRange, G.velRange, G.sampleID, G.pan, G.overridingRootKey, G.startAddrsOffset,
            G.endAddrsOffset, G.startloopAddrsOffset, G.endloopAddrsOffset, G.startAddrsCoarseOffset,
            G.endAddrsCoarseOffset, G.startloopAddrsCoarseOffset, G.endloopAddrsCoarseOffset}
    first = inst.zones[0].gens
    common = {k: v for k, v in first.items() if k not in skip and all(z.gens.get(k) == v for z in inst.zones)}
    for k, v in common.items():
        inst.global_zone.gens[k] = v
        for z in inst.zones:
            del z.gens[k]
    m0 = [m.key() + (m.amount,) for m in inst.zones[0].mods]
    if m0 and all([m.key() + (m.amount,) for m in z.mods] == m0 for z in inst.zones):
        inst.global_zone.mods = [m.copy() for m in inst.zones[0].mods]
        for z in inst.zones:
            z.mods = []


def read_sfz(path: str, options: SfzImportOptions | None = None, progress: ProgressFn = no_progress) -> Bank:
    opts = options or SfzImportOptions()
    progress(0.0, f"Parsing {os.path.basename(path)}")
    p = _Parser(path, opts)
    p.parse_file(path)
    p.finish()
    base_dir = os.path.dirname(os.path.abspath(path))
    title = os.path.splitext(os.path.basename(path))[0]
    bank = Bank(info={"INAM": title[:255], "isng": "EMU8000", "ICMT": f"Imported from {os.path.basename(path)}"},
                path=path)
    conv = _Conv()

    # ---- filter regions (triggers, round robins) and group them by keyswitch
    regions: list[_Region] = []
    for r in p.regions:
        ops = r.opcodes
        trig = (ops.get("trigger") or "attack").lower()
        if trig not in ("attack", "first", "legato"):
            if not opts.include_release_triggers:
                conv.warn[f"skipped {trig}-trigger regions (SF2 has no release samples)"] += 1
                continue
        if opts.first_round_robin_only:
            lr = _f(ops, "lorand")
            if lr is not None and lr > 0.0001:
                conv.warn["skipped extra round-robin layers (lorand > 0)"] += 1
                continue
            sp = _i(ops, "seqposition")
            if sp is not None and sp > 1:
                conv.warn["skipped extra round-robin layers (seq_position > 1)"] += 1
                continue
        if not ops.get("sample"):
            conv.warn["regions without sample"] += 1
            continue
        if ops["sample"].startswith("*"):
            conv.warn[f"generated waveform {ops['sample']} not supported"] += 1
            continue
        regions.append(r)

    def sw_of(ops) -> int | None:
        for k in ("swlast", "swlolast", "swdown"):
            v = _i(ops, k)
            if v is not None:
                return v
        return None

    def label_of(ops) -> str:
        for k in ("masterlabel", "grouplabel", "regionlabel"):
            if ops.get(k):
                return ops[k].strip()
        return ""

    # Partition 1: MIDI program (loprog) - e.g. single-file multi-instrument banks.
    progs = sorted({_i(r.opcodes, "loprog") for r in regions if _i(r.opcodes, "loprog") is not None})
    prog_parts: list[int | None] = progs if len(progs) > 1 else [progs[0] if progs else None]
    # Partition 2: keyswitch articulations inside each program.
    plan: list[tuple[str, int | None, int | None, list[_Region]]] = []  # (name, program, sw, regions)
    for prog in prog_parts:
        regs = [r for r in regions if _i(r.opcodes, "loprog") in (None, prog)] if len(prog_parts) > 1 else regions
        pname = title
        if len(prog_parts) > 1:
            lab = next((label_of(r.opcodes) for r in regs
                        if _i(r.opcodes, "loprog") == prog and label_of(r.opcodes)), "")
            pname = lab or f"{title} {prog:03d}"
        sw_values = sorted({sw_of(r.opcodes) for r in regs if sw_of(r.opcodes) is not None})
        labels: dict[int, str] = {}
        sw_default = None
        for r in regs:
            sv = sw_of(r.opcodes)
            if sv is not None and sv not in labels and r.opcodes.get("swlabel"):
                labels[sv] = r.opcodes["swlabel"]
            if sw_default is None and _i(r.opcodes, "swdefault") is not None:
                sw_default = _i(r.opcodes, "swdefault")
        if sw_default not in sw_values:
            sw_default = sw_values[0] if sw_values else None
        if len(sw_values) > 1 and opts.split_keyswitches:
            arts = [sw_default] + [v for v in sw_values if v != sw_default]
        else:
            arts = [sw_default]
            if len(sw_values) > 1:
                conv.warn["keyswitch articulations other than the default were skipped"] += 1
        for sw in arts:
            name = pname
            if len(arts) > 1:
                from .units import key_name
                name = f"{pname} - {labels.get(sw) or 'KS ' + key_name(sw)}"
            plan.append((name, prog if len(prog_parts) > 1 else None, sw,
                         [r for r in regs if sw_of(r.opcodes) in (None, sw)]))

    # ---- samples
    srefs: dict[str, _SampleRef] = {}
    used_once: set[str] = set()
    missing: Counter = Counter()

    def get_sref(rel: str) -> _SampleRef | None:
        full = resolve_path(base_dir, rel)
        if full is None:
            missing[rel] += 1
            return None
        key = os.path.normcase(full)
        if key in srefs:
            return srefs[key]
        try:
            info = probe_audio(full)
        except AudioError as e:
            conv.warn[str(e)] += 1
            return None
        name = os.path.splitext(os.path.basename(full))[0]
        loop = info.loop
        lstart, lend = (loop if loop else (0, 0))
        left = Sample(name if info.channels == 1 else name + "L",
                      FileSampleData(full, 0, info.frames, info.bits), info.rate,
                      info.root_key if info.root_key is not None else 60, 0,
                      min(lstart, info.frames), min(lend, info.frames), SampleType.MONO, None,
                      os.path.basename(path))
        right = None
        if info.channels >= 2:
            right = Sample(name + "R", FileSampleData(full, 1, info.frames, info.bits), info.rate,
                           left.root_key, 0, left.loop_start, left.loop_end,
                           SampleType.RIGHT, left, os.path.basename(path))
            left.stype = SampleType.LEFT
            left.link = right
            if info.channels > 2:
                conv.warn["audio files with more than 2 channels: only the first 2 are used"] += 1
        bank.samples.append(left)
        if right is not None:
            bank.samples.append(right)
        sref = _SampleRef(left, right, loop, info.root_key)
        srefs[key] = sref
        return sref

    n = max(1, sum(len(x[3]) for x in plan))
    done = 0
    taken: set[tuple[int, int]] = set()
    for iname, prog, _sw, regs in plan:
        inst = Instrument(iname, origin=os.path.basename(path))
        for r in regs:
            done += 1
            if done % 64 == 0:
                progress(0.1 + 0.8 * done / n, f"Converting regions of {title}")
            sref = get_sref(r.opcodes["sample"])
            if sref is None:
                continue
            k = os.path.normcase(sref.left.data.path)  # type: ignore[attr-defined]
            first = k not in used_once
            used_once.add(k)
            inst.zones.extend(_region_to_zones(r.opcodes, sref, conv, first))
        _factor_globals(inst)
        if not inst.zones:
            continue
        bank.instruments.append(inst)
        bnk, pg = 0, (prog if prog is not None and 0 <= prog <= 127 else len(bank.presets) % 128)
        while (bnk, pg) in taken:
            pg += 1
            if pg > 127:
                bnk, pg = bnk + 1, 0
        taken.add((bnk, pg))
        bank.presets.append(Preset(iname, bnk, pg, Zone(), [Zone(instrument=inst)],
                                   origin=os.path.basename(path)))

    for rel, cnt in missing.items():
        bank.warnings.append(f"missing sample file: {rel} ({cnt} region(s))")
    for msg, cnt in conv.warn.items():
        bank.warnings.append(f"{msg} [{cnt}]")
    for op, cnt in p.unsupported.most_common():
        bank.warnings.append(f"unsupported opcode {op} [{cnt}]")
    for h, cnt in p.unknown_headers.items():
        bank.warnings.append(f"unknown header <{h}> [{cnt}]")
    if not bank.presets:
        raise SfzError(f"no playable regions in {os.path.basename(path)}"
                       + (f" ({len(missing)} sample file(s) missing)" if missing else ""))
    progress(1.0, "Done")
    return bank
