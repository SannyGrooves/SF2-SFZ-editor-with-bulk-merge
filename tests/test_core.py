import os

import numpy as np
import pytest

from sfforge.core.export import ExportOptions, export_bank
from sfforge.core.generators import G, SampleType, range_pack, range_unpack
from sfforge.core.importer import scan_paths
from sfforge.core.merge import MergeOptions, MergeSource, merge_banks, split_for_sf2
from sfforge.core.model import Bank, Instrument, Preset, Sample, ArraySampleData, Zone, Sf2SampleData
from sfforge.core.sf2_reader import read_sf2
from sfforge.core.sf2_writer import write_sf2, plan_sf2
from sfforge.core.sfz_reader import read_sfz
from sfforge.core.sfz_writer import SfzExportOptions, write_sfz
from sfforge.core import units


@pytest.fixture(autouse=True)
def _release_maps():
    yield
    Sf2SampleData.release_all()


def test_units_roundtrip():
    assert units.parse_key("c4") == 60
    assert units.parse_key("C#4") == 61
    assert units.parse_key("db4") == 61
    assert units.parse_key("c-1") == 0
    assert units.key_name(60) == "C4"
    for s in (0.01, 0.5, 2.0, 10.0):
        assert abs(units.tc_to_seconds(units.seconds_to_tc(s)) - s) / s < 0.001
    assert units.seconds_to_tc(0) == -12000
    assert abs(units.abscent_to_hz(units.hz_to_abscent(2000)) - 2000) < 1
    assert units.percent_to_sustain_cb(50) == 60
    assert units.db_to_atten_cb(6) == 150
    assert units.parse_gen(G.keyRange, "C3-E4") == range_pack(48, 64)
    assert units.parse_gen(G.attackVolEnv, "1.000 s") == 0
    assert units.parse_gen(G.initialAttenuation, units.format_gen(G.initialAttenuation, 150)) == 150


def test_sfz_import(sfz_library):
    b = read_sfz(str(sfz_library / "piano.sfz"))
    assert len(b.presets) == 1 and len(b.instruments) == 1
    inst = b.instruments[0]
    # release + round robin regions skipped, two velocity layers + one upper region kept
    assert len(inst.zones) == 3
    names = sorted(s.name for s in b.samples)
    assert names == ["Piano C4", "Piano G4"]
    z0, z1, z2 = inst.zones
    assert z0.key_range == (48, 64) and z0.vel_range == (1, 100)
    assert z1.vel_range == (101, 127)
    # shared generators moved to the global zone: attack, filter, release from #include
    gz = inst.global_zone.gens
    assert gz[G.attackVolEnv] == units.seconds_to_tc(0.01)
    assert gz[G.initialFilterFc] == units.hz_to_abscent(2000)
    assert gz[G.initialFilterQ] == 30
    # release from the #included <global>; the one_shot region gets a long release instead
    assert z0.gens[G.releaseVolEnv] == units.seconds_to_tc(0.5)
    # volume=$VOL (-6 dB) -> 150 cB; the second layer overrides volume=0
    assert z0.gens[G.initialAttenuation] == 150
    assert G.initialAttenuation not in z1.gens
    assert z1.gens[G.fineTune] == -10
    assert z2.gens[G.pan] == -250
    assert z2.gens[G.releaseVolEnv] == 8000  # one_shot
    c4 = next(s for s in b.samples if s.name == "Piano C4")
    assert (c4.loop_start, c4.loop_end) == (5000, 15000)
    assert z0.gens.get(G.sampleModes, inst.global_zone.gens.get(G.sampleModes)) == 1
    assert any("release" in w for w in b.warnings)
    assert any("round-robin" in w for w in b.warnings)


def test_sfz_stereo_24bit(sfz_library):
    b = read_sfz(str(sfz_library / "pad.sfz"))
    assert len(b.samples) == 2
    l, r = b.samples
    assert l.stype == SampleType.LEFT and r.stype == SampleType.RIGHT and l.link is r and r.link is l
    assert l.data.bits == 24 and l.rate == 48000 and l.root_key == 69
    zl, zr = b.instruments[0].zones
    assert zl.gens[G.pan] == -250 and zr.gens[G.pan] == 250  # width=50
    g = b.instruments[0].global_zone.gens
    assert g[G.exclusiveClass] == 3
    assert g[G.vibLfoToPitch] == 20
    assert g[G.sustainVolEnv] == units.percent_to_sustain_cb(50)


def test_sfz_keyswitch_split(sfz_library):
    b = read_sfz(str(sfz_library / "ks.sfz"))
    assert [p.name for p in b.presets] == ["ks - Sustain", "ks - Staccato"]
    assert [p.program for p in b.presets] == [0, 1]


