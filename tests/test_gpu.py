"""Ekran kartı dosyaları: gereksiz indirme olmasın, yarım kalan kullanılmasın. İnternete ve gerçek karta dokunulmaz."""
import threading
import types
import zipfile

import pytest

from dexstant import gpu, local_voice, stt
from dexstant.steps import ModelError


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(gpu, "HOME", tmp_path)
    monkeypatch.setattr(gpu, "LIBS", tmp_path / "cuda")
    monkeypatch.setattr(gpu, "MODEL", tmp_path / "ses-modeli")
    monkeypatch.setattr(gpu, "FILES", {"model.bin": (4, None), "config.json": (2, None)})
    monkeypatch.setattr(gpu, "ROOM", 0)
    monkeypatch.setattr(gpu, "packaged", lambda: [])
    monkeypatch.setattr(gpu, "card", lambda: True)
    return tmp_path


def server(monkeypatch, asked, broken=False):
    def get(url, path, size, digest, cancel, tell):
        asked.append(path.name)
        if cancel.is_set():
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.suffix == ".whl":
            with zipfile.ZipFile(path, "w") as z:
                for n in gpu.DLLS[:1] if broken else gpu.DLLS:
                    z.writestr(f"nvidia/cublas/bin/{n}", "dll")
        else:
            path.write_bytes(b"x" * size)
        tell(size)
        return True
    monkeypatch.setattr(local_voice, "get", get)


def test_pull_installs_everything_once(home, monkeypatch):
    asked, seen = [], []
    server(monkeypatch, asked)
    assert not gpu.usable(False) and gpu.model() is None
    assert gpu.pull(seen.append, threading.Event())
    assert gpu.libs() == [home / "cuda"] and gpu.model() == str(home / "ses-modeli") and gpu.usable(True)
    assert seen == sorted(seen) and seen[-1] <= 99 and not (home / "cublas.whl").exists()
    asked.clear()
    assert gpu.pull(seen.append, threading.Event()) and asked == []  # ikinci kez inmez


def test_existing_large_model_is_not_downloaded_again(home, monkeypatch):
    asked = []
    server(monkeypatch, asked)
    assert gpu.pull(lambda p: None, threading.Event(), has_model=True) and asked == ["cublas.whl"]


def test_cancelled_or_broken_download_is_not_used(home, monkeypatch):
    stop = threading.Event()
    stop.set()
    server(monkeypatch, [])
    assert not gpu.pull(lambda p: None, stop) and not gpu.libs()
    server(monkeypatch, [], broken=True)
    with pytest.raises(ModelError):
        gpu.pull(lambda p: None, threading.Event())
    assert not gpu.libs() and not gpu.usable(True)


@pytest.mark.parametrize("card,libs", [(False, True), (True, False)])
def test_large_model_is_never_requested_without_a_usable_card(home, monkeypatch, card, libs):
    """Kitaplık, kart olmasa da büyük modeli (1,6 GB) indirmeye başlıyordu."""
    import faster_whisper
    asked = []

    class Model:
        def __init__(self, source, device, compute_type):
            asked.append((source, device))
    monkeypatch.setattr(faster_whisper, "WhisperModel", Model)
    monkeypatch.setattr(gpu, "card", lambda: card)
    monkeypatch.setattr(gpu, "libs", lambda: [home] if libs else [])
    monkeypatch.setattr(stt, "_local", lambda name: name)
    monkeypatch.setattr(stt.Transcriber, "_raw", lambda self, audio, hint=None: [])
    t = stt.Transcriber.__new__(stt.Transcriber)
    t._open()
    assert asked == [("small", "cpu")] and t.device == "cpu"


def test_offer_only_when_it_helps(home, monkeypatch):
    from dexstant.app import Assistant
    a = Assistant.__new__(Assistant)
    a.gpu_percent, a.stt = None, types.SimpleNamespace(device="cpu")
    monkeypatch.setattr(stt, "has_large", lambda: False)
    assert a.gpu_state()["offer"]
    a.stt.device = "cuda"
    assert not a.gpu_state()["offer"]
    a.stt.device = "cpu"
    monkeypatch.setattr(gpu, "card", lambda: False)
    assert not a.gpu_state()["offer"]


def test_new_google_account_connection_is_closed(tmp_path, monkeypatch):
    from dexstant import accounts
    said = []
    monkeypatch.setattr(accounts, "known", lambda: [])
    monkeypatch.setattr(accounts, "make", lambda *a, **k: pytest.fail("bağlanmamalı"))
    assert accounts.connect("antigravity", key="", tell=said.append) is False and "API anahtarı" in said[0]
