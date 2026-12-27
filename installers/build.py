"""Build the SF Forge installer for the system this runs on.

    python -m pip install -r installers/requirements-build.txt
    python installers/build.py

Results go to dist/installers/. Each system can only build its own installer.
"""
from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DIST = ROOT / "dist"
OUT = DIST / "installers"


def run(*cmd):
    print("+", *cmd, flush=True)
    subprocess.run([str(c) for c in cmd], check=True, cwd=ROOT)


def find_iscc() -> str:
    found = shutil.which("ISCC")
    if found:
        return found
    for var in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        for sub in ("Inno Setup 6", "Programs/Inno Setup 6"):
            p = Path(os.environ.get(var, "")) / sub / "ISCC.exe"
            if p.is_file():
                return str(p)
    sys.exit("Inno Setup 6 is needed to build the Windows installer: https://jrsoftware.org/isdl.php")


def main():
    version = re.search(r'__version__ = "([^"]+)"', (ROOT / "sfforge/__init__.py").read_text("utf-8")).group(1)
    OUT.mkdir(parents=True, exist_ok=True)
    run(sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--distpath", DIST,
        "--workpath", ROOT / "build" / "pyinstaller", HERE / "sfforge.spec")
    if sys.platform == "win32":
        run(find_iscc(), f"/DAppVersion={version}", f"/O{OUT}", HERE / "windows" / "sfforge.iss")
    elif sys.platform == "darwin":
        run("bash", HERE / "macos" / "make_dmg.sh", version, platform.machine())
    else:
        run("bash", HERE / "linux" / "make_packages.sh", version)
    print("\n".join(["Built:"] + [f"  {p}" for p in sorted(OUT.iterdir())]))


if __name__ == "__main__":
    main()
