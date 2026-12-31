"""Zamanlanmış işler ve talimatlar."""
import datetime as d
import json
import threading

import pytest

from dexstant import accounts, app, dil, memory, saved, schedule, windows
from dexstant.agent import Agent
from dexstant.commands import parse
from test_hand import DONE, Desk

ALARM = app.chime.alarm  # conftest denemelerde susturur
NOW = d.datetime(2026, 12, 26, 21, 0)  # cumartesi


@pytest.fixture(autouse=True)
def folder(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setattr(windows, "locked", lambda: False)
    monkeypatch.setattr(app.time, "sleep", lambda s: None)
    return tmp_path


def add(when, goal="haberleri özetle", now=NOW):
    problem, job = schedule.save(schedule.from_model(when, goal), now)
    return problem or job["next"]


@pytest.mark.parametrize("when, want", [
    ("once 2026-12-27 09:00", "2026-12-27T09:00:00"), ("once 2026-12-26 20:59", "past"), ("daily 09:00", "2026-12-27T09:00:00"), ("daily 21:30", "2026-12-26T21:30:00"), ("daily 9:00", "2026-12-27T09:00:00"),
    ("weekly 1,3 09:00", "2026-12-28T09:00:00"), ("weekly 6 20:00", "2027-01-02T20:00:00"), ("monthly 15 09:00", "2027-01-15T09:00:00"), ("every 30", "2026-12-26T21:30:00"), ("DAILY 09:00 screen", "2026-12-27T09:00:00"),
    ("every 1", "time"), ("weekly 09:00", "days"), ("weekly 8 09:00", "days"), ("daily 25:00", "time"), ("yarın", "time"), ("", "time"), ("once 2026-13-01 09:00", "time"), ("monthly 40 09:00", "time"),
])
def test_times_from_the_model(when, want):
    assert add(when) == want


def test_short_month_uses_its_last_day_and_new_year_is_crossed():
    job = schedule._clean({"goal": "x", "kind": "monthly", "day": 31, "time": "09:00"})
    assert schedule.next_time(job, d.datetime(2027, 1, 31, 10)) == d.datetime(2027, 2, 28, 9)


def test_once_ends_and_routine_moves_on():
    add("once 2026-12-26 21:10", "a")
    add("daily 21:10", "b")
    later = NOW + d.timedelta(minutes=10)
    assert [j["goal"] for j in schedule.due(later)] == ["a", "b"] and schedule.due(NOW) == [] and schedule.wait(NOW) == 20.0
    for j in schedule.due(later):
        schedule.started(j["id"], later)
        schedule.finished(j["id"], True, "tamam")
    assert schedule.due(later) == [] and [(j["goal"], j["on"], j["next"]) for j in schedule.jobs()] == [("b", True, "2026-12-27T21:10:00")]  # yapılan geçici iş listeden kalktı


def test_failed_once_job_stays_a_week_and_can_be_rescheduled():
    add("once 2026-12-26 21:10", "a")
    later, job = NOW + d.timedelta(minutes=10), schedule.jobs()[0]
    schedule.started(job["id"], later)
    schedule.tidy(later)  # iş sürerken uygulama kapanmış
    assert schedule.jobs()[0]["ok"] is False
    assert schedule.save({**job, "date": "2026-12-28"}, later)[1]["ok"] is None
    schedule.started(job["id"], later)
    schedule.finished(job["id"], False, "olmadı")
    schedule.tidy(later + d.timedelta(days=6))
    assert len(schedule.jobs()) == 1
    schedule.tidy(later + d.timedelta(days=8))
    assert schedule.jobs() == []


def test_run_now_does_not_drop_a_job_that_is_still_waiting():
    add("once 2026-12-28 21:10", "a")
    schedule.finished(schedule.jobs()[0]["id"], True, "tamam")
    assert schedule.jobs()[0]["on"]


def test_edit_keeps_the_job_and_switch_pauses_it():
    add("daily 09:00")
    job = schedule.jobs()[0]
    assert schedule.save({**job, "kind": "weekly", "days": [7], "goal": "yeni"}, NOW)[0] == "" and len(schedule.jobs()) == 1 and schedule.jobs()[0]["id"] == job["id"]
    assert schedule.switch(job["id"], False, NOW) == "" and schedule.due(NOW + d.timedelta(days=9)) == []
    assert schedule.switch(job["id"], True, NOW) == "" and schedule.jobs()[0]["next"] == "2026-12-27T09:00:00"
    assert schedule.save({**job, "id": "yok"}, NOW)[0] == "gone" and schedule.save({**job, "goal": " "}, NOW)[0] == "empty"


@pytest.fixture
def helper(monkeypatch):
    sent = []
    monkeypatch.setattr(app, "notify", lambda title, text, note="", silent=False: sent.append((title, text)))
    a = app.Assistant(emit=lambda kind, data=None: None, log=lambda s: None)
    a.ready, a.sent = True, sent
    return a


def test_clock_starts_a_due_job_once(helper):
    add("daily 21:10")
    helper.check_clock(NOW)
    assert helper.jobs.empty()
    late = NOW + d.timedelta(minutes=40)
    helper.check_clock(late)
    helper.check_clock(late)
    assert helper.jobs.get_nowait()[0] == "timed" and helper.jobs.empty()


def test_clock_waits_while_busy_talking_or_locked(helper, monkeypatch):
    add("once 2026-12-26 21:10")
    late = NOW + d.timedelta(minutes=11)
    helper.listener.set_busy(True)
    helper.check_clock(late)
    helper.listener.set_busy(False)
    monkeypatch.setattr(windows, "locked", lambda: True)
    helper.check_clock(late)
    assert helper.jobs.empty() and schedule.due(late)
    monkeypatch.setattr(windows, "locked", lambda: False)
    helper.check_clock(late)
    assert not helper.jobs.empty()


def test_job_missed_by_hours_is_reported_not_done(helper):
    add("once 2026-12-26 21:10")
    add("daily 21:10", "b")
    helper.check_clock(NOW + d.timedelta(hours=3))
    assert helper.jobs.empty() and [s[0] for s in helper.sent] == ["Zamanlanmış iş kaçırıldı"] * 2
    assert [j["on"] for j in schedule.jobs()] == [True, False] and schedule.jobs()[1]["ok"] is False


class Brain(app.Brain):
    def __init__(self, reply="Üç haber var."):
        self.desk, self.model, self.talk, self.log = Desk(), object(), ["Kullanıcı: selam"], lambda s: None
        self.confirm, self.cancel, self.on_step, self.seen, self.reply = None, threading.Event(), None, [], reply
        self.last = ("önceki iş", ["adım"])

    def warm_up(self):
        pass

    def _handle(self, text, guide=""):
        self.seen.append((text, self.background, self.timed, self.talk))
        self.asked_model, self.steps = True, ["x"]
        return self.reply


def test_timed_job_runs_reports_and_leaves_the_chat_alone(helper):
    add("daily 21:10", "haberleri **özetle**")
    b = Brain()
    helper._do_timed(b, schedule.jobs()[0])
    assert b.seen == [("haberleri **özetle**", True, True, [])] and b.last == ("önceki iş", ["adım"]) and b.talk == ["Kullanıcı: selam"] and not b.timed
    assert [s[0] for s in helper.sent] == ["Zamanlanmış iş tamamlandı"] and "Üç haber" in helper.sent[0][1]
    assert schedule.jobs()[0]["ok"] is True and schedule.jobs()[0]["result"] == "Üç haber var."


def test_screen_job_can_be_stopped_before_it_starts(helper):
    add("daily 21:10 screen")
    helper.cancel.set()
    b = Brain()
    helper._do_timed(b, schedule.jobs()[0])
    assert b.seen == [] and helper.sent == [] and schedule.jobs()[0]["ok"] is False


def test_reminder_needs_no_model(helper, monkeypatch):
    rang = []
    monkeypatch.setattr(app.chime, "alarm", lambda: rang.append(1))
    add("every 10", "Hatırlat: su iç")
    b = Brain()
    helper._do_timed(b, schedule.jobs()[0])
    assert b.seen == [] and helper.sent == [("Hatırlatma", "su iç")] and rang == [1]


def test_planned_shutdown_warns_instead_of_asking(helper, monkeypatch):
    done, waited = [], []
    b = Brain()
    b.timed, b.saying = True, "bilgisayarı kapat"
    monkeypatch.setattr(b.cancel, "wait", lambda s: waited.append(s))
    assert b._sure("?", lambda: done.append(1)) == "" and done == [1] and waited == [60] and helper.sent[0][0] == "Zamanlanmış iş 1 dakika sonra yapılacak"
    monkeypatch.setattr(b.cancel, "wait", lambda s: True)
    assert b._sure("?", lambda: done.append(2)) == "İptal ettim." and done == [1]


def plan(goal, answers, timed=False):
    desk, b = Desk(), Brain()
    agent = Agent(desk, lambda m: answers.pop(0), lambda q: True, threading.Event(), ask=False)
    if not timed:
        agent.schedule, agent.remember = b.plan, b.remember
    return agent.run(goal), desk.done


def test_model_plans_without_touching_anything():
    year = d.date.today().year + 1
    said, done = plan("yılbaşından sonra sabah dokuzda haberleri özetle", [("schedule_job", {"name": "yarın", "text": "x"}), ("schedule_job", {"name": f"once {year}-02-03 09:00", "text": "Haberleri özetle"})])
    assert said == f"Tamam, zamanlandı: Haberleri özetle. Zamanı: 03.02.{year} 09:00." and done == [] and schedule.jobs()[0]["goal"] == "Haberleri özetle" and not schedule.jobs()[0]["screen"]
    assert plan("her gün 9'da maç sonuçlarını bul", [("schedule_job", {"name": "daily 09:00 screen", "text": "Maç sonuçlarını bul"})])[0].startswith("Tamam, rutin işlere eklendi")
    assert len(schedule.jobs()) == 2 and not schedule.jobs()[0]["screen"]  # model eklese de kullanıcı ekran demedi


def test_screen_only_when_the_user_says_so():
    b = Brain()
    for b.saying, want in (("her gün 9'da haberleri aç", False), ("her gün 9'da haberleri ekranda aç", True)):
        b.plan("daily 09:00 screen", want and "a" or "b")
        assert next(j for j in schedule.jobs() if j["goal"] == (want and "a" or "b"))["screen"] is want


def test_running_job_or_screen_text_cannot_plan_more():
    assert plan("haberleri özetle", [("schedule_job", {"name": "daily 09:00", "text": "x"}), DONE])[0] == "Bitti."
    assert plan("her gün haberleri özetle", [("schedule_job", {"name": "daily 09:00", "text": "x"}), DONE], timed=True)[0] == "Bitti." and schedule.jobs() == []
    assert plan("sayfayı özetle", [("remember", {"text": "x"}), DONE])[0] == "Bitti." and memory.read() == ""


@pytest.mark.parametrize("text", ["her gün Chrome aç", "10 dakika sonra Spotify'ı aç", "yarın Spotify'ı kapat", "saat 5'te Chrome ve Spotify'ı aç", "her sabah Spotify'ı aç"])
def test_timed_wish_is_not_done_right_now(text):
    assert parse(text) is None


def test_instructions_are_read_before_every_job(monkeypatch):
    assert memory.told() == ""
    memory.write("Kısa cevap ver.\r\nMüzik deyince Spotify kullan.")
    assert memory.add("kısa cevap ver.") == "" and memory.add("Haberleri TRT'den al") == "" and len(memory.read().splitlines()) == 3 and memory.add("x" * 4000) == "full"
    asked = []

    class Agent:
        thought, steps, told, finished, ignored = 0.0, [], [], True, False
        __init__ = lambda self, *a, **k: None
        run = lambda self, goal, before, *a, **k: asked.append(before) or "Tamam."
    monkeypatch.setattr(app, "Agent", Agent)
    monkeypatch.setattr(accounts, "asks", lambda: False)
    app.Brain._handle(Brain(), "bir şarkı öner")
    assert "Müzik deyince Spotify kullan." in asked[0]


def test_remember_by_voice():
    b = Brain()
    assert b.handle("Şunu hatırla: toplantılarım 30 dakika olsun.") == "Tamam, talimatlara eklendi: toplantılarım 30 dakika olsun."
    assert memory.read() == "toplantılarım 30 dakika olsun." and b.seen == [] and memory.wants("bunu hatırlıyor musun") == ""


def test_answers_are_translated():
    dil.use("en")
    try:
        assert dil.say("Tamam, zamanlandı: News. Zamanı: 03.02.2027 09:00.") == "Done, scheduled: News. Time: 03.02.2027 09:00."
    finally:
        dil.use("tr")


def test_broken_file_does_not_stop_anything(folder):
    path = folder / "Dexstant" / "zamanli.json"
    path.parent.mkdir()
    path.write_text("{bozuk", encoding="utf-8")
    assert schedule.jobs() == [] and add("daily 09:00") and path.with_suffix(".bozuk").exists() and len(json.loads(path.read_text(encoding="utf-8"))) == 1


LISTS = {"tr": ("Zamanlanmış işlerimi göster", "Kayıtlı işlerimi aç", "Talimatlarımı göster"), "en": ("Show my reminders", "Show my saved jobs", "Open my instructions"), "es": ("Muestra mis tareas programadas", "Abre mis tareas guardadas", "Abre mis instrucciones"),
         "fr": ("Affiche mes rappels", "Montre mes tâches enregistrées", "Ouvre mes instructions"), "de": ("Zeige meine Erinnerungen", "Öffne meine gespeicherten Aufgaben", "Öffne meine Anweisungen"), "pt": ("Mostre meus lembretes", "Abra minhas tarefas salvas", "Abra minhas instruções")}


@pytest.mark.parametrize("language", LISTS)
def test_lists_open_and_reminders_read_right_in_every_language(language):
    dil.use(language)
    try:
        assert [(parse(t).kind, parse(t).arg) for t in LISTS[language]] == [("own", "zaman"), ("own", "isler"), ("own", "talimat")]
        b, shown = Brain(), []
        b.on_show = shown.append
        assert app.Brain._fast(b, parse(LISTS[language][0])) == "" and shown == ["zaman"]
        said = b.plan("daily 09:00", "Hatırlat: su iç")[1]
        goal = schedule.jobs()[0]["goal"]
        assert schedule.REMIND.fullmatch(goal)[1] == "su iç" and (language == "tr") == goal.startswith("Hatırlatma")
        assert (dil.say(said) == said) == (language == "tr")
    finally:
        dil.use("tr")


def test_every_text_the_app_says_is_translated():
    """dil.say(...) ve notify(...) içine yazılmış her sabit söz öteki dillerde de olmalı."""
    import pathlib
    import re
    found = set()
    for f in pathlib.Path(app.__file__).parent.glob("*.py"):
        text = f.read_text(encoding="utf-8")
        for call in re.findall(r"(?:dil\.say|\bsay)\((.*)", text):
            found |= {a or b for a, b in re.findall(r'(?<![\w])"([^"{}]*)"|(?<![\w])\'([^\'{}]*)\'', call.split("#")[0])}
    found = {t for t in found if re.search(r"[A-ZÇĞİÖŞÜ]\w+", t) and not re.search(r"[\\<]", t)}
    from dexstant import diller
    same = {"Dexstant", "Esc"}
    assert sorted(t for t in found - same if t not in dil._EN and t == _in(t, "en")) == []
    assert sorted(t for t in found - same if t in dil._EN and t not in diller.TEXTS) == []


def _in(text, language):
    dil.use(language)
    try:
        return dil.say(text)
    finally:
        dil.use("tr")


def test_alarm_is_soft_and_rings_even_when_the_listening_sound_is_off(monkeypatch):
    import sounddevice

    from dexstant import chime
    played = []
    monkeypatch.setattr(sounddevice, "play", lambda wave, rate: played.append((abs(wave).max(), len(wave) / rate)))
    monkeypatch.setattr(chime, "loud", "off")
    ALARM()
    assert 0.03 < played[0][0] < 0.15 and 2 < played[0][1] < 5


def test_reminder_does_not_wait_for_a_long_job(helper, monkeypatch):
    rang = []
    monkeypatch.setattr(app.chime, "alarm", lambda: rang.append(1))
    add("once 2026-12-26 21:10", "Rappel : boire")
    helper.listener.set_busy(True)
    helper.check_clock(NOW + d.timedelta(minutes=11))
    assert helper.sent == [("Hatırlatma", "boire")] and rang == [1] and helper.jobs.empty() and schedule.jobs() == []
