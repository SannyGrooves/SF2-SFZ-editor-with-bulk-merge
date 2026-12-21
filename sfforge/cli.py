"""Command line interface.

    sfforge info  FILE...
    sfforge convert IN OUT [--layout L] [--bits 16|24]
    sfforge merge  IN... -o OUT [--numbering N] [--layout L] [--no-dedupe] ...
    sfforge gui   [FILE...]

OUT ending in .sf2 writes a SoundFont 2 bank; anything else (a folder, or a .sfz file)
writes SFZ.
"""
from __future__ import annotations

import argparse
import os
import sys
import time

from .core.export import ExportOptions, export_bank, guess_format
from .core.importer import load_bank, scan_paths
from .core.merge import NUMBERING, MergeOptions, MergeSource, merge_banks
from .core.sfz_reader import SfzImportOptions
from .core.sfz_writer import LAYOUTS, SfzExportOptions


def _progress(quiet: bool):
    last = [0.0]

    def fn(frac: float, msg: str):
        if quiet:
            return
        now = time.time()
        if now - last[0] > 0.25 or frac >= 1.0:
            last[0] = now
            sys.stderr.write(f"\r[{int(frac * 100):3d}%] {msg[:70]:<70}")
            sys.stderr.flush()
            if frac >= 1.0:
                sys.stderr.write("\r" + " " * 80 + "\r")
    return fn


def _sfz_import_opts(a) -> SfzImportOptions:
    return SfzImportOptions(split_keyswitches=not a.no_keyswitch_split,
                            include_release_triggers=a.release_triggers,
                            first_round_robin_only=not a.all_round_robins)


def _export_opts(a, out: str) -> ExportOptions:
    fmt = a.format or guess_format(out)
    return ExportOptions(format=fmt, bits=a.bits, auto_split=not a.no_split,
                         sfz=SfzExportOptions(layout=a.layout, bits=a.bits, keyswitch_start=a.keyswitch_start))


def cmd_info(a) -> int:
    rc = 0
    for path in scan_paths(a.files, recursive=a.recursive):
        try:
            b = load_bank(path, _sfz_import_opts(a))
        except Exception as e:  # noqa: BLE001
            print(f"{path}: ERROR {e}")
            rc = 1
            continue
        st = b.stats()
        bits = {s.data.bits for s in b.samples}
        print(f"{path}\n  name: {b.name}   version {b.version[0]}.{b.version[1]:02d}   "
              f"{st['presets']} presets, {st['instruments']} instruments, {st['samples']} samples "
              f"({'/'.join(str(x) for x in sorted(bits))}-bit)")
        if a.presets:
            for p in sorted(b.presets, key=lambda p: (p.bank, p.program)):
                print(f"    {p.bank:3d}:{p.program:3d}  {p.name}")
        for w in b.warnings:
            print(f"  ! {w}")
    return rc


def cmd_convert(a) -> int:
    b = load_bank(a.input, _sfz_import_opts(a), _progress(a.quiet))
    files = export_bank(b, a.output, None, _export_opts(a, a.output), _progress(a.quiet))
    for w in b.warnings:
        print(f"! {w}")
    print("wrote:\n  " + "\n  ".join(files))
    return 0


def cmd_merge(a) -> int:
    files = scan_paths(a.inputs, recursive=not a.no_recursive)
    if not files:
        print("no .sf2/.sf3/.sfz files found", file=sys.stderr)
        return 2
    sources = []
    failed = 0
    for i, f in enumerate(files, 1):
        if not a.quiet:
            sys.stderr.write(f"\rLoading {i}/{len(files)}: {os.path.basename(f)[:60]:<60}")
        try:
            b = load_bank(f, _sfz_import_opts(a))
        except Exception as e:  # noqa: BLE001 - keep going with the other files
            print(f"\n! skipped {f}: {e}", file=sys.stderr)
            failed += 1
            continue
        for w in b.warnings:
            if a.verbose:
                print(f"\n  {os.path.basename(f)}: {w}", file=sys.stderr)
        sources.append(MergeSource(b, None, os.path.basename(f)))
    if not a.quiet:
        sys.stderr.write("\n")
    name = a.name or os.path.splitext(os.path.basename(a.output.rstrip("/\\")))[0] or "Merged bank"
    res = merge_banks(sources, MergeOptions(numbering=a.numbering, start_bank=a.start_bank,
                                            keep_drums=not a.no_drum_bank, dedupe_samples=not a.no_dedupe,
                                            dedupe_instruments=not a.no_dedupe, prefix_names=a.prefix_names,
                                            bank_name=name, optimize=not a.no_optimize), _progress(a.quiet))
    out = export_bank(res.bank, a.output, None, _export_opts(a, a.output), _progress(a.quiet))
    lines = list(res.report)
    if failed:
        lines.append(f"{failed} file(s) could not be loaded")
    lines += [f"{lbl}: '{nm}' {ob}:{op} -> {nb}:{np_}" for lbl, nm, (ob, op), (nb, np_) in res.moves] if a.verbose else []
    lines += res.bank.warnings
    for line in lines:
        print(line)
    if a.report:
        with open(a.report, "w", encoding="utf-8") as f:
            f.write("\n".join(res.report) + "\n\nPreset map (bank:program  name  <- source file)\n")
            for p in res.bank.presets:
                f.write(f"{p.bank:3d}:{p.program:3d}  {p.name:<22} <- {p.origin}\n")
            f.write("\n".join(res.bank.warnings) + "\n")
    print("wrote:\n  " + "\n  ".join(out))
    return 0


