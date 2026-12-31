import json
import threading
import pytest
from dexstant.agent import MAX_STEPS, NEEDS_FRONT, Agent, Steer, describe
from dexstant.safety import is_yes, needs_confirmation
from dexstant.commands import parse, wants_background
from dexstant.steps import NoPicture, to_call
from dexstant.screen import Element, Snapshot


@pytest.mark.parametrize("name", ["Gönder", "SİL", "Satın al", "Send", "Delete file", "Ödemeyi tamamla", "Kaldır", "Submit"])
def test_risky_clicks_need_confirmation(name):
    assert needs_confirmation("click", {"name": name})


def test_safe_and_unnamed_clicks():
    assert needs_confirmation("click", {"name": "Dosya"}) is None
    assert needs_confirmation("click", {"name": "Silgi"}) is None
    assert needs_confirmation("click", {"name": ""})


def test_enter_needs_confirmation_except_after_search():
    assert needs_confirmation("press_key", {"key": "enter", "last_field": "Mesaj yaz"})
    assert needs_confirmation("press_key", {"key": "enter", "last_field": ""})
    assert needs_confirmation("press_key", {"key": "enter", "last_field": "Google'da ara"}) is None
    assert needs_confirmation("press_key", {"key": "tab"}) is None
    assert needs_confirmation("press_key", {"key": "alt+f4"})


def test_yes_is_strict():
    assert is_yes("Evet.") and is_yes("Evet, gönder") and is_yes("Onaylıyorum")
    for t in ("Hayır", "evet deme", "yok evet değil", "", None, "belki", "olmaz", "evet ama bekle"):
        assert not is_yes(t)


class Desk:
    """Sahte masaüstü: yapılanları kaydeder."""
    stubborn, under = False, []

    def __init__(self, els, changes=True):
        self.els, self.changes, self.log, self.n = els, changes, [], 0

    def begin(self): ...

    def look(self, snap, front=False):
        return b"png", 100, 50

    def in_password(self):
        return False

    def names_at(self, snap, points):
        return self.under

    def snapshot(self):
        self.n += 1
        return Snapshot(1, f"Pencere {self.n if self.changes else 0}", self.els)

    def do(self, name, args, snap, front=False):
        if self.stubborn and not front:
            return NEEDS_FRONT
        self.log.append((name, args))
        return "tamam"


class Model:
    def __init__(self, *calls):
        self.calls, self.seen = list(calls), 0

    def __call__(self, messages):
        self.seen += 1
        return self.calls.pop(0) if len(self.calls) > 1 else self.calls[0]


OK = Element(1, "Button", "Dosya", (0, 0, 10, 10))
SEND = Element(2, "Button", "Gönder", (0, 0, 10, 10))
PW = Element(3, "Edit", "Parola", (0, 0, 10, 10), password=True)


def run(desk, model, confirm=lambda q: True, cancel=None, background=False, goal="hedef"):
    return Agent(desk, model, confirm, cancel or threading.Event()).run(goal, background=background)


def test_does_step_then_finishes():
    d = Desk([OK])
    assert run(d, Model(("click", {"id": 1}), ("done", {"message": "Bitti"}))) == "Bitti"
    assert d.log == [("click", {"id": 1})]


def test_step_limit():
    m = Model(("scroll", {"direction": "down"}))
    d = Desk([OK])
    run(d, m)
    assert m.seen == MAX_STEPS


def test_repeat_without_change_stops():
    d = Desk([OK], changes=False)
    run(d, Model(("click", {"id": 1})))
    assert len(d.log) == 1


def test_refused_confirmation_does_not_act():
    d = Desk([SEND])
    run(d, Model(("click", {"id": 2})), confirm=lambda q: False)
    assert d.log == []


def test_password_and_unknown_id_never_act():
    d = Desk([PW])
    run(d, Model(("type_text", {"id": 3, "text": "x"}), ("click", {"id": 99}), ("done", {"message": "ok"})))
    assert d.log == []


def test_bad_model_arguments_do_not_crash():
    d = Desk([OK])
    assert run(d, Model(("click", {"id": "abc"}), ("nonsense", {}), ("done", {}))) == "Tamam."
    assert d.log == []


def test_cancel_before_action():
    d, c = Desk([OK]), threading.Event()

    def model(_):
        c.set()
        return ("click", {"id": 1})
    run(d, model, cancel=c)
    assert d.log == []


