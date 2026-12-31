"""Ses modelinin hazır kopyası: küçük, sahte bir model dosyasıyla."""
import struct

import numpy as np
import pytest

from dexstant import fast_voice


def _text(s):
    return struct.pack("<H", len(s) + 1) + s.encode() + b"\0"


def _var(name, v, code):
    return _text(name) + struct.pack(f"<B{v.ndim}IBI", v.ndim, *v.shape, code, v.nbytes) + v.tobytes()


W = np.array([[1, -2, .5], [0, 0, 0]], np.float16)


@pytest.fixture
def source(tmp_path, monkeypatch):
    monkeypatch.setattr(fast_voice, "STORE", tmp_path / "ses")
    monkeypatch.setattr(fast_voice, "ROOM", 0)
    folder = tmp_path / "model"
    folder.mkdir()
    (folder / "config.json").write_text("{}")
    (folder / "model.bin").write_bytes(struct.pack("<I", 6) + _text("WhisperSpec") + struct.pack("<II", 3, 2) + _var("a/weight", W, 4) + _var("a/bias", W[0], 4)
                                       + struct.pack("<I", 1) + _text("b/weight") + _text("a/weight"))
    return folder


def test_copy_is_made_once_and_keeps_the_numbers(source):
    assert fast_voice.ready(str(source)) is None and fast_voice.make(str(source))
    folder = fast_voice.ready(str(source))
    raw = open(folder + "/model.bin", "rb").read()
    scale = np.array([63.5, 1], np.float32)
    assert raw == (struct.pack("<I", 6) + _text("WhisperSpec") + struct.pack("<II", 3, 3) + _var("a/weight", np.array([[64, -127, 32], [0, 0, 0]], np.int8), 1) + _var("a/weight_scale", scale, 0)
                   + _var("a/bias", W[0], 4) + struct.pack("<I", 2) + _text("b/weight") + _text("a/weight") + _text("b/weight_scale") + _text("a/weight_scale"))
    assert (fast_voice.STORE / folder / "config.json").exists() and [p.name for p in fast_voice.STORE.iterdir()] == [folder.split("\\")[-1]]


@pytest.mark.parametrize("spoil", [lambda b: b[:-9], lambda b: b"\7" + b[1:], lambda b: b + b"fazla"])
def test_unknown_or_broken_file_leaves_no_copy(source, spoil):
    p = source / "model.bin"
    p.write_bytes(spoil(p.read_bytes()))
    assert not fast_voice.make(str(source)) and fast_voice.ready(str(source)) is None and not list(fast_voice.STORE.iterdir())


def test_no_copy_when_disk_is_nearly_full(source, monkeypatch):
    monkeypatch.setattr(fast_voice, "ROOM", 1 << 60)
    assert not fast_voice.make(str(source)) and fast_voice.ready(str(source)) is None


def test_broken_copy_is_dropped_and_the_original_is_used(source):
    from dexstant.stt import Transcriber
    fast_voice.make(str(source))

    def load(*a, **k):
        raise RuntimeError("bozuk")
    assert Transcriber._quick(str(source), load) is None and fast_voice.ready(str(source)) is None
