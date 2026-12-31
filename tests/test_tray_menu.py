"""Tepsi menüsü: ne gösterdiği, seçince ne yaptığı. Ekrana hiçbir şey konmaz."""
import threading
import types

import pytest

from dexstant import accounts, dil, menu, symbols, textfilter
from dexstant.canvas import Canvas
from dexstant.menu import Popup, Row
from dexstant.overlay import Pill
from dexstant.steps import ModelError
from dexstant.tray_menu import TrayMenu


@pytest.fixture
def tray(monkeypatch):
    done = []
    a = types.SimpleNamespace(teaching=False, session=False, ears=object(), mic_on=True, listener=types.SimpleNamespace(busy=False), brain=None,
                              toggle=lambda: done.append("konuş"), stop=lambda: done.append("dur"), clear_marks=lambda: done.append("sil"))
    t = TrayMenu(a, lambda: done.append("aç"), lambda models=False: done.append(("ayar", models)), lambda *m: done.append(m), lambda on: done.append(("mic", on)), lambda: done.append("çık"))
    t.keys, t.done = {"talk": "Ctrl + Shift + Space", "window": "Ctrl + Alt + O"}, done
    accounts.save("claude_code", "b")
    accounts.save("chatgpt", "y")
    lists = {"chatgpt": [{"id": "x", "title": "X"}, {"id": "y", "title": "Y"}], "claude_code": None}
    for p in lists:
        monkeypatch.setitem(accounts.ACCOUNT_LISTS, p, lambda load_now=False, p=p: lists[p])
    t.lists = lists
    return t


def names(rows):
    return [r.text for r in rows]


def test_main_page_shows_actions_with_shortcuts(tray):
    rows = tray.main()
    assert names(rows) == ["Sesli Etkileşim", "Arayüzü aç", "Seslenince dinle", "", "Model", "Ayarlar", "", "Çıkış"]
    assert (rows[0].note, rows[1].note, rows[2].on) == ("Ctrl + Shift + Space", "Ctrl + Alt + O", True)
    for r in rows:
        if r.act:
            r.act()
    assert tray.done == ["konuş", "aç", ("mic", False), ("ayar", False), "çık"]


def test_rows_follow_what_is_happening(tray):
    a = tray.a
    a.session = a.listener.busy = True
    a.brain = types.SimpleNamespace(desk=types.SimpleNamespace(marks=True))
    rows = {r.text: r for r in tray.main()}
    assert {"Sesli Etkileşimi kapat", "İşi durdur", "Ekrandaki çizimleri sil"} <= set(rows)
    assert rows["Model"].page is None  # iş sürerken model değişmez
    a.session, a.listener.busy, a.ears = False, False, None
    assert tray.main()[0].act is None  # ses hazır değil
    textfilter.set_wake(None)
    assert "Seslenince dinle" not in names(tray.main())
    a.teaching = True
    assert names(tray.main()) == ["Arayüzü aç", "", "Çıkış"]


def test_model_is_chosen_without_the_window(tray):
    rows = next(r for r in tray.main() if r.text == "Model").page()
    assert names(rows) == ["ChatGPT", "", "X", "Y", "", "Claude"] and rows[0].back and rows[3].chosen
    rows[2].act()
    rows[3].act()  # zaten seçili: bir şey yapılmaz
    assert tray.done == [("chatgpt", "x")]


def test_list_is_fetched_once_and_failure_is_said(tray, monkeypatch):
    came, go, asked = threading.Event(), threading.Event(), []

    def slow(load_now=False):
        if load_now:
            asked.append(1)
            go.wait(3)
            raise ModelError("olmadı")
    monkeypatch.setitem(accounts.ACCOUNT_LISTS, "claude_code", slow)
    tray.changed = came.set
    assert "Modeller getiriliyor" in names(tray.models("claude_code")) and "Modeller getiriliyor" in names(tray.models("claude_code"))
    go.set()
    assert came.wait(3) and len(asked) == 1
    assert "Model listesi alınamadı" in names(tray.models("claude_code"))


def test_without_a_model_the_window_opens(tray, monkeypatch):
    monkeypatch.setattr(accounts, "load", dict)
    next(r for r in tray.main() if r.text == "Model seç").act()
    assert tray.done == [("ayar", True)]


@pytest.fixture
def popup(monkeypatch):
    p = Popup(lambda: True)
    p.put = lambda *a: None
    p.k, p.area, p.corner = 1.0, (0, 0, 1920, 1040), (1900, 1060)
    yield p
    p.close()


def test_popup_fits_the_screen_and_answers_mouse_and_keys(popup):
    done = threading.Event()
    second = lambda: [Row("geri", page=first, back=True), Row("yap", done.set)]
    first = lambda: [Row("kapalı"), Row(), Row("sayfa", page=second)]
    popup.go(first)
    assert popup.x + popup.w <= 1920 and popup.y + popup.h <= 1040
    point = lambda i: next(int(y + h / 2) << 16 | 60 for j, _, y, h in popup._spots() if j == i)
    popup._message(popup.hwnd, 0x0202, 0, point(0))
    assert popup.page is first  # seçilemeyen satır menüyü kapatmaz
    popup._message(popup.hwnd, 0x0202, 0, point(2))
    assert popup.page is second
    popup._message(popup.hwnd, 0x0100, 0x25, 0)  # sol ok: geri
    assert popup.page is first
    for key in (0x28, 0x0D, 0x28, 0x0D):
        popup._message(popup.hwnd, 0x0100, key, 0)
    assert done.wait(3) and popup.page is None


def test_long_lists_scroll(popup):
    popup.go(lambda: [Row(str(i), print) for i in range(40)])
    assert len(list(popup._spots())) <= 12
    popup.step(-1)
    assert popup.at == 39 and 39 in [s[0] for s in popup._spots()]


def test_colors_match_the_window():
    import re
    css = (symbols.PAGE / "stil.css").read_text(encoding="utf-8")
    for name, light, dark in (("alan", menu.LIGHT.back, menu.DARK.back), ("yazi", menu.LIGHT.text, menu.DARK.text), ("soluk", menu.LIGHT.faint, menu.DARK.faint), ("cizgi", menu.LIGHT.edge, menu.DARK.edge), ("bagli", menu.LIGHT.good, menu.DARK.good)):
        assert re.search(rf"--{name}: light-dark\(#(\w+), #(\w+)\)", css).groups() == (f"{light & 0xFFFFFF:06x}", f"{dark & 0xFFFFFF:06x}")


def test_every_logo_and_icon_can_be_drawn():
    for p in accounts.PROVIDERS:
        c = Canvas(40, 40)
        symbols.logo(c, p, 4, 4, 32, 0xFF000000, True)
        assert sum(c.alpha(x, y) > 0 for x in range(40) for y in range(40)) > 150 and c.alpha(0, 0) == 0, p
        c.close()
    for name in ("mic", "stop", "ayar", "silgi", "check", "back", *symbols.OWN):
        c = Canvas(40, 40)
        symbols.icon(c, name, 4, 4, 32, 0xFF000000)
        assert any(c.alpha(x, y) for x in range(40) for y in range(40)) and c.alpha(0, 0) == 0, name
        c.close()


def test_picked_model_stays_readable_in_the_pill():
    p = Pill()
    p.event("picked", "Model: X", 10)
    p.event("state", "idle", 10.1)
    p.tick(12)
    assert p.on and p.text == "Model: X"
    p.tick(13)
    assert not p.on


def test_menu_words_are_translated():
    dil.use("en")
    try:
        assert dil.say("Sesli Etkileşim") == "Voice Interaction"
    finally:
        dil.use("tr")