@pytest.mark.parametrize("allow", [True, False])
def test_window_comes_to_front_only_with_permission(allow):
    d, asked = Desk([OK]), []
    d.stubborn = True
    run(d, Model(("click", {"id": 1}), ("done", {"message": "ok"})), confirm=lambda q: asked.append(q) or allow, background=True)
    assert len(asked) == 1 and "öne" in asked[0]
    assert bool(d.log) is allow


def test_enter_asks_once():
    d, asked = Desk([OK]), []
    d.stubborn = True
    run(d, Model(("press_key", {"key": "enter"}), ("done", {"message": "ok"})), confirm=lambda q: asked.append(q) or True, background=True)
    assert len(asked) == 1 and len(d.log) == 1


def test_picture_is_sent_only_when_asked_and_only_once():
    pics, steps = [], iter([("look", {}), ("minimize_others", {}), ("done", {"message": "ok"})])

    def model(messages):
        pics.append(messages[1]["image"])
        return next(steps)
    run(Desk([OK]), model)
    assert pics == [None, b"png", None]


def test_step_text_while_running_done_and_failed():
    el = Element(1, "düğme", "Search", (0, 0, 1, 1))
    assert describe("click", {"id": 1}, el) == "Tıklanıyor: Search"
    assert describe("click", {"id": 1}, el, "yapıldı") == "Tıklandı: Search"
    assert describe("look", {}, None, "yapılmadı: görüntü alınamadı") == "Pencereye bakılamadı (görüntü alınamadı)"
    assert describe("create_file", {"name": "a"}, None, "yapıldı, dosyanın adı a.txt") == "Oluşturuldu: a.txt"
    assert len(describe("type_text", {"text": "x" * 500}, None)) < 80


def test_every_started_step_is_reported_finished():
    seen = []
    snap = Snapshot(1, "p", [])
    desk = type("D", (), {"begin": lambda s: None, "snapshot": lambda s: snap, "do": lambda s, n, a, sn, front=False: "yapıldı", "look": lambda s, sn, front=False: None})()
    plan = iter([("scroll", {"direction": "down"}), ("done", {"message": "bitti"})])
    Agent(desk, lambda m: next(plan), lambda q: True, threading.Event(), on_step=lambda *a: seen.append(a)).run("x")
    assert [(k, s) for k, _, s in seen] == [("think", "start"), ("scroll", "start"), ("scroll", "done"), ("think", "start")]


def test_visible_mode_uses_cursor_without_asking():
    d = Desk([OK])
    d.stubborn = True  # arka planda olmaz
    run(d, Model(("click", {"id": 1}), ("done", {"message": "ok"})), confirm=lambda q: pytest.fail("sormamalı"))
    assert d.log == [("click", {"id": 1})]


def test_drag_reply_becomes_points_and_brings_new_picture():
    reply = json.dumps({"action": "drag", "id": None, "points": [{"x": 1, "y": 2}, {"x": 3, "y": 4}], "name": "1. hücre", "folder": None, "text": None})
    pics, steps = [], iter([("look", {}), to_call(reply), ("done", {"message": "ok"})])

    def model(messages):
        pics.append(messages[1]["image"])
        return next(steps)
    d = Desk([OK])
    run(d, model)
    assert d.log == [("drag", {"points": [(1, 2), (3, 4)], "name": "1. hücre"})]
    assert pics == [None, b"png", b"png"]


@pytest.mark.parametrize("bad", [{"points": [(1, 2)]}, {"points": []}, {"points": "x"}, {}])
def test_bad_drag_never_acts(bad):
    d = Desk([OK])
    run(d, Model(("drag", bad), ("done", {"message": "ok"})))
    assert d.log == []


def test_real_name_under_point_is_checked():
    d, asked = Desk([OK]), []
    d.under = ["Gönder"]
    run(d, Model(("look", {}), ("click", {"points": [(5, 5)], "name": "mavi alan"}), ("done", {"message": "ok"})), confirm=lambda q: asked.append(q) or False)
    assert "Gönder" in asked[0] and d.log == []


def test_key_sequence_is_free_only_if_every_key_is():
    assert needs_confirmation("press_key", {"key": "right right down"}) is None
    assert needs_confirmation("press_key", {"key": "right enter"})


