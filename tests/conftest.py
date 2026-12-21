import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from sfforge.core.audio import write_wav  # noqa: E402


def tone(freq: float, n: int, rate: int = 44100, amp: float = 0.5) -> np.ndarray:
    t = np.arange(n) / rate
    return amp * np.sin(2 * np.pi * freq * t)


@pytest.fixture(autouse=True)
def _isolated_settings(tmp_path_factory):
    """Keep the GUI's QSettings out of the real user profile during tests."""
    try:
        from PySide6.QtCore import QSettings
    except ImportError:
        yield
        return
    d = tmp_path_factory.mktemp("settings")
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(d))
    yield


@pytest.fixture
def sfz_library(tmp_path):
    """A small SFZ library exercising most importer features."""
    root = tmp_path / "Lib"
    smp = root / "My Samples"
    smp.mkdir(parents=True)
    # mono 16-bit with a loop in the smpl chunk
    a = (tone(261.63, 20000) * 32767).astype(np.int16)
    write_wav(str(smp / "Piano C4.wav"), [a], 44100, 16, loop=(5000, 15000), root_key=60)
    # mono 16-bit, no loop
    b = (tone(392.0, 12000) * 32767).astype(np.int16)
    write_wav(str(smp / "Piano G4.wav"), [b], 44100, 16)
    # stereo 24-bit
    l24 = (tone(440, 9000) * 8388607).astype(np.int32)
    r24 = (tone(441, 9000) * 8388607).astype(np.int32)
    write_wav(str(smp / "pad_a4.wav"), [l24, r24], 48000, 24, loop=(1000, 8000), root_key=69)
    # release / round robin / keyswitch material
    c = (tone(100, 4000) * 30000).astype(np.int16)
    write_wav(str(smp / "rel.wav"), [c], 44100, 16)
    write_wav(str(smp / "rr2.wav"), [c], 44100, 16)
    (root / "common.sfzh").write_text("<global> ampeg_release=0.5 // shared release\n", encoding="utf-8")
    (root / "piano.sfz").write_text("""
// test piano
/* block
   comment */
#define $VOL -6
<control> default_path=My Samples/
#include "common.sfzh"
<group> volume=$VOL ampeg_attack=0.01 fil_type=lpf_2p cutoff=2000 resonance=3
<region> sample=Piano C4.wav lokey=c3 hikey=e4 pitch_keycenter=c4 lovel=1 hivel=100
<region> sample=Piano C4.wav lokey=c3 hikey=e4 pitch_keycenter=c4 lovel=101 hivel=127 volume=0 tune=-10
<region> sample=Piano G4.wav lokey=f4 hikey=b5 pitch_keycenter=g4 pan=-50 loop_mode=one_shot
<region> sample=rel.wav key=50 trigger=release
<region> sample=rr2.wav key=51 lorand=0.5 hirand=1
""", encoding="utf-8")
    (root / "pad.sfz").write_text("""
<group> ampeg_attack=0.2 ampeg_sustain=50 pitchlfo_freq=5 pitchlfo_depth=20 group=3 off_by=3
<region> sample=My Samples\\pad_a4.wav lokey=0 hikey=127 pitch_keycenter=69 width=50
""", encoding="utf-8")
    (root / "ks.sfz").write_text("""
<global> sw_lokey=24 sw_hikey=25 sw_default=24
<group> sw_last=24 sw_label=Sustain
<region> sample=My Samples/Piano C4.wav lokey=36 hikey=96
<group> sw_last=25 sw_label=Staccato
<region> sample=My Samples/Piano G4.wav lokey=36 hikey=96 ampeg_release=0.05
""", encoding="utf-8")
    return root
