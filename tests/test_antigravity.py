"""Gemini'nin agy ile resmî bağlantısı (ACP): görüntü, durdurma ve sınırlar. Gerçek agy açılmaz."""
import json
import threading
import time

import pytest

from dexstant import antigravity as g
from dexstant.agent import Agent, system_prompt
from dexstant.screen import Element, Snapshot
from dexstant.steps import ModelError


class Agy:
    """agy yerine konuşur: play(agy, istek) session/prompt gelince çağrılır."""
    pid = 0

    def __init__(self, model, play):
        self.model, self.play, self.got, self.count, self.dead = model, play, [], 0, None
        self.stdin = self

    def poll(self):
        return self.dead

    def flush(self): ...

    def write(self, line):
        msg = json.loads(line)
        self.got.append(msg)
        if msg.get("method") == "session/new":
            self.count += 1
            self.reply(msg, {"sessionId": f"s{self.count}"})
        elif msg.get("method") == "session/prompt":
            threading.Thread(target=self.play, args=(self, msg), daemon=True).start()
        elif "method" in msg and "id" in msg:
            self.reply(msg, {})

    def reply(self, msg, result):
        self.model.inbox.put({"id": msg["id"], "result": result})

    def update(self, msg, kind, **data):
        self.model.inbox.put({"method": "session/update", "params": {"sessionId": msg["params"]["sessionId"], "update": {"sessionUpdate": kind, **data}}})

    def say(self, msg, step):
        text = json.dumps(step, ensure_ascii=False)
        for part in (text[:5], text[5:]):
            self.update(msg, "agent_message_chunk", content={"type": "text", "text": part})
        self.reply(msg, {"stopReason": "end_turn"})

    def asked(self, method):
        return [m for m in self.got if m.get("method") == method]


@pytest.fixture
def make(monkeypatch, tmp_path):
    monkeypatch.setattr(g, "forget", lambda c: True)

    def start(play):
        m = g.AntigravityModel(cancel=threading.Event())
        m.started = []

        def begin():
            m._reset()
            m.system, m.home, m.proc = system_prompt(), tmp_path / str(len(m.started)), Agy(m, play)
            m.home.mkdir()
            m.started.append(m.proc)
        monkeypatch.setattr(m, "_start", begin)
        monkeypatch.setattr(g.subprocess, "run", lambda *a, **k: setattr(m.started[-1], "dead", 1))
        return m
    return start


class Desk:
    marks = False

    def __init__(self):
        self.did = []

    def begin(self): ...
    snapshot = lambda self: Snapshot(1, "x", [Element(1, "Button", "Tamam", (0, 0, 9, 9))])
    glance = look = lambda self, *a, **k: (b"png", 100, 50)
    names_at = lambda self, *a: []

    def do(self, name, args, snap, front=False):
        self.did.append((name, args))
        return "yapıldı"


ASK = [{"content": "s"}, {"content": "h"}]


def test_gemini_sees_the_screen_with_every_request(make):
    steps = iter([{"action": "click", "id": 1}, {"action": "done", "text": "Bitti"}])
    m, d = make(lambda a, msg: a.say(msg, next(steps))), Desk()
    assert Agent(d, m, lambda q: True, m.cancel, ask=False).run("tamam'a bas") == "Bitti"
    prompts = [p["params"]["prompt"] for p in m.started[0].asked("session/prompt")]
    assert d.did == [("click", {"id": 1})] and len(prompts) == 2
    assert all([part["type"] for part in p] == ["text", "image"] for p in prompts) and "tamam'a bas" in prompts[0][0]["text"]
    assert m.started[0].asked("session/set_model")[0]["params"]["modelId"] == m.default_model


def test_no_tools_are_given_and_every_permission_is_refused(make):
    def play(a, msg):
        a.model.inbox.put({"id": 99, "method": "session/request_permission", "params": {}})
        a.say(msg, {"action": "done", "text": "ok"})
    m = make(play)
    assert m(ASK) == ("done", {"message": "ok"})
    agy = m.started[0]
    assert agy.asked("session/new")[0]["params"]["mcpServers"] == [] and [x for x in agy.got if x.get("id") == 99 and "error" in x]


def test_gemini_using_its_own_tool_is_stopped(make):
    m = make(lambda a, msg: a.update(msg, "tool_call", title="read_file"))
    with pytest.raises(ModelError, match="kendi aracını"):
        m(ASK)
    assert m.proc is None and len(m.started) == 3  # iki kez hatırlatılır, araç hiç çalışmaz


def test_gemini_continues_after_being_reminded_that_tools_are_off(make):
    def play(a, msg):
        if "Kendi araçların" in msg["params"]["prompt"][0]["text"]:
            a.say(msg, {"action": "done", "text": "ok"})
        else:
            a.update(msg, "tool_call", title="read_file")
    m = make(play)
    assert m(ASK) == ("done", {"message": "ok"}) and m.started[0].dead


