"""One entry point to save a bank as SF2 (auto-split when over format limits) or SFZ."""
from __future__ import annotations

import os
from dataclasses import dataclass, field

from .merge import split_for_sf2
from .model import Bank, Preset, ProgressFn, no_progress
from .sf2_writer import Sf2WriteError, plan_sf2, write_sf2
from .sfz_writer import SfzExportOptions, write_sfz


@dataclass
class ExportOptions:
    format: str = "sf2"                 # 'sf2' or 'sfz'
    bits: int | None = None             # 16, 24, or None = keep
    auto_split: bool = True             # SF2: write several files when over the 65535 / 4 GiB limits
    sfz: SfzExportOptions = field(default_factory=SfzExportOptions)


def guess_format(path: str) -> str:
    return "sf2" if path.lower().endswith((".sf2", ".sf3")) else "sfz"


def export_bank(bank: Bank, path: str, presets: list[Preset] | None = None,
                options: ExportOptions | None = None, progress: ProgressFn = no_progress) -> list[str]:
    """Save ``bank``. For SF2, ``path`` is the .sf2 file; for SFZ it is the output folder
    (or a .sfz file name for single-file layouts, whose folder is then used).
    Returns the files written."""
    opts = options or ExportOptions(format=guess_format(path))
    if opts.format == "sf2":
        if not path.lower().endswith(".sf2"):
            path += ".sf2"
        bits = opts.bits
        if bits is None:
            src = bank.used_samples(presets) if presets is not None else bank.samples
            n24 = sum(1 for s in src if s.data.bits == 24)
            bits = 24 if n24 else 16
            if 0 < n24 < len(src):
                bank.warnings.append(f"{n24} of {len(src)} samples are 24-bit, so the SF2 is written as "
                                     "24-bit (sm24); choose 16-bit output for a smaller, more compatible file")
        limits = plan_sf2(bank, presets, bits)[-1]
        if not limits.problems():
            write_sf2(bank, path, presets, bits, progress)
            return [path]
        if not opts.auto_split:
            raise Sf2WriteError("; ".join(limits.problems()) + " - enable auto-split or export as SFZ")
        parts = split_for_sf2(bank, presets)
        stem = os.path.splitext(path)[0]
        files = []
        for i, part in enumerate(parts, 1):
            pth = f"{stem}_part{i}.sf2"

            def sub(f, msg, i=i):
                progress((i - 1 + f) / len(parts), f"Part {i}/{len(parts)}: {msg}")
            write_sf2(bank, pth, part, bits, sub)
            files.append(pth)
        bank.warnings.append(f"SF2 limits exceeded; wrote {len(parts)} files: " +
                             ", ".join(os.path.basename(f) for f in files))
        return files
    # sfz
    out_dir = path
    sfz_opts = opts.sfz
    if opts.bits is not None:
        sfz_opts.bits = opts.bits
    if path.lower().endswith(".sfz"):
        out_dir = os.path.dirname(path) or "."
        if sfz_opts.layout == "folder":
            sfz_opts.layout = "single-programs"
        sfz_opts.file_name = os.path.basename(path)
    return write_sfz(bank, out_dir, presets, sfz_opts, progress)