def test_sf2_roundtrip_from_sfz(sfz_library, tmp_path):
    b = read_sfz(str(sfz_library / "pad.sfz"))
    out = tmp_path / "pad.sf2"
    write_sf2(b, str(out))
    b2 = read_sf2(str(out))
    assert b2.version == (2, 4)  # 24-bit samples kept with sm24
    assert np.array_equal(b.samples[0].data.load(), b2.samples[0].data.load())
    assert np.array_equal(b.samples[1].data.load(), b2.samples[1].data.load())
    assert b2.samples[0].link is b2.samples[1]
    assert b2.instruments[0].global_zone.gens == b.instruments[0].global_zone.gens
    # 16-bit forced
    write_sf2(b, str(tmp_path / "pad16.sf2"), bits=16)
    b3 = read_sf2(str(tmp_path / "pad16.sf2"))
    assert b3.version == (2, 1)
    assert np.array_equal(b3.samples[0].data.load(), b.samples[0].data.as16())


def test_sfz_export_and_reimport(sfz_library, tmp_path):
    b = read_sfz(str(sfz_library / "piano.sfz"))
    files = write_sfz(b, str(tmp_path / "out"))
    assert len(files) == 1 and files[0].endswith(".sfz")
    text = open(files[0], encoding="utf-8").read()
    assert "<region>" in text and "default_path=samples/" in text
    b2 = read_sfz(files[0])
    z_a = b.instruments[0].zones
    z_b = b2.instruments[0].zones
    assert len(z_a) == len(z_b)
    for x, y in zip(z_a, z_b):
        assert x.key_range == y.key_range and x.vel_range == y.vel_range
    ga = {**b.instruments[0].global_zone.gens}
    gb = {**b2.instruments[0].global_zone.gens}
    for k in (G.attackVolEnv, G.initialFilterFc, G.initialFilterQ):
        assert abs(ga[k] - gb[k]) <= 2, k


def test_stereo_pair_exported_as_one_region(sfz_library, tmp_path):
    b = read_sfz(str(sfz_library / "pad.sfz"))
    files = write_sfz(b, str(tmp_path / "o"))
    text = open(files[0], encoding="utf-8").read()
    assert text.count("<region>") == 1
    assert "width=50" in text
    wavs = os.listdir(tmp_path / "o" / "samples")
    assert len(wavs) == 1
    b2 = read_sfz(files[0])
    assert len(b2.samples) == 2 and b2.samples[0].data.bits == 24


def test_single_file_layouts(sfz_library, tmp_path):
    banks = [read_sfz(str(sfz_library / f)) for f in ("piano.sfz", "pad.sfz", "ks.sfz")]
    res = merge_banks([MergeSource(x, None, os.path.basename(x.path)) for x in banks],
                      MergeOptions(numbering="sequential"))
    m = res.bank
    assert len(m.presets) == 4
    assert sorted((p.bank, p.program) for p in m.presets) == [(0, 0), (0, 1), (0, 2), (0, 3)]
    f = write_sfz(m, str(tmp_path / "prog"), options=SfzExportOptions(layout="single-programs"))
    t = open(f[0], encoding="utf-8").read()
    assert t.count("<master>") == 4 and "loprog=3 hiprog=3" in t
    back = read_sfz(f[0])  # program-split re-import: one preset per <master>
    assert [p.program for p in back.presets] == [0, 1, 2, 3]
    assert [p.name for p in back.presets] == [p.name for p in m.presets]
    f = write_sfz(m, str(tmp_path / "ks"), options=SfzExportOptions(layout="single-keyswitch", keyswitch_start=12))
    t = open(f[0], encoding="utf-8").read()
    assert "sw_lokey=12 sw_hikey=15" in t and "sw_last=15" in t
    back = read_sfz(f[0])
    assert len(back.presets) == 4


def _mk_bank(name, n_presets, bank_no=0, shared=None):
    b = Bank(info={"INAM": name})
    data = shared if shared is not None else ArraySampleData((np.arange(1000) % 200 - 100).astype(np.int16))
    s = Sample(f"{name} smp", data, 44100, 60, 0, 100, 900)
    b.samples.append(s)
    inst = Instrument(f"{name} inst", Zone(), [Zone({G.attackVolEnv: -1200}, sample=s)])
    b.instruments.append(inst)
    for i in range(n_presets):
        b.presets.append(Preset(f"{name} {i}", bank_no, i, Zone(), [Zone(instrument=inst)]))
    return b


