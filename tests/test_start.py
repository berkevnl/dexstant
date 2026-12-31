"""Açılış: kullanıcı açınca pencere görünür, Windows başlatınca görünmez. Gerçek kayıt defterine dokunulmaz."""
import sys

import pytest

from dexstant import __main__ as start, accounts, system, ui


class Stop(Exception): ...


@pytest.mark.parametrize("welcomed,quiet,hidden", [(True, False, False), (True, True, True), (False, True, False)])
def test_window_is_hidden_only_when_windows_starts_it(monkeypatch, welcomed, quiet, hidden):
    accounts.save("chatgpt", None)
    if welcomed:
        accounts.set_welcomed()
    seen = []

    def window(*a, **k):
        seen.append(k["hidden"])
        raise Stop
    monkeypatch.setattr(ui, "already_running", lambda: False)
    monkeypatch.setattr(ui.webview, "create_window", window)
    monkeypatch.setattr(ui.webview, "screens", [type("S", (), {"x": 0, "y": 0, "width": 1920, "height": 1080})()])
    with pytest.raises(Stop):
        ui.run(quiet=quiet)
    assert seen == [hidden]


@pytest.mark.parametrize("args,quiet", [([], False), (["--sessiz"], True)])
def test_only_the_windows_entry_starts_quietly(monkeypatch, args, quiet):
    asked = []
    monkeypatch.setattr(sys, "argv", ["dexstant", *args])
    monkeypatch.setattr(ui, "run", lambda mic, quiet=False, updated=False: asked.append(quiet))
    start.main()
    assert asked == [quiet]


@pytest.fixture
def entry(monkeypatch):
    kept = {}

    class Key:
        def __enter__(self): return self
        def __exit__(self, *a): ...

    def read(k, name):
        if name not in kept:
            raise FileNotFoundError
        return kept[name], 1
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", r"C:\Masaüstü\Dexstant.exe")
    monkeypatch.setattr(system.winreg, "OpenKey", lambda *a: Key())
    monkeypatch.setattr(system.winreg, "CreateKey", lambda *a: Key())
    monkeypatch.setattr(system.winreg, "QueryValueEx", read)
    monkeypatch.setattr(system.winreg, "SetValueEx", lambda k, name, r, t, value: kept.__setitem__(name, value))
    return kept


def test_old_entry_is_renewed_but_a_closed_setting_stays_closed(entry):
    system.refresh_autostart()
    assert entry == {}
    entry["Dexstant"] = r'"C:\Masaüstü\Dexstant.exe"'
    assert system.autostart()
    system.refresh_autostart()
    assert entry["Dexstant"] == r'"C:\Masaüstü\Dexstant.exe" --sessiz' and system.autostart()
    entry["Dexstant"] = r'"C:\Başka\Dexstant.exe" --sessiz'
    system.refresh_autostart()
    assert not system.autostart() and "Başka" in entry["Dexstant"]
