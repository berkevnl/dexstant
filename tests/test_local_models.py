import io
import json
import threading

import pytest

from dexstant import local_models as lm
from dexstant.steps import ModelError


def best(vram, ram):
    return [i for i, r in lm.rate({"vram": vram, "ram": ram}).items() if r == "önerilen"]


@pytest.mark.parametrize("vram,ram,model", [(8, 15.6, "qwen3.5:4b"), (12, 32, "qwen3.5:9b"), (24, 64, "qwen3.5:27b"), (6, 16, "qwen3.5:4b"), (0, 16, "qwen3.5:2b")])
def test_recommendation_fits_the_computer(vram, ram, model):
    assert best(vram, ram) == [model]


def test_nothing_recommended_on_a_weak_computer():
    assert best(0, 4) == []


def test_too_big_for_users_laptop():
    r = lm.rate({"vram": 8, "ram": 15.6})
    assert r["qwen3.5:9b"] == "yavaş" and r["qwen3.5:27b"] == "büyük"


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setattr(lm, "ensure_running", lambda: True)
    monkeypatch.setattr(lm.shutil, "disk_usage", lambda p: type("D", (), {"free": 100e9}))

    def reply(*lines):
        monkeypatch.setattr(lm.urllib.request, "urlopen", lambda *a, **k: io.BytesIO("\n".join(map(json.dumps, lines)).encode()))
    return reply


def test_pull_reports_progress(server):
    server({"status": "pulling", "digest": "a", "total": 3300000000, "completed": 1650000000}, {"status": "success"})
    seen = []
    assert lm.pull("qwen3.5:4b", seen.append, threading.Event()) is True
    assert seen == [50]


def test_pull_error_and_early_end_are_not_success(server):
    for lines in ([{"error": "yok"}], [{"status": "pulling manifest"}]):
        server(*lines)
        with pytest.raises(ModelError):
            lm.pull("qwen3.5:4b", lambda p: None, threading.Event())


def test_pull_can_be_cancelled_and_only_takes_listed_models(server):
    c = threading.Event()
    c.set()
    server({"status": "success"})
    assert lm.pull("qwen3.5:4b", lambda p: None, c) is False
    with pytest.raises(ModelError):
        lm.pull("baska/model", lambda p: None, threading.Event())


def test_full_disk_is_explained(server, monkeypatch):
    monkeypatch.setattr(lm.shutil, "disk_usage", lambda p: type("D", (), {"free": 1e9}))
    with pytest.raises(ModelError, match="yer"):
        lm.pull("qwen3.5:4b", lambda p: None, threading.Event())


def test_local_model_reads_one_step():
    m = lm.OllamaModel(post=lambda *a: {"message": {"content": '{"action":"click","id":2,"text":null}'}})
    assert m([{"content": "s"}, {"content": "u"}]) == ("click", {"id": 2})


def failing(monkeypatch, code, body):
    from dexstant import api_models

    def urlopen(*a, **k):
        raise api_models.urllib.error.HTTPError("u", code, "", {}, io.BytesIO(body))
    monkeypatch.setattr(api_models.urllib.request, "urlopen", urlopen)
    with pytest.raises(ModelError) as e:
        lm.OllamaModel("qwen3.5:4b")([{"content": "s"}, {"content": "u"}])
    return str(e.value)


def test_ollama_errors_are_explained(monkeypatch):
    """Ollama hatayı düz metin yollar; bu, programı AttributeError ile düşürüyordu."""
    monkeypatch.setattr(lm, "installed", lambda: [])
    assert "bilgisayarında yok" in failing(monkeypatch, 404, b'{"error":"model not found"}')
    assert "more system memory" in failing(monkeypatch, 500, b'{"error":"model requires more system memory"}')


def test_closed_ollama_is_started_once(monkeypatch):
    calls, opened = [], []

    def post(*a):
        calls.append(1)
        if len(calls) == 1:
            raise ModelError("Modele ulaşılamadı. Bağlantını denetle.")
        return {"message": {"content": '{"step": "done"}'}}
    monkeypatch.setattr(lm, "installed", lambda: None)
    monkeypatch.setattr(lm, "ensure_running", lambda: opened.append(1) or True)
    m = lm.OllamaModel("qwen3.5:4b", post=post)
    assert m._wait("u", {}, {}, 5)["message"] and len(calls) == 2 and opened == [1]


def test_small_model_sees_the_schema_and_examples():
    """Ollama şemayı modele göstermez; görmeyen küçük model Not Defteri'ni bile açamıyordu."""
    sent = []
    m = lm.OllamaModel(post=lambda *a: sent.append(a[2]) or {"message": {"content": '{"action":"open_app","name":"Not Defteri","text":null}'}})
    assert m([{"content": "s"}, {"content": "u"}]) == ("open_app", {"name": "Not Defteri"})  # adı yanlış alana yazsa da anlaşılır
    system = sent[0]["messages"][0]["content"]
    assert system.startswith("s") and '"open_app"' in system and "Örnekler" in system
