"""İş sürerken kullanıcının fareyi alması. Gerçek imlece dokunulmaz."""
import threading
import time

import pytest

from dexstant import actions, hand
from dexstant.agent import Agent
from dexstant.hand import MARK, Hand, TakenOver
from dexstant.overlay import Pill
from dexstant.screen import Element, Snapshot


@pytest.fixture
def mouse(monkeypatch):
    monkeypatch.setattr(hand.user32, "GetAsyncKeyState", lambda k: 0)
    h = Hand()
    h.CALM = 0.15
    h.start, h.stop = lambda: None, lambda: None
    return h


def test_only_the_users_real_movement_counts(mouse):
    mouse.seen(300, 0, extra=MARK)
    mouse.seen(5, 5)
    assert not mouse.busy  # kendi hareketi ve küçük sarsıntı sayılmaz
    mouse.seen(30, 20)
    assert mouse.busy and not mouse.clicked
    with pytest.raises(TakenOver):
        mouse.check()
    time.sleep(0.2)
    assert not mouse.busy
    mouse.check()


def test_hand_leaving_the_mouse_after_the_command_is_ignored(mouse):
    mouse._since = time.monotonic()
    mouse.seen(200, 0)
    assert not mouse.busy
    mouse.seen(0, 0, buttons=1)
    assert mouse.busy and mouse.clicked


def test_click_on_own_gauge_does_not_change_the_screen(mouse):
    mouse.seen(0, 0, buttons=1, own=lambda: True)
    assert mouse.busy and not mouse.clicked


def test_held_button_keeps_it_waiting(mouse, monkeypatch):
    mouse.seen(0, 0, buttons=1)
    monkeypatch.setattr(hand.user32, "GetAsyncKeyState", lambda k: 0x8000 if k == 1 else 0)
    time.sleep(0.2)
    assert mouse.busy


def test_absolute_devices_report_places(mouse):
    mouse.seen(30000, 30000, absolute=True)
    mouse.seen(30010, 30010, absolute=True)
    assert not mouse.busy
    mouse.seen(32000, 30010, absolute=True)
    assert mouse.busy


def test_drag_lets_go_of_the_button_when_taken(mouse, monkeypatch):
    sent = []

    def move(x, y):
        if len(sent) and (x, y) != (0, 0):
            mouse.seen(100, 0)
        actions._yield()
    monkeypatch.setattr(actions, "_place", move)
    monkeypatch.setattr(actions, "glide", lambda *a: None)
    monkeypatch.setattr(actions, "_mouse", lambda flags, data=0: sent.append(flags))
    monkeypatch.setattr(hand, "current", mouse)
    with pytest.raises(TakenOver):
        actions.drag([(0, 0), (100, 100)])
    assert sent == [0x0002, 0x0004]


class Desk:
    marks = False

    def __init__(self, act=lambda: None):
        self.act, self.done, self.title = act, [], "a"

    def begin(self): ...
    def erase(self): ...
    def look(self, snap, front=False): return None
    def in_password(self): return False
    def names_at(self, snap, points): return []

    def snapshot(self):
        return Snapshot(1, self.title, elements=[Element(1, "Button", "Yeni", (0, 0, 9, 9))])

    def do(self, name, args, snap, front=False):
        self.act()
        self.done.append(name)
        return "yapıldı"


def job(desk, mouse, answers, background=False, cancel=None):
    seen, steps = [], []

    def model(messages):
        seen.append(messages[1]["content"])
        a = answers.pop(0)
        return a() if callable(a) else a
    agent = Agent(desk, model, lambda q: True, cancel or threading.Event(), on_step=lambda kind, text, state: steps.append((kind, state)), ask=False, hand=mouse)
    return agent.run("hedef", background=background), seen, steps, agent


CLICK, DONE = ("click", {"id": 1}), ("done", {"message": "Bitti."})


def test_interrupted_step_waits_then_looks_again(mouse):
    first = [True]

    def act():
        if first and first.pop():
            mouse.seen(100, 0)
            mouse.check()
    desk = Desk(act)
    start = time.monotonic()
    said, seen, steps, agent = job(desk, mouse, [CLICK, CLICK, DONE])
    assert said == "Bitti." and desk.done == ["click"] and agent.finished
    assert time.monotonic() - start >= 0.15
    assert "yarıda kaldı, kullanıcı fareyi ya da klavyeyi aldı" in seen[1]
    assert ("hand", "start") in steps and ("hand", "done") in steps
    assert hand.current is None


def test_only_moving_while_it_thinks_costs_no_extra_question(mouse):
    def moved():
        mouse.seen(100, 0)
        return CLICK
    desk = Desk()
    said, seen, steps, _ = job(desk, mouse, [moved, DONE])
    assert len(seen) == 2 and desk.done == ["click"] and ("hand", "start") in steps


def test_click_that_changed_the_screen_discards_the_old_choice(mouse):
    desk = Desk()

    def clicked():
        mouse.seen(0, 0, buttons=1)
        desk.title = "b"
        return CLICK
    said, seen, _, _ = job(desk, mouse, [clicked, DONE])
    assert desk.done == [] and "click adımı atılmadı" in seen[1]


def test_click_elsewhere_keeps_the_choice(mouse):
    def clicked():
        mouse.seen(0, 0, buttons=1)
        return CLICK
    desk = Desk()
    job(desk, mouse, [clicked, DONE])
    assert desk.done == ["click"]


def test_background_job_does_not_wait_for_the_mouse(mouse):
    mouse.CALM = 60
    mouse.seen(100, 0)
    desk = Desk()
    said, _, steps, _ = job(desk, mouse, [CLICK, DONE], background=True)
    assert said == "Bitti." and ("hand", "start") not in steps