def test_stopping_is_immediate_and_the_late_answer_is_ignored(make):
    def play(a, msg):
        if len(a.asked("session/prompt")) > 1:
            return a.say(msg, {"action": "done", "text": "yeni"})
        a.model.cancel.set()
        time.sleep(0.4)
        a.say(msg, {"action": "click", "id": 1})
    m, d = make(play), Desk()
    since = time.perf_counter()
    assert Agent(d, m, lambda q: True, m.cancel, ask=False).run("x") == "İptal ettim."
    assert time.perf_counter() - since < 0.4 and not d.did and m.started[0].asked("session/cancel")
    m.cancel.clear()
    assert m(ASK) == ("done", {"message": "yeni"}) and len(m.started[0].asked("session/new")) == 2


def test_long_conversation_is_renewed(make):
    m = make(lambda a, msg: a.say(msg, {"action": "look"}))
    for _ in range(g.TURNS + 1):
        m(ASK)
    assert len(m.started) == 1 and len(m.started[0].asked("session/new")) == 2


@pytest.mark.parametrize("error, want", [({"code": -32000, "message": "auth"}, "Google girişi"), ({"message": "RESOURCE_EXHAUSTED quota"}, "hakkın"), ({"message": "x"}, "cevap veremedi")])
def test_errors_are_explained(make, error, want):
    m = make(lambda a, msg: a.model.inbox.put({"id": msg["id"], "error": error}))
    with pytest.raises(ModelError, match=want):
        m(ASK)


OURS, THEIRS = "90ebac67-a1bd-4e31-be20-43e94681548d", "2b9ae06d-554e-417a-a503-bb6a6c8546f6"


@pytest.fixture
def records(tmp_path, monkeypatch):
    """agy'nin kayıt klasörü yerine geçici klasör."""
    ran, root = [], tmp_path / "brain"
    for name in (OURS, THEIRS):
        (root / name).mkdir(parents=True)
        (root / name / "media_0.png").write_bytes(b"x")
    monkeypatch.setattr(g, "_records", lambda: root)
    monkeypatch.setattr(g, "_run", lambda *a, **k: ran.append(a) or "")
    return root, ran


def test_only_our_conversation_is_forgotten_with_its_screenshots(records):
    root, ran = records
    assert g.forget(OURS) and [p.name for p in root.iterdir()] == [THEIRS] and ran == [("conversations", "clean", "--yes", OURS)]


@pytest.mark.parametrize("bad", ["..", "", ".", "*", "../brain", OURS + "/..", "--older-than", OURS.upper()])
def test_anything_but_an_exact_id_deletes_nothing(records, bad):
    root, ran = records
    g.forget(bad)
    assert len(list(root.iterdir())) == 2 and not ran


def test_leftovers_of_a_crash_are_removed_but_a_running_app_is_not_touched(records, tmp_path, monkeypatch):
    root, ran = records
    monkeypatch.setattr(g, "_alive", lambda pid: pid == 2)
    homes = tmp_path / "homes"
    for name, pid, id in (("a", 1, OURS), ("b", 2, THEIRS)):
        (homes / name).mkdir(parents=True)
        (homes / name / "konusma.txt").write_text(f"{pid}\n{id}", encoding="utf-8")
    g.sweep(homes)
    assert [p.name for p in homes.iterdir()] == ["b"] and [p.name for p in root.iterdir()] == [THEIRS]


def test_catalog_lists_every_model_fastest_first(monkeypatch):
    monkeypatch.setattr(g, "_catalog", None)
    monkeypatch.setattr(g, "exe", lambda: "agy")
    monkeypatch.setattr(g, "_run", lambda *a, **k: "Fetching...\ngemini-helium-high\tx\ngemini-helium-low\tx\ngemini-4-hydrogen-low\tx\n")
    assert [m["id"] for m in g.catalog(True)] == ["gemini-4-hydrogen-low", "gemini-helium-low", "gemini-helium-high"]


def test_every_conversation_of_a_crashed_run_is_forgotten(records, tmp_path, monkeypatch):
    root, _ = records
    monkeypatch.setattr(g, "_alive", lambda pid: False)
    (tmp_path / "homes" / "a").mkdir(parents=True)
    (tmp_path / "homes" / "a" / "konusma.txt").write_text(f"1\n{OURS}\n{THEIRS}", encoding="utf-8")
    g.sweep(tmp_path / "homes")
    assert not list(root.iterdir())


def test_low_credit_is_said_instead_of_asking_forever(make):
    """agy yetersiz krediyi hata olarak değil, düz cevap olarak yazıyor (26 Aralık 2026'da görüldü)."""
    def play(agy, msg):
        agy.update(msg, "agent_message_chunk", content={"type": "text", "text": "\n⚠ Your AI credits balance is too low to continue.\n"})
        agy.reply(msg, {"stopReason": "end_turn"})
    m = make(play)
    with pytest.raises(ModelError, match="kredin") as e:
        m([{"content": system_prompt()}, {"content": "Hedef: saat kaç"}])
    assert e.value.code == 429 and len(m.started[0].asked("session/prompt")) == 1


def test_unclear_answers_do_not_repeat_forever():
    asked = []
    with pytest.raises(ModelError, match="anlaşılır"):
        Agent(Desk(), lambda messages: asked.append(1) or ("geçersiz", {}), lambda q: True, threading.Event()).run("bir şey yap")
    assert len(asked) == 4
