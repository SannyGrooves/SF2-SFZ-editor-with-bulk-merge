"""Lossless generator optimization.

The SF2 format addresses generators with 16-bit indices, so one file holds at most
65,535 instrument generators. Big merged banks hit that limit long before 4 GB. This pass
shrinks the generator lists without changing how anything sounds:

* zone values equal to what the zone would inherit anyway (global zone or default) are
  dropped;
* for every generator, the value most zones use becomes the global value (the "mode"),
  and only the zones that differ keep an explicit value - when that is fewer records.
"""
from __future__ import annotations

from collections import Counter

from .generators import G, default
from .model import Bank, Instrument, Preset

_SKIP = {G.keyRange, G.velRange, G.instrument, G.sampleID}


def _optimize_owner(owner: Instrument | Preset, preset_level: bool) -> int:
    """Returns the number of generator records saved."""
    glob = owner.global_zone.gens
    zones = owner.zones
    before = len(glob) + sum(len(z.gens) for z in zones)

    def dflt(g: int) -> int:
        return 0 if preset_level else default(G(g))

    # 1) global values equal to the default are useless
    for g in [g for g in glob if g not in _SKIP and glob[g] == dflt(g)]:
        del glob[g]
    # 2) zone values equal to what they inherit are useless
    for z in zones:
        for g in [g for g in z.gens if g not in _SKIP and z.gens[g] == glob.get(g, dflt(g))]:
            del z.gens[g]
    # 3) move the most common value of each generator into the global zone
    if len(zones) >= 2:
        gens = {g for z in zones for g in z.gens} | set(glob)
        for g in gens - _SKIP:
            eff = [z.gens.get(g, glob.get(g, dflt(g))) for z in zones]
            mode, _n = Counter(eff).most_common(1)[0]
            cur = sum(1 for z in zones if g in z.gens) + (1 if g in glob else 0)
            new = sum(1 for e in eff if e != mode) + (0 if mode == dflt(g) else 1)
            if new >= cur:
                continue
            if mode == dflt(g):
                glob.pop(g, None)
            else:
                glob[g] = mode
            for z, e in zip(zones, eff):
                if e == mode:
                    z.gens.pop(g, None)
                else:
                    z.gens[g] = e
    return before - (len(glob) + sum(len(z.gens) for z in zones))


def optimize_bank(bank: Bank) -> int:
    """Optimize every instrument and preset in place; returns generator records saved."""
    saved = 0
    for inst in bank.instruments:
        saved += _optimize_owner(inst, False)
    for p in bank.presets:
        saved += _optimize_owner(p, True)
    return saved