@pytest.mark.parametrize("text, want", [
    ("Arka planda Spotify'ı aç", (True, "Spotify'ı aç")), ("arkaplanda hava durumunu araştır", (True, "hava durumunu araştır")),
    ("Bunu arka planda yap", (True, "Bunu yap")), ("Spotify'ı aç", (False, "Spotify'ı aç")),
    ("arka planı mavi yap", (False, "arka planı mavi yap")), ("arka planda ne çalışıyor", (False, "arka planda ne çalışıyor"))])
def test_background_only_when_asked(text, want):
    assert wants_background(text) == want


def test_points_without_picture_are_not_used():
    d, steps = Desk([OK]), iter([("click", {"points": [(5, 5)], "name": "a"}), ("click", {"points": [(6, 6)], "name": "a"}), ("done", {"message": "ok"})])
    run(d, lambda m: next(steps))
    assert [a["points"] for _, a in d.log] == [[(6, 6)]]  # ilki yerine güncel görüntü gönderildi


def test_models_with_own_scale_hit_the_same_place():
    class Scaled(Model):
        scale = 1000
    d = Desk([OK])  # sahte görüntü 100x50
    run(d, Scaled(("look", {}), ("click", {"points": [(500, 500)], "name": "a"}), ("done", {"message": "ok"})))
    assert d.log[0][1]["points"] == [(50, 25)]


def test_drawing_keeps_picture_and_is_erased_by_command():
    pics, steps = [], iter([("look", {}), ("draw", {"points": [(1, 1), (-1, -1), (9, 9)], "name": "ok", "text": ""}), ("write", {"points": [(2, 2)], "text": "bak"}), ("done", {"message": "ok"})])

    def model(messages):
        pics.append(messages[1]["image"])
        return next(steps)
    d = Desk([OK])
    run(d, model)
    assert [n for n, _ in d.log] == ["draw", "write"] and pics == [None, b"png", b"png", b"png"]
    for t in ("çizimleri sil", "yazdıklarını sil", "ekranı temizle", "Çizdiklerini geri sil."):
        assert parse(t).kind == "erase", t
    assert parse("dosyayı sil") is None


def test_without_asking_it_just_does_the_job():
    d = Desk([OK, SEND])
    Agent(d, Model(("click", {"id": 2}), ("done", {"message": "ok"})), lambda q: pytest.fail("sormamalı"), threading.Event(), ask=False).run("hedef")
    assert d.log == [("click", {"id": 2})]


def test_without_asking_background_job_never_takes_the_cursor():
    d = Desk([OK, SEND])
    fronts, real = [], d.do
    d.do = lambda name, args, snap, front=False: fronts.append(front) or NEEDS_FRONT
    m = Model(("click", {"id": 1}), ("done", {"message": "olmadı"}))
    assert Agent(d, m, lambda q: pytest.fail("sormamalı"), threading.Event(), ask=False).run("hedef", background=True) == "olmadı"
    assert fronts == [False]


def test_new_words_change_the_running_job():
    steer, asked, d = Steer(), [], Desk([OK, SEND])

    def model(messages):
        asked.append(messages[1]["content"])
        if len(asked) == 1:
            steer.say("onu değil Dosya'yı aç")  # model düşünürken söylendi: seçtiği adım artık eskidi
            return "click", {"id": 2}
        return ("click", {"id": 1}) if len(asked) == 2 else ("done", {"message": "ok"})
    assert Agent(d, model, lambda q: True, threading.Event(), steer=steer).run("Gönder'e bas") == "ok"
    assert d.log == [("click", {"id": 1})]
    assert "onu değil Dosya'yı aç" not in asked[0] and all("onu değil Dosya'yı aç" in a and "Gönder'e bas" in a for a in asked[1:])


def test_words_said_while_finishing_are_not_lost():
    steer, n = Steer(), []

    def model(messages):
        n.append(1)
        if len(n) == 1:
            steer.say("bir de Dosya'ya bas")
        return "done", {"message": str(len(n))}
    assert Agent(Desk([OK]), model, lambda q: True, threading.Event(), steer=steer).run("x") == "2"


def test_job_waits_while_user_is_talking_and_can_still_be_stopped():
    steer, cancel, d, out = Steer(), threading.Event(), Desk([OK]), []
    steer.pause()
    t = threading.Thread(target=lambda: out.append(Agent(d, Model(("click", {"id": 1})), lambda q: True, cancel, steer=steer).run("x")))
    t.start()
    t.join(0.2)
    assert t.is_alive() and d.log == []
    cancel.set()
    t.join(1)
    assert out == ["İptal ettim."] and d.log == []