def test_merge_numbering_and_dedupe():
    shared = ArraySampleData((np.arange(1000) % 200 - 100).astype(np.int16))
    a = _mk_bank("A", 3, shared=shared)
    b = _mk_bank("B", 2, shared=shared)
    d = _mk_bank("D", 1, bank_no=128)
    r = merge_banks([MergeSource(a, label="a.sf2"), MergeSource(b, label="b.sf2"), MergeSource(d, label="d.sf2")],
                    MergeOptions(numbering="keep"))
    slots = [(p.bank, p.program) for p in r.bank.presets]
    assert len(set(slots)) == len(slots) == 6
    assert (128, 0) in slots
    assert len(r.bank.samples) == 1          # identical PCM stored once
    assert len(r.bank.instruments) == 1      # identical instruments stored once
    r = merge_banks([MergeSource(a, label="a"), MergeSource(b, label="b"), MergeSource(d, label="d")],
                    MergeOptions(numbering="per-file-bank", dedupe_samples=False, dedupe_instruments=False))
    assert sorted({p.bank for p in r.bank.presets}) == [0, 1, 128]
    assert len(r.bank.samples) == 3
    r = merge_banks([MergeSource(a, [a.presets[1]], "a")], MergeOptions())
    assert [p.name for p in r.bank.presets] == ["A 1"]


def test_split_for_sf2_limits():
    b = Bank(info={"INAM": "big"})
    s = Sample("s", ArraySampleData(np.zeros(10, np.int16)))
    b.samples.append(s)
    for i in range(300):
        inst = Instrument(f"i{i}", Zone(), [Zone({G.pan: k, G.attackVolEnv: 1, G.decayVolEnv: 2}, sample=s)
                                            for k in range(100)])
        b.instruments.append(inst)
        b.presets.append(Preset(f"p{i}", i // 128, i % 128, Zone(), [Zone(instrument=inst)]))
    lim = plan_sf2(b)[-1]
    assert lim.problems()  # 300 * 100 * 4 generators > 65535
    parts = split_for_sf2(b)
    assert len(parts) >= 2 and sum(len(p) for p in parts) == 300
    for part in parts:
        assert not plan_sf2(b, part)[-1].problems()


def test_export_auto_split(tmp_path):
    b = Bank(info={"INAM": "big"})
    s = Sample("s", ArraySampleData(np.zeros(10, np.int16)))
    b.samples.append(s)
    for i in range(200):
        inst = Instrument(f"i{i}", Zone(), [Zone({G.pan: k, G.attackVolEnv: 1, G.decayVolEnv: 2}, sample=s)
                                            for k in range(100)])
        b.instruments.append(inst)
        b.presets.append(Preset(f"p{i}", i // 128, i % 128, Zone(), [Zone(instrument=inst)]))
    files = export_bank(b, str(tmp_path / "big.sf2"), options=ExportOptions(format="sf2"))
    assert len(files) >= 2
    total = sum(len(read_sf2(f).presets) for f in files)
    assert total == 200


def test_scan_paths(sfz_library):
    found = scan_paths([str(sfz_library)])
    assert [os.path.basename(f) for f in found] == ["ks.sfz", "pad.sfz", "piano.sfz"]


def test_overwrite_source_sf2(sfz_library, tmp_path):
    b = read_sfz(str(sfz_library / "piano.sfz"))
    p = tmp_path / "x.sf2"
    write_sf2(b, str(p))
    b2 = read_sf2(str(p))
    before = b2.samples[0].data.load().copy()
    b2.samples[0].data.load()  # map the file
    b2.presets[0].name = "Renamed"
    write_sf2(b2, str(p))      # save over the file the samples are mapped from
    b3 = read_sf2(str(p))
    assert b3.presets[0].name == "Renamed"
    assert np.array_equal(b3.samples[0].data.load(), before)
    assert np.array_equal(b2.samples[0].data.load(), before)  # bank still usable after save


def test_bank_clone_independent(sfz_library):
    b = read_sfz(str(sfz_library / "pad.sfz"))
    c = b.clone()
    c.instruments[0].zones[0].gens[G.pan] = 0
    c.samples[0].name = "x"
    assert b.instruments[0].zones[0].gens[G.pan] == -250
    assert b.samples[0].name != "x"
    assert c.samples[0].link is c.samples[1]
    assert c.instruments[0].zones[0].sample is c.samples[0]
    assert c.presets[0].zones[0].instrument is c.instruments[0]


def test_ranges():
    assert range_unpack(range_pack(10, 20)) == (10, 20)


def test_optimize_is_lossless(sfz_library):
    from sfforge.core.optimize import optimize_bank
    from sfforge.core.sfz_writer import resolve_preset
    banks = [read_sfz(str(sfz_library / f)) for f in ("piano.sfz", "pad.sfz", "ks.sfz")]
    m = merge_banks([MergeSource(b) for b in banks], MergeOptions(optimize=False)).bank
    # add redundancy: default values and values equal to the global zone
    inst = m.instruments[0]
    for z in inst.zones:
        z.gens[G.scaleTuning] = 100
        z.gens[G.attackVolEnv] = inst.global_zone.gens.get(G.attackVolEnv, -12000)
    def snap():
        return [[(id(z.sample), z.key, z.vel, z.gens) for _, _, zs in resolve_preset(p) for z in zs] for p in m.presets]
    before = snap()
    saved = optimize_bank(m)
    assert saved > 0
    assert snap() == before
