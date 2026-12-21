"""Bulk import: find soundfont files in folders and load them by extension."""
from __future__ import annotations

import os
from typing import Iterable

from .model import Bank, ProgressFn, no_progress
from .sf2_reader import read_sf2
from .sfz_reader import SfzImportOptions, read_sfz

SUPPORTED_EXT = (".sf2", ".sf3", ".sfz")


def scan_paths(paths: Iterable[str], recursive: bool = True) -> list[str]:
    """Expand files and folders into a sorted, de-duplicated list of .sf2/.sf3/.sfz files."""
    out: list[str] = []
    seen: set[str] = set()
    for p in paths:
        if os.path.isdir(p):
            walker = os.walk(p) if recursive else [(p, [], os.listdir(p))]
            found = []
            for root, dirs, files in walker:
                dirs.sort(key=str.lower)
                for f in files:
                    if f.lower().endswith(SUPPORTED_EXT):
                        found.append(os.path.join(root, f))
            found.sort(key=lambda x: x.lower())
            cand = found
        else:
            cand = [p]
        for c in cand:
            key = os.path.normcase(os.path.abspath(c))
            if key not in seen and c.lower().endswith(SUPPORTED_EXT):
                seen.add(key)
                out.append(c)
    return out


def load_bank(path: str, sfz_options: SfzImportOptions | None = None,
              progress: ProgressFn = no_progress) -> Bank:
    ext = os.path.splitext(path)[1].lower()
    if ext in (".sf2", ".sf3"):
        return read_sf2(path, progress)
    if ext == ".sfz":
        return read_sfz(path, sfz_options, progress)
    raise ValueError(f"unsupported file type: {path}")