def test_background_noise_cannot_hold_the_job_forever():
    steer, d, n = Steer(), Desk([OK]), []

    def model(messages):
        n.append(messages[1]["content"])
        steer.say("şarkı sözü", sure=False)
        return ("click", {"id": 1}) if len(d.log) < 2 else ("done", {"message": "bitti"})
    assert Agent(d, model, lambda q: True, threading.Event(), steer=steer).run("x") == "bitti"
    assert len(d.log) == 2 and len(n) <= 6 and "yok say" in n[-1]


BOX = Element(3, "Edit", "Ara", (0, 0, 10, 10))


def plan_of(first, *then):
    return first[0], {**first[1], "then": list(then)}


def go(d, *calls, **kw):
    m = Model(*calls)
    return Agent(d, m, lambda q: True, threading.Event(), **kw).run("hedef"), m


def test_certain_steps_run_without_asking_model_again():
    d = Desk([OK, SEND, BOX])
    d.snapshot = lambda: Snapshot(1, "Pencere", d.els)
    out, m = go(d, plan_of(("type_text", {"id": 3, "text": "caz"}), ("press_key", {"key": "enter"})), ("done", {"message": "ok"}))
    assert out == "ok" and [n for n, _ in d.log] == ["type_text", "press_key"] and m.seen == 2


@pytest.mark.parametrize("risky", [("click", {"id": 2}), ("press_key", {"key": "alt+f4"})])
def test_risky_step_is_never_taken_from_the_plan(risky):
    d = Desk([OK, SEND, BOX])
    go(d, plan_of(("click", {"id": 1}), risky), ("done", {"message": "ok"}), ask=False)
    assert d.log == [("click", {"id": 1})]


def test_enter_in_a_message_box_is_not_planned():
    d = Desk([Element(1, "Edit", "Mesaj yaz", (0, 0, 9, 9))])
    go(d, plan_of(("type_text", {"id": 1, "text": "selam"}), ("press_key", {"key": "enter"})), ("done", {"message": "ok"}), ask=False)
    assert [n for n, _ in d.log] == ["type_text"]


def test_plan_is_dropped_when_window_or_element_changes():
    for later in (Snapshot(2, "Başka", [OK, SEND, BOX]), Snapshot(1, "Pencere", [SEND])):
        d, n = Desk([]), []
        d.snapshot = lambda: n.append(1) or (Snapshot(1, "Pencere", [OK, SEND, BOX]) if len(n) == 1 else later)
        go(d, plan_of(("click", {"id": 3}), ("click", {"id": 1})), ("done", {"message": "ok"}))
        assert d.log == [("click", {"id": 3})]


def test_planned_element_is_found_by_name_when_numbers_shift():
    d, n = Desk([]), []
    d.snapshot = lambda: n.append(1) or Snapshot(1, "P", [OK, BOX] if len(n) == 1 else [SEND, Element(7, "Button", "Dosya", (5, 5, 9, 9))])
    go(d, plan_of(("click", {"id": 3}), ("click", {"id": 1})), ("done", {"message": "ok"}))
    assert d.log == [("click", {"id": 3}), ("click", {"id": 7})]


def test_plan_is_dropped_when_step_fails_or_user_speaks():
    d = Desk([OK, BOX])
    d.do = lambda name, args, snap, front=False: d.log.append(name) or "yapılmadı: ekran değişti"
    go(d, plan_of(("click", {"id": 3}), ("click", {"id": 1})), ("done", {"message": "ok"}))
    assert d.log == ["click"]
    d, s = Desk([OK, BOX]), Steer()
    d.do = lambda name, args, snap, front=False: d.log.append(name) or s.say("dur bakalım") or "tamam"
    go(d, plan_of(("click", {"id": 3}), ("click", {"id": 1})), ("done", {"message": "ok"}), steer=s)
    assert d.log == ["click"]


def test_done_is_accepted_early_only_when_result_is_certain():
    early = ("done", {"message": "bitti"})
    out, m = go(Desk([OK]), plan_of(("open_app", {"name": "Spotify"}), early), ("done", {"message": "baktım"}))
    assert (out, m.seen) == ("bitti", 1)
    out, m = go(Desk([OK]), plan_of(("click", {"id": 1}), early), ("done", {"message": "baktım"}))
    assert (out, m.seen) == ("baktım", 2)


