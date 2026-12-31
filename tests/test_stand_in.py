"""Kullanım hakkı dolunca başka modele geçiş. Hak gerçekten bitirilmez, sahte hatalarla denenir."""
import threading
import time

import pytest

from dexstant import accounts, app, claude_code, dil, local_models, stand_in
from dexstant.agent import Agent
from dexstant.screen import Snapshot
from dexstant.steps import ModelError
from test_agent import OK, Desk

LIMIT = ModelError("ChatGPT kullanım hakkın şimdilik doldu. Başka model seç ya da sonra dene.", 429)


class Fake:
    def __init__(self, *calls):
        self.calls, self.seen, self.warm, self.closed = list(calls), [], 0, 0

    def warm_up(self):
        self.warm += 1

    def close(self):
        self.closed += 1

    def __call__(self, messages):
        self.seen.append(messages[1]["content"])
        step = self.calls.pop(0) if len(self.calls) > 1 else self.calls[0]
        if isinstance(step, Exception):
            raise step
        return step


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setattr(accounts, "load_key", lambda p: "k")
    monkeypatch.setattr(claude_code, "login", lambda: "account")
    monkeypatch.setattr(local_models, "ensure_running", lambda: False)
    dil.use("tr")
    return tmp_path


def known(*providers, use="chatgpt", model="gpt-x"):
    for p in providers:
        accounts.save(p, None)
    accounts.save(use, model)


@pytest.fixture
def brain(home, monkeypatch):
    b = app.Brain.__new__(app.Brain)
    b.desk = Desk([OK])
    b.desk.on_desktop = b.desk.whole = False
    b.talk, b.background, b.cancel, b.answer, b.asked, b.shown, b.used = [], False, threading.Event(), True, [], [], []
    b.confirm, b.log, b.on_step = lambda q: b.asked.append(q) or b.answer, lambda s: None, lambda k, t, s: b.shown.append((k, t, s))
    b.on_switch = lambda: b.used.append(b.using().get("provider"))
    b.model, b.fakes = Fake(LIMIT), {}
    monkeypatch.setattr(accounts, "make", lambda p, model=None, cancel=None, key=None: b.fakes[p])
    return b


def test_order_is_accounts_then_free_then_local_then_paid(home, monkeypatch):
    known("openai", "openrouter", "claude_code", "gemini", "chatgpt")
    monkeypatch.setattr(local_models, "ensure_running", lambda: True)
    monkeypatch.setattr(local_models, "installed", lambda: ["qwen3.5:4b"])
    monkeypatch.setattr(local_models, "hardware", lambda: {"gpu": "x", "vram": 8.0, "ram": 16})
    got = list(stand_in.options({"chatgpt"}))
    assert [(p, paid) for p, _, paid in got] == [("claude_code", False), ("openrouter", False), ("ollama", False), ("openai", True), ("gemini", True)]
    assert got[1][1].endswith(":free") and got[2][1] == "qwen3.5:4b"


def test_what_costs_money_is_marked(home, monkeypatch):
    known("openrouter", "claude_code", "chatgpt")
    accounts.save("openrouter", "firma/pahali")
    monkeypatch.setattr(claude_code, "login", lambda: "own")  # kayıtlı anahtar ya da bulut hesabı
    got = list(stand_in.options({"chatgpt"}))
    assert [(p, paid) for p, _, paid in got] == [("openrouter", False), ("claude_code", True), ("openrouter", True)] and got[0][1].endswith(":free")


def test_job_goes_on_from_where_it_stopped(brain):
    known("claude_code")
    brain.talk = ["Kullanıcı: selam\nSen: merhaba"]
    brain.model = first = Fake(("click", {"id": 1}), LIMIT)
    brain.fakes["claude_code"] = second = Fake(("done", {"message": "Bitti"}))
    assert brain._handle("şu işi yap") == "Bitti" and brain.worked and not brain.asked
    assert "click" in second.seen[0] and "selam" in second.seen[0] and "şu işi yap" in second.seen[0]  # adımlar, sohbet ve hedef
    assert ("switch", "ChatGPT kullanım hakkı doldu, Claude ile sürüyor", "done") in brain.shown or any(k == "switch" and "ile sürüyor" in t for k, t, _ in brain.shown)
    assert brain.desk.log == [("click", {"id": 1})] and len(first.seen) == 2
    assert accounts.load()["provider"] == "chatgpt" and brain.using()["provider"] == "claude_code" == brain.used[-1]


def test_stays_until_the_chosen_model_is_tried_again(brain, monkeypatch):
    known("claude_code")
    brain.fakes["claude_code"] = second = Fake(("done", {"message": "ok"}))
    brain._handle("bir")
    brain._handle("iki")
    assert len(brain.model.seen) == 1 and len(second.seen) == 2
    now = time.monotonic()
    monkeypatch.setattr(app.time, "monotonic", lambda: now + stand_in.REST + 5)
    brain.model.calls = [("done", {"message": "yine ben"})]
    assert brain._handle("üç") == "yine ben" and not brain.stand and second.closed and brain.using()["provider"] == "chatgpt"


