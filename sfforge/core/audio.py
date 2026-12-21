"""Audio file I/O for SFZ samples.

WAV is parsed natively (PCM 8/16/24/32-bit, float 32/64, WAVE_FORMAT_EXTENSIBLE) so the
``smpl`` chunk (root key, fine tune, loop points) is read too. Other formats (FLAC, OGG,
AIFF...) go through the optional ``soundfile`` package.
"""
from __future__ import annotations

import os
import struct
from dataclasses import dataclass
from functools import lru_cache

import numpy as np


@dataclass
class AudioInfo:
    frames: int
    channels: int
    rate: int
    bits: int
    loop: tuple[int, int] | None = None   # inclusive start, exclusive end
    root_key: int | None = None
    fine_tune: int = 0                     # cents


@dataclass
class AudioFile:
    data: np.ndarray        # float32, shape (frames, channels), range [-1, 1)
    info: AudioInfo


class AudioError(Exception):
    pass


def _parse_wav(path: str, want_data: bool):
    with open(path, "rb") as f:
        head = f.read(12)
        if len(head) < 12 or head[:4] not in (b"RIFF", b"RF64") or head[8:12] != b"WAVE":
            raise AudioError(f"not a WAV file: {path}")
        fmt = None
        data_pos = data_len = None
        loop = None
        root = None
        fine = 0
        while True:
            ch = f.read(8)
            if len(ch) < 8:
                break
            cid, size = ch[:4], struct.unpack("<I", ch[4:])[0]
            pos = f.tell()
            if cid == b"fmt ":
                fmt = f.read(min(size, 40))
            elif cid == b"data":
                data_pos, data_len = pos, size
                if size == 0xFFFFFFFF:  # unfinished / RF64: data runs to end of file
                    data_len = os.path.getsize(path) - pos
            elif cid == b"smpl" and size >= 36:
                b = f.read(size)
                (_m, _p, _period, unity, pfrac, _fmt, _off, nloops, _sd) = struct.unpack("<9I", b[:36])
                root = unity if unity <= 127 else None
                # pitch fraction is a fraction of a semitone (0x80000000 = 50 cents)
                fine = int(round(pfrac / 4294967296.0 * 100)) if pfrac else 0
                if nloops >= 1 and len(b) >= 60:
                    (_cue, _typ, ls, le, _frac, _cnt) = struct.unpack("<6I", b[36:60])
                    if le > ls:
                        loop = (ls, le + 1)  # smpl chunk end is inclusive
            f.seek(pos + size + (size & 1))
        if fmt is None or data_pos is None:
            raise AudioError(f"WAV file without fmt/data chunk: {path}")
        tag, channels, rate, _brate, align, bits = struct.unpack("<HHIIHH", fmt[:16])
        if tag == 0xFFFE and len(fmt) >= 26:
            tag = struct.unpack("<H", fmt[24:26])[0]
        if channels == 0 or align == 0:
            raise AudioError(f"bad WAV header: {path}")
        frames = data_len // align
        info = AudioInfo(frames, channels, rate, bits, loop, root, fine)
        if not want_data:
            return info, None
        f.seek(data_pos)
        raw = f.read(frames * align)
    frames = len(raw) // align
    info.frames = frames
    raw = raw[: frames * align]
    width = align // channels
    if tag == 3:  # IEEE float
        dt = "<f4" if width == 4 else "<f8"
        a = np.frombuffer(raw, dtype=dt).astype(np.float32)
    elif tag == 1:
        if width == 1:
            a = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
        elif width == 2:
            a = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
        elif width == 3:
            b = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3).astype(np.int32)
            v = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
            v = np.where(v & 0x800000, v - 0x1000000, v)
            a = v.astype(np.float32) / 8388608.0
        elif width == 4:
            a = (np.frombuffer(raw, dtype="<i4").astype(np.float64) / 2147483648.0).astype(np.float32)
        else:
            raise AudioError(f"unsupported WAV sample width {width}: {path}")
    else:
        raise AudioError(f"unsupported WAV format tag {tag}: {path}")
    return info, a.reshape(-1, channels)