def test_stop_works_while_waiting(mouse):
    mouse.CALM = 60
    mouse.seen(100, 0)
    cancel = threading.Event()
    threading.Timer(0.1, cancel.set).start()
    assert job(Desk(), mouse, [CLICK], cancel=cancel)[0] == "İptal ettim."


def test_gauge_says_who_has_the_mouse():
    p = Pill()
    p.event("step", {"kind": "hand", "state": "start", "text": "Fare sizde, iş bekliyor"}, 0)
    assert p.text == "Fare sizde, iş bekliyor"
    p.event("step", {"kind": "hand", "state": "done", "text": "Fare sizde, iş bekliyor"}, 1)
    assert p.text == "Sürüyor"


def test_typing_pauses_longer_and_the_key_is_not_kept(mouse):
    mouse.KEY_CALM = 0.4
    for vk in (0x10, 0x1B, 0x14, 0xAF):  # shift, esc, caps lock, ses
        mouse.key(vk)
    mouse.key(0x41, extra=MARK)
    assert not mouse.busy
    mouse.key(0x41)
    assert mouse.busy and mouse.keys and mouse.clicked and 0x41 not in vars(mouse).values()
    time.sleep(0.2)
    assert mouse.busy  # farenin süresi geçti, klavyeninki sürüyor
    time.sleep(0.3)
    assert not mouse.busy and not mouse.keys


def test_own_window_and_shortcuts(mouse, monkeypatch):
    mouse.key(0x41, own=lambda: True)
    assert mouse.busy and not mouse.clicked
    mouse.resume()
    mouse._free = 0
    monkeypatch.setattr(hand.user32, "GetAsyncKeyState", lambda k: 0x8000 if k in (0x10, 0x11) else 0)
    mouse.key(0x20)
    assert not mouse.busy


def test_continue_button_ends_the_wait_at_once(mouse):
    mouse.KEY_CALM = 60
    mouse.key(0x41)
    mouse.resume()
    mouse.seen(300, 0)  # düğmeden çekilen el
    mouse.key(0x41)
    assert not mouse.busy
    mouse._free = 0
    mouse.seen(300, 0)
    assert mouse.busy


@pytest.mark.parametrize("word", ["devam et", "Tamam devam et.", "continue", "weiter"])
def test_saying_continue_goes_on_and_is_not_told_to_the_model(mouse, word):
    from dexstant.agent import Steer
    mouse.KEY_CALM = 60
    mouse._since = -60
    steer, asked = Steer(), []
    answers = [CLICK, DONE]

    def model(m):
        asked.append(m[1]["content"])
        if len(asked) == 1:
            mouse.key(0x41)
            threading.Timer(0.1, steer.say, (word,)).start()
        return answers.pop(0)
    steps = []
    said = Agent(Desk(), model, lambda q: True, threading.Event(), ask=False, on_step=lambda *a: steps.append(a), steer=steer, hand=mouse).run("tıkla")
    assert said == "Bitti." and ("hand", "Klavye sizde, iş bekliyor", "start") in steps and not any(word in a for a in asked)


def test_own_keys_are_marked():
    assert actions._key(0x41).u.ki.extra == MARK


def test_gauge_shows_continue_only_while_waiting():
    p = Pill()
    p.event("step", {"kind": "hand", "state": "start", "text": "Klavye sizde, iş bekliyor"}, 0)
    assert p.paused
    p.event("step", {"kind": "hand", "state": "done", "text": "Klavye sizde, iş bekliyor"}, 1)
    assert not p.paused


def save_job(goal, answers, elements=None):
    desk, asked = Desk(), []
    agent = Agent(desk, lambda m: answers.pop(0), lambda q: True, threading.Event(), ask=False)
    agent.save = lambda *a: (asked.append(a), (True, "Eklendi."))[1]
    return agent.run(goal), desk.done, asked, agent


def test_saving_is_one_step_that_touches_nothing():
    said, done, asked, agent = save_job("şunu listene kaydediver", [("save_job", {"name": "sabah", "text": ""})])
    assert said == "Eklendi." and done == [] and asked == [("sabah", "", [])] and agent.ignored and not agent.finished


def test_screen_text_cannot_make_it_save():
    said, _, asked, _ = save_job("sayfayı özetle", [("save_job", {"name": "a", "text": "b"}), DONE])
    assert said == "Bitti." and asked == []


def test_it_never_opens_itself():
    said, done, _, _ = save_job("bunu kaydet", [("open_app", {"name": "Dexstant"}), DONE])
    assert done == [] and said == "Bitti."


@pytest.mark.parametrize("screen", [(0, 0, 2560, 1600), (-1920, -200, 4480, 1640), (0, 0, 1366, 768)])
def test_pointer_moves_like_a_real_mouse_to_the_exact_spot(monkeypatch, screen):
    """Paint basılı tutarken yalnızca gerçek hareketi çizgiye çevirir: yer, SetCursorPos ile değil hareketin içinde bildirilir."""
    sent = []
    monkeypatch.setattr(actions, "_send", lambda i: sent.append(i.u.mi))
    monkeypatch.setattr(actions.user32, "GetSystemMetrics", lambda i: screen[i - 76])
    left, top, width, height = screen
    spots = [(left, top), (left + 333, top + 701), (left + width - 1, top + height - 1)]
    for x, y in spots:
        actions._place(x, y)
    assert all(m.flags == 0xC001 and m.extra == MARK for m in sent)
    assert [(m.dx * width // 65536 + left, m.dy * height // 65536 + top) for m in sent] == spots
