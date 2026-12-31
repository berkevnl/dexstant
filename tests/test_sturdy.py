"""Alışılmadık yazı ya da tek bir aksaklık, yapılmış işi hatalı göstermemeli ve hiçbir döngüyü durdurmamalı."""
import io
import json
import queue
import sys
import threading
import time

import pytest

from dexstant import accounts, actions, api_models, app, codex, history, memory, notify, ui
from test_assistant import FakeEars, a, ears, replies, say, wait  # noqa: F401

HALF = "tamam \ud83d bitti"  # emojinin yarısı: pencere adlarında ve model cevaplarında çıkabiliyor
SMILE = "Selamı gönderdim 😊"


def test_emoji_in_the_reply_does_not_turn_the_job_into_an_error(monkeypatch):
    """Pencereli exe'de olduğu gibi: çıktı eski Windows kodlamasıyla açılmış."""
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(io.BytesIO(), encoding="cp1254"))
    seen = []
    a = app.Assistant(emit=lambda kind, data=None: seen.append((kind, data)))
    a.brain = type("B", (), {"handle": lambda s, t: SMILE, "background": False, "thought": 0.0, "worked": None, "steps": [], "asked_model": False, "failed": False})()
    a._do(a.brain, "text", "selam yaz")
    assert ("reply", SMILE) in seen


@pytest.mark.parametrize("closed", [True, False])
def test_log_never_raises(monkeypatch, closed):
    out = io.TextIOWrapper(io.BytesIO(), encoding="cp1254")
    if closed:
        out.close()
    monkeypatch.setattr(sys, "stdout", out)
    app.Assistant().log(SMILE)
    app.Brain(lambda q: True, threading.Event()).log(SMILE)


def test_half_emoji_is_stored_and_files_stay_whole():
    accounts._write(deneme="eski")
    accounts._write(deneme=HALF)
    assert accounts._read()["deneme"].startswith("tamam") and not list(accounts._settings_path().parent.glob("*.yeni"))
    history.add(HALF, "ok", HALF, [HALF])
    memory.write(HALF)
    assert len(history.items()) == 1 and "bitti" in memory.read()


def test_settings_written_at_the_same_time_do_not_lose_each_other():
    threads = [threading.Thread(target=accounts._write, kwargs={f"k{i}": i}) for i in range(30)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert {f"k{i}" for i in range(30)} <= set(accounts._read())


def test_half_emoji_is_typed_without_an_error(monkeypatch):
    monkeypatch.setattr(actions, "_yield", lambda: None)
    sent = []
    monkeypatch.setattr(actions, "_send", lambda *k: sent.append(k))
    actions.type_text(HALF)
    assert len(sent) == len(HALF) - 1


def test_half_emoji_reaches_models_as_valid_text(monkeypatch):
    bodies = []

    def urlopen(req, timeout):
        bodies.append(json.loads(req.data.decode("utf-8")))
        return io.BytesIO(b"{}")
    monkeypatch.setattr(api_models.urllib.request, "urlopen", urlopen)
    api_models._post("https://x", {}, {"t": HALF, "s": SMILE}, 1)
    assert bodies == [{"t": "tamam ? bitti", "s": SMILE}]


def test_toast_survives_control_characters(monkeypatch):
    envs = []
    monkeypatch.setattr(notify.subprocess, "Popen", lambda *a, env, **k: envs.append(env) or 1)
    monkeypatch.setattr(notify, "_link", lambda: None)
    monkeypatch.setattr(notify.winreg, "SetValueEx", lambda *a: None)
    monkeypatch.setattr(notify.winreg, "CreateKey", lambda *a: io.BytesIO())
    assert notify.notify("a\0b", "satır\nç\x1b[1m" + HALF)
    assert envs[0]["DEXSTANT_TITLE"] == "ab" and envs[0]["DEXSTANT_TEXT"] == "satır\nç[1mtamam  bitti"


def test_window_keeps_updating_after_one_bad_event(monkeypatch):
    shown, closed = [], threading.Event()

    def js(code):
        if "patla" in code:
            raise RuntimeError("sayfa hatası")
        shown.append(code)
    api = type("A", (), {"_ready": threading.Event(), "_events": queue.Queue(), "_picked": None})()
    api._ready.set()
    api._window = type("W", (), {"evaluate_js": staticmethod(js), "events": type("E", (), {"closed": closed})})()
    layer = type("L", (), {"send": staticmethod(lambda kind, data: 1 / 0 if kind == "çizilemez" else None)})()
    for kind in ("patla", "çizilemez", "reply"):
        api._events.put((kind, "x"))
    t = threading.Thread(target=ui._pump, args=(api, layer), daemon=True)
    t.start()
    wait(lambda: any("reply" in s for s in shown))
    closed.set()
    api._events.put(("patla", "x"))
    t.join(2)
    assert not t.is_alive()  # pencere kapanınca biter


def test_wake_loop_survives_an_error(a, monkeypatch):  # noqa: F811
    heard = []

    def redirect(text, sure):
        heard.append(text)
        if len(heard) == 1:
            raise RuntimeError("beklenmeyen")
    monkeypatch.setattr(a, "_redirect", redirect)
    a.stt = lambda audio: audio
    threading.Thread(target=a._wake_loop, daemon=True).start()
    a.overheard.put(("bir", True, None))
    wait(lambda: heard == ["bir"])
    a.overheard.put(("iki", True, None))
    wait(lambda: heard == ["bir", "iki"])


def test_listening_survives_a_broken_microphone(a):  # noqa: F811
    """Çıkarılan mikrofon kapatılırken hata verir; sonraki dinleme yine çalışmalı."""
    a.ears = e = FakeEars()
    real = e.stream
    opened = []

    def stream():
        s = real()
        opened.append(s)
        if len(opened) == 1:
            s.close = lambda: 1 / 0
        return s
    e.stream = stream
    a.set_mic(True)
    wait(lambda: len(opened) == 1)
    a.set_mic(False)
    time.sleep(0.3)
    a.set_mic(True)
    wait(lambda: len(opened) == 2, 4)