def probe_audio(path: str) -> AudioInfo:
    if path.lower().endswith((".wav", ".wave")):
        try:
            return _parse_wav(path, want_data=False)[0]
        except AudioError:
            pass
    try:
        import soundfile as sf
    except ImportError as e:
        raise AudioError(f"reading {os.path.splitext(path)[1]} files needs the 'soundfile' package") from e
    try:
        i = sf.info(path)
    except Exception as e:  # noqa: BLE001 - libsndfile raises RuntimeError / LibsndfileError
        raise AudioError(f"cannot read {path}: {e}") from e
    sub = (i.subtype or "").upper()
    bits = 24 if ("24" in sub or "32" in sub or "FLOAT" in sub or "DOUBLE" in sub) else 16
    return AudioInfo(i.frames, i.channels, i.samplerate, bits)


@lru_cache(maxsize=4)
def _read_cached(path: str, mtime: float) -> AudioFile:
    if path.lower().endswith((".wav", ".wave")):
        try:
            info, data = _parse_wav(path, want_data=True)
            return AudioFile(data, info)
        except AudioError:
            pass
    try:
        import soundfile as sf
    except ImportError as e:
        raise AudioError(f"reading {os.path.splitext(path)[1]} files needs the 'soundfile' package") from e
    try:
        data, rate = sf.read(path, dtype="float32", always_2d=True)
    except Exception as e:  # noqa: BLE001
        raise AudioError(f"cannot read {path}: {e}") from e
    info = probe_audio(path)
    info.frames, info.rate = len(data), rate
    return AudioFile(data, info)


def read_audio(path: str) -> AudioFile:
    """Read a whole audio file as float32 (frames, channels). Cached for stereo pairs."""
    try:
        mtime = os.path.getmtime(path)
    except OSError as e:
        raise AudioError(f"file not found: {path}") from e
    return _read_cached(os.path.abspath(path), mtime)


def write_wav(path: str, channels: list[np.ndarray], rate: int, bits: int = 16,
              loop: tuple[int, int] | None = None, root_key: int | None = None, fine_tune: int = 0):
    """Write int16 (bits=16) or int32 24-bit-range (bits=24) channel arrays to a WAV file.

    A ``smpl`` chunk is added with root key, tuning and loop (end exclusive) so samplers
    that read WAV metadata pick up the loop too.
    """
    n = min(len(c) for c in channels)
    nch = len(channels)
    if bits == 16:
        inter = np.empty((n, nch), dtype="<i2")
        for i, c in enumerate(channels):
            inter[:, i] = c[:n].astype(np.int16) if c.dtype == np.int16 else (c[:n] >> 8).astype(np.int16)
        raw = inter.tobytes()
        width = 2
    else:
        inter = np.empty((n, nch), dtype=np.int32)
        for i, c in enumerate(channels):
            inter[:, i] = (c[:n].astype(np.int32) << 8) if c.dtype == np.int16 else c[:n]
        b = inter.reshape(-1).astype("<i4").view(np.uint8).reshape(-1, 4)[:, :3]
        raw = np.ascontiguousarray(b).tobytes()
        width = 3
    align = width * nch
    fmt = struct.pack("<HHIIHH", 1, nch, rate, rate * align, align, width * 8)
    chunks = [b"fmt " + struct.pack("<I", len(fmt)) + fmt]
    if loop is not None or root_key is not None:
        unity = root_key if root_key is not None else 60
        frac = int(round(max(0, min(99, fine_tune)) / 100.0 * 4294967296.0)) & 0xFFFFFFFF
        period = int(round(1e9 / rate))
        loops = b""
        nloops = 0
        if loop is not None and loop[1] > loop[0]:
            nloops = 1
            loops = struct.pack("<6I", 0, 0, loop[0], loop[1] - 1, 0, 0)
        smpl = struct.pack("<9I", 0, 0, period, unity, frac, 0, 0, nloops, 0) + loops
        chunks.append(b"smpl" + struct.pack("<I", len(smpl)) + smpl)
    data_hdr = b"data" + struct.pack("<I", len(raw))
    pad = b"\x00" if len(raw) & 1 else b""
    body = b"WAVE" + b"".join(chunks) + data_hdr + raw + pad
    with open(path, "wb") as f:
        f.write(b"RIFF" + struct.pack("<I", len(body)) + body)


def to_int_pcm(x: np.ndarray, bits: int) -> np.ndarray:
    """float [-1,1) -> int16 or 24-bit int32."""
    if bits == 16:
        return np.clip(np.round(x * 32768.0), -32768, 32767).astype(np.int16)
    return np.clip(np.round(x * 8388608.0), -8388608, 8388607).astype(np.int32)