def test_plan_is_read_from_model_answer():
    step = {"action": "type_text", "id": 3, "points": None, "name": None, "folder": None, "text": "caz"}
    assert to_call(json.dumps({**step, "then": [{"action": "press_key", "id": None, "text": "enter"}]})) == \
        ("type_text", {"id": 3, "text": "caz", "then": [("press_key", {"key": "enter"})]})
    assert to_call(json.dumps({**step, "then": []})) == ("type_text", {"id": 3, "text": "caz"})


def test_model_that_watches_gets_fresh_picture_each_time():
    seen, d = [], Desk([OK])
    d.glance = lambda snap: (b"ekran", 100, 50)

    class Watcher(Model):
        watches = True

        def __call__(self, messages):
            seen.append((messages[1]["image"], messages[1]["glance"]))
            return super().__call__(messages)
    Agent(d, Watcher(("click", {"id": 1}), ("done", {"message": "ok"})), lambda q: True, threading.Event()).run("x")
    assert seen == [(b"ekran", True)] * 2


def test_app_name_is_only_the_first_line():
    d = Desk([OK])
    go(d, ("open_app", {"name": "Hesap Makinesi\n12*8="}), ("done", {"message": "ok"}))
    assert d.log == [("open_app", {"name": "Hesap Makinesi"})]


def drawn_desk():
    d = Desk([OK])
    d.marks = True
    d.erase = lambda: d.log.append("silindi") or setattr(d, "marks", False)
    return d


def test_old_drawings_are_cleared_when_new_command_starts():
    d = drawn_desk()
    draw = ("draw", {"points": [(1, 1), (5, 5)], "name": "ok", "text": ""})
    go(d, draw, draw, ("done", {"message": "ok"}))
    assert [x if x == "silindi" else x[0] for x in d.log] == ["silindi", "draw"]  # kendi çizdiği silinmez
    d = drawn_desk()
    go(d, ("done", {"message": "Saat üç."}))
    assert d.log == ["silindi"]


def test_talk_not_meant_for_it_keeps_drawings():
    d = drawn_desk()
    go(d, ("done", {"message": "-"}))
    assert d.marks and d.log == []


@pytest.mark.parametrize("text,open_mic,left", [("saat kaç", True, False), ("bunu özetle", False, False), ("bunu özetle", True, True)])
def test_instant_and_typed_commands_clear_drawings_at_once(monkeypatch, text, open_mic, left):
    from dexstant import app
    d = drawn_desk()
    b = app.Brain.__new__(app.Brain)
    b.desk, b.background, b.open_mic, b.log, b.talk, b.model = d, False, open_mic, lambda s: None, [], None
    b.warm_up = lambda: (_ for _ in ()).throw(app.ModelError("yok"))
    b._handle(text)
    assert d.marks == left


def refuses_pictures(*steps):
    class Refuses(Model):
        watches = True

        def __call__(self, messages):
            if messages[1]["image"]:
                self.refused = getattr(self, "refused", 0) + 1
                raise NoPicture("yok", 503)
            assert "görüntüsü ektedir" not in messages[1]["content"]
            return super().__call__(messages)
    return Refuses(*steps)


def test_work_goes_on_without_screenshots_when_provider_refuses_them():
    d, shown = Desk([OK]), []
    d.glance = lambda snap: (b"ekran", 100, 50)
    m = refuses_pictures(("click", {"id": 1}), ("done", {"message": "ok"}))
    assert Agent(d, m, lambda q: True, threading.Event(), on_step=lambda k, t, s: shown.append((k, s))).run("x") == "ok"
    assert d.log == [("click", {"id": 1})] and shown.count(("look", "fail")) == 1


def test_stops_clearly_when_seeing_is_required():
    d = Desk([OK])
    d.glance = lambda snap: (b"ekran", 100, 50)
    d.look = lambda snap, front=True: (b"ekran", 100, 50)
    m = refuses_pictures(*[("look", {})] * 8)
    assert "görmem gerekiyor" in Agent(d, m, lambda q: True, threading.Event()).run("x") and m.refused <= 5


