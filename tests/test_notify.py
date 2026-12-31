"""Arka plan bildiriminde ne yazdığı. Gerçek bildirim gönderilmez."""
import pytest

from dexstant import accounts, app, notify
from dexstant.steps import ModelError


@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setattr(app, "notify", lambda *a: out.append(a))
    monkeypatch.setattr(accounts, "load", lambda: {"provider": "chatgpt", "model": "gpt-6.1-terra"})
    monkeypatch.setattr(accounts, "asks", lambda: False)
    return out


def brain(answer):
    import threading
    b = app.Brain(lambda q: True, threading.Event(), log=lambda t: None, model=answer)
    b.warm_up = lambda: None
    return b


def test_notification_names_the_model_and_the_result(sent):
    assert brain(lambda messages: ("done", {"message": "Rapor hazır."})).handle("arka planda raporu özetle") == "Rapor hazır."
    assert sent == [("Arka plandaki iş bitti", "Rapor hazır.", "Model: GPT-6.1 Terra")]


def test_failure_is_not_announced_as_finished(sent):
    def fail(messages):
        raise ModelError("Hakkın doldu.")
    brain(fail).handle("arka planda raporu özetle")
    assert sent == [("Arka plandaki iş tamamlanamadı", "Hakkın doldu.", "Model: GPT-6.1 Terra")]


def test_logo_is_kept_outside_the_temporary_folder(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    kept = notify._logo()
    assert kept.is_relative_to(tmp_path) and kept.read_bytes() == notify.LOGO.read_bytes()
    kept.write_bytes(b"eski")
    assert notify._logo().read_bytes() == notify.LOGO.read_bytes()


def test_click_opens_the_chat_and_nothing_in_the_address_is_an_option(monkeypatch):
    import sys

    from dexstant import __main__, tray, ui
    asked = []
    monkeypatch.setattr(tray, "already_running", lambda chat=False: asked.append(chat) or True)
    monkeypatch.setattr(ui, "run", lambda *a, **k: asked.append("açıldı"))
    monkeypatch.setattr(sys, "argv", ["Dexstant.exe", "dexstant:sohbet", "--connect", "openai"])
    __main__.main()
    assert asked == [True]
    monkeypatch.setattr(tray, "already_running", lambda chat=False: False)
    monkeypatch.setattr(ui, "run", lambda mic, quiet=False, updated=False: asked.append((mic, quiet)))
    monkeypatch.setattr(sys, "argv", ["Dexstant.exe", "DEXSTANT:sohbet", "--text", "sil"])
    __main__.main()
    assert asked[-1] == (None, False)
    assert 'launch="dexstant:sohbet"' in notify._SCRIPT and notify._command().endswith('"%1"')
