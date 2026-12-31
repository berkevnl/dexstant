"""Masaüstü ve pencere takibi: gerçek pencere olmadan."""
import time
import threading

import pytest

from dexstant import actions, windows
from dexstant.screen import Element, Snapshot

TERMINAL, PDF, DESK = 10, 20, 99
ICON = Element(1, "ListItem", "Ders Notu", (100, 100, 200, 200))


class Reader:
    def snapshot(self, hwnd):
        return Snapshot(hwnd, "x", [ICON])

    def still_there(self, el):
        return True

    def rect(self, el):
        return el.rect


class World:
    """Sahte Windows: hangi pencere önde, hangisi inik."""

    def __init__(self):
        self.front, self.windows, self.small, self.covered, self.log = TERMINAL, [TERMINAL], set(), False, []


@pytest.fixture
def w(monkeypatch):
    w = World()

    def minimize(hwnd):
        w.log.append("küçült")
        w.small |= set(w.windows)
        w.front, w.covered = DESK, False

    def raise_(hwnd):
        w.log.append(("öne", hwnd))
        w.front = hwnd
        return True

    def click(x, y, kind="click", cancel=None):
        w.log.append((kind, x, y))
        if kind == "double_click":
            w.windows.insert(0, PDF)
            w.front = PDF
    for name, f in {"open_windows": lambda: [(h, str(h)) for h in w.windows], "desktop": lambda: DESK, "is_desktop": lambda h: h == DESK, "foreground": lambda: w.front,
                    "is_small": lambda h: h in w.small, "bring_to_front": raise_, "minimize_others": minimize, "hide_own": lambda: [], "put_own_behind": lambda h: None,
                    "open_behind": lambda h: None, "capture": lambda h, *a: (b"p", 100, 100), "rect": lambda h: (0, 0, 1000, 1000),
                    "belongs": lambda h, x, y: not w.covered}.items():
        monkeypatch.setattr(windows, name, f)
    monkeypatch.setattr(actions, "installed_apps", dict)
    monkeypatch.setattr(actions, "_mouse", lambda *a: None)
    monkeypatch.setattr(actions, "click", click)
    monkeypatch.setattr(actions, "press", lambda k: minimize(0) if k == "win+d" else None)
    monkeypatch.setattr(actions.time, "sleep", lambda s: None)
    w.desk = actions.Desktop(Reader(), threading.Event())
    w.desk.begin()
    return w


def test_desktop_can_be_chosen_and_file_opened_without_touching_windows(w):
    snap = w.desk.snapshot()
    assert snap.others[-1][0] == DESK and "Masaüstü" in snap.others[-1][1]
    assert w.desk.do("use_window", {"id": len(snap.others)}, snap, front=True) == "yapıldı"
    snap = w.desk.snapshot()
    assert snap.hwnd == DESK and snap.title == "Masaüstü"
    assert w.desk.do("double_click", {"id": 1}, snap, front=True) == "yapıldı"
    assert w.log == [("double_click", 150, 150)]  # simge görünüyordu: hiçbir pencere küçültülmedi, öne alınmadı
    assert w.desk.snapshot().hwnd == PDF  # açılan pencereye kendiliğinden geçer


def test_windows_covering_the_icon_are_moved_aside(w):
    w.covered, w.desk.target = True, DESK
    assert w.desk.do("double_click", {"id": 1}, w.desk.snapshot(), front=True) == "yapıldı"
    assert w.log == ["küçült", ("double_click", 150, 150)]


def test_looking_does_not_bring_window_to_front(w):
    w.front = DESK
    assert w.desk.look(w.desk.snapshot(), front=True)
    assert w.log == []


def test_after_show_desktop_it_works_on_desktop_not_on_terminal(w):
    w.desk.do("press_key", {"key": "win+d"}, w.desk.snapshot(), front=True)
    assert w.desk.snapshot().hwnd == DESK


def test_starts_on_desktop_when_user_is_looking_at_it(w):
    w.front = DESK
    w.desk.begin()
    assert w.desk.target == DESK
    w.front, w.small = 0, {TERMINAL}
    w.desk.begin()
    assert w.desk.target == DESK


