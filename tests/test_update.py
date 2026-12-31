"""Güncelleme: yayın denetimi, indirme, doğrulama, yer değiştirme. İnternete çıkılmaz."""
import hashlib
import io
import json
import re
import sys
import urllib.error
from pathlib import Path

import pytest

from dexstant import __version__, dil, update
from dexstant.steps import ModelError

EXE = b"MZ yeni" * 1000


def release(tag="v99.0.0", **change):
    return {"tag_name": tag, "assets": [{"name": "kaynak.zip"}, {"name": "Dexstant.exe", "size": len(EXE), "digest": "sha256:" + hashlib.sha256(EXE).hexdigest(),
                                                                "browser_download_url": update.FILES + f"{tag}/Dexstant.exe", **change}]}


@pytest.fixture
def net(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "yerel"))
    pages = {}

    def get(url, timeout):
        got = next((v for k, v in pages.items() if url.startswith(k)), urllib.error.URLError("yok"))
        if isinstance(got, Exception):
            raise got
        return io.BytesIO(got if isinstance(got, bytes) else json.dumps(got).encode())
    monkeypatch.setattr(update, "_open", get)
    return pages


def test_versions():
    assert update.number("v0.10.0") > update.number("0.9.9") > update.number("v0.9") and update.number("v1.2") == (1, 2, 0)
    assert update.number("son-surum") == update.number("v1.2.0-beta") == update.number(None) == ()
    assert update.number(__version__) and f'version = "{__version__}"' in (Path(__file__).parents[1] / "pyproject.toml").read_text(encoding="utf-8")


def test_only_newer_and_verifiable_releases_are_offered(net):
    assert update.check() is None  # internet yok
    net[update.LATEST] = release()
    assert update.check()["version"] == "99.0.0"
    for bad in (release("v" + __version__), release("v0.0.1"), release("deneme"), release(digest=None), release(digest="md5:1"), release(size=0), release(size=update.LARGEST + 1),
                release(name="Baska.exe"), release(browser_download_url="https://example.com/Dexstant.exe"), {"message": "Not Found"}, [], {"tag_name": "v99.0.0", "assets": None}, b"<html>"):
        net[update.LATEST] = bad
        assert update.check() is None, bad


def test_download_is_verified(net):
    net[update.LATEST], net[update.FILES] = release(), EXE
    new, seen = update.check(), []
    path = update.fetch(new, seen.append)
    assert path.read_bytes() == EXE and seen[-1] == 100
    for body, why in ((EXE[:-1] + b"x", update.BAD), (EXE + b"x", update.BAD), (EXE[:-1], update.CUT), (urllib.error.URLError("koptu"), update.CUT)):
        net[update.FILES] = body
        with pytest.raises(ModelError, match=re.escape(why)):
            update.fetch(new, seen.append)
        assert not path.exists()


def test_swap_keeps_the_old_one_and_undoes_a_failure(net, tmp_path, monkeypatch):
    exe, new = tmp_path / "Dexstant.exe", update.folder() / "yeni.exe"
    new.parent.mkdir(parents=True)
    exe.write_bytes(b"eski"), new.write_bytes(b"yeni")
    old = update.swap(new, exe)
    assert (exe.read_bytes(), old.read_bytes()) == (b"yeni", b"eski")
    update.back(old, exe)
    assert exe.read_bytes() == b"eski"
    new.write_bytes(b"yeni")
    monkeypatch.setattr(update.shutil, "move", lambda *a: (_ for _ in ()).throw(OSError("dolu")))
    with pytest.raises(ModelError):
        update.swap(new, exe)
    assert exe.read_bytes() == b"eski"


@pytest.fixture
def updater(net, tmp_path, monkeypatch):
    exe = tmp_path / "Dexstant.exe"
    exe.write_bytes(b"eski")
    monkeypatch.setattr(sys, "executable", str(exe))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(update.time, "sleep", lambda s: None)
    monkeypatch.setattr(update, "works", lambda p: True)
    started, told, left = [], [], []
    monkeypatch.setattr(update.subprocess, "Popen", lambda args, **k: started.append((args, k["env"])))
    monkeypatch.setattr(update.threading, "Timer", lambda *a: type("T", (), {"start": lambda self: None})())
    net[update.LATEST], net[update.FILES] = release(), EXE
    u = update.Updater(lambda kind, data: told.append(data), lambda: False, lambda: left.append(True))
    u.exe, u.started, u.told, u.left = exe, started, told, left
    return u


def test_one_click_updates_and_reopens(updater, monkeypatch):
    monkeypatch.setenv("_PYI_ARCHIVE_FILE", "eski")
    updater.look()
    assert updater.told == [{"state": "new", "version": "99.0.0"}] and updater.exe.read_bytes() == b"eski"
    waits = iter([True, True, False])
    updater.busy = lambda: next(waits)
    updater._run()
    states = [t["state"] for t in updater.told]
    assert states.count("waiting") == 2 and states[-1] == "opening" and updater.left == [True]
    (args, env), = updater.started
    assert args == [str(updater.exe), update.FLAG] and updater.exe.read_bytes() == EXE and "_PYI_ARCHIVE_FILE" not in env
    assert (update.folder() / "eski.exe").read_bytes() == b"eski"
    update.clean()  # yeni sürüm açılınca
    assert not any(update.folder().iterdir())


def test_a_version_that_cannot_start_is_not_installed(updater, monkeypatch):
    updater.look()
    monkeypatch.setattr(update, "works", lambda p: False)
    updater._run()
    assert updater.told[-1] == {"state": "error", "version": "99.0.0", "why": update.DEAD} and updater.exe.read_bytes() == b"eski" and not updater.left

    def refuse(*a, **k):
        raise OSError("engellendi")
    monkeypatch.setattr(update, "works", lambda p: True)
    monkeypatch.setattr(update.subprocess, "Popen", refuse)
    updater._run()
    assert updater.told[-1]["why"] == update.DEAD and updater.exe.read_bytes() == b"eski" and not updater.left


def test_source_runs_never_look(updater, monkeypatch):
    monkeypatch.setattr(sys, "frozen", False)
    monkeypatch.setattr(update, "check", lambda: pytest.fail("bakmamalı"))
    updater.look()
    updater.start()
    assert updater.told == []


def test_reasons_are_translated():
    try:
        for language in dil.LANGUAGES[1:]:
            dil.use(language)
            assert all(dil.say(t) != t for t in (update.CUT, update.BAD, update.DEAD, update.STUCK))
    finally:
        dil.use("tr")


@pytest.mark.parametrize("place, looks", [("Microsoft/WinGet/Packages/berkevnl.Dexstant_x/Dexstant.exe", False), ("Winget denemeleri/Dexstant.exe", True)])
def test_a_winget_copy_is_left_to_winget(updater, monkeypatch, tmp_path, place, looks):
    """Exe'yi biz değiştirirsek winget onu bozulmuş sayar ve güncellemez."""
    monkeypatch.setattr(sys, "executable", str(tmp_path / place))
    updater.look()
    assert bool(updater.told) is looks