@pytest.mark.parametrize("url, want", [
    ("https://www.youtube.com/results?search_query=enes+batur", True), ("youtube.com", True), ("http://a.b/c", True), ("localhost:80", False),
    ("file:///C:/Windows/win.ini", False), ("javascript:alert(1)", False), ("ms-settings:", False), ("https://ad@kötü.com", False), ("C:\\x.exe", False), ("https://a.com/x y", False), ("", False)])
def test_only_web_addresses_are_opened(url, want):
    from dexstant.agent import _clean, web_address
    assert bool(web_address(url)) == want and bool(_clean("open_url", {"url": url})) == want


def test_steps_are_shown_short():
    from dexstant.agent import describe
    card = Element(1, "Hyperlink", "Enes Batur Doğrulandı @newdaynewgame•17,8 Mn abone Merhaba Ben Enes Batur, Geri döndük", (0, 0, 9, 9))
    assert describe("click", {"id": 1}, card, "yapıldı") == "Tıklandı: Enes Batur Doğrulandı @newdaynewgame"
    assert describe("open_url", {"url": "https://www.youtube.com/results?search_query=enes+batur"}, None, "yapıldı") == "Açıldı: youtube.com, enes batur"


def test_thinking_time_is_measured():
    import time as t

    class Slow(Model):
        def __call__(self, messages):
            t.sleep(0.05)
            return super().__call__(messages)
    a = Agent(Desk([OK]), Slow(("click", {"id": 1}), ("done", {"message": "ok"})), lambda q: True, threading.Event())
    a.run("x")
    assert 0.09 <= a.thought < 0.5


def test_drawing_color_reaches_the_screen_step():
    import json

    from dexstant.steps import to_call
    for given, want in (("#1E90FF", "#1e90ff"), ("kırmızı", "#e53935"), ("f0a", "#ff00aa"), (None, ""), ("url(x)", "")):
        name, args = to_call(json.dumps({"action": "write", "points": [{"x": 2, "y": 2}], "text": "bak", "color": given}))
        d = Desk([OK])
        go(d, ("look", {}), (name, args), ("done", {"message": "ok"}))
        assert d.log[0][1]["color"] == want, given


@pytest.mark.parametrize("goal, look, whole", [
    ("ekranımı incele, görev çubuğunun üstüne 58 yaz", {}, True), ("write 58 above the taskbar", {}, True),
    ("en alta 58 yaz", {"name": "ekran"}, True), ("en alta 58 yaz", {}, False)])
def test_whole_screen_is_shown_when_it_is_meant(goal, look, whole):
    said = []

    class Watch(Model):
        def __call__(self, messages):
            said.append(messages[1]["content"])
            return super().__call__(messages)
    d = Desk([OK])
    run(d, Watch(("look", look), ("done", {"message": "ok"})), goal=goal)
    assert getattr(d, "whole", False) == whole and ("Bütün ekranın" in said[-1]) == whole


def test_endless_model_is_not_stopped_at_the_step_limit():
    steps = [("scroll", {"direction": "down"})] * 90 + [("done", {"message": "Bitti"})]
    m, d = Model(*steps), Desk([OK])
    m.endless = True
    assert run(d, m) == "Bitti" and len(d.log) == 90


def test_endless_model_still_stops_when_going_in_circles():
    m, d = Model(*[("scroll", {"direction": "down"}), ("scroll", {"direction": "up"})] * 50), Desk([OK], changes=False)
    m.endless = True
    assert "takıldım" in run(d, m) and len(d.log) < 20


def test_scroll_can_aim_at_a_text_and_shows_the_result():
    assert to_call('{"action":"scroll","text":"down","name":"Kargo ücreti"}') == ("scroll", {"direction": "down", "name": "Kargo ücreti"})
    assert to_call('{"action":"scroll","text":"up","name":null}') == ("scroll", {"direction": "up"})
    assert describe("scroll", {"direction": "down", "name": "Kargo ücreti"}, None) == "Kaydırılıyor: Kargo ücreti"
    pics, steps = [], iter([("scroll", {"name": "Kargo  ücreti"}), ("scroll", {"direction": "yana"}), ("done", {"message": "ok"})])

    def model(messages):
        pics.append(messages[1]["image"])
        return next(steps)
    d = Desk([OK])
    run(d, model)
    assert d.log == [("scroll", {"direction": "down", "name": "Kargo ücreti"})]  # yön yoksa aşağı; anlaşılmayan yön uygulanmaz
    assert pics == [None, b"png", None]