def cmd_gui(a) -> int:
    from .gui.app import main as gui_main
    return gui_main(a.files)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="sfforge", description="SF2/SFZ editor and bulk bank combiner")
    sub = ap.add_subparsers(dest="cmd")

    def import_flags(p):
        p.add_argument("--no-keyswitch-split", action="store_true",
                       help="SFZ import: keep only the default keyswitch articulation")
        p.add_argument("--release-triggers", action="store_true",
                       help="SFZ import: also import trigger=release regions")
        p.add_argument("--all-round-robins", action="store_true",
                       help="SFZ import: keep every round-robin layer (they will all sound at once in SF2)")

    def export_flags(p):
        p.add_argument("--format", choices=["sf2", "sfz"], help="force output format (default: from OUT)")
        p.add_argument("--layout", choices=LAYOUTS, default="folder",
                       help="SFZ output: folder (one .sfz per preset), single-programs, single-keyswitch")
        p.add_argument("--keyswitch-start", type=int, default=0, help="first keyswitch key for single-keyswitch")
        p.add_argument("--bits", type=int, choices=[16, 24], help="sample resolution (default: keep)")
        p.add_argument("--no-split", action="store_true", help="SF2: fail instead of splitting over format limits")
        p.add_argument("-q", "--quiet", action="store_true")

    p = sub.add_parser("info", help="show what is in soundfont files")
    p.add_argument("files", nargs="+")
    p.add_argument("-r", "--recursive", action="store_true")
    p.add_argument("-p", "--presets", action="store_true", help="list presets")
    import_flags(p)
    p.set_defaults(fn=cmd_info)

    p = sub.add_parser("convert", help="convert one file SF2 <-> SFZ")
    p.add_argument("input")
    p.add_argument("output")
    import_flags(p)
    export_flags(p)
    p.set_defaults(fn=cmd_convert)

    p = sub.add_parser("merge", help="combine many SF2/SFZ files (or folders) into one bank")
    p.add_argument("inputs", nargs="+", help="files and/or folders (folders are searched recursively)")
    p.add_argument("-o", "--output", required=True, help="out.sf2, out.sfz, or an output folder (SFZ)")
    p.add_argument("--name", help="bank name (default: output file name)")
    p.add_argument("--numbering", choices=NUMBERING, default="per-file-bank")
    p.add_argument("--start-bank", type=int, default=0)
    p.add_argument("--no-drum-bank", action="store_true", help="treat bank 128 like any other bank")
    p.add_argument("--no-dedupe", action="store_true", help="do not merge identical samples/instruments")
    p.add_argument("--prefix-names", action="store_true", help="prefix preset names with the source file name")
    p.add_argument("--no-optimize", action="store_true",
                   help="keep redundant generators (by default they are removed losslessly)")
    p.add_argument("--no-recursive", action="store_true")
    p.add_argument("--report", help="write a text report of the merge (preset map, warnings)")
    p.add_argument("-v", "--verbose", action="store_true")
    import_flags(p)
    export_flags(p)
    p.set_defaults(fn=cmd_merge)

    p = sub.add_parser("gui", help="open the editor")
    p.add_argument("files", nargs="*")
    p.set_defaults(fn=cmd_gui)
    return ap


def main(argv: list[str] | None = None) -> int:
    ap = build_parser()
    a = ap.parse_args(argv)
    if not getattr(a, "cmd", None):
        return cmd_gui(argparse.Namespace(files=[]))
    try:
        return a.fn(a)
    except KeyboardInterrupt:
        return 130
    except Exception as e:  # noqa: BLE001 - top-level: print a clean error
        print(f"error: {e}", file=sys.stderr)
        if os.environ.get("SFFORGE_DEBUG"):
            raise
        return 1


if __name__ == "__main__":
    sys.exit(main())
