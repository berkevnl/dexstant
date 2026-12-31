"""Kısayollar: seçme, çakışma, varsayılana dönme. Windows'a kayıt taklit edilir."""
import threading

import pytest

from dexstant import accounts, hotkey as h


class Windows:
    def __init__(self, taken=()):
        self.taken, self.mine = {h.parse(n) for n in taken}, {}

    def RegisterHotKey(self, _, id, mods, key):
        combo = mods & ~0x4000, key
        if combo in self.taken or combo in self.mine.values():
            return 0
        self.mine[id] = combo
        return 1

    def UnregisterHotKey(self, _, id):
        self.mine.pop(id, None)


@pytest.fixture
def keys(monkeypatch):
    monkeypatch.setattr(h.Hotkeys, "_loop", lambda self: None)
    monkeypatch.setattr(h.Hotkeys, "_do", lambda self, work: work())

    def start(custom=None, taken=()):
        k = h.Hotkeys({}, custom or {}, lambda names: None)
        k._user32 = Windows(taken)
        k._take_all()
        return k
    return start


def test_only_safe_combinations_are_accepted():
    assert h.parse("Ctrl + Alt + M") == (3, 0x4D) and h.parse("Ctrl + Shift + Space") == (6, 0x20) and h.parse("Alt + F9") == (1, 0x78)
    assert not any(h.parse(n) for n in ("Ctrl + C", "Shift + A", "A", "F5", "Alt + F4", "Ctrl + Ctrl + A", "Ctrl + Alt + Enter", "Win + Alt + A", "", None))
    assert all(h.parse(n) for names in h.DEFAULTS.values() for n in names)


def test_taken_defaults_fall_back_and_never_repeat(keys):
    k = keys(taken=["Ctrl + Alt + O"])
    assert k.names == {"talk": "Ctrl + Shift + Space", "window": "Ctrl + Alt + Space", "mute": "Ctrl + Alt + M"}


def test_choosing_a_shortcut_and_returning_to_the_default(keys):
    k = keys()
    assert k.set("mute", "Ctrl + Alt + K") == "" and k.names["mute"] == "Ctrl + Alt + K" and k.custom == {"mute": "Ctrl + Alt + K"}
    assert k.set("mute", None) == "" and k.names["mute"] == "Ctrl + Alt + M" and k.custom == {}


def test_refused_choice_leaves_everything_as_it_was(keys):
    k = keys({"mute": "Ctrl + Alt + K"}, taken=["Ctrl + Alt + J"])
    before = dict(k.names)
    assert [k.set("mute", n) for n in ("Ctrl + Alt + J", "Ctrl + Alt + O", "Ctrl + C")] == ["taken", "taken", "bad"]
    assert k.names == before and k.custom == {"mute": "Ctrl + Alt + K"} and len(k._user32.mine) == 3


def test_old_shortcuts_are_silent_while_new_ones_are_read(keys):
    k = keys()
    k.pause(True)
    assert k._user32.mine == {}
    k.pause(False)
    assert len(k._user32.mine) == 3


def test_choice_is_remembered(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert accounts.shortcuts() == {}
    accounts.set_shortcuts({"mute": "Ctrl + Alt + K"})
    assert accounts.shortcuts() == {"mute": "Ctrl + Alt + K"}


def test_real_windows_registration_works():
    got, ready = [], threading.Event()
    k = h.Hotkeys({}, {"talk": "Ctrl + Alt + Shift + F7", "window": "Ctrl + Alt + Shift + F8", "mute": "Ctrl + Alt + Shift + F11"}, lambda n: (got.append(n), ready.set()))
    assert ready.wait(3) and all(got[0].values())
    assert k.set("mute", "Ctrl + Alt + Shift + F12") in ("", "taken")
    k.pause(True)  # gerçek kısayollar bırakılsın
