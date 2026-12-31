"""İş geçmişi: neyin yazıldığı, ne kadar tutulduğu, yeniden yapma."""
import datetime
import json

import pytest

from dexstant import accounts, history, saved
from dexstant.commands import parse
from test_assistant import a, replies, wait  # noqa: F401


def test_newest_first_and_old_ones_leave():
    now = datetime.datetime(2026, 12, 26, 12)
    history.add("eski", "ok", now=now - datetime.timedelta(days=40))
    history.add("bir", "ok", "sonuç", ["adım"], now=now)
    history.add("iki", "fail", now=now)
    assert [j["goal"] for j in history.items()] == ["iki", "bir"]
    one = history.items()[1]
    assert history.get(one["id"])["steps"] == ["adım"] and one["reply"] == "sonuç"
    history.delete(one["id"])
    assert [j["goal"] for j in history.items()] == ["iki"]
    history.clear()
    assert history.items() == [] and not history._path().exists()


def test_long_list_is_cut_and_broken_file_is_survived():
    for i in range(3):
        history.add(f"iş {i}", "ok")
    history._path().write_text(json.dumps(history.items() * 200), encoding="utf-8")
    history.add("son", "ok")
    assert len(history.items()) == history.MOST and history.items()[0]["goal"] == "son"
    history._path().write_text("{", encoding="utf-8")
    assert history.items() == []


def done(a, worked=True, failed=False, asked=False, steps=()):
    def handle(text):
        a.brain.worked, a.brain.failed, a.brain.asked_model, a.brain.steps = worked, failed, asked, list(steps)
        return "tamam"
    a.brain.handle = handle


@pytest.mark.parametrize("worked,failed,state", [(True, False, "ok"), (False, False, "fail"), (True, True, "fail")])
def test_finished_work_is_written(a, worked, failed, state):
    accounts.save("chatgpt", "gpt-6-astra")
    done(a, worked, failed, True, ["Tıklandı"])
    a.submit("bir iş")
    wait(lambda: replies(a) and a.seen[-1] == ("state", "idle"))
    [j] = history.items()
    assert (j["goal"], j["state"], j["reply"], j["steps"], j["model"]) == ("bir iş", state, "tamam", ["Tıklandı"], "GPT-6 Astra")


@pytest.mark.parametrize("asked,steps,background,kept", [(True, [], False, 0), (False, ["sesi aç"], False, 0), (True, ["Tıklandı"], False, 1), (True, [], True, 1)])
def test_only_real_work_is_kept(a, asked, steps, background, kept):
    done(a, True, False, asked, steps)
    a.brain.background = background
    a.submit("bir söz")
    wait(lambda: replies(a) and a.seen[-1] == ("state", "idle"))
    assert len(history.items()) == kept


def test_routine_stays_one_line_and_counts():
    history.add("elle", "ok")
    for state in ("ok", "fail", "ok", "ok"):
        history.add("haberler", state, state, kind="timed")
    history.add("spor", "ok", kind="timed")
    assert [(j["goal"], j.get("count")) for j in history.items()] == [("spor", 1), ("haberler", 3), ("elle", None)]
    history.add("haberler", "fail", "olmadı", kind="timed")
    first = history.items()[0]
    assert (first["goal"], first["state"], first["reply"], first["count"]) == ("haberler", "fail", "olmadı", 3)


def test_words_not_meant_for_it_are_not_written(a):
    done(a, None)
    a.submit("başkasıyla konuşma")
    wait(lambda: replies(a) and a.seen[-1] == ("state", "idle"))
    assert history.items() == []


@pytest.mark.parametrize("steps,kept", [(["Tıklandı"], ["stopped"]), ([], [])])
def test_stopped_work_says_so(a, steps, kept):
    def handle(text):
        a.brain.asked_model, a.brain.steps = True, steps
        a.cancel.wait(3)
        return "durdu"
    a.brain.handle = handle
    a.submit("uzun")
    wait(lambda: ("heard", "uzun") in a.seen)
    a.stop()
    wait(lambda: replies(a) and a.seen[-1] == ("state", "idle"))
    assert [j["state"] for j in history.items()] == kept and not any(j["reply"] for j in history.items())


def test_again_keeps_the_background(a):
    done(a)
    history.add("haberleri özetle", "ok", background=True)
    assert a.repeat(history.items()[0]["id"]) and not a.repeat("yok")
    wait(lambda: replies(a))
    assert ("heard", "arka planda haberleri özetle") in a.seen


def test_real_brain_marks_showing_a_list_as_no_work(monkeypatch):
    from dexstant.app import Brain
    b = Brain.__new__(Brain)
    b.on_show = lambda part: None
    c = parse("iş geçmişimi göster")
    assert (c.kind, c.arg) == ("own", "gecmis")
    b._fast(c)
    assert b.worked is None


def test_kept_from_history(monkeypatch):
    from dexstant.ui import Api
    api = Api.__new__(Api)
    history.add("haberleri özetle", "ok", "x", ["Tarayıcı açıldı"])
    assert api.keep_history(history.items()[0]["id"]) == ""
    assert saved.jobs()[0]["steps"] == ["Tarayıcı açıldı"] and api.keep_history("yok") == "gone"