def test_starts_on_desktop_when_user_mentions_it(w):
    w.desk.on_desktop = True
    w.desk.begin()
    assert w.desk.snapshot().title == "Masaüstü" and w.log == []


def test_whole_screen_can_be_marked_but_clicks_stay_in_the_window(w, monkeypatch):
    """Görev çubuğu pencerenin dışındadır: yazı oraya konabilir, tıklama oraya gidemez."""
    monkeypatch.setattr(actions.windows, "rect", lambda h: (100, 100, 500, 400))
    monkeypatch.setattr(actions.windows, "screen_of", lambda h: (0, 0, 1920, 1080))
    monkeypatch.setattr(actions.windows, "capture", lambda h, width=1280, area=None: (b"p", 960, 540) if area else (b"p", 400, 300))
    painted, w.desk.paint = [], lambda d: painted.append(d)
    snap = w.desk.snapshot()
    write = {"points": [(300, 520)], "name": "kalem", "text": "58", "color": ""}
    w.desk.look(snap)
    assert "dışında" in w.desk.do("write", write, snap, front=True) and not painted
    w.desk.whole = True
    w.desk.look(snap)
    w.log.clear()
    assert w.desk.do("write", write, snap, front=True) == "yapıldı"
    assert painted[0]["strokes"] == [[(600, 1040)]] and w.log == []  # pencerelerin sırası değişmedi
    assert w.desk._on_screen([(100, 100)]) == [(200, 200)]
    with pytest.raises(ValueError, match="use_window"):
        w.desk._on_screen([(300, 520)])
    w.desk.begin()
    assert not w.desk.whole


def test_screen_picture_is_a_small_jpeg_and_leaks_nothing():
    import ctypes
    from dexstant import windows
    handles = lambda: ctypes.windll.user32.GetGuiResources(ctypes.c_void_p(-1), 0)
    shot, w, h = windows.capture(None, 640, (0, 0, 800, 500))
    assert shot[:3] == b"\xff\xd8\xff" and shot[-2:] == b"\xff\xd9" and (w, h) == (640, 400)
    before = handles()
    for _ in range(30):
        windows.capture(None, 640, (0, 0, 800, 500))
    assert handles() <= before + 3


def test_app_list_is_remembered_and_refreshed(monkeypatch, tmp_path):
    import threading
    from dexstant import actions, apps
    monkeypatch.setenv("APPDATA", str(tmp_path))
    gate = threading.Event()
    lists = iter([{"Eski": "1"}, {"Yeni": "2"}])
    monkeypatch.setattr(actions, "installed_apps", lambda: (gate.wait(3) if apps.known_apps() else None, next(lists))[1])
    assert actions.Desktop(None, threading.Event()).apps == {"Eski": "1"}  # ilk açılışta beklenir
    d = actions.Desktop(None, threading.Event())
    assert d.apps == {"Eski": "1"}  # sonrakinde hazırdır
    gate.set()
    end = time.monotonic() + 3
    while d.apps != {"Yeni": "2"} and time.monotonic() < end:
        time.sleep(0.02)
    assert d.apps == {"Yeni": "2"} and apps.known_apps() in ({"Yeni": "2"}, {"Eski": "1"})


def test_misheard_app_is_found_by_sound_only_when_clear():
    from dexstant.apps import find_app, find_sound
    apps = {n: n for n in ("Spotify", "Discord", "Google Chrome", "Word", "WordPad", "Hesap Makinesi", "Steam", "Paint")}
    assert find_app("sputifli", apps) is None and find_sound("sputifli", apps)[0] == "Spotify" and find_sound("diskort", apps)[0] == "Discord"
    assert all(find_sound(q, apps) is None for q in ("rapor", "ders notları", "fatura", "word", "takvim"))


def test_full_size_pixels_match_the_window():
    from dexstant import windows
    hwnd = windows.desktop()
    p, r = windows.pixels(hwnd), windows.rect(hwnd)
    assert p.shape == (r[3] - r[1], r[2] - r[0], 3)


