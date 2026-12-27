"""Check an installed copy of SF Forge.  Usage: test_install.py CLI GUI [SCREENSHOT.png]

Uses synthesized demo banks. Needs numpy and soundfile to make them; the installed
programs run with their own bundled copies.
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def run(*cmd) -> str:
    print("+", *cmd, flush=True)
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, timeout=180)
    print(r.stdout[-1500:], r.stderr[-1500:], flush=True)
    if r.returncode:
        sys.exit(f"FAILED with exit code {r.returncode}")
    return r.stdout


def main():
    import soundfile

    from sfforge import __version__
    from tools.demo_assets import build

    cli, gui = sys.argv[1:3]
    shot = os.path.abspath(sys.argv[3]) if len(sys.argv) > 3 else None
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp)
        demo = tmp / "demo"
        files = build(str(demo))
        # one FLAC-based SFZ, which needs the bundled libsndfile
        flac = tmp / "flac"
        flac.mkdir()
        soundfile.write(flac / "a.flac", [0.1, -0.1] * 2000, 44100)
        (flac / "Flac.sfz").write_text("<region> sample=a.flac key=60\n")

        assert "1 samples" in run(cli, "info", flac / "Flac.sfz")
        merged = tmp / "All.sf2"
        run(cli, "merge", demo, flac, "-o", merged, "-q")
        assert merged.stat().st_size > 100_000
        info = run(cli, "info", "-p", merged)
        assert "Flac" in info, "the FLAC instrument is missing from the combined bank"
        run(cli, "convert", merged, tmp / "sfz", "-q")
        assert list((tmp / "sfz").rglob("*.sfz"))

        shot = shot or str(tmp / "shot.png")
        run(gui, "--smoke-test", shot, *files, merged)
        assert os.path.getsize(shot) > 10_000
    print(f"SF Forge {__version__}: installed copy works")


if __name__ == "__main__":
    main()