def test_paid_key_is_used_only_with_a_yes(brain):
    known("openai")
    brain.fakes["openai"] = paid = Fake(("done", {"message": "ok"}))
    brain.answer = False
    assert brain._handle("bir") == str(LIMIT) and len(brain.asked) == 1 and "ücret" in brain.asked[0] and not paid.seen
    brain.timed = True  # zamanlanmış işte soracak kimse yok
    assert brain._handle("iki") == str(LIMIT) and len(brain.asked) == 1
    brain.timed, brain.answer = False, True
    assert brain._handle("üç") == "ok" and len(brain.asked) == 2


def test_switched_off_means_the_old_message(brain):
    known("claude_code")
    accounts.set_switches(False)
    assert not accounts.switches() and brain._handle("bir") == str(LIMIT) and not brain.stand and not brain.shown[1:]


def test_turning_it_off_goes_back_to_the_chosen_model(brain):
    known("claude_code")
    brain.fakes["claude_code"] = Fake(("done", {"message": "ok"}))
    brain._handle("bir")
    accounts.set_switches(False)
    assert brain._handle("iki") == str(LIMIT) and not brain.stand


def test_other_errors_do_not_switch(brain):
    known("claude_code")
    brain.model = Fake(ModelError("Modele ulaşılamadı. Bağlantını denetle."))
    assert "ulaşılamadı" in brain._handle("bir") and not brain.stand


def test_all_used_up_ends_with_the_error(brain):
    known("claude_code", "openrouter")
    brain.fakes["claude_code"], brain.fakes["openrouter"] = Fake(ModelError("Claude kullanım hakkın şimdilik doldu.", 429)), Fake(ModelError("x", 402))
    assert brain._handle("bir") == "x" and brain.failed and not brain.stand
    assert {"chatgpt", "claude_code", "openrouter:free"} == set(brain.spent)


def test_model_that_cannot_open_is_passed_over(brain):
    known("claude_code", "openrouter")

    class Broken(Fake):
        def warm_up(self):
            raise ModelError("açılmadı")
    brain.fakes["claude_code"], brain.fakes["openrouter"] = Broken(None), Fake(("done", {"message": "ok"}))
    assert brain._handle("bir") == "ok" and brain.stand[0] == "openrouter"


def test_busy_is_not_called_used_up_and_waits_less(brain):
    known("claude_code", "openai")
    brain.model = Fake(ModelError("çok sık", 429, busy=True))
    brain.fakes["claude_code"] = Fake(("done", {"message": "ok"}))
    assert brain._handle("bir") == "ok" and any("cevap vermedi" in t for _, t, _ in brain.shown)
    assert brain.stand[3] - time.monotonic() <= stand_in.PAUSE


def test_stopping_does_not_switch(brain):
    known("claude_code")

    class Stops(Fake):
        def __call__(self, messages):
            brain.cancel.set()
            raise LIMIT
    brain.model = Stops(None)
    brain._handle("bir")
    assert not brain.stand


def test_unfinished_steps_are_told_next_time(brain):
    known()
    brain.model = Fake(("click", {"id": 1}), LIMIT, ("done", {"message": "ok"}))
    accounts.set_switches(False)
    brain.handle("uzun iş")
    assert "yarım kaldı" in brain.talk[-1] and "Tıkla" in brain.talk[-1]
    brain.handle("devam et bakalım işe")
    assert "yarım kaldı" in brain.model.seen[-1]


def test_new_choice_forgets_the_stand_in(brain):
    known("claude_code")
    brain.fakes["claude_code"] = other = Fake(("done", {"message": "ok"}))
    brain._handle("bir")
    brain.drop_stand(forget=True)
    assert not brain.stand and not brain.spent and other.closed


@pytest.mark.parametrize("language", ["en", "es", "fr", "de", "pt"])
def test_shown_in_every_language(language):
    dil.use(language)
    try:
        for t in ("ChatGPT kullanım hakkı doldu, Claude ile sürüyor", "ChatGPT cevap vermedi, Claude ile sürüyor", "ChatGPT kullanım hakkı doldu. İş Gemini ile sürsün mü? Kullandıkça ücret yazılır."):
            said = dil.say(t)
            assert said != t and "ChatGPT" in said and "\\" not in said
    finally:
        dil.use("tr")


def test_agent_without_a_stand_in_still_fails():
    with pytest.raises(ModelError):
        Agent(Desk([OK]), Fake(LIMIT), lambda q: True, threading.Event()).run("hedef")