def test_path_is_solved_on_the_real_window_pixels(monkeypatch):
    import numpy as np
    from tests.test_path_game import draw, ends
    d = actions.Desktop.__new__(actions.Desktop)
    d.cancel = threading.Event()
    monkeypatch.setattr(windows, "rect", lambda h: (100, 200, 240, 340))
    monkeypatch.setattr(windows, "pixels", lambda h: draw(3, 3, [((0, 0), (0, 1))]).astype(np.uint8))
    points = d._path([(x + 100, y + 200) for x, y in ends(3, 3)], "1 . .\n. . .\n. . 2", 1)
    assert points[:2] == [(130, 230), (130, 270)] and points[-1] == (210, 310) and len(points) == 9


class Page(Reader):
    """Sahte sayfa: yeni yerini birkaç bakış sonra bildirir (tarayıcılar gibi)."""
    texts, late = {}, 3

    def __init__(self):
        self.at, self.shown, self.wait, self.asked = 0.0, 0.0, 0, []

    def scroller(self, hwnd):
        return self

    def height(self, pane):
        return 1000

    def go(self, to):
        self.at, self.wait = max(0.0, min(100.0, to)), self.late

    def place(self, pane):
        self.wait -= 1
        if self.wait <= 0:
            self.shown = self.at
        return self.shown

    def scroll(self, pane, way, part):
        self.asked.append((way, part))
        self.go(self.at + (-10 if way == "up" else 10))

    def find_text(self, pane, text, way):
        return [text] if text in self.texts else []

    def show(self, e):
        self.go(self.texts[e])
        return True

    def in_view(self, pane, e):
        return self.shown == self.texts[e]


@pytest.fixture
def page(w):
    w.desk.reader = Page()
    return w.desk


def test_scroll_waits_until_the_page_has_really_moved(page):
    assert page._scroll({"direction": "down"}, PDF) == "yapıldı, sayfanın yüzde 10 yeri"
    assert page.reader.asked == [("down", actions.SCROLL_PART)] and actions.SCROLL_PART < 1  # arada yer atlanmaz


def test_scroll_goes_straight_to_the_text(page):
    page.reader.texts = {"Kargo": 62.0}
    assert page._scroll({"direction": "down", "name": "Kargo"}, PDF) == 'yapıldı: "Kargo" artık ekranda, sayfanın yüzde 62 yeri'
    assert not page.reader.asked
    said = page._scroll({"direction": "down", "name": "yok"}, PDF)
    assert said.startswith("yapıldı, sayfanın yüzde 72 yeri") and "bulunamadı" in said


def test_scroll_stops_at_the_end(page):
    page.reader.at = page.reader.shown = 100.0
    assert "zaten en altta" in page._scroll({"direction": "down"}, PDF)
    assert not page.reader.asked


def test_scroll_says_when_nothing_moved(page, monkeypatch):
    monkeypatch.setattr(page.reader, "scroll", lambda *a: None)
    monkeypatch.setattr(page.cancel, "wait", lambda s=None: False)
    assert "kaymadı" in page._scroll({"direction": "down"}, PDF)


def test_wheel_turns_by_the_height_of_the_page(monkeypatch):
    monkeypatch.setattr(actions, "user32", type("U", (), {"SystemParametersInfoW": lambda *a: 1, "GetDpiForWindow": lambda *a: 96})())
    assert [actions.notches(h) for h in (100, 500, 1000, 5000)] == [1, 3, 6, 12]


def test_wheel_is_only_for_windows_that_cannot_scroll_themselves(page, w, monkeypatch):
    page.target, turned = PDF, []
    w.windows.insert(0, PDF)
    monkeypatch.setattr(actions, "scroll", lambda way, count: turned.append((way, count)))
    monkeypatch.setattr(actions, "notches", lambda height, hwnd: 4)
    assert page.do("scroll", {"direction": "down"}, page.snapshot(), front=True) == "yapıldı, sayfanın yüzde 10 yeri" and not turned
    monkeypatch.setattr(page.reader, "scroller", lambda hwnd: None)
    monkeypatch.setattr(page.cancel, "wait", lambda s=None: False)
    page.do("scroll", {"direction": "down"}, page.snapshot(), front=True)
    assert turned == [("down", 4)]
